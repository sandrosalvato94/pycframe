"""Tests of pack/unpack on random protocols, against a separate encoder.

Each seed gives a protocol with fields of every kind. The bytes of its messages come
from an encoder written here in Python, which reads the internal model: the generated
C must unpack them and pack the same bytes again. Every message is also tried cut at
every length and with every byte changed, in buffers of the exact size.
"""

import random
import struct

import pytest
from run_c import run_c
from test_crc import crc

from pycframe import Enum, Packet, Protocol, types
from pycframe.types import (
    ArrayType,
    BitfieldType,
    CrcType,
    EnumType,
    Kind,
    StructType,
    VarArrayType,
)

SEEDS = range(20)
INTEGERS = ["u8", "u16", "u32", "u64", "i8", "i16", "i32", "i64"]
UNSIGNED = INTEGERS[:4]
ALGORITHMS = {
    "u8": ["smbus", "xor", "sum", "sum_ones", "sum_twos"],
    "u16": ["modbus", "ccitt_false", "xmodem"],
    "u32": ["crc32"],
}
KINDS = [
    "integer",
    "integer",
    "float",
    "bool",
    "const",
    "array",
    "array",
    "enum",
    "enum_array",
    "bitfield",
    "reserved",
    "struct",
    "struct_array",
    "crc",
    "crc",
]


def encode_value(type_, endian, const, rng):
    """Return the bytes of a random value of the type, which is not a struct."""
    if isinstance(type_, EnumType):
        value = rng.choice(list(type_.values.values()))
        return value.to_bytes(type_.size, endian, signed=type_.base.kind is Kind.SIGNED)
    if isinstance(type_, BitfieldType):
        bits, word, used = type_.size * 8, 0, 0
        for group in type_.bits:
            value = group.reserved_value if group.name is None else rng.getrandbits(group.width)
            shift = used if type_.bit_order == "lsb" else bits - used - group.width
            word |= value << shift
            used += group.width
        return word.to_bytes(type_.size, endian)
    if type_.kind is Kind.BOOL:
        return bytes([rng.randrange(2)])
    if type_.kind is Kind.FLOAT:
        value = rng.choice([0.0, -1.5, 3.25e10, rng.uniform(-1e6, 1e6)])
        return struct.pack(("<" if endian == "little" else ">") + "fd"[type_.size // 8], value)
    low, high = type_.min_value, type_.max_value
    value = rng.choice([low, high, rng.randint(low, high)]) if const is None else const
    return value.to_bytes(type_.size, endian, signed=type_.kind is Kind.SIGNED)


def encode(struct_, default, rng, lengths):
    """Return the bytes of a random message.

    ``default`` is the byte order of the protocol. ``lengths`` tells how long the
    variable-length arrays are: "empty", "full" or "random".
    """
    wire = bytearray()
    places, counts = {}, {}
    maximums = {
        field.type.count: field.type.max_length
        for field in struct_.fields
        if isinstance(field.type, VarArrayType)
    }

    def element(field, type_):
        if isinstance(type_, StructType):
            return encode(type_, default, rng, lengths)
        return encode_value(type_, field.endian or default, field.const, rng)

    for field in struct_.fields:
        places[field.name] = len(wire)
        endian, type_ = field.endian or default, field.type
        if isinstance(type_, ArrayType):
            wire += b"".join(element(field, type_.element) for _ in range(type_.length))
        elif isinstance(type_, VarArrayType):
            wire += b"".join(element(field, type_.element) for _ in range(counts[type_.count]))
        elif isinstance(type_, CrcType):
            start = 0 if type_.start is None else places[type_.start]
            wire += crc(type_.algorithm, wire[start:]).to_bytes(type_.size, endian)
        elif field.name in maximums:
            largest = maximums[field.name]
            count = {"empty": 0, "full": largest}.get(lengths, rng.randint(0, largest))
            counts[field.name] = count
            wire += count.to_bytes(type_.size, endian)
        else:
            wire += element(field, type_)
    return bytes(wire)


class Generator:
    """Builds a random protocol, named ``rnd``, with the methods of ``Packet``."""

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.seed = seed
        self.count = 0
        self.enums = []

    def name(self, prefix):
        self.count += 1
        return f"{prefix}{self.count}"

    def endian(self, base):
        """Return the argument with the byte order of a field, if it can have one."""
        choice = self.rng.choice([None, None, "little", "big"])
        return {} if choice is None or getattr(types, base).size == 1 else {"endian": choice}

    def enum(self):
        """Return an enum and its only size, new or already used."""
        rng = self.rng
        if self.enums and rng.random() < 0.4:
            return rng.choice(self.enums)
        base = rng.choice(INTEGERS)
        type_ = getattr(types, base)
        values = {type_.min_value, type_.max_value} if rng.random() < 0.3 else set()
        while len(values) < rng.randint(1, 5):
            values.add(rng.randint(max(type_.min_value, -300), min(type_.max_value, 300)))
        enum = Enum(self.name("en"), {f"V{i}": value for i, value in enumerate(sorted(values))})
        self.enums.append((enum, base))
        return enum, base

    def array(self, *, small=False):
        """Return the arguments with the length of an array."""
        rng = self.rng
        var_length = rng.random() < 0.5
        length = rng.randint(1, 4)
        if var_length and not small and rng.random() < 0.15:
            length = rng.choice([255, 256, 300])  # the last ones need a length of 16 bits
        return {"length": length, "var_length": var_length}

    def bitfield(self, packet, field):
        rng = self.rng
        base = rng.choice(UNSIGNED)
        order = rng.choice(["lsb", "msb"])
        bits = getattr(packet, f"bitfield_{base}")(field, bit_order=order, **self.endian(base))
        left = getattr(types, base).size * 8
        named = False
        while left:
            width = min(left, rng.choice([1, 1, 2, 3, 5, 8, 12, 16, 31, 32, 33, 64]))
            # Reserved bytes are another kind of field: here at least one group has a name.
            if rng.random() < 0.25 and (named or left > width):
                bits.reserved(width, rng.getrandbits(width) if rng.random() < 0.5 else 0)
            elif width == 1:
                bits.bit(self.name("b"))
                named = True
            else:
                bits.bits(self.name("b"), width)
                named = True
            left -= width

    def packet(self, name, levels=0, depth=0, start=None):
        """Return a packet inside ``levels`` arrays and ``depth`` other packets."""
        rng = self.rng
        packet = Packet(name)
        if start:
            start(packet)
        base = rng.choice(INTEGERS)
        getattr(packet, base)(self.name("f"), **self.endian(base))  # a member is needed
        for _ in range(rng.randint(0, 7)):
            kind, field = rng.choice(KINDS), self.name("f")
            if kind == "integer":
                base = rng.choice(INTEGERS)
                scale = {}
                if rng.random() < 0.3:
                    scale = {
                        "factor": rng.choice([0.01, -2, 1, 1e-5]),
                        "offset": rng.choice([0, -40, 2.5]),
                        "phys_type": rng.choice(["float", "double"]),
                    }
                getattr(packet, base)(field, **self.endian(base), **scale)
            elif kind == "float":
                base = rng.choice(["f32", "f64"])
                getattr(packet, base)(field, **self.endian(base))
            elif kind == "bool":
                packet.bool8(field)
            elif kind == "const":
                base = rng.choice(INTEGERS)
                low, high = getattr(types, base).min_value, getattr(types, base).max_value
                value = rng.choice([low, high, rng.randint(low, high)])
                getattr(packet, base)(field, const=value, **self.endian(base))
            elif kind == "array" and levels < 3:
                base = rng.choice([*INTEGERS, "f32", "f64", "bool8"])
                getattr(packet, f"array_{base}")(field, **self.array(), **self.endian(base))
            elif kind == "enum":
                enum, base = self.enum()
                getattr(packet, f"enum_{base}")(field, enum, **self.endian(base))
            elif kind == "enum_array" and levels < 3:
                enum, base = self.enum()
                method = getattr(packet, f"array_enum_{base}")
                method(field, enum, **self.array(), **self.endian(base))
            elif kind == "bitfield":
                self.bitfield(packet, field)
            elif kind == "reserved":
                base = rng.choice(UNSIGNED)
                high = getattr(types, base).max_value
                value = rng.choice([0, high, rng.randint(0, high)])
                getattr(packet, f"reserved_{base}")(value, **self.endian(base))
            elif kind == "struct" and depth < 3:
                packet.struct(field, self.packet(self.name("pk"), levels, depth + 1))
            elif kind == "struct_array" and levels < 3 and depth < 3:
                inner = self.packet(self.name("pk"), levels + 1, depth + 1)
                packet.array_struct(field, inner, **self.array(small=True))
            elif kind == "crc":
                base = rng.choice(["u8", "u16", "u32"])
                names = [field.name for field in packet._fields if field.name is not None]
                first = rng.choice([None, None, *names])
                method = getattr(packet, f"crc_{base}")
                method(field, rng.choice(ALGORITHMS[base]), start=first, **self.endian(base))
        if depth == 0:
            self.end(packet)
        return packet

    def end(self, packet):
        """Add what takes turns with the seeds, so that a few of them have every case."""
        pairs = [(base, name) for base, names in ALGORITHMS.items() for name in names]
        base, algorithm = pairs[self.seed % len(pairs)]
        length = (255, 256, 300)[self.seed % 3]  # the last ones need a length of 16 bits
        packet.array_u8(self.name("f"), length, var_length=True)
        getattr(packet, f"crc_{base}")(self.name("f"), algorithm, **self.endian(base))

    def protocol(self):
        rng = self.rng
        endian = rng.choice(["little", "big"])
        with_ids, with_sync = rng.random() < 0.5, rng.random() < 0.5
        id_base = rng.choice(["u8", "u16", "u32"])
        id_endian = self.endian(id_base)
        ids = rng.sample(range(256), 3)
        packets = []
        for index in range(rng.randint(1, 3)):
            start = None
            # Some messages have no ID, but not the first one.
            if with_ids and (index == 0 or rng.random() < 0.8):

                def start(packet, value=ids[index]):
                    if with_sync:
                        packet.u16("sync", const=0xA55A, endian="big")
                    getattr(packet, f"id_{id_base}")("kind", value, **id_endian)

            packets.append(self.packet(self.name("msg"), start=start))
        return Protocol("rnd", packets, endian=endian)


# The checks of one message, given its bytes. Every buffer has the exact size and is on
# the heap: the sanitizers of GCC see any other access.
HARNESS = """\
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "rnd_proto.h"

static int failures = 0;
static const char *sample = "";

#define CHECK(condition) \\
    do { \\
        if (!(condition)) { \\
            failures++; \\
            printf("%s: %s\\n", sample, #condition); \\
        } \\
    } while (0)

static uint8_t *copy_of(const uint8_t *data, size_t size)
{
    uint8_t *copy = malloc((size > 0u) ? size : 1u);

    memcpy(copy, data, size);
    return copy;
}

/* After an error nothing is written: neither the struct, nor the buffer, nor the length. */
#define TEST(MESSAGE, MAX_SIZE) \\
static void test_##MESSAGE(const uint8_t *wire, size_t size) \\
{ \\
    MESSAGE##_t *msg = malloc(sizeof *msg); \\
    MESSAGE##_t *other = malloc(sizeof *other); \\
    MESSAGE##_t *old = malloc(sizeof *old); \\
    uint8_t *in = copy_of(wire, size); \\
    uint8_t *out = malloc(size); \\
    size_t consumed = 99999u; \\
    size_t length = 99999u; \\
    \\
    memset(msg, 0xA5, sizeof *msg); \\
    memset(old, 0xA5, sizeof *old); \\
    CHECK(size <= MAX_SIZE); \\
    CHECK(MESSAGE##_unpack(msg, in, size, &consumed) == PCF_OK); \\
    CHECK(consumed == size); \\
    CHECK(MESSAGE##_pack(msg, out, size, &length) == PCF_OK); \\
    CHECK(length == size); \\
    CHECK(memcmp(out, wire, size) == 0); \\
    \\
    /* A buffer with one byte less. */ \\
    memset(out, 0xEE, size); \\
    length = 99999u; \\
    CHECK(MESSAGE##_pack(msg, out, size - 1u, &length) == PCF_ERR_BUF_TOO_SMALL); \\
    CHECK(length == 99999u); \\
    for (size_t i = 0u; i < size; i++) { \\
        CHECK(out[i] == 0xEEu); \\
    } \\
    \\
    /* The message cut at every length. */ \\
    for (size_t cut = 0u; cut < size; cut++) { \\
        uint8_t *part = copy_of(wire, cut); \\
        \\
        memset(other, 0xA5, sizeof *other); \\
        consumed = 99999u; \\
        CHECK(MESSAGE##_unpack(other, part, cut, &consumed) != PCF_OK); \\
        CHECK(consumed == 99999u); \\
        CHECK(memcmp(other, old, sizeof *other) == 0); \\
        free(part); \\
    } \\
    \\
    /* Every byte changed: an error, or a message that can be packed again. */ \\
    for (size_t i = 0u; i < size; i++) { \\
        static const uint8_t changes[3] = { 0xFFu, 0x01u, 0x80u }; \\
        \\
        for (size_t j = 0u; j < 3u; j++) { \\
            in[i] = (uint8_t)(wire[i] ^ changes[j]); \\
            memset(other, 0xA5, sizeof *other); \\
            consumed = 99999u; \\
            if (MESSAGE##_unpack(other, in, size, &consumed) == PCF_OK) { \\
                uint8_t *again = malloc(size); \\
                \\
                CHECK(consumed <= size); \\
                CHECK(MESSAGE##_pack(other, again, consumed, &length) == PCF_OK); \\
                CHECK(length == consumed); \\
                free(again); \\
            } else { \\
                CHECK(consumed == 99999u); \\
                CHECK(memcmp(other, old, sizeof *other) == 0); \\
            } \\
            in[i] = wire[i]; \\
        } \\
    } \\
    \\
    free(msg); \\
    free(other); \\
    free(old); \\
    free(in); \\
    free(out); \\
}
"""

# The function for all the messages must give the same struct as the one of the message.
COMMON = """\
        {
            static rnd_message_t any;
            static MESSAGE_t one;
            size_t consumed = 0u;

            memset(&any, 0xA5, sizeof any);
            memset(&one, 0xA5, sizeof one);
            CHECK(rnd_unpack(&any, wire, sizeof wire, &consumed) == PCF_OK);
            CHECK(consumed == sizeof wire);
            CHECK(any.kind == CONSTANT_KIND);
            CHECK(MESSAGE_unpack(&one, wire, sizeof wire, &consumed) == PCF_OK);
            CHECK(memcmp(&any.data.NAME, &one, sizeof one) == 0);
        }
"""


def write_main(folder, messages, samples):
    """Write the program that checks the bytes of each message, given by name."""
    lines = [HARNESS]
    for message in messages:
        name = f"rnd_{message.name}"
        lines.append(f"TEST({name}, {name.upper()}_MAX_SIZE)\n")
    lines.append("int main(void)\n{")
    for message in messages:
        name = f"rnd_{message.name}"
        for index, wire in enumerate(samples[message.name]):
            lines += [
                "    {",
                f"        static const uint8_t wire[{len(wire)}] = {{",
                f"            {', '.join(f'0x{byte:02X}u' for byte in wire)}",
                "        };",
                "",
                f'        sample = "{message.name}, sample {index}";',
                f"        test_{name}(wire, sizeof wire);",
            ]
            if message.id:
                common = COMMON.replace("MESSAGE", name).replace("CONSTANT", name.upper())
                lines.append(common.replace("NAME", message.name).rstrip("\n"))
            lines.append("    }")
    lines += ["", "    return failures;", "}", ""]
    (folder / "main.c").write_text("\n".join(lines), encoding="utf-8")


def random_samples(protocol, rng):
    """Return the bytes of some random messages, for each message of the protocol."""
    lengths = ["empty", "full", "random", "random", "random", "random"]
    return {
        message.name: [encode(message, protocol.endian, rng, choice) for choice in lengths]
        for message in protocol._structs
    }


@pytest.mark.parametrize("seed", SEEDS)
def test_random_protocol(tmp_path, seed):
    generator = Generator(seed)
    protocol = generator.protocol()
    protocol.generate(tmp_path, pack_unpack=True)
    samples = random_samples(protocol, generator.rng)
    for message in protocol._structs:
        for wire in samples[message.name]:
            assert message.min_size <= len(wire) <= message.max_size
    write_main(tmp_path, protocol._structs, samples)
    run_c(tmp_path)


def test_protocols_have_every_kind_of_field():
    # Proves that the seeds do not leave out a part of the generated code.
    source = ""
    for seed in SEEDS:
        protocol = Generator(seed).protocol()
        source += protocol.generate_header()
        source += "".join(repr(message) for message in protocol._structs)
    for text in (
        *(f"name='{name}'" for name in (*INTEGERS, "f32", "f64", "bool8")),
        *(f"algorithm='{name}'" for names in ALGORITHMS.values() for name in names),
        *("ArrayType", "VarArrayType", "EnumType", "BitfieldType", "StructType", "Scale("),
        *("bit_order='msb'", "endian='big'", "endian='little'", "is_id=True"),
        *("max_length=255", "max_length=300"),
    ):
        assert text in source, text


def test_wrong_bytes_are_found(tmp_path):
    # Proves that the program written by write_main, used by the other test, detects errors.
    packet = Packet("msg")
    packet.u16("a", endian="big")
    packet.crc_u16("crc", "modbus")
    protocol = Protocol("rnd", [packet])
    protocol.generate(tmp_path, pack_unpack=True)
    wire = encode(protocol._structs[0], "little", random.Random(0), "random")
    assert wire[2:] == crc("modbus", wire[:2]).to_bytes(2, "little")
    write_main(tmp_path, protocol._structs, {"msg": [wire, bytes([wire[0] ^ 1]) + wire[1:]]})
    with pytest.raises(AssertionError) as error:
        run_c(tmp_path)
    assert "msg, sample 1: rnd_msg_unpack(msg, in, size, &consumed) == PCF_OK" in str(error.value)
    assert "sample 0" not in str(error.value)

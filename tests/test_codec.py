"""Tests of the generated pack/unpack functions.

The bytes on the wire are written by hand: reading back what was just written would
not find an error made in the same way by both functions.
"""

import re
import subprocess
from itertools import pairwise
from pathlib import Path

import pytest
from run_c import FLAGS, run_c
from test_cgen_compiled import COMPILER

from pycframe import Enum, Packet, Protocol
from pycframe.cgen import generate_header
from pycframe.codec import generate_source
from pycframe.types import EnumType, Field, StructType, VarArrayType, u8

EXPECTED = Path(__file__).parent / "data" / "pack_unpack"
FILES = ["motor_proto.c", "motor_proto.h", "pcf_runtime.h"]

# Prints and counts the wrong conditions, so that one run shows all of them.
CHECK = """\
#include <stdio.h>
#include <string.h>

static int failures = 0;

#define CHECK(condition) \\
    do { \\
        if (!(condition)) { \\
            failures++; \\
            printf("line %d: %s\\n", __LINE__, #condition); \\
        } \\
    } while (0)

"""


def motor_protocol():
    direction = Enum("direction", {"FORWARD": 0, "REVERSE": 1})
    fault = Enum("fault", {"NONE": 0, "SENSOR": -300})
    status = Packet("status")
    status.u32("rpm")
    status.u16("legacy_id", endian="big")
    status.bool8("ready")
    status.i8("offset")
    status.i16("torque")
    status.f32("voltage")
    status.f64("energy", endian="big")
    status.u8("code")
    command = Packet("command")
    command.enum_u8("direction", direction)
    command.enum_i16("fault", fault, endian="big")
    command.enum_u8("previous", direction)
    history = Packet("history")
    history.u32("time")
    history.array_i16("samples", 4)
    history.array_enum_u8("directions", direction, 3)
    history.u8("code")
    log = Packet("log")
    log.u32("time")
    log.array_u8("data", 16, var_length=True)
    mode = Enum("mode", {"IDLE": 0, "RUN": 1, "FAULT": 0x0102})
    log.array_enum_u16("modes", mode, 300, var_length=True, endian="big")
    log.u32("total")
    report = Packet("report")
    alarms = report.bitfield_u8("alarms", bit_order="msb")
    alarms.bit("hot")
    alarms.bits("level", 7)
    flags = report.bitfield_u16("flags", endian="big")
    flags.bit("ready")
    flags.bits("mode", 3)
    flags.reserved(4, 5)
    flags.bits("load", 8)
    report.bitfield_u8("spare").reserved(8, 0xA5)
    report.bitfield_u8("padding").reserved(8)
    reading = Packet("reading")
    reading.enum_u8("unit", Enum("unit", {"VOLT": 0, "AMPERE": 1}))
    reading.array_i16("values", 8, var_length=True)
    survey = Packet("survey")
    survey.struct("last", reading)
    survey.array_struct("log", reading, 4, var_length=True)
    survey.u8("code")
    marker = Packet("marker")
    marker.u8("tag", const=0x5A)
    marker.u8("number")
    hello = Packet("hello")
    hello.u8("sync", const=0xAA)
    hello.u16("version", const=0x0102, endian="big")
    hello.i16("offset", const=-300)
    hello.u32("serial")
    hello.array_struct("markers", marker, 2)
    return Protocol("motor", [status, command, history, log, report, survey, hello])


def write_main(folder, includes, body):
    text = f"{includes}\n{CHECK}int main(void)\n{{\n{body}\n    return failures;\n}}\n"
    (folder / "main.c").write_text(text, encoding="utf-8")


def c_bytes(text):
    return ", ".join(f"0x{byte:02X}u" for byte in bytes.fromhex(text))


@pytest.mark.parametrize("name", ["motor_proto.h", "motor_proto.c"])
def test_complete_files(tmp_path, name):
    motor_protocol().generate(tmp_path, pack_unpack=True)
    assert sorted(path.name for path in tmp_path.iterdir()) == FILES
    assert (tmp_path / name).read_bytes() == (EXPECTED / name).read_bytes()


@pytest.mark.skipif(COMPILER is None, reason="no C compiler (gcc or clang) on the PATH")
def test_files_compile(tmp_path):
    motor_protocol().generate(tmp_path, pack_unpack=True)
    command = [COMPILER, *FLAGS, "-fsyntax-only", "motor_proto.c"]
    result = subprocess.run(command, check=False, cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_run_c_finds_failures(tmp_path):
    # Proves that CHECK and run_c, used by the other tests, detect errors.
    write_main(tmp_path, "", "    CHECK(1 + 1 == 2);\n    CHECK(1 + 1 == 3);")
    with pytest.raises(AssertionError, match=r"1 \+ 1 == 3") as error:
        run_c(tmp_path)
    assert "1 + 1 == 2" not in str(error.value)


# Type, value in C and its bytes from the most significant one.
VALUES = [
    ("u8", "0xA5u", "A5"),
    ("i8", "-2", "FE"),
    ("bool8", "true", "01"),
    ("u16", "0x0102u", "01 02"),
    ("i16", "-292", "FE DC"),
    ("u32", "0x01020384u", "01 02 03 84"),
    ("i32", "-19088744", "FE DC BA 98"),
    ("f32", "-118.625f", "C2 ED 40 00"),
    ("u64", "UINT64_C(0x0102030405060788)", "01 02 03 04 05 06 07 88"),
    ("i64", "-INT64_C(81985529216486896)", "FE DC BA 98 76 54 32 10"),
    ("f64", "-118.625", "C0 5D A8 00 00 00 00 00"),
]


@pytest.mark.parametrize("endian", ["little", "big"])
def test_bytes_of_every_type(tmp_path, endian):
    # Each type with the byte order of the protocol, and with both explicit ones.
    packet = Packet("msg")
    wire, fields = [], []
    for order in (None, "little", "big"):
        for type_, value, big in VALUES:
            name = f"{type_}_{order}"
            one_byte = len(bytes.fromhex(big)) == 1
            options = {} if one_byte else {"endian": order}
            on_wire = big.split() if (order or endian) == "big" else big.split()[::-1]
            zeros = ["00"] * len(on_wire)
            zero = "false" if type_ == "bool8" else "0"
            getattr(packet, type_)(name, **options)
            getattr(packet, f"array_{type_}")(f"a_{name}", 3, **options)
            getattr(packet, f"array_{type_}")(f"one_{name}", 1, **options)
            wire += [*on_wire, *on_wire, *zeros, *on_wire, *on_wire]
            fields.append((name, value))
            fields += [(f"a_{name}[{i}]", v) for i, v in enumerate((value, zero, value))]
            fields.append((f"one_{name}[0]", value))
            getattr(packet, f"array_{type_}")(f"v_{name}", 4, var_length=True, **options)
            wire += ["02", *on_wire, *zeros]
            fields += [(f"v_{name}_length", "2u"), (f"v_{name}[0]", value), (f"v_{name}[1]", zero)]
            if type_ == "u16":  # a length of two bytes has the byte order of the array
                packet.array_u16(f"w_{name}", 300, var_length=True, **options)
                wire += ["00", "01"] if (order or endian) == "big" else ["01", "00"]
                wire += on_wire
                fields += [(f"w_{name}_length", "1u"), (f"w_{name}[0]", value)]
            if type_[0] in "ui":  # the same integer as an enum
                number = int.from_bytes(bytes.fromhex(big), signed=type_[0] == "i")
                enum = Enum(f"e_{type_}", {"ZERO": 0, "VALUE": number})
                constant = f"APP_E_{type_.upper()}_VALUE"
                getattr(packet, f"enum_{type_}")(f"e_{name}", enum, **options)
                getattr(packet, f"array_enum_{type_}")(f"ae_{name}", enum, 2, **options)
                wire += [*on_wire, *zeros, *on_wire]
                fields.append((f"e_{name}", constant))
                fields += [(f"ae_{name}[0]", "0"), (f"ae_{name}[1]", constant)]
    size = len(wire)
    protocol = Protocol("app", [packet], endian=endian)
    protocol.generate(tmp_path, pack_unpack=True)
    struct = protocol._structs[0]
    lines = [
        f"static const uint8_t wire[{size}] = {{{c_bytes(''.join(wire))}}};",
        "app_msg_t in, out;",
        f"uint8_t buf[{size + 1}];",
        "size_t length = 0u;",
        "memset(buf, 0xEE, sizeof buf);",
        "memset(&out, 0, sizeof out);",
        *(f"in.{name} = {value};" for name, value in fields),
        f"CHECK(APP_MSG_MIN_SIZE == {struct.min_size}u);",
        f"CHECK(APP_MSG_MAX_SIZE == {struct.max_size}u);",
        "CHECK(app_msg_pack(&in, buf, sizeof buf, &length) == PCF_OK);",
        f"CHECK(length == {size}u);",
        *(f"CHECK(buf[{i}] == wire[{i}]);" for i in range(size)),
        f"CHECK(buf[{size}] == 0xEEu);",
        "length = 0u;",
        "CHECK(app_msg_unpack(&out, wire, sizeof wire, &length) == PCF_OK);",
        f"CHECK(length == {size}u);",
        *(f"CHECK(out.{name} == {value});" for name, value in fields),
    ]
    write_main(tmp_path, '#include "app_proto.h"', "\n".join(f"    {line}" for line in lines))
    run_c(tmp_path)


def test_errors_and_limits(tmp_path):
    motor_protocol().generate(tmp_path, pack_unpack=True)
    wire = c_bytes("78563412 ABCD 01 FE DCFE 0040EDC2 C05DA80000000000 A5")
    body = f"""\
    static const uint8_t wire[23] = {{{wire}}};
    const motor_status_t in = {{0x12345678u, 0xABCDu, true, -2, -292, -118.625f, -118.625, 0xA5u}};
    motor_status_t out;
    uint8_t buf[23];
    size_t length = 99u;

    /* The exact size is enough. */
    CHECK(motor_status_pack(&in, buf, 23u, &length) == PCF_OK);
    CHECK(length == 23u);
    CHECK(memcmp(buf, wire, 23u) == 0);

    /* Every byte other than 0 is true. */
    buf[6] = 0x80u;
    CHECK(motor_status_unpack(&out, buf, 23u, &length) == PCF_OK);
    CHECK(out.ready);
    buf[6] = 0u;
    CHECK(motor_status_unpack(&out, buf, 23u, &length) == PCF_OK);
    CHECK(!out.ready);

    /* After an error nothing is written. */
    length = 99u;
    memset(buf, 0xEE, sizeof buf);
    CHECK(motor_status_pack(&in, buf, 22u, &length) == PCF_ERR_BUF_TOO_SMALL);
    CHECK(motor_status_pack(&in, buf, 0u, &length) == PCF_ERR_BUF_TOO_SMALL);
    CHECK(buf[0] == 0xEEu);
    out.rpm = 5u;
    CHECK(motor_status_unpack(&out, wire, 22u, &length) == PCF_ERR_BUF_TOO_SMALL);
    CHECK(out.rpm == 5u);
    CHECK(length == 99u);

    CHECK(motor_status_pack(NULL, buf, 23u, &length) == PCF_ERR_NULL_PTR);
    CHECK(motor_status_pack(&in, NULL, 23u, &length) == PCF_ERR_NULL_PTR);
    CHECK(motor_status_pack(&in, buf, 23u, NULL) == PCF_ERR_NULL_PTR);
    CHECK(motor_status_unpack(NULL, wire, 23u, &length) == PCF_ERR_NULL_PTR);
    CHECK(motor_status_unpack(&out, NULL, 23u, &length) == PCF_ERR_NULL_PTR);
    CHECK(motor_status_unpack(&out, wire, 23u, NULL) == PCF_ERR_NULL_PTR);
"""
    write_main(tmp_path, '#include "motor_proto.h"', body)
    run_c(tmp_path)


def test_wrong_enum_values(tmp_path):
    motor_protocol().generate(tmp_path, pack_unpack=True)
    body = """\
    motor_command_t in = {MOTOR_DIRECTION_REVERSE, MOTOR_FAULT_SENSOR, 0u};
    motor_command_t out = {9u, 9, 9u};
    uint8_t buf[4];
    size_t length = 99u;

    CHECK(motor_command_pack(&in, buf, 4u, &length) == PCF_OK);
    CHECK(buf[0] == 0x01u && buf[1] == 0xFEu && buf[2] == 0xD4u && buf[3] == 0x00u);

    /* A wrong value in each field: after the error nothing is written. */
    length = 99u;
    memset(buf, 0xEE, sizeof buf);
    in.direction = 2u;
    CHECK(motor_command_pack(&in, buf, 4u, &length) == PCF_ERR_BAD_ENUM);
    CHECK(motor_command_pack(&in, buf, 3u, &length) == PCF_ERR_BUF_TOO_SMALL);
    in.direction = MOTOR_DIRECTION_FORWARD;
    in.fault = 300;
    CHECK(motor_command_pack(&in, buf, 4u, &length) == PCF_ERR_BAD_ENUM);
    in.fault = MOTOR_FAULT_NONE;
    in.previous = 0xFFu;
    CHECK(motor_command_pack(&in, buf, 4u, &length) == PCF_ERR_BAD_ENUM);
    CHECK(buf[0] == 0xEEu && buf[1] == 0xEEu && buf[2] == 0xEEu && buf[3] == 0xEEu);
    {
        static const uint8_t wrong[3][4] = {
            {0x02u, 0xFEu, 0xD4u, 0x00u},
            {0x01u, 0xD4u, 0xFEu, 0x00u}, /* the right bytes in the wrong order */
            {0x01u, 0xFEu, 0xD4u, 0xFFu},
        };
        size_t i;

        for (i = 0u; i < 3u; i++) {
            CHECK(motor_command_unpack(&out, wrong[i], 4u, &length) == PCF_ERR_BAD_ENUM);
        }
        CHECK(motor_command_unpack(&out, wrong[0], 3u, &length) == PCF_ERR_BUF_TOO_SMALL);
    }
    CHECK(out.direction == 9u && out.fault == 9 && out.previous == 9u);
    CHECK(length == 99u);
"""
    write_main(tmp_path, '#include "motor_proto.h"', body)
    run_c(tmp_path)


def test_arrays(tmp_path):
    motor_protocol().generate(tmp_path, pack_unpack=True)
    wire = c_bytes("04030201 0100 FEFF 0300 FCFF 01 00 01 A5")
    body = f"""\
    static const uint8_t wire[16] = {{{wire}}};
    const motor_history_t good = {{0x01020304u, {{1, -2, 3, -4}}, {{1u, 0u, 1u}}, 0xA5u}};
    motor_history_t in = good, out;
    uint8_t buf[17];
    size_t length = 0u;
    size_t i;

    memset(buf, 0xEE, sizeof buf);
    CHECK(motor_history_pack(&in, buf, 16u, &length) == PCF_OK);
    CHECK(length == 16u);
    CHECK(memcmp(buf, wire, 16u) == 0);
    CHECK(buf[16] == 0xEEu);
    CHECK(motor_history_unpack(&out, wire, 16u, &length) == PCF_OK);
    CHECK(out.time == good.time && out.code == good.code);
    for (i = 0u; i < 4u; i++) {{
        CHECK(out.samples[i] == good.samples[i]);
    }}
    for (i = 0u; i < 3u; i++) {{
        CHECK(out.directions[i] == good.directions[i]);
    }}

    /* A wrong enum in each position: after the error nothing is written. */
    length = 99u;
    out.time = 5u;
    for (i = 0u; i < 3u; i++) {{
        memset(buf, 0xEE, sizeof buf);
        in = good;
        in.directions[i] = 2u;
        CHECK(motor_history_pack(&in, buf, 16u, &length) == PCF_ERR_BAD_ENUM);
        CHECK(buf[0] == 0xEEu && buf[15] == 0xEEu);

        memcpy(buf, wire, 16u);
        buf[12u + i] = 2u;
        CHECK(motor_history_unpack(&out, buf, 16u, &length) == PCF_ERR_BAD_ENUM);
    }}
    CHECK(out.time == 5u);
    CHECK(motor_history_pack(&good, buf, 15u, &length) == PCF_ERR_BUF_TOO_SMALL);
    CHECK(motor_history_unpack(&out, wire, 15u, &length) == PCF_ERR_BUF_TOO_SMALL);
    CHECK(length == 99u);
"""
    write_main(tmp_path, '#include "motor_proto.h"', body)
    run_c(tmp_path)


def test_variable_arrays(tmp_path):
    motor_protocol().generate(tmp_path, pack_unpack=True)
    wire = c_bytes("04030201 03 AABBCC 0002 0102 0001 0A090807")
    body = f"""\
    static const uint8_t wire[18] = {{{wire}}};
    static motor_log_t in, out, old;
    static uint8_t buf[MOTOR_LOG_MAX_SIZE];
    uint8_t bad[18];
    size_t length = 0u;
    size_t i;

    CHECK(MOTOR_LOG_MIN_SIZE == 11u && MOTOR_LOG_MAX_SIZE == 627u);
    memset(&old, 0x55, sizeof old);
    in.time = 0x01020304u;
    in.data_length = 3u;
    in.data[0] = 0xAAu;
    in.data[1] = 0xBBu;
    in.data[2] = 0xCCu;
    in.modes_length = 2u;
    in.modes[0] = MOTOR_MODE_FAULT;
    in.modes[1] = MOTOR_MODE_RUN;
    in.total = 0x0708090Au;

    /* The buffer needs only the bytes of the message. */
    CHECK(pack_exact(&in, 18u, &length, buf) == PCF_OK && length == 18u);
    CHECK(memcmp(buf, wire, 18u) == 0);
    out = old;
    CHECK(unpack_exact(&out, wire, 18u, &length) == PCF_OK && length == 18u);
    CHECK(out.time == in.time && out.total == in.total);
    CHECK(out.data_length == 3u && out.data[0] == 0xAAu && out.data[2] == 0xCCu);
    CHECK(out.modes_length == 2u && out.modes[0] == 0x0102u && out.modes[1] == 1u);
    /* The elements after the length are not touched. */
    CHECK(out.data[3] == 0x55u && out.modes[2] == 0x5555u);

    /* Truncated at every byte. */
    for (i = 0u; i < 18u; i++) {{
        CHECK_UNPACK_ERROR(wire, i, PCF_ERR_BUF_TOO_SMALL);
        CHECK_PACK_ERROR(i, PCF_ERR_BUF_TOO_SMALL);
    }}

    CHECK_WRONG_BYTE(4, 17u, PCF_ERR_LEN_OVERFLOW);
    CHECK_WRONG_BYTE(4, 255u, PCF_ERR_LEN_OVERFLOW);
    CHECK_WRONG_BYTE(4, 8u, PCF_ERR_BUF_TOO_SMALL);
    CHECK_WRONG_BYTE(8, 0xFFu, PCF_ERR_LEN_OVERFLOW);
    CHECK_WRONG_BYTE(9, 3u, PCF_ERR_BUF_TOO_SMALL);
    CHECK_WRONG_BYTE(11, 3u, PCF_ERR_BAD_ENUM);
    CHECK_WRONG_BYTE(13, 9u, PCF_ERR_BAD_ENUM);

    in.data_length = 17u;
    CHECK_PACK_ERROR(627u, PCF_ERR_LEN_OVERFLOW);
    in.data_length = 3u;
    in.modes_length = 301u;
    CHECK_PACK_ERROR(627u, PCF_ERR_LEN_OVERFLOW);
    in.modes_length = 2u;
    in.modes[1] = 7u;
    CHECK_PACK_ERROR(627u, PCF_ERR_BAD_ENUM);

    /* A wrong enum after the length is not part of the message. */
    in.modes_length = 1u;
    CHECK(pack_exact(&in, 16u, &length, buf) == PCF_OK && length == 16u);

    in.data_length = 0u;
    in.modes_length = 0u;
    CHECK(pack_exact(&in, 11u, &length, buf) == PCF_OK && length == MOTOR_LOG_MIN_SIZE);
    CHECK(unpack_exact(&out, buf, 11u, &length) == PCF_OK && length == 11u);
    CHECK(out.data_length == 0u && out.modes_length == 0u && out.total == in.total);

    in.data_length = 16u;
    in.modes_length = 300u;
    for (i = 0u; i < 300u; i++) {{
        in.modes[i] = (uint16_t)(i % 2u);
    }}
    CHECK_PACK_ERROR(626u, PCF_ERR_BUF_TOO_SMALL);
    CHECK(pack_exact(&in, 627u, &length, buf) == PCF_OK && length == MOTOR_LOG_MAX_SIZE);
    CHECK(unpack_exact(&out, buf, 627u, &length) == PCF_OK && length == 627u);
    CHECK(out.modes[299] == 1u && out.total == in.total);
"""
    write_main(tmp_path, exact_helpers("motor_log"), body + RANDOM_MESSAGES)
    run_c(tmp_path)


RANDOM_MESSAGES = """
    /* Random bytes, mostly small so that many messages are valid. */
    srand(1u);
    for (long n = 0; n < 50000; n++) {
        size_t size = (size_t)(rand() % 60);

        for (i = 0u; i < size; i++) {
            buf[i] = (uint8_t)((rand() % 3 != 0) ? (rand() % 3) : rand());
        }
        out = old;
        length = 99u;
        if (unpack_exact(&out, buf, size, &length) == PCF_OK) {
            size_t packed = 0u;
            uint8_t again[60];

            valid_messages++;
            CHECK(length <= size);
            CHECK(pack_exact(&out, length, &packed, again) == PCF_OK && packed == length);
            CHECK(memcmp(buf, again, length) == 0);
        } else {
            CHECK(length == 99u && memcmp(&out, &old, sizeof out) == 0);
        }
    }
    CHECK(valid_messages > 100);
"""


def exact_helpers(message):
    return EXACT_HELPERS.replace("MESSAGE", message)


# Buffers of the exact size on the heap: the sanitizers of GCC see any other access.
EXACT_HELPERS = """\
#include <stdlib.h>
#include "motor_proto.h"

static long valid_messages = 0;

static pcf_status_t unpack_exact(MESSAGE_t *msg, const uint8_t *wire, size_t size,
                                 size_t *consumed)
{
    uint8_t *copy = malloc((size > 0u) ? size : 1u);
    pcf_status_t status;

    memcpy(copy, wire, size);
    status = MESSAGE_unpack(msg, copy, size, consumed);
    free(copy);
    return status;
}

/* PCF_ERR_GENERIC if something was written after an error. */
static pcf_status_t pack_exact(const MESSAGE_t *msg, size_t size, size_t *length,
                               uint8_t *result)
{
    uint8_t *copy = malloc((size > 0u) ? size : 1u);
    pcf_status_t status;
    size_t i;

    memset(copy, 0xEE, (size > 0u) ? size : 1u);
    status = MESSAGE_pack(msg, copy, size, length);
    if (status == PCF_OK) {
        memcpy(result, copy, *length);
    } else {
        for (i = 0u; i < size; i++) {
            if (copy[i] != 0xEEu) {
                status = PCF_ERR_GENERIC;
            }
        }
    }
    free(copy);
    return status;
}

/* After an error the struct, the buffer and the length do not change. */
#define CHECK_UNPACK_ERROR(bytes, size, error) \\
    do { \\
        out = old; \\
        length = 99u; \\
        CHECK(unpack_exact(&out, bytes, size, &length) == error); \\
        CHECK(length == 99u && memcmp(&out, &old, sizeof out) == 0); \\
    } while (0)

#define CHECK_PACK_ERROR(size, error) \\
    do { \\
        length = 99u; \\
        CHECK(pack_exact(&in, size, &length, buf) == error); \\
        CHECK(length == 99u); \\
    } while (0)

#define CHECK_WRONG_BYTE(index, value, error) \\
    do { \\
        memcpy(bad, wire, sizeof bad); \\
        bad[index] = value; \\
        CHECK_UNPACK_ERROR(bad, sizeof bad, error); \\
    } while (0)
"""


# For each type: value of "rest", then the integer with the first group from the least and
# from the most significant bit. The groups are ready = 1 (1 bit), mode = 5 (3 bits),
# reserved = 9 (4 bits) and rest.
BITFIELDS = {
    "u8": (None, "9B", "D9"),
    "u16": ("0xC3u", "C3 9B", "D9 C3"),
    "u32": ("0x123456u", "12 34 56 9B", "D9 12 34 56"),
    "u64": ("UINT64_C(0x0123456789ABCD)", "01 23 45 67 89 AB CD 9B", "D9 01 23 45 67 89 AB CD"),
}


def test_bitfields(tmp_path):
    packet = Packet("msg")
    wire, reserved, values, too_large = [], [], [], []
    for type_, (rest, lsb, msb) in BITFIELDS.items():
        for bit_order, big in (("lsb", lsb.split()), ("msb", msb.split())):
            # Where the reserved bits are: the high half or the low half of the first byte.
            mask = ["00"] * (len(big) - 1)
            mask = [*mask, "F0"] if bit_order == "lsb" else ["0F", *mask]
            for endian in ("little", "big"):
                name = f"{type_}_{bit_order}_{endian}"
                options = {} if type_ == "u8" else {"endian": endian}
                field = getattr(packet, f"bitfield_{type_}")(name, bit_order=bit_order, **options)
                field.bit("ready")
                field.bits("mode", 3)
                field.reserved(4, 9)
                values += [(f"{name}.ready", "true"), (f"{name}.mode", "5u")]
                too_large.append((f"{name}.mode", "8u"))
                if rest:
                    width = len(big) * 8 - 8
                    field.bits("rest", width)
                    values.append((f"{name}.rest", rest))
                    if width > 8:  # 8 bits fill the uint8_t
                        too_large.append((f"{name}.rest", f"(UINT64_C(1) << {width})"))
                step = 1 if endian == "big" else -1
                wire += big[::step]
                reserved += mask[::step]
    size = len(wire)
    Protocol("app", [packet]).generate(tmp_path, pack_unpack=True)
    lines = [
        f"static const uint8_t wire[{size}] = {{{c_bytes(''.join(wire))}}};",
        f"static const uint8_t reserved[{size}] = {{{c_bytes(''.join(reserved))}}};",
        "app_msg_t good, in, out;",
        f"uint8_t buf[{size}];",
        "size_t length = 0u;",
        "size_t i;",
        "memset(&good, 0, sizeof good);",
        *(f"good.{name} = {value};" for name, value in values),
        "CHECK(app_msg_pack(&good, buf, sizeof buf, &length) == PCF_OK);",
        f"CHECK(length == {size}u);",
        *(f"CHECK(buf[{i}] == wire[{i}]);" for i in range(size)),
        # The value of the reserved bits does not matter on unpack.
        "for (i = 0u; i < sizeof buf; i++) {",
        "    buf[i] = (uint8_t)(wire[i] ^ reserved[i]);",
        "}",
        "memset(&out, 0, sizeof out);",
        "CHECK(app_msg_unpack(&out, buf, sizeof buf, &length) == PCF_OK);",
        *(f"CHECK(out.{name} == {value});" for name, value in values),
        "length = 99u;",
        "memset(buf, 0xEE, sizeof buf);",
    ]
    for name, value in too_large:
        lines += [
            "in = good;",
            f"in.{name} = {value};",
            "CHECK(app_msg_pack(&in, buf, sizeof buf, &length) == PCF_ERR_BAD_BITS);",
            f"in.{name} = {value} - 1u;",
            "CHECK(app_msg_pack(&in, out_buf, sizeof out_buf, &length) == PCF_OK);",
            "length = 99u;",
        ]
    lines += ["for (i = 0u; i < sizeof buf; i++) {", "    CHECK(buf[i] == 0xEEu);", "}"]
    lines.insert(3, f"uint8_t out_buf[{size}];")
    write_main(tmp_path, '#include "app_proto.h"', "\n".join(f"    {line}" for line in lines))
    run_c(tmp_path)


# For each type: value and its bytes from the most significant one.
RESERVED = {
    "u16": (0x1234, "12 34"),
    "u32": (0x01020384, "01 02 03 84"),
    "u64": (0x0102030405060788, "01 02 03 04 05 06 07 88"),
}


@pytest.mark.parametrize("endian", ["little", "big"])
def test_reserved_bytes(tmp_path, endian):
    item = Packet("item")
    item.u8("x")
    item.reserved_u8(0xA5)
    packet = Packet("msg")
    packet.reserved_u8(0x11)
    packet.u8("a")
    wire = ["11", "01"]
    for type_, (value, big) in RESERVED.items():
        for order in (None, "little", "big"):
            getattr(packet, f"reserved_{type_}")(value, endian=order)
            wire += big.split() if (order or endian) == "big" else big.split()[::-1]
    packet.struct("one", item)
    packet.array_struct("fixed", item, 2)
    packet.array_struct("variable", item, 3, var_length=True)
    packet.reserved_u16()
    packet.enum_u8("mode", Enum("mode", {"IDLE": 0, "RUN": 1}))
    packet.reserved_u8()
    wire += ["02", "A5", "03", "A5", "04", "A5"]
    wire += ["02", "05", "A5", "06", "A5", "00", "00", "01", "00"]
    size = len(wire)
    # Everything but a, the x of each item, the length and the mode.
    used = [1, *(size - i for i in (15, 13, 11, 9, 8, 6, 2))]
    Protocol("app", [packet], endian=endian).generate(tmp_path, pack_unpack=True)
    names = ["a", "one.x", "fixed[0].x", "fixed[1].x", "variable[0].x", "variable[1].x"]
    values = [*zip(names, range(1, 7)), ("variable_length", 2), ("mode", 1)]
    lines = [
        f"static const uint8_t wire[{size}] = {{{c_bytes(''.join(wire))}}};",
        "static app_msg_t in, out, old;",
        "static uint8_t buf[APP_MSG_MAX_SIZE];",
        f"uint8_t bad[{size}];",
        "size_t length = 0u;",
        "size_t i;",
        "memset(&old, 0x55, sizeof old);",
        f"CHECK(APP_MSG_MIN_SIZE == {size - 4}u && APP_MSG_MAX_SIZE == {size + 2}u);",
        *(f"in.{name} = {value}u;" for name, value in values),
        f"CHECK(pack_exact(&in, {size}u, &length, buf) == PCF_OK && length == {size}u);",
        *(f"CHECK(buf[{i}] == wire[{i}]);" for i in range(size)),
        # The value of the reserved bytes does not matter on unpack.
        *(f"buf[{i}] ^= 0xFFu;" for i in range(size) if i not in used),
        "out = old;",
        f"CHECK(unpack_exact(&out, buf, {size}u, &length) == PCF_OK && length == {size}u);",
        *(f"CHECK(out.{name} == {value}u);" for name, value in values),
        f"for (i = 0u; i < {size}u; i++) {{",
        "    CHECK_UNPACK_ERROR(wire, i, PCF_ERR_BUF_TOO_SMALL);",
        "    CHECK_PACK_ERROR(i, PCF_ERR_BUF_TOO_SMALL);",
        "}",
        f"CHECK_WRONG_BYTE({size - 2}, 2u, PCF_ERR_BAD_ENUM);",
        "CHECK(valid_messages == 0);",
    ]
    helpers = exact_helpers("app_msg").replace("motor_proto.h", "app_proto.h")
    write_main(tmp_path, helpers, "\n".join(f"    {line}" for line in lines))
    run_c(tmp_path)


def test_reserved_bytes_do_not_need_the_bits_variable(tmp_path):
    packet = Packet("msg")
    packet.u8("a")
    packet.reserved_u64(1)
    Protocol("app", [packet]).generate(tmp_path / "alone", pack_unpack=True)
    assert "bits" not in (tmp_path / "alone" / "app_proto.c").read_text(encoding="utf-8")

    packet = Packet("msg")
    packet.reserved_u64(1)
    packet.bitfield_u8("flags").bits("level", 8)
    Protocol("app", [packet]).generate(tmp_path / "mixed", pack_unpack=True)
    source = (tmp_path / "mixed" / "app_proto.c").read_text(encoding="utf-8")
    # Its size is that of the bitfield, not of the reserved bytes.
    assert source.count("uint32_t bits;") == 2
    assert "uint64_t bits;" not in source


def test_nested_packets_of_variable_size(tmp_path):
    motor_protocol().generate(tmp_path, pack_unpack=True)
    # last: unit, length, 1 value; log: length, an empty reading, one with 2 values; code
    wire = c_bytes("01 01 FEFF 02 00 00 01 02 0300 0400 07")
    body = f"""\
    static const uint8_t wire[14] = {{{wire}}};
    static motor_survey_t good, in, out, old;
    static uint8_t buf[MOTOR_SURVEY_MAX_SIZE];
    uint8_t bad[14];
    size_t length = 0u;
    size_t i;

    CHECK(MOTOR_SURVEY_MIN_SIZE == 4u && MOTOR_SURVEY_MAX_SIZE == 92u);
    memset(&old, 0x55, sizeof old);
    good.last.unit = MOTOR_UNIT_AMPERE;
    good.last.values_length = 1u;
    good.last.values[0] = -2;
    good.log_length = 2u;
    good.log[1].unit = MOTOR_UNIT_AMPERE;
    good.log[1].values_length = 2u;
    good.log[1].values[0] = 3;
    good.log[1].values[1] = 4;
    good.log[2].unit = 9u; /* after the length: not part of the message */
    good.log[2].values_length = 99u;
    good.code = 7u;

    in = good;
    CHECK(pack_exact(&in, 14u, &length, buf) == PCF_OK && length == 14u);
    CHECK(memcmp(buf, wire, 14u) == 0);
    out = old;
    CHECK(unpack_exact(&out, wire, 14u, &length) == PCF_OK && length == 14u);
    CHECK(out.last.unit == 1u && out.last.values_length == 1u && out.last.values[0] == -2);
    CHECK(out.log_length == 2u && out.log[0].unit == 0u && out.log[0].values_length == 0u);
    CHECK(out.log[1].unit == 1u && out.log[1].values_length == 2u);
    CHECK(out.log[1].values[0] == 3 && out.log[1].values[1] == 4 && out.code == 7u);
    CHECK(out.log[2].unit == 0x55u && out.log[1].values[2] == 0x5555);

    for (i = 0u; i < 14u; i++) {{
        CHECK_UNPACK_ERROR(wire, i, PCF_ERR_BUF_TOO_SMALL);
        CHECK_PACK_ERROR(i, PCF_ERR_BUF_TOO_SMALL);
    }}

    CHECK_WRONG_BYTE(0, 2u, PCF_ERR_BAD_ENUM);
    CHECK_WRONG_BYTE(1, 9u, PCF_ERR_LEN_OVERFLOW);
    CHECK_WRONG_BYTE(4, 5u, PCF_ERR_LEN_OVERFLOW);
    CHECK_WRONG_BYTE(4, 3u, PCF_ERR_BUF_TOO_SMALL);
    CHECK_WRONG_BYTE(5, 2u, PCF_ERR_BAD_ENUM);
    CHECK_WRONG_BYTE(7, 0xFFu, PCF_ERR_BAD_ENUM);
    CHECK_WRONG_BYTE(8, 9u, PCF_ERR_LEN_OVERFLOW);
    CHECK_WRONG_BYTE(8, 3u, PCF_ERR_BUF_TOO_SMALL);

    in.last.values_length = 9u;
    CHECK_PACK_ERROR(92u, PCF_ERR_LEN_OVERFLOW);
    in = good;
    in.log_length = 255u;
    CHECK_PACK_ERROR(92u, PCF_ERR_LEN_OVERFLOW);
    in = good;
    in.log[1].values_length = 9u;
    CHECK_PACK_ERROR(92u, PCF_ERR_LEN_OVERFLOW);
    in = good;
    in.last.unit = 2u;
    CHECK_PACK_ERROR(92u, PCF_ERR_BAD_ENUM);
    in = good;
    in.log[0].unit = 2u;
    CHECK_PACK_ERROR(92u, PCF_ERR_BAD_ENUM);
    in = good;
    in.log[1].unit = 2u;
    CHECK_PACK_ERROR(92u, PCF_ERR_BAD_ENUM);

    in = good;
    in.last.values_length = 8u;
    in.log_length = 4u;
    for (i = 0u; i < 4u; i++) {{
        in.log[i].unit = MOTOR_UNIT_VOLT;
        in.log[i].values_length = 8u;
    }}
    in.log[3].values[7] = -300;
    CHECK_PACK_ERROR(91u, PCF_ERR_BUF_TOO_SMALL);
    CHECK(pack_exact(&in, 92u, &length, buf) == PCF_OK && length == MOTOR_SURVEY_MAX_SIZE);
    CHECK(unpack_exact(&out, buf, 92u, &length) == PCF_OK && length == 92u);
    CHECK(out.log[3].values[7] == -300 && out.code == 7u);
"""
    write_main(tmp_path, exact_helpers("motor_survey"), body + RANDOM_MESSAGES)
    run_c(tmp_path)


def test_three_levels_of_arrays(tmp_path):
    point = Packet("point")
    flags = point.bitfield_u8("flags")
    flags.bit("on")
    flags.bits("level", 3)
    flags.reserved(4)
    point.array_u16("xy", 2, endian="big")
    point.enum_u8("kind", Enum("kind", {"FREE": 0, "FIXED": 1}))
    line = Packet("line")
    line.struct("start", point)
    line.array_struct("points", point, 2)
    line.u8("tag")
    shape = Packet("shape")
    shape.array_struct("lines", line, 2)
    shape.struct("origin", point)
    shape.u32("total")
    Protocol("app", [shape]).generate(tmp_path, pack_unpack=True)

    # Seven points, each with different values: flags, x and y big-endian, kind.
    points = [
        "lines[0].start",
        "lines[0].points[0]",
        "lines[0].points[1]",
        "lines[1].start",
        "lines[1].points[0]",
        "lines[1].points[1]",
        "origin",
    ]
    wire = c_bytes(
        "03 0101 0201 01  00 0102 0202 00  05 0103 0203 01  A1"
        "06 0104 0204 00  09 0105 0205 01  0A 0106 0206 00  A2"
        "0F 0107 0207 01  04030201"
    )
    levels = [1, 0, 2, 3, 4, 5, 7]
    on = [1, 0, 1, 0, 1, 0, 1]
    kinds = [1, 0, 1, 0, 1, 0, 1]
    values = [("lines[0].tag", "0xA1u"), ("lines[1].tag", "0xA2u"), ("total", "0x01020304u")]
    for i, name in enumerate(points):
        values += [
            (f"{name}.flags.on", "true" if on[i] else "false"),
            (f"{name}.flags.level", f"{levels[i]}u"),
            (f"{name}.xy[0]", f"0x010{i + 1}u"),
            (f"{name}.xy[1]", f"0x020{i + 1}u"),
            (f"{name}.kind", f"{kinds[i]}u"),
        ]
    lines = [
        f"static const uint8_t wire[48] = {{{wire}}};",
        "static app_shape_t good, in, out, old;",
        "static uint8_t buf[APP_SHAPE_MAX_SIZE];",
        "uint8_t bad[48];",
        "size_t length = 0u;",
        "memset(&old, 0x55, sizeof old);",
        *(f"good.{name} = {value};" for name, value in values),
        "in = good;",
        "CHECK(pack_exact(&in, 48u, &length, buf) == PCF_OK && length == 48u);",
        *(f"CHECK(buf[{i}] == wire[{i}]);" for i in range(48)),
        "CHECK(unpack_exact(&out, wire, 48u, &length) == PCF_OK && length == 48u);",
        *(f"CHECK(out.{name} == {value});" for name, value in values),
        "CHECK_PACK_ERROR(47u, PCF_ERR_BUF_TOO_SMALL);",
        "CHECK_UNPACK_ERROR(wire, 47u, PCF_ERR_BUF_TOO_SMALL);",
    ]
    for name, kind in zip(points, [5, 11, 17, 24, 30, 36, 43]):
        lines += [
            f"in = good; in.{name}.flags.level = 8u;",
            "CHECK_PACK_ERROR(48u, PCF_ERR_BAD_BITS);",
            f"in = good; in.{name}.kind = 2u;",
            "CHECK_PACK_ERROR(48u, PCF_ERR_BAD_ENUM);",
            f"CHECK_WRONG_BYTE({kind}, 2u, PCF_ERR_BAD_ENUM);",
        ]
    lines.append("CHECK(valid_messages == 0);")
    helpers = exact_helpers("app_shape").replace("motor_proto.h", "app_proto.h")
    write_main(tmp_path, helpers, "\n".join(f"    {line}" for line in lines))
    run_c(tmp_path)


def test_constants(tmp_path):
    # Every integer type in both byte orders, then constants inside arrays of structs.
    packet = Packet("msg")
    wire, names = [], []
    for order in ("little", "big"):
        for type_, _, big in VALUES:
            if type_[0] not in "ui":
                continue
            name = f"{type_}_{order}"
            number = int.from_bytes(bytes.fromhex(big), signed=type_[0] == "i")
            options = {} if type_.endswith("8") else {"endian": order}
            getattr(packet, type_)(name, const=number, **options)
            names.append((name, f"APP_MSG_{name.upper()}"))
            wire += big.split() if order == "big" else big.split()[::-1]
    constants = len(wire)
    item = Packet("item")
    item.u8("x")
    item.u8("mark", const=0x5A)
    packet.array_struct("fixed", item, 2)
    packet.array_struct("variable", item, 3, var_length=True)
    for array in ("fixed", "variable"):
        names += [(f"{array}[{i}].mark", "APP_ITEM_MARK") for i in (0, 1)]
    wire += ["01", "5A", "02", "5A", "02", "03", "5A", "04", "5A"]
    size = len(wire)
    Protocol("app", [packet]).generate(tmp_path, pack_unpack=True)
    values = [(value, big) for type_, value, big in VALUES if type_[0] in "ui"]
    lines = [
        f"static const uint8_t wire[{size}] = {{{c_bytes(''.join(wire))}}};",
        "static app_msg_t good, in, out, old;",
        "static uint8_t buf[APP_MSG_MAX_SIZE];",
        f"uint8_t bad[{size}];",
        "size_t length = 0u;",
        "size_t i;",
        "memset(&old, 0x55, sizeof old);",
        *(f"good.{name} = {macro};" for name, macro in names),
        "good.fixed[0].x = 1u; good.fixed[1].x = 2u; good.variable_length = 2u;",
        "good.variable[0].x = 3u; good.variable[1].x = 4u;",
        *(
            f"CHECK({macro} == {value});"
            for (_, macro), (value, _) in zip(names[: 2 * len(values)], values * 2)
        ),
        "in = good;",
        f"CHECK(pack_exact(&in, {size}u, &length, buf) == PCF_OK && length == {size}u);",
        *(f"CHECK(buf[{i}] == wire[{i}]);" for i in range(size)),
        "out = old;",
        f"CHECK(unpack_exact(&out, wire, {size}u, &length) == PCF_OK && length == {size}u);",
        *(f"CHECK(out.{name} == {macro});" for name, macro in names),
        # A wrong bit in each byte of the constants, on the wire.
        f"for (i = 0u; i < {constants}u; i++) {{",
        "    CHECK_WRONG_BYTE(i, (uint8_t)(wire[i] ^ 0x01u), PCF_ERR_BAD_CONST);",
        "}",
        *(f"CHECK_WRONG_BYTE({size - i}, 0x5Bu, PCF_ERR_BAD_CONST);" for i in (1, 3, 6, 8)),
    ]
    for name, macro in names:
        lines += [
            "in = good;",
            f"in.{name} = 0;",
            f"CHECK(in.{name} != {macro});",
            f"CHECK_PACK_ERROR({size}u, PCF_ERR_BAD_CONST);",
        ]
    lines += [
        "in = good; in.variable[2].mark = 0u; /* after the length */",
        f"CHECK(pack_exact(&in, {size}u, &length, buf) == PCF_OK);",
        f"CHECK_PACK_ERROR({size - 1}u, PCF_ERR_BUF_TOO_SMALL);",
        "CHECK(valid_messages == 0);",
    ]
    helpers = exact_helpers("app_msg").replace("motor_proto.h", "app_proto.h")
    write_main(tmp_path, helpers, "\n".join(f"    {line}" for line in lines))
    run_c(tmp_path)


def test_too_many_nested_arrays(tmp_path):
    packets = [Packet(name) for name in ("a", "b", "c", "d")]
    packets[0].array_u8("bytes", 2)
    for inner, outer in pairwise(packets):
        outer.array_struct("items", inner, 2)
    Protocol("app", packets[:3]).generate(tmp_path / "three", pack_unpack=True)
    protocol = Protocol("app", packets)
    message = "message 'd', field 'items[i].items[j].items[k].bytes': pack/unpack supports 3 nested"
    with pytest.raises(ValueError, match=re.escape(message)):
        protocol.generate(tmp_path / "four", pack_unpack=True)
    assert not (tmp_path / "four").exists()
    protocol.generate(tmp_path / "four")  # the header has no limit


@pytest.mark.skipif(COMPILER is None, reason="no C compiler (gcc or clang) on the PATH")
def test_largest_length_of_its_type(tmp_path):
    # A check that is always false is a warning, here an error.
    packet = Packet("msg")
    packet.array_u8("a", 255, var_length=True)
    packet.array_u16("b", 65535, var_length=True)
    item, outer = Packet("item"), Packet("outer")
    item.array_u8("c", 255, var_length=True)
    outer.array_struct("items", item, 2)
    Protocol("app", [packet, outer]).generate(tmp_path, pack_unpack=True)
    source = (tmp_path / "app_proto.c").read_text(encoding="utf-8")
    assert "PCF_ERR_LEN_OVERFLOW" not in source
    command = [COMPILER, *FLAGS, "-fsyntax-only", "app_proto.c"]
    result = subprocess.run(command, check=False, cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "fields",
    [
        [Field("n", u8), Field("x", u8), Field("a", VarArrayType(u8, "n", 4))],
        [Field("n", u8), Field("a", VarArrayType(u8, "n", 4, "bytes"))],
    ],
)
def test_lengths_of_the_model_not_supported(fields):
    # Packet never describes them, the internal model can.
    with pytest.raises(ValueError, match="field 'a': pack/unpack needs the length in elements"):
        generate_source("app", [StructType("msg", fields)], "little")


def test_every_function_has_one_return(tmp_path):
    motor_protocol().generate(tmp_path, pack_unpack=True)
    for name in ("motor_proto.c", "pcf_runtime.h"):
        for function in (tmp_path / name).read_text(encoding="utf-8").split("\n}\n"):
            assert function.count("return") <= 1


def test_only_the_header_by_default(tmp_path):
    protocol = motor_protocol()
    protocol.generate(tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["motor_proto.h"]
    header = (tmp_path / "motor_proto.h").read_text(encoding="utf-8")
    assert header == protocol.generate_header()
    assert "pcf_" not in header


def test_wrong_pack_unpack(tmp_path):
    with pytest.raises(ValueError, match="pack_unpack must be True or False, not 1"):
        motor_protocol().generate(tmp_path, pack_unpack=1)


@pytest.mark.parametrize(
    ("protocol", "field", "message"),
    [
        ("PCF", Field("a", u8), "protocol name 'PCF' is reserved for the runtime"),
        ("app", Field("NULL", u8), "member name 'NULL' is a C macro"),
        (
            "app",
            Field("min_size", u8, const=1),
            "size of message 'status' and field 'min_size' of struct 'status' give the same",
        ),
        (
            "app",
            Field("a", EnumType("status", u8, {"MIN_SIZE": 0})),
            "the minimum size of message 'status' and MIN_SIZE of enum 'status' give the same",
        ),
    ],
)
def test_names_that_clash_only_with_pack_unpack(protocol, field, message):
    struct = StructType("status", [field])
    assert generate_header(protocol, [struct])
    with pytest.raises(ValueError, match=message):
        generate_header(protocol, [struct], [struct])

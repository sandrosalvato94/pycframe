"""Tests of the CRCs and checksums: runtime, position of the bytes covered, errors.

The expected values come from a separate implementation, one bit at a time and with the
parameters of the published catalogues, which is checked against their check values.
"""

import functools
import operator
import random
import subprocess
from pathlib import Path

import pytest
from run_c import FLAGS, run_c
from test_cgen_compiled import COMPILER
from test_codec import c_bytes, exact_helpers, write_main

from pycframe import Packet, Protocol
from pycframe.types import CRC_ALGORITHMS

EXPECTED = Path(__file__).parent / "data" / "crc"

# Bits, polynomial, initial value, reflected, final XOR, check value of "123456789".
CATALOGUE = {
    "smbus": (8, 0x07, 0x00, False, 0x00, 0xF4),
    "modbus": (16, 0x8005, 0xFFFF, True, 0x0000, 0x4B37),
    "ccitt_false": (16, 0x1021, 0xFFFF, False, 0x0000, 0x29B1),
    "xmodem": (16, 0x1021, 0x0000, False, 0x0000, 0x31C3),
    "crc32": (32, 0x04C11DB7, 0xFFFFFFFF, True, 0xFFFFFFFF, 0xCBF43926),
}
# The checksums of 8 bits: how to compute them, check value of "123456789" worked by hand.
CHECKSUMS = {
    "xor": (lambda data: functools.reduce(operator.xor, data, 0), 0x31),
    "sum": (lambda data: sum(data) % 256, 0xDD),
    "sum_ones": (lambda data: 255 - sum(data) % 256, 0x22),
    "sum_twos": (lambda data: -sum(data) % 256, 0x23),
}
FUNCTIONS = {
    "smbus": "crc8_smbus",
    "xor": "crc8_xor",
    "sum": "crc8_sum",
    "sum_ones": "crc8_sum_ones",
    "sum_twos": "crc8_sum_twos",
    "modbus": "crc16_modbus",
    "ccitt_false": "crc16_ccitt_false",
    "xmodem": "crc16_xmodem",
    "crc32": "crc32",
}


def reflect(value, bits):
    return int(f"{value:0{bits}b}"[::-1], 2)


def crc(algorithm, data):
    if algorithm in CHECKSUMS:
        return CHECKSUMS[algorithm][0](data)
    bits, polynomial, value, reflected, final, _ = CATALOGUE[algorithm]
    for byte in data:
        value ^= (reflect(byte, 8) if reflected else byte) << (bits - 8)
        for _ in range(8):
            carry = value >> (bits - 1)
            value = ((value << 1) & ((1 << bits) - 1)) ^ (polynomial if carry else 0)
    return (reflect(value, bits) if reflected else value) ^ final


def crc_bytes(algorithm, data, endian="little"):
    return crc(algorithm, data).to_bytes(CRC_ALGORITHMS[algorithm].size, endian)


def link_protocol():
    request = Packet("request")  # of Modbus RTU
    request.u8("unit")
    request.u8("function")
    request.u16("address")
    request.u16("count")
    request.crc_u16("crc", "modbus", endian="little")
    header = Packet("header")
    header.u8("sync", const=0xAA)
    header.u8("size")
    header.crc_u8("crc", "smbus")
    block = Packet("block")
    block.u8("channel")
    block.u16("value", endian="little")
    block.crc_u8("crc", "smbus")
    status = Packet("status")
    status.u8("sync", const=0xAA)
    status.u8("mode")
    status.array_struct("blocks", block, 4, var_length=True)
    status.struct("next", header)
    status.array_u8("data", 8, var_length=True)
    status.crc_u16("data_crc", "xmodem", start="data")
    status.crc_u32("crc", "crc32", start="mode")
    return Protocol("link", [request, status], endian="big")


def check_message(folder, message, values, wire, *, free=()):
    """Check pack and unpack of a message, then unpack with every bit changed.

    ``free`` are the positions of the bytes not covered by any check.
    """
    size = len(wire)
    protocol = message.partition("_")[0]
    covered = ", ".join("0u" if i in free else "1u" for i in range(size))
    lines = [
        f"static const uint8_t wire[{size}] = {{{c_bytes(wire.hex())}}};",
        f"static const uint8_t covered[{size}] = {{{covered}}};",
        f"static {message}_t in, out, old;",
        f"static uint8_t buf[{message.upper()}_MAX_SIZE];",
        f"uint8_t bad[{size}];",
        "size_t length = 0u;",
        "size_t i;",
        "memset(&old, 0x55, sizeof old);",
        *(f"in.{name} = {value};" for name, value in values),
        f"CHECK(pack_exact(&in, {size}u, &length, buf) == PCF_OK && length == {size}u);",
        *(f"CHECK(buf[{i}] == wire[{i}]);" for i in range(size)),
        "out = old;",
        f"CHECK(unpack_exact(&out, wire, {size}u, &length) == PCF_OK && length == {size}u);",
        *(f"CHECK(out.{name} == {value});" for name, value in values),
        f"for (i = 0u; i < {8 * size}u; i++) {{",
        "    pcf_status_t status;",
        "",
        "    memcpy(bad, wire, sizeof bad);",
        "    bad[i / 8u] ^= (uint8_t)(1u << (i % 8u));",
        "    out = old;",
        "    length = 99u;",
        "    status = unpack_exact(&out, bad, sizeof bad, &length);",
        "    CHECK((status == PCF_OK) == (covered[i / 8u] == 0u));",
        "    if (status != PCF_OK) {",
        "        CHECK(length == 99u && memcmp(&out, &old, sizeof out) == 0);",
        "    }",
        "}",
        # The CRC itself, the last byte.
        f"CHECK_WRONG_BYTE({size - 1}, (uint8_t)(wire[{size - 1}] ^ 0xFFu), PCF_ERR_BAD_CRC);",
        f"for (i = 0u; i < {size}u; i++) {{",
        "    CHECK_UNPACK_ERROR(wire, i, PCF_ERR_BUF_TOO_SMALL);",
        "    CHECK_PACK_ERROR(i, PCF_ERR_BUF_TOO_SMALL);",
        "}",
        "CHECK(valid_messages == 0);",
    ]
    helpers = exact_helpers(message).replace("motor_proto.h", f"{protocol}_proto.h")
    write_main(folder, helpers, "\n".join(f"    {line}" if line else "" for line in lines))
    run_c(folder)


def test_expected_values_are_those_of_the_catalogue():
    assert list(FUNCTIONS) == list(CRC_ALGORITHMS)
    assert {*CATALOGUE, *CHECKSUMS} == {*CRC_ALGORITHMS}
    for algorithm, (bits, *_, check) in CATALOGUE.items():
        assert crc(algorithm, b"123456789") == check
        assert CRC_ALGORITHMS[algorithm].size * 8 == bits
    for algorithm, (_, check) in CHECKSUMS.items():
        assert crc(algorithm, b"123456789") == check
        assert CRC_ALGORITHMS[algorithm].size == 1


def test_functions_of_the_runtime(tmp_path):
    link_protocol().generate(tmp_path, pack_unpack=True)
    data = bytes(range(256)) + random.Random(1).randbytes(200) + b"123456789"
    ranges = [(0, 0), (0, 1), (255, 1), (0, 256), (256, 200), (456, 9), (100, 333)]
    lines = [f"static const uint8_t data[{len(data)}] = {{{c_bytes(data.hex())}}};"]
    for algorithm, function in FUNCTIONS.items():
        for start, size in ranges:
            value = crc(algorithm, data[start : start + size])
            lines.append(f"CHECK(pcf_{function}(&data[{start}], {size}u) == 0x{value:X}u);")
    write_main(tmp_path, '#include "pcf_runtime.h"', "\n".join(f"    {line}" for line in lines))
    run_c(tmp_path)


@pytest.mark.parametrize("name", ["link_proto.h", "link_proto.c"])
def test_complete_files(tmp_path, name):
    link_protocol().generate(tmp_path, pack_unpack=True)
    names = ["link_proto.c", "link_proto.h", "pcf_runtime.c", "pcf_runtime.h"]
    assert sorted(path.name for path in tmp_path.iterdir()) == names
    assert (tmp_path / name).read_bytes() == (EXPECTED / name).read_bytes()


def test_modbus_request(tmp_path):
    # A known request: read 10 registers of unit 1 from address 0.
    link_protocol().generate(tmp_path, pack_unpack=True)
    values = [("unit", "1u"), ("function", "3u"), ("address", "0u"), ("count", "10u")]
    check_message(tmp_path, "link_request", values, bytes.fromhex("01 03 0000 000A C5CD"))


@pytest.mark.parametrize(
    ("algorithm", "start", "wire"),
    [
        ("sum_twos", None, "01 03 0000 000A F2"),  # LRC of the same Modbus request
        ("sum_ones", "c", "FF FF 01 02 01 FB"),  # ping of a Dynamixel 1.0 servo
        ("xor", "b", "AA 10 01 0F 1E"),
        ("sum", "b", "AA F0 0F 03 02"),  # the sum is 0x102
    ],
)
def test_checksums(tmp_path, algorithm, start, wire):
    wire = bytes.fromhex(wire)
    names = "abcdefg"[: len(wire) - 1]
    packet = Packet("msg")
    for name in names:
        packet.u8(name)
    packet.crc_u8("check", algorithm, start=start)
    Protocol("app", [packet]).generate(tmp_path, pack_unpack=True)
    values = [(name, f"{byte}u") for name, byte in zip(names, wire)]
    free = range(names.index(start)) if start else ()
    check_message(tmp_path, "app_msg", values, wire, free=free)


def test_nested_crcs(tmp_path):
    link_protocol().generate(tmp_path, pack_unpack=True)
    values = [("sync", "0xAAu"), ("mode", "7u"), ("blocks_length", "2u")]
    values += [("blocks[0].channel", "1u"), ("blocks[0].value", "0x0102u")]
    values += [("blocks[1].channel", "2u"), ("blocks[1].value", "0x0304u")]
    values += [("next.sync", "0xAAu"), ("next.size", "9u"), ("data_length", "3u")]
    values += [(f"data[{i}]", f"{i + 5}u") for i in range(3)]
    blocks = [bytes.fromhex("01 0201"), bytes.fromhex("02 0403")]
    header, data = bytes.fromhex("AA 09"), bytes.fromhex("05 06 07")
    wire = bytes.fromhex("AA 07 02") + b"".join(b + crc_bytes("smbus", b) for b in blocks)
    wire += header + crc_bytes("smbus", header) + b"\x03" + data + crc_bytes("xmodem", data, "big")
    wire += crc_bytes("crc32", wire[1:], "big")
    check_message(tmp_path, "link_status", values, wire)


def test_wrong_crc_with_the_others_right(tmp_path):
    # Each CRC is wrong alone: the ones after it are computed on the wrong bytes.
    link_protocol().generate(tmp_path, pack_unpack=True)
    lines = [
        "static link_status_t out;",
        "size_t length = 99u;",
        "CHECK(valid_messages == 0);",
    ]
    for wrong in (None, "block", "header", "data"):
        block, header, data = bytes.fromhex("01 0201"), bytes.fromhex("AA 09"), b"\x05"
        change = {name: 1 if name == wrong else 0 for name in ("block", "header", "data")}
        wire = b"\xaa\x07\x01" + block + bytes([crc("smbus", block) ^ change["block"]])
        wire += header + bytes([crc("smbus", header) ^ change["header"]]) + b"\x01" + data
        wire += (crc("xmodem", data) ^ change["data"]).to_bytes(2, "big")
        wire += crc_bytes("crc32", wire[1:], "big")
        status = "PCF_ERR_BAD_CRC" if wrong else "PCF_OK"
        lines += [
            "{",
            f"    static const uint8_t wire[{len(wire)}] = {{{c_bytes(wire.hex())}}};",
            f"    CHECK(unpack_exact(&out, wire, sizeof wire, &length) == {status});",
            "}",
        ]
    lines.append("CHECK(pack_exact(&out, 0u, &length, NULL) == PCF_ERR_BUF_TOO_SMALL);")
    helpers = exact_helpers("link_status").replace("motor_proto.h", "link_proto.h")
    write_main(tmp_path, helpers, "\n".join(f"    {line}" for line in lines))
    run_c(tmp_path)


@pytest.mark.parametrize("endian", ["little", "big"])
def test_every_algorithm_and_byte_order(tmp_path, endian):
    packet = Packet("msg")
    packet.reserved_u16(0x1234, endian="big")
    packet.u8("a")
    wire = bytes.fromhex("1234 07")
    for algorithm, type_ in CRC_ALGORITHMS.items():
        for order in (None, "little", "big") if type_.size > 1 else (None,):
            options = {"endian": order} if type_.size > 1 else {}
            method = getattr(packet, f"crc_{type_.name}")
            method(f"{algorithm}_{order}", algorithm, **options)
            wire += crc_bytes(algorithm, wire, order or endian)
    Protocol("app", [packet], endian=endian).generate(tmp_path, pack_unpack=True)
    check_message(tmp_path, "app_msg", [("a", "7u")], wire)


def test_first_byte_covered(tmp_path):
    # Every kind of start, at a position that is always the same and after an array.
    item = Packet("item")
    item.u8("x")
    item.u8("y")
    item.crc_u8("crc", "smbus", start="y")
    packet = Packet("msg")
    packet.u8("sync")
    packet.u16("a")
    packet.crc_u8("a_crc", "smbus", start="a")
    packet.struct("one", item)
    packet.array_u8("data", 4, var_length=True)
    packet.crc_u8("length_crc", "smbus", start="data_length")
    packet.array_u8("text", 4, var_length=True)
    packet.crc_u8("text_crc", "smbus", start="text")
    packet.array_struct("items", item, 2)
    packet.crc_u8("items_crc", "smbus", start="items")
    packet.struct("last", item)
    packet.crc_u16("last_crc", "modbus", start="last")
    packet.crc_u16("last_crc_again", "modbus", start="last_crc")
    packet.crc_u8("same_start", "smbus", start="last")
    Protocol("app", [packet]).generate(tmp_path, pack_unpack=True)

    def with_crc(data, algorithm="smbus"):
        return data + crc_bytes(algorithm, data)

    items = b"\x05" + with_crc(b"\x06") + b"\x07" + with_crc(b"\x08")
    wire = b"\x99" + with_crc(b"\x02\x01") + b"\x03" + with_crc(b"\x04")
    wire += with_crc(b"\x02\x0a\x0b") + b"\x01" + with_crc(b"\x0c") + with_crc(items)
    last = with_crc(b"\x09" + with_crc(b"\x0d"), "modbus")
    wire += with_crc(last + crc_bytes("modbus", last[-2:]))
    values = [("sync", "0x99u"), ("a", "0x0102u"), ("one.x", "3u"), ("one.y", "4u")]
    values += [("data_length", "2u"), ("data[0]", "10u"), ("data[1]", "11u")]
    values += [("text_length", "1u"), ("text[0]", "12u"), ("items[0].x", "5u")]
    values += [("items[0].y", "6u"), ("items[1].x", "7u"), ("items[1].y", "8u")]
    values += [("last.x", "9u"), ("last.y", "13u")]
    # Not covered: sync and one.x. The length of text is checked by the CRCs after it.
    check_message(tmp_path, "app_msg", values, wire, free=(0, 4))


def test_crc_in_three_levels_of_arrays(tmp_path):
    point, line, shape = Packet("point"), Packet("line"), Packet("shape")
    point.u8("x")
    point.array_u8("tail", 3, var_length=True)
    point.crc_u8("crc", "smbus")
    line.array_struct("points", point, 2)
    line.crc_u16("crc", "ccitt_false")
    shape.array_struct("lines", line, 2)
    shape.crc_u32("crc", "crc32")
    Protocol("app", [shape]).generate(tmp_path, pack_unpack=True)
    wire, values = b"", []
    for i in range(2):
        points = b""
        for j in range(2):
            data = bytes([16 * i + j, i + j, *range(1, i + j + 1)])
            points += data + crc_bytes("smbus", data)
            name = f"lines[{i}].points[{j}]"
            values += [(f"{name}.x", f"{16 * i + j}u"), (f"{name}.tail_length", f"{i + j}u")]
            values += [(f"{name}.tail[{k}]", f"{k + 1}u") for k in range(i + j)]
        wire += points + crc_bytes("ccitt_false", points)
    check_message(tmp_path, "app_shape", values, wire + crc_bytes("crc32", wire))


@pytest.mark.skipif(COMPILER is None, reason="no C compiler (gcc or clang) on the PATH")
def test_functions_left_out(tmp_path):
    link_protocol().generate(tmp_path, pack_unpack=True)

    def compile_with(source, *macros, mode="-fsyntax-only"):
        options = [f"-D{macro}" for macro in macros]
        command = [COMPILER, *FLAGS, mode, *options, source]
        return subprocess.run(command, check=False, cwd=tmp_path, capture_output=True, text=True)

    macros = [f"PCF_NO_{function.upper()}" for function in FUNCTIONS.values()]
    # All the functions, none, all but one and one alone: what is left compiles.
    only_one = [[other for other in macros if other != macro] for macro in macros]
    for left_out in ([], macros, *([macro] for macro in macros), *only_one):
        result = compile_with("pcf_runtime.c", *left_out)
        assert result.returncode == 0, result.stderr
        text = compile_with("pcf_runtime.c", *left_out, mode="-E").stdout
        for macro, function in zip(macros, FUNCTIONS.values()):
            definition = f" pcf_{function}(const uint8_t *data, size_t length)\n{{"
            assert (definition in text) == (macro not in left_out)
        # The internal functions are there only for the ones that call them.
        for internal, users in {
            "sum_bytes": ("CRC8_SUM", "CRC8_SUM_ONES", "CRC8_SUM_TWOS"),
            "crc16_1021": ("CRC16_CCITT_FALSE", "CRC16_XMODEM"),
        }.items():
            needed = any(f"PCF_NO_{user}" not in left_out for user in users)
            assert (f"{internal}(" in text) == needed
    used = {"crc8_smbus", "crc16_modbus", "crc16_xmodem", "crc32"}
    for macro, function in zip(macros, FUNCTIONS.values()):
        result = compile_with("link_proto.c", macro)
        if function not in used:
            assert result.returncode == 0, result.stderr
        else:
            assert f"link_proto.c uses pcf_{function}(): do not define {macro}" in result.stderr


def test_runtime_source_only_with_a_crc(tmp_path):
    inner, outer, plain = Packet("inner"), Packet("outer"), Packet("plain")
    inner.u8("a")
    inner.crc_u8("crc", "smbus")
    outer.array_struct("items", inner, 2)
    plain.u8("a")
    Protocol("app", [plain]).generate(tmp_path / "plain", pack_unpack=True)
    assert not (tmp_path / "plain" / "pcf_runtime.c").exists()
    Protocol("app", [outer]).generate(tmp_path / "crc", pack_unpack=True)
    assert (tmp_path / "crc" / "pcf_runtime.c").exists()
    Protocol("app", [outer]).generate(tmp_path / "header")
    assert [path.name for path in (tmp_path / "header").iterdir()] == ["app_proto.h"]


def test_every_function_has_one_return(tmp_path):
    link_protocol().generate(tmp_path, pack_unpack=True)
    for name in ("link_proto.c", "pcf_runtime.c"):
        for function in (tmp_path / name).read_text(encoding="utf-8").split("\n}\n"):
            assert function.count("return") <= 1

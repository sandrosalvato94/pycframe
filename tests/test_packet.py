"""Tests of the Python front-end: packets built step by step."""

import os
import re
import subprocess
from pathlib import Path

import pytest
from test_cgen_compiled import COMPILER, FLAGS

from pycframe import Enum, Packet, Protocol, types
from pycframe.cgen import generate_header
from pycframe.types import (
    ArrayType,
    BitfieldType,
    Bits,
    CrcType,
    EnumType,
    Field,
    StructType,
    VarArrayType,
)

EXPECTED = Path(__file__).parent / "data" / "motor_proto.h"

BASE_TYPES = ["u8", "u16", "u32", "u64", "i8", "i16", "i32", "i64", "f32", "f64", "bool8"]
INTEGERS = BASE_TYPES[:8]

DIRECTION = {"FORWARD": 0, "REVERSE": 1}


def new_reading():
    reading = Packet("reading")
    reading.u8("channel")
    reading.i16("value")
    return reading


def motor_protocol():
    direction = Enum("direction", DIRECTION)
    reading = new_reading()
    status = Packet("status")
    status.u32("rpm")
    flags = status.bitfield_u8("flags")
    flags.bit("ready")
    flags.bits("mode", 3)
    flags.reserved(4)
    status.bool8("ready")
    status.array_i16("samples", 4)
    status.array_u8("data", 16, var_length=True)
    status.enum_u8("direction", direction)
    status.struct("last", reading)
    status.array_struct("readings", reading, 4, var_length=True)
    history = Packet("history")
    history.f32("speed")
    history.array_u32("log", 256, var_length=True)
    history.array_enum_u8("past", direction, 8, var_length=True)
    return Protocol("motor", [status, history])


def header_of(packet):
    return Protocol("app", [packet]).generate_header()


def header_of_model(*fields):
    return generate_header("app", [StructType("msg", fields)])


def test_complete_header():
    assert motor_protocol().generate_header() == EXPECTED.read_text(encoding="utf-8")


@pytest.mark.skipif(COMPILER is None, reason="no C compiler (gcc or clang) on the PATH")
def test_header_compiles(tmp_path):
    header = motor_protocol().generate_header()
    (tmp_path / "motor_proto.h").write_text(header, encoding="utf-8")
    (tmp_path / "main.c").write_text('#include "motor_proto.h"\n', encoding="utf-8")
    command = [COMPILER, *FLAGS, "main.c"]
    result = subprocess.run(command, check=False, cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", BASE_TYPES)
def test_every_base_type_has_its_methods(name):
    type_ = getattr(types, name)
    packet = Packet("msg")
    getattr(packet, name)("value")
    getattr(packet, f"array_{name}")("fixed", 3)
    getattr(packet, f"array_{name}")("variable", 4, var_length=True)
    assert header_of(packet) == header_of_model(
        Field("value", type_),
        Field("fixed", ArrayType(type_, 3)),
        Field("variable_length", types.u8),
        Field("variable", VarArrayType(type_, "variable_length", 4)),
    )


@pytest.mark.parametrize(
    ("length", "c_type"),
    [(255, "uint8_t"), (256, "uint16_t"), (65535, "uint16_t"), (65536, "uint32_t")],
)
def test_length_field_has_the_smallest_type(length, c_type):
    packet = Packet("msg")
    packet.array_u8("data", length, var_length=True)
    assert f"    {c_type} data_length;\n    uint8_t data[{length}];" in header_of(packet)


@pytest.mark.parametrize(
    ("add", "message"),
    [
        (lambda p: p.u8("2x"), "'2x' is not a valid C identifier"),
        (lambda p: p.u8("int"), "'int' is not a valid C identifier"),
        (lambda p: p.u8(5), "field name 5 is not a string"),
        (lambda p: p.array_u8(5, 4), "field name 5 is not a string"),
        (lambda p: p.u16("rpm"), "already has a field named 'rpm'"),
        (lambda p: p.array_u8("b", 0), "array length must be at least 1, not 0"),
        (lambda p: p.array_u8("b", "n"), "array length 'n' is not an integer"),
        (lambda p: p.array_u8("b", None, var_length=True), "array length None is not an integer"),
        (lambda p: p.array_u8("b", 4, var_length=1), "var_length must be True or False, not 1"),
        (lambda p: p.array_u8("b", 1 << 32, var_length=True), "does not fit in u32"),
        (lambda p: p.array_u8("a", 4, var_length=True), "already has a field named 'a_length'"),
    ],
)
def test_wrong_fields(add, message):
    packet = Packet("msg")
    packet.u8("rpm")
    packet.u8("a_length")
    with pytest.raises(ValueError, match=r"packet 'msg', field ") as error:
        add(packet)
    assert message in str(error.value)
    # The refused field leaves nothing behind.
    assert header_of(packet) == header_of_model(Field("rpm", types.u8), Field("a_length", types.u8))


def test_var_length_must_be_named():
    with pytest.raises(TypeError):
        Packet("msg").array_u8("data", 16, True)


@pytest.mark.parametrize("name", ["my packet", "struct", "", 5])
def test_wrong_names(name):
    with pytest.raises(ValueError, match="packet name"):
        Packet(name)
    with pytest.raises(ValueError, match="protocol name"):
        Protocol(name, [])


def test_wrong_packets():
    first, second, empty = Packet("status"), Packet("Status"), Packet("empty")
    first.u8("a")
    second.u8("b")
    for packets, message in [
        ([], "at least one Packet"),
        (first, "at least one Packet"),
        ([first, "second"], "'second' is not a Packet"),
        ([first, empty], "packet 'empty' has no fields"),
        ([first, second], "more than one packet named 'Status'"),
        ([first, first], "more than one packet named 'status'"),
    ]:
        with pytest.raises(ValueError, match=message):
            Protocol("app", packets)
    first.u8("still_open")  # a refused protocol does not complete its packets


def test_packet_is_complete_once_in_a_protocol():
    packet = Packet("msg")
    packet.u8("a")
    protocol = Protocol("app", [packet])
    with pytest.raises(ValueError, match="the packet is complete"):
        packet.u8("b")
    assert protocol.generate_header() == header_of_model(Field("a", types.u8))
    assert header_of(packet) == protocol.generate_header()  # it can be in more protocols


def test_generate_writes_in_output_by_default(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    motor_protocol().generate()
    assert [p.name for p in tmp_path.rglob("*")] == ["output", "motor_proto.h"]
    # Compared as bytes: line endings are LF on every system.
    assert (tmp_path / "output" / "motor_proto.h").read_bytes() == EXPECTED.read_bytes()


def test_generate_creates_the_given_folder(tmp_path):
    motor_protocol().generate(tmp_path / "src" / "generated")
    assert (tmp_path / "src" / "generated" / "motor_proto.h").is_file()


def test_generate_writes_only_changed_files(tmp_path):
    path = tmp_path / "motor_proto.h"
    motor_protocol().generate(tmp_path)
    os.utime(path, (0, 0))
    motor_protocol().generate(tmp_path)
    assert path.stat().st_mtime == 0

    path.write_text("old", encoding="utf-8")
    motor_protocol().generate(tmp_path)
    assert path.read_bytes() == EXPECTED.read_bytes()


def test_generate_writes_nothing_after_an_error(tmp_path):
    packet = Packet("msg")
    packet.u8("true")  # a macro of stdbool.h, found by the generator
    with pytest.raises(ValueError, match="is a C macro"):
        Protocol("app", [packet]).generate(tmp_path / "output")
    assert not (tmp_path / "output").exists()


def test_generated_file_name_is_lowercase(tmp_path):
    packet = Packet("msg")
    packet.u8("a")
    Protocol("App", [packet]).generate(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["app_proto.h"]


@pytest.mark.parametrize("name", INTEGERS)
def test_every_integer_type_has_its_enum_methods(name):
    enum = Enum("direction", DIRECTION)
    packet = Packet("msg")
    getattr(packet, f"enum_{name}")("value", enum)
    getattr(packet, f"array_enum_{name}")("fixed", enum, 3)
    getattr(packet, f"array_enum_{name}")("variable", enum, 4, var_length=True)
    type_ = EnumType("direction", getattr(types, name), DIRECTION)
    assert header_of(packet) == header_of_model(
        Field("value", type_),
        Field("fixed", ArrayType(type_, 3)),
        Field("variable_length", types.u8),
        Field("variable", VarArrayType(type_, "variable_length", 4)),
    )


@pytest.mark.parametrize(
    ("name", "values", "message"),
    [
        ("my enum", DIRECTION, "enum name 'my enum' is not a valid C identifier"),
        (5, DIRECTION, "enum name 5 is not a string"),
        ("e", {}, "enum 'e' has no values"),
        ("e", ["A", "B"], "values must be a dict"),
        ("e", {5: 0}, "value name 5 is not a string"),
        ("e", {"A B": 0}, "value name 'A B' is not a valid C identifier"),
        ("e", {"A": "0"}, "A = '0' is not an integer"),
        ("e", {"A": 0, "a": 1}, "give the same C constant"),
        ("e", {"A": 0, "B": 0}, "have the same value 0"),
        ("e", {"A": 1 << 64}, "does not fit in u64"),
        ("e", {"A": -1, "B": 1 << 63}, "does not fit in i64"),
    ],
)
def test_wrong_enums(name, values, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        Enum(name, values)


def test_enum_values_are_a_copy():
    values = dict(DIRECTION)
    enum = Enum("direction", values)
    values["STOP"] = 2
    assert enum.values == DIRECTION


@pytest.mark.parametrize(
    ("add", "message"),
    [
        (lambda p, e: p.enum_u8("a", e), "enum 'speed': FAST = 300 does not fit in u8"),
        (lambda p, e: p.array_enum_i8("a", e, 2), "enum 'speed': FAST = 300 does not fit in i8"),
        (lambda p, e: p.enum_u16("a", {"FAST": 300}), "{'FAST': 300} is not an Enum"),
        (lambda p, e: p.enum_u16("2x", e), "'2x' is not a valid C identifier"),
        (lambda p, e: p.array_enum_u16("a", e, 0), "array length must be at least 1, not 0"),
    ],
)
def test_wrong_enum_fields(add, message):
    with pytest.raises(ValueError, match=r"packet 'msg', field ") as error:
        add(Packet("msg"), Enum("speed", {"SLOW": 1, "FAST": 300}))
    assert message in str(error.value)


def test_enum_has_one_size_in_the_protocol():
    direction = Enum("direction", DIRECTION)
    first, second = Packet("first"), Packet("second")
    first.enum_u8("a", direction)
    second.array_enum_u16("b", direction, 2)
    with pytest.raises(ValueError, match="it is u8 in first.a and u16 in second.b"):
        Protocol("app", [first, second])
    first.u8("still_open")  # a refused protocol does not complete its packets


@pytest.mark.parametrize(("name", "values"), [("mode", {"IDLE": 1}), ("Mode", {"IDLE": 0})])
def test_enums_with_the_same_name_must_be_equal(name, values):
    packet = Packet("msg")
    packet.enum_u8("a", Enum("mode", {"IDLE": 0}))
    packet.enum_u8("b", Enum(name, values))
    with pytest.raises(ValueError, match=r"msg\.a and msg\.b have different enums"):
        Protocol("app", [packet])


def test_equal_enums_can_be_defined_twice():
    packet = Packet("msg")
    packet.enum_u8("a", Enum("mode", {"IDLE": 0}))
    packet.enum_u8("b", Enum("mode", {"IDLE": 0}))
    assert header_of(packet).count("#define APP_MODE_IDLE") == 1


@pytest.mark.parametrize("name", INTEGERS[:4])
@pytest.mark.parametrize("bit_order", ["lsb", "msb"])
def test_every_unsigned_type_has_its_bitfield_method(name, bit_order):
    base = getattr(types, name)
    rest = base.size * 8 - 6
    packet = Packet("msg")
    flags = getattr(packet, f"bitfield_{name}")("flags", bit_order=bit_order)
    flags.bit("ready")
    flags.reserved(3, 5)
    packet.u8("after")  # the groups can be added later: the field keeps its place
    flags.bits("mode", 2)
    flags.reserved(rest)
    groups = [Bits("ready", 1), Bits.reserved(3, 5), Bits("mode", 2), Bits.reserved(rest)]
    expected = [
        Field("flags", BitfieldType(base, groups, bit_order)),
        Field("after", types.u8),
    ]
    # The bit order and the reserved value are not visible in the header.
    assert Protocol("app", [packet])._structs == [StructType("msg", expected)]


def test_bit_order_is_lsb_by_default():
    packet = Packet("msg")
    packet.bitfield_u8("flags").bits("all", 8)
    assert Protocol("app", [packet])._structs[0].fields[0].type.bit_order == "lsb"


@pytest.mark.parametrize(
    ("add", "message"),
    [
        (lambda f: f.bit("2x"), "'2x' is not a valid C identifier"),
        (lambda f: f.bits(None, 2), "bit group name None is not a string"),
        (lambda f: f.bit("ready"), "already a bit group named 'ready'"),
        (lambda f: f.bits("a", 0), "width must be between 1 and 64, not 0"),
        (lambda f: f.bits("a", "2"), "width '2' is not an integer"),
        (lambda f: f.bits("a", 8), "bit group 'a': width is 8, but 7 of 8 bits are left"),
        (lambda f: f.reserved(8), "reserved bits: width is 8, but 7 of 8 bits are left"),
        (lambda f: f.reserved(2, 4), "value 4 does not fit in 2 bits"),
    ],
)
def test_wrong_bit_groups(add, message):
    packet = Packet("msg")
    flags = packet.bitfield_u8("flags")
    flags.bit("ready")
    with pytest.raises(ValueError, match=r"packet 'msg', field 'flags': ") as error:
        add(flags)
    assert message in str(error.value)
    flags.bits("rest", 7)  # the refused group leaves nothing behind
    assert "uint8_t rest;" in header_of(packet)


@pytest.mark.parametrize(
    ("add", "message"),
    [
        (lambda p: p.bitfield_u8("2x"), "'2x' is not a valid C identifier"),
        (lambda p: p.bitfield_u8("a"), "already has a field named 'a'"),
        (lambda p: p.bitfield_u8("b", bit_order="big"), "must be 'lsb' or 'msb', not 'big'"),
    ],
)
def test_wrong_bitfields(add, message):
    packet = Packet("msg")
    packet.u8("a")
    with pytest.raises(ValueError, match=r"packet 'msg', field ") as error:
        add(packet)
    assert message in str(error.value)


def test_missing_bits_are_found_by_the_protocol():
    packet = Packet("status")
    flags = packet.bitfield_u8("flags")
    flags.bits("mode", 4)
    message = r"^packet 'status', field 'flags': 4 of 8 bits are not declared, .* reserved\(4\)$"
    with pytest.raises(ValueError, match=message):
        Protocol("app", [packet])
    flags.reserved(4)  # a refused protocol does not complete its packets
    Protocol("app", [packet])
    with pytest.raises(ValueError, match="the packet is complete"):
        flags.bit("late")


@pytest.mark.parametrize("name", INTEGERS[:4])
def test_every_unsigned_type_has_its_reserved_method(name):
    base = getattr(types, name)
    packet = Packet("msg")
    reserved = getattr(packet, f"reserved_{name}")
    reserved()
    packet.u8("a")
    reserved(base.max_value)
    expected = [
        Field(None, BitfieldType(base, [Bits.reserved(base.size * 8)])),
        Field("a", types.u8),
        Field(None, BitfieldType(base, [Bits.reserved(base.size * 8, base.max_value)])),
    ]
    if name != "u8":
        for endian in ("little", "big"):
            reserved(1, endian=endian)
            type_ = BitfieldType(base, [Bits.reserved(base.size * 8, 1)])
            expected.append(Field(None, type_, endian))
    assert Protocol("app", [packet])._structs == [StructType("msg", expected)]
    assert header_of(packet) == header_of_model(Field("a", types.u8))


@pytest.mark.parametrize(
    ("add", "message"),
    [
        (lambda p: p.reserved_u8(256), "reserved_u8: .*value 256 does not fit in 8 bits"),
        (lambda p: p.reserved_u16(-1), "reserved_u16: .*value -1 does not fit in 16 bits"),
        (lambda p: p.reserved_u32(1 << 32), "reserved_u32: .* does not fit in 32 bits"),
        (lambda p: p.reserved_u64("0"), "reserved_u64: .*value '0' is not an integer"),
        (lambda p: p.reserved_u16(endian="msb"), "reserved_u16: endian must be 'little' or 'big'"),
    ],
)
def test_wrong_reserved_bytes(add, message):
    packet = Packet("msg")
    packet.u8("a")
    with pytest.raises(ValueError, match=f"^packet 'msg', {message}"):
        add(packet)
    assert fields_of(packet) == (Field("a", types.u8),)
    with pytest.raises(ValueError, match="reserved_u8: the packet is complete"):
        packet.reserved_u8()


def test_packet_of_reserved_bytes_alone(tmp_path):
    packet = Packet("msg")
    packet.reserved_u32()
    protocol = Protocol("app", [packet])
    with pytest.raises(ValueError, match="'msg' has only reserved bits and CRCs: it would be"):
        protocol.generate(tmp_path / "output", pack_unpack=True)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("algorithm", types.CRC_ALGORITHMS)
def test_every_algorithm_has_its_crc_method(algorithm):
    base = types.CRC_ALGORITHMS[algorithm]
    packet = Packet("msg")
    packet.u8("a")
    add = getattr(packet, f"crc_{base.name}")
    add("crc", algorithm)
    add("again", algorithm, start="a")
    expected = [
        Field("a", types.u8),
        Field("crc", CrcType(base, algorithm)),
        Field("again", CrcType(base, algorithm, "a")),
    ]
    if base.size > 1:
        add("big", algorithm, endian="big")
        expected.append(Field("big", CrcType(base, algorithm), "big"))
    assert Protocol("app", [packet])._structs == [StructType("msg", expected)]
    assert header_of(packet) == header_of_model(Field("a", types.u8))  # no member


@pytest.mark.parametrize(
    ("add", "message"),
    [
        (lambda p: p.crc_u8("2x", "smbus"), "'2x' is not a valid C identifier"),
        (lambda p: p.crc_u8("a", "smbus"), "already has a field named 'a'"),
        (lambda p: p.crc_u8("crc", "modbus"), "'modbus' is not one of those of u8: smbus"),
        (lambda p: p.crc_u16("crc", "Modbus"), "modbus, ccitt_false, xmodem"),
        (lambda p: p.crc_u32("crc", 32), "32 is not one of those of u32: crc32"),
        (lambda p: p.crc_u8("crc", "smbus", start="b"), "start 'b' is not an earlier field"),
        (lambda p: p.crc_u8("crc", "smbus", start="crc"), "start 'crc' is not an earlier field"),
        (lambda p: p.crc_u16("crc", "modbus", endian="msb"), "endian must be 'little' or 'big'"),
    ],
)
def test_wrong_crcs(add, message):
    packet = Packet("msg")
    packet.u8("a")
    packet.reserved_u8()
    with pytest.raises(ValueError, match=r"packet 'msg', field ") as error:
        add(packet)
    assert message in str(error.value)
    assert len(fields_of(packet)) == 2


def test_crc_needs_something_to_cover():
    with pytest.raises(ValueError, match="field 'crc': a CRC needs at least one field before it"):
        Packet("msg").crc_u8("crc", "smbus")


def test_nested_packets():
    reading = new_reading()
    log = Packet("log")
    log.array_struct("items", reading, 5, var_length=True)
    packet = Packet("msg")
    packet.struct("last", reading)
    packet.array_struct("logs", log, 2)
    reading_type = StructType("reading", [Field("channel", types.u8), Field("value", types.i16)])
    items = Field("items", VarArrayType(reading_type, "items_length", 5))
    log_type = StructType("log", [Field("items_length", types.u8), items])
    header = header_of(packet)
    assert header == header_of_model(
        Field("last", reading_type), Field("logs", ArrayType(log_type, 2))
    )
    assert header.count("} app_reading_t;") == 1


@pytest.mark.parametrize(
    ("add", "message"),
    [
        (lambda p, r: p.struct("a", "reading"), "'reading' is not a Packet"),
        (lambda p, r: p.struct("2x", r), "'2x' is not a valid C identifier"),
        (lambda p, r: p.struct("a", p), "a packet cannot contain itself"),
        (lambda p, r: p.array_struct("a", p, 2), "a packet cannot contain itself"),
        (lambda p, r: p.struct("a", Packet("empty")), "packet 'empty' has no fields"),
        (lambda p, r: p.array_struct("a", r, 0), "array length must be at least 1, not 0"),
    ],
)
def test_wrong_nested_packets(add, message):
    packet, reading = Packet("msg"), new_reading()
    packet.u8("first")
    with pytest.raises(ValueError, match=r"packet 'msg', field ") as error:
        add(packet, reading)
    assert message in str(error.value)
    reading.u8("still_open")  # a refused field does not complete the packet


def test_missing_bits_of_a_nested_packet_are_found_at_once():
    nested = Packet("nested")
    nested.bitfield_u8("flags").bit("ready")
    with pytest.raises(ValueError, match=r"packet 'nested', field 'flags': 7 of 8 bits"):
        Packet("msg").struct("a", nested)


@pytest.mark.parametrize("method", ["struct", "array_struct"])
def test_packet_is_complete_once_used_as_a_field(method):
    inner, outer = new_reading(), Packet("outer")
    getattr(outer, method)("inner", inner, *([2] if method == "array_struct" else []))
    with pytest.raises(ValueError, match="the packet is complete"):
        inner.u8("late")
    with pytest.raises(ValueError, match="the packet is complete"):
        inner.struct("cycle", outer)
    outer.u8("still_open")


def test_nested_packet_can_also_be_a_message():
    reading, packet = new_reading(), Packet("msg")
    packet.struct("last", reading)
    header = Protocol("app", [packet, reading]).generate_header()
    assert header.count("} app_reading_t;") == 1


def test_nested_packets_with_the_same_name_must_be_equal():
    packet, other = Packet("msg"), Packet("Reading")
    other.u8("channel")
    packet.struct("a", new_reading())
    packet.struct("b", new_reading())
    Protocol("app", [packet])

    packet = Packet("msg")
    packet.struct("a", new_reading())
    packet.struct("b", other)
    with pytest.raises(ValueError, match="two different packets have the same name 'Reading' in C"):
        Protocol("app", [packet])


def test_enum_has_one_size_in_nested_packets_too():
    direction = Enum("direction", DIRECTION)
    inner, outer = Packet("inner"), Packet("outer")
    inner.enum_u8("a", direction)
    outer.struct("inner", inner)
    outer.enum_u16("b", direction)
    with pytest.raises(ValueError, match=r"it is u8 in inner\.a and u16 in outer\.b"):
        Protocol("app", [outer])


def fields_of(packet):
    return Protocol("app", [packet])._structs[0].fields


@pytest.mark.parametrize("endian", ["little", "big", None])
@pytest.mark.parametrize("name", [n for n in BASE_TYPES if getattr(types, n).size > 1])
def test_endian_of_every_method(name, endian):
    # The byte order is not visible in the header.
    type_ = getattr(types, name)
    packet = Packet("msg")
    getattr(packet, name)("value", endian=endian)
    getattr(packet, f"array_{name}")("array", 3, endian=endian)
    expected = [Field("value", type_, endian), Field("array", ArrayType(type_, 3), endian)]
    if name in INTEGERS:
        enum = Enum("direction", DIRECTION)
        getattr(packet, f"enum_{name}")("mode", enum, endian=endian)
        getattr(packet, f"array_enum_{name}")("modes", enum, 3, endian=endian)
        enum_type = EnumType("direction", type_, DIRECTION)
        expected.append(Field("mode", enum_type, endian))
        expected.append(Field("modes", ArrayType(enum_type, 3), endian))
    if name in INTEGERS[:4]:
        width = type_.size * 8
        getattr(packet, f"bitfield_{name}")("flags", endian=endian).bits("all", width)
        expected.append(Field("flags", BitfieldType(type_, [Bits("all", width)]), endian))
    assert fields_of(packet) == tuple(expected)


@pytest.mark.parametrize(
    "method",
    [
        "u8",
        "i8",
        "bool8",
        "array_u8",
        "array_i8",
        "array_bool8",
        "enum_u8",
        "enum_i8",
        "array_enum_u8",
        "array_enum_i8",
        "bitfield_u8",
        "struct",
        "array_struct",
    ],
)
def test_no_endian_for_one_byte_and_nested_packets(method):
    with pytest.raises(TypeError, match="unexpected keyword argument 'endian'"):
        getattr(Packet("msg"), method)("a", endian="big")


@pytest.mark.parametrize(("length", "endian"), [(255, None), (256, "big")])
def test_length_field_has_the_byte_order_of_its_array(length, endian):
    packet = Packet("msg")
    packet.array_u16("data", length, var_length=True, endian="big")
    packet.array_u8("text", 300, var_length=True)
    data_length, data, text_length, text = fields_of(packet)
    assert (data_length.endian, data.endian) == (endian, "big")
    assert (text_length.endian, text.endian) == (None, None)


@pytest.mark.parametrize("endian", ["Big", "", 1, True])
def test_wrong_endian(endian):
    message = "endian must be 'little' or 'big', not "
    packet = Packet("msg")
    for add in (
        lambda: packet.u16("a", endian=endian),
        lambda: packet.array_u16("a", 2, endian=endian),
        lambda: packet.bitfield_u16("a", endian=endian),
    ):
        with pytest.raises(ValueError, match=f"^packet 'msg', field 'a': {message}"):
            add()
    packet.u8("a")  # the refused fields leave nothing behind
    with pytest.raises(ValueError, match=f"^protocol 'app': {message}"):
        Protocol("app", [packet], endian=endian)
    with pytest.raises(ValueError, match=message):
        Protocol("app", [packet], endian=None)
    packet.u8("still_open")


def test_protocol_is_little_endian_by_default():
    assert Protocol("app", [new_reading()]).endian == "little"
    assert Protocol("app", [new_reading()], endian="big").endian == "big"


def test_endian_does_not_change_the_header():
    plain, big = Packet("msg"), Packet("msg")
    plain.u16("a")
    big.u16("a", endian="big")
    assert header_of(plain) == header_of(big)


def test_packets_that_differ_only_in_endian_are_different():
    first, second, outer = Packet("item"), Packet("item"), Packet("outer")
    first.u16("a")
    second.u16("a", endian="big")
    outer.struct("x", first)
    outer.struct("y", second)
    with pytest.raises(ValueError, match="two different packets have the same name 'item'"):
        Protocol("app", [outer])


@pytest.mark.parametrize("name", INTEGERS)
def test_every_integer_type_can_be_constant(name):
    type_ = getattr(types, name)
    for value in (type_.min_value, type_.max_value, 0):
        packet = Packet("msg")
        getattr(packet, name)("sync", const=value)
        assert fields_of(packet) == (Field("sync", type_, const=value),)


def test_constants_in_the_header():
    item, packet = Packet("item"), Packet("msg")
    item.i16("mark", const=-300)
    packet.u8("sync", const=0xAA)
    packet.u8("Sync2", const=0)
    packet.struct("item", item)
    header = header_of(packet)
    assert "#define APP_ITEM_MARK ((int16_t)-300)\n\n" in header
    assert "#define APP_MSG_SYNC ((uint8_t)170u)\n" in header
    assert "#define APP_MSG_SYNC2 ((uint8_t)0u)\n" in header
    assert "    uint8_t sync;\n    uint8_t Sync2;\n" in header


@pytest.mark.parametrize(
    ("add", "message"),
    [
        (lambda p: p.u8("a", const=300), "const 300 does not fit in u8"),
        (lambda p: p.u16("a", const=-1), "const -1 does not fit in u16"),
        (lambda p: p.i8("a", const=128), "const 128 does not fit in i8"),
        (lambda p: p.u8("a", const="0xAA"), "const '0xAA' is not an integer"),
        (lambda p: p.u8("a", const=True), "const True is not an integer"),
        (lambda p: p.u8("a", const=1.0), "const 1.0 is not an integer"),
    ],
)
def test_wrong_constants(add, message):
    with pytest.raises(ValueError, match=f"^packet 'msg', field 'a': {message}$"):
        add(Packet("msg"))


@pytest.mark.parametrize("method", ["f32", "f64", "bool8", "array_u8", "enum_u8", "bitfield_u8"])
def test_only_integers_can_be_constant(method):
    with pytest.raises(TypeError, match="unexpected keyword argument 'const'"):
        getattr(Packet("msg"), method)("a", const=1)


def test_constants_that_give_the_same_name():
    packet = Packet("msg")
    packet.u8("sync", const=1)
    packet.u8("SYNC", const=2)
    with pytest.raises(ValueError, match="give the same C constant APP_MSG_SYNC"):
        header_of(packet)

"""Tests of the Python front-end: packets built step by step."""

import os
import re
import subprocess
from pathlib import Path

import pytest
from test_cgen_compiled import COMPILER, FLAGS

from pycframe import Enum, Packet, Protocol, types
from pycframe.cgen import generate_header
from pycframe.types import ArrayType, EnumType, Field, StructType, VarArrayType

EXPECTED = Path(__file__).parent / "data" / "motor_proto.h"

BASE_TYPES = ["u8", "u16", "u32", "u64", "i8", "i16", "i32", "i64", "f32", "f64", "bool8"]
INTEGERS = BASE_TYPES[:8]

DIRECTION = {"FORWARD": 0, "REVERSE": 1}


def motor_protocol():
    direction = Enum("direction", DIRECTION)
    status = Packet("status")
    status.u32("rpm")
    status.bool8("ready")
    status.array_i16("samples", 4)
    status.array_u8("data", 16, var_length=True)
    status.enum_u8("direction", direction)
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
    with pytest.raises(ValueError, match="already part of a protocol"):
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

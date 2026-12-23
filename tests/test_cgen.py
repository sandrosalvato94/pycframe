"""Tests of the generated header, compared as text."""

from pathlib import Path

import pytest

from pycframe import types
from pycframe.cgen import generate_header
from pycframe.types import (
    ArrayType,
    BitfieldType,
    Bits,
    EnumType,
    Field,
    StructType,
    VarArrayType,
)

EXPECTED = Path(__file__).parent / "data" / "app_proto.h"

DIRECTION = EnumType("direction", types.u8, {"FORWARD": 0, "REVERSE": 1})
READING = StructType("reading", [Field("channel", types.u8), Field("value", types.i16)])
FLAGS = BitfieldType(types.u8, [Bits("ready", 1), Bits("mode", 3), Bits.reserved(4)])
STATUS = StructType(
    "status",
    [
        Field("rpm", types.u32),
        Field("direction", DIRECTION),
        Field("flags", FLAGS),
        Field("readings", ArrayType(READING, 2)),
        Field("length", types.u8),
        Field("data", VarArrayType(types.u8, "length", 16)),
    ],
)


def one_field(name, type_, struct="msg"):
    return StructType(struct, [Field(name, type_)])


def test_complete_header():
    assert generate_header("app", [STATUS]) == EXPECTED.read_text(encoding="utf-8")


def test_shared_types_are_generated_once():
    other = StructType("other", [Field("last", READING), Field("direction", DIRECTION)])
    header = generate_header("app", [STATUS, other, READING])
    assert header.count("} app_reading_t;") == 1
    assert header.count("#define APP_DIRECTION_FORWARD") == 1


def test_contained_structs_come_first():
    items = Field("items", VarArrayType(READING, "n", 2))
    middle = StructType("middle", [Field("n", types.u8), items])
    outer = one_field("middle", middle, "outer")
    header = generate_header("app", [outer])
    positions = [header.index(f"}} app_{name}_t;") for name in ("reading", "middle", "outer")]
    assert positions == sorted(positions)


def test_names_follow_the_case_rules():
    header = generate_header("App", [one_field("Dir", DIRECTION, "Status")])
    assert "#ifndef APP_PROTO_H" in header
    assert "uint8_t Dir;" in header
    assert "} app_status_t;" in header


def test_field_with_only_reserved_bits_has_no_member():
    spare = Field("spare", BitfieldType(types.u8, [Bits.reserved(8)]))
    header = generate_header("app", [StructType("msg", [Field("a", types.u8), spare])])
    assert "spare" not in header


@pytest.mark.parametrize(
    ("protocol", "structs", "message"),
    [
        ("my app", [READING], "protocol name 'my app' is not a valid C identifier"),
        ("app", [], "no structs to generate"),
        ("app", [types.u8], "is not a StructType"),
        ("app", [READING, one_field("a", types.u8, "Reading")], "different structs named"),
        (
            "app",
            [
                one_field("a", EnumType("mode", types.u8, {"IDLE": 0}), "x"),
                one_field("a", EnumType("mode", types.u8, {"IDLE": 1}), "y"),
            ],
            "different enums named",
        ),
        (
            "app",
            [
                one_field("a", EnumType("a_b", types.u8, {"C": 0}), "x"),
                one_field("a", EnumType("a", types.u8, {"B_C": 0}), "y"),
            ],
            "give the same C constant APP_A_B_C",
        ),
        (
            "app",
            [one_field("a", EnumType("proto", types.u8, {"H": 0}))],
            "give the same C constant APP_PROTO_H",
        ),
        ("app", [one_field("bool", types.u8)], "member name 'bool' is a C macro"),
        (
            "app",
            [one_field("bits", BitfieldType(types.u8, [Bits("true", 8)]))],
            "member name 'true' is a C macro",
        ),
        (
            "app",
            [one_field("APP_DIRECTION_FORWARD", DIRECTION)],
            "member name 'APP_DIRECTION_FORWARD' is a C macro",
        ),
        (
            "app",
            [one_field("spare", BitfieldType(types.u8, [Bits.reserved(8)]))],
            "has only reserved bits",
        ),
    ],
)
def test_header_rejects_bad_definitions(protocol, structs, message):
    with pytest.raises(ValueError, match=message):
        generate_header(protocol, structs)

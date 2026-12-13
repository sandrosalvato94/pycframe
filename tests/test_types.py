from dataclasses import FrozenInstanceError

import pytest

from pycframe import types
from pycframe.types import Kind


@pytest.mark.parametrize(
    ("name", "kind", "size", "c_type"),
    [
        ("u8", Kind.UNSIGNED, 1, "uint8_t"),
        ("u16", Kind.UNSIGNED, 2, "uint16_t"),
        ("u32", Kind.UNSIGNED, 4, "uint32_t"),
        ("u64", Kind.UNSIGNED, 8, "uint64_t"),
        ("i8", Kind.SIGNED, 1, "int8_t"),
        ("i16", Kind.SIGNED, 2, "int16_t"),
        ("i32", Kind.SIGNED, 4, "int32_t"),
        ("i64", Kind.SIGNED, 8, "int64_t"),
        ("f32", Kind.FLOAT, 4, "float"),
        ("f64", Kind.FLOAT, 8, "double"),
        ("bool8", Kind.BOOL, 1, "bool"),
    ],
)
def test_definition(name, kind, size, c_type):
    base_type = getattr(types, name)
    assert base_type.name == name
    assert base_type.kind is kind
    assert base_type.size == size
    assert base_type.c_type == c_type


@pytest.mark.parametrize(
    ("base_type", "min_value", "max_value"),
    [
        (types.u8, 0, 255),
        (types.u16, 0, 65_535),
        (types.u32, 0, 4_294_967_295),
        (types.u64, 0, 18_446_744_073_709_551_615),
        (types.i8, -128, 127),
        (types.i16, -32_768, 32_767),
        (types.i32, -2_147_483_648, 2_147_483_647),
        (types.i64, -9_223_372_036_854_775_808, 9_223_372_036_854_775_807),
    ],
    ids=lambda value: getattr(value, "name", None),
)
def test_integer_range(base_type, min_value, max_value):
    assert base_type.min_value == min_value
    assert base_type.max_value == max_value


@pytest.mark.parametrize("base_type", [types.f32, types.f64, types.bool8], ids=lambda t: t.name)
def test_non_integer_types_have_no_range(base_type):
    assert base_type.min_value is None
    assert base_type.max_value is None


def test_base_types_are_immutable():
    with pytest.raises(FrozenInstanceError):
        types.u8.size = 2

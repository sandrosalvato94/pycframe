from dataclasses import FrozenInstanceError

import pytest

from pycframe import types
from pycframe.types import ArrayType, EnumType, Kind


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


def test_enum_uses_its_base_type():
    mode = EnumType("mode", types.u16, {"IDLE": 0, "RUN": 1, "FAULT": 0x10})
    assert mode.size == 2
    assert mode.c_type == "uint16_t"
    assert dict(mode.values) == {"IDLE": 0, "RUN": 1, "FAULT": 0x10}


@pytest.mark.parametrize(
    ("base", "values"),
    [
        (types.u8, {"LOW": 0, "HIGH": 255}),
        (types.i8, {"LOW": -128, "HIGH": 127}),
        (types.u64, {"HIGH": 0xFFFF_FFFF_FFFF_FFFF}),
    ],
)
def test_enum_accepts_base_type_limits(base, values):
    assert dict(EnumType("limits", base, values).values) == values


@pytest.mark.parametrize(
    ("name", "base", "values", "message"),
    [
        ("mode", types.f32, {"IDLE": 0}, "f32 is not an integer"),
        ("mode", types.bool8, {"IDLE": 0}, "bool8 is not an integer"),
        ("mode", types.u8, {}, "has no values"),
        ("mode", types.u8, {"RUN": 256}, "does not fit in u8"),
        ("mode", types.u8, {"RUN": -1}, "does not fit in u8"),
        ("mode", types.i8, {"RUN": 128}, "does not fit in i8"),
        ("mode", types.u8, {"RUN": 1.0}, "is not an integer"),
        ("mode", types.u8, {"RUN": True}, "is not an integer"),
        ("my mode", types.u8, {"RUN": 1}, "not a valid C identifier"),
        ("switch", types.u8, {"RUN": 1}, "not a valid C identifier"),
        ("mode", types.u8, {"1RUN": 1}, "not a valid C identifier"),
        ("mode", types.u8, {"default": 1}, "not a valid C identifier"),
        ("mode", types.u8, {"RUN": 1, "GO": 1}, "RUN and GO have the same value 1"),
        ("mode", types.u8, {"RUN": 1, "run": 2}, "RUN and run give the same C constant"),
    ],
)
def test_enum_rejects_bad_definitions(name, base, values, message):
    with pytest.raises(ValueError, match=message):
        EnumType(name, base, values)


def test_enum_is_immutable():
    source = {"IDLE": 0}
    mode = EnumType("mode", types.u8, source)
    source["RUN"] = 1
    assert dict(mode.values) == {"IDLE": 0}
    with pytest.raises(TypeError):
        mode.values["RUN"] = 1


@pytest.mark.parametrize(
    ("element", "length", "size"),
    [
        (types.u8, 1, 1),
        (types.u8, 16, 16),
        (types.i16, 9, 18),
        (types.f64, 3, 24),
        (types.bool8, 4, 4),
        (EnumType("mode", types.u16, {"IDLE": 0}), 5, 10),
    ],
)
def test_array_size(element, length, size):
    array = ArrayType(element, length)
    assert array.element == element
    assert array.length == length
    assert array.size == size


@pytest.mark.parametrize(
    ("element", "length", "message"),
    [
        (types.u8, 0, "must be at least 1"),
        (types.u8, -1, "must be at least 1"),
        (types.u8, 2.0, "is not an integer"),
        (types.u8, True, "is not an integer"),
        (ArrayType(types.u8, 3), 3, "must be a base type or an enum"),
        ("u8", 3, "must be a base type or an enum"),
    ],
)
def test_array_rejects_bad_definitions(element, length, message):
    with pytest.raises(ValueError, match=message):
        ArrayType(element, length)


def test_array_is_immutable():
    with pytest.raises(FrozenInstanceError):
        ArrayType(types.u8, 4).length = 5

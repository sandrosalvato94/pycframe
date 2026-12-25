"""Python front-end: describes packets step by step and fills the internal model."""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from pycframe import cgen, types
from pycframe.types import (
    ArrayType,
    BaseType,
    EnumType,
    Field,
    StructType,
    VarArrayType,
    _check_c_name,
)

# Types of the length of an array, from the smallest.
_LENGTH_TYPES = (types.u8, types.u16, types.u32)


def _check_name(name: object, what: str) -> None:
    if not isinstance(name, str):
        raise ValueError(f"{what} {name!r} is not a string")
    _check_c_name(name, what)


class Enum:
    """Named integer values, defined once and used by any number of fields.

    The size on the wire is chosen by the field, and must be the same in the
    whole protocol: the C constants, shared by all the fields, have a type.
    """

    def __init__(self, name: str, values: Mapping[str, int]) -> None:
        _check_name(name, "enum name")
        if not isinstance(values, Mapping):
            raise ValueError(f"enum {name!r}: values must be a dict, not {values!r}")
        for value_name in values:
            _check_name(value_name, f"enum {name!r}: value name")
        # The widest type accepts every value that some field can hold.
        signed = any(isinstance(value, int) and value < 0 for value in values.values())
        self.name = name
        self.values = EnumType(name, types.i64 if signed else types.u64, values).values


def _enum_type(enum: Enum, base: BaseType) -> EnumType:
    if not isinstance(enum, Enum):
        raise ValueError(f"{enum!r} is not an Enum")
    return EnumType(enum.name, base, enum.values)


def _value(name: str, type_: BaseType | EnumType) -> list[Field]:
    _check_name(name, "field name")
    return [Field(name, type_)]


def _array(name: str, element: BaseType | EnumType, length: int, var_length: bool) -> list[Field]:
    _check_name(name, "field name")
    fixed = Field(name, ArrayType(element, length))
    if not isinstance(var_length, bool):
        raise ValueError(f"var_length must be True or False, not {var_length!r}")
    if not var_length:
        return [fixed]
    length_type = next((t for t in _LENGTH_TYPES if length <= t.max_value), None)
    if length_type is None:
        raise ValueError(f"array length {length} does not fit in {_LENGTH_TYPES[-1].name}")
    counter = Field(f"{name}_length", length_type)
    return [counter, Field(name, VarArrayType(element, counter.name, length))]


def _enum_value(name: str, enum: Enum, base: BaseType) -> list[Field]:
    return _value(name, _enum_type(enum, base))


def _enum_array(
    name: str, enum: Enum, base: BaseType, length: int, var_length: bool
) -> list[Field]:
    return _array(name, _enum_type(enum, base), length, var_length)


class Packet:
    """A packet built one field at a time, in the order of the wire.

    There is one method for each base type, one for the enums stored in each
    integer type, and one for the arrays of each of them. With
    ``var_length=True`` the length of an array is the maximum: a field named
    ``<name>_length``, right before the array, holds the number of valid elements.

    A packet is complete when it becomes part of a protocol.
    """

    def __init__(self, name: str) -> None:
        _check_name(name, "packet name")
        self.name = name
        self._fields: dict[str, Field] = {}
        self._complete = False

    def u8(self, name: str) -> None:
        """Add an unsigned integer of 8 bits."""
        self._add(_value, name, types.u8)

    def u16(self, name: str) -> None:
        """Add an unsigned integer of 16 bits."""
        self._add(_value, name, types.u16)

    def u32(self, name: str) -> None:
        """Add an unsigned integer of 32 bits."""
        self._add(_value, name, types.u32)

    def u64(self, name: str) -> None:
        """Add an unsigned integer of 64 bits."""
        self._add(_value, name, types.u64)

    def i8(self, name: str) -> None:
        """Add a signed integer of 8 bits."""
        self._add(_value, name, types.i8)

    def i16(self, name: str) -> None:
        """Add a signed integer of 16 bits."""
        self._add(_value, name, types.i16)

    def i32(self, name: str) -> None:
        """Add a signed integer of 32 bits."""
        self._add(_value, name, types.i32)

    def i64(self, name: str) -> None:
        """Add a signed integer of 64 bits."""
        self._add(_value, name, types.i64)

    def f32(self, name: str) -> None:
        """Add a floating point number of 32 bits."""
        self._add(_value, name, types.f32)

    def f64(self, name: str) -> None:
        """Add a floating point number of 64 bits."""
        self._add(_value, name, types.f64)

    def bool8(self, name: str) -> None:
        """Add a boolean, one byte on the wire."""
        self._add(_value, name, types.bool8)

    def array_u8(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of unsigned integers of 8 bits."""
        self._add(_array, name, types.u8, length, var_length)

    def array_u16(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of unsigned integers of 16 bits."""
        self._add(_array, name, types.u16, length, var_length)

    def array_u32(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of unsigned integers of 32 bits."""
        self._add(_array, name, types.u32, length, var_length)

    def array_u64(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of unsigned integers of 64 bits."""
        self._add(_array, name, types.u64, length, var_length)

    def array_i8(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of signed integers of 8 bits."""
        self._add(_array, name, types.i8, length, var_length)

    def array_i16(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of signed integers of 16 bits."""
        self._add(_array, name, types.i16, length, var_length)

    def array_i32(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of signed integers of 32 bits."""
        self._add(_array, name, types.i32, length, var_length)

    def array_i64(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of signed integers of 64 bits."""
        self._add(_array, name, types.i64, length, var_length)

    def array_f32(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of floating point numbers of 32 bits."""
        self._add(_array, name, types.f32, length, var_length)

    def array_f64(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of floating point numbers of 64 bits."""
        self._add(_array, name, types.f64, length, var_length)

    def array_bool8(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of booleans, one byte each on the wire."""
        self._add(_array, name, types.bool8, length, var_length)

    def enum_u8(self, name: str, enum: Enum) -> None:
        """Add an enum stored in an unsigned integer of 8 bits."""
        self._add(_enum_value, name, enum, types.u8)

    def enum_u16(self, name: str, enum: Enum) -> None:
        """Add an enum stored in an unsigned integer of 16 bits."""
        self._add(_enum_value, name, enum, types.u16)

    def enum_u32(self, name: str, enum: Enum) -> None:
        """Add an enum stored in an unsigned integer of 32 bits."""
        self._add(_enum_value, name, enum, types.u32)

    def enum_u64(self, name: str, enum: Enum) -> None:
        """Add an enum stored in an unsigned integer of 64 bits."""
        self._add(_enum_value, name, enum, types.u64)

    def enum_i8(self, name: str, enum: Enum) -> None:
        """Add an enum stored in a signed integer of 8 bits."""
        self._add(_enum_value, name, enum, types.i8)

    def enum_i16(self, name: str, enum: Enum) -> None:
        """Add an enum stored in a signed integer of 16 bits."""
        self._add(_enum_value, name, enum, types.i16)

    def enum_i32(self, name: str, enum: Enum) -> None:
        """Add an enum stored in a signed integer of 32 bits."""
        self._add(_enum_value, name, enum, types.i32)

    def enum_i64(self, name: str, enum: Enum) -> None:
        """Add an enum stored in a signed integer of 64 bits."""
        self._add(_enum_value, name, enum, types.i64)

    def array_enum_u8(
        self, name: str, enum: Enum, length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of enums stored in unsigned integers of 8 bits."""
        self._add(_enum_array, name, enum, types.u8, length, var_length)

    def array_enum_u16(
        self, name: str, enum: Enum, length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of enums stored in unsigned integers of 16 bits."""
        self._add(_enum_array, name, enum, types.u16, length, var_length)

    def array_enum_u32(
        self, name: str, enum: Enum, length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of enums stored in unsigned integers of 32 bits."""
        self._add(_enum_array, name, enum, types.u32, length, var_length)

    def array_enum_u64(
        self, name: str, enum: Enum, length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of enums stored in unsigned integers of 64 bits."""
        self._add(_enum_array, name, enum, types.u64, length, var_length)

    def array_enum_i8(
        self, name: str, enum: Enum, length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of enums stored in signed integers of 8 bits."""
        self._add(_enum_array, name, enum, types.i8, length, var_length)

    def array_enum_i16(
        self, name: str, enum: Enum, length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of enums stored in signed integers of 16 bits."""
        self._add(_enum_array, name, enum, types.i16, length, var_length)

    def array_enum_i32(
        self, name: str, enum: Enum, length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of enums stored in signed integers of 32 bits."""
        self._add(_enum_array, name, enum, types.i32, length, var_length)

    def array_enum_i64(
        self, name: str, enum: Enum, length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of enums stored in signed integers of 64 bits."""
        self._add(_enum_array, name, enum, types.i64, length, var_length)

    def _add(self, make_fields: Callable[..., list[Field]], name: str, *arguments: object) -> None:
        label = f"packet {self.name!r}, field {name!r}"
        if self._complete:
            raise ValueError(f"{label}: the packet is already part of a protocol")
        try:
            fields = make_fields(name, *arguments)
        except ValueError as error:
            raise ValueError(f"{label}: {error}") from None
        for field in fields:
            if field.name in self._fields:
                raise ValueError(f"{label}: the packet already has a field named {field.name!r}")
        self._fields.update({field.name: field for field in fields})


def _check_enums(packets: Sequence[Packet]) -> None:
    """Check that fields with the same enum name have the same enum and size."""
    known: dict[str, tuple[EnumType, str]] = {}
    for packet in packets:
        for field in packet._fields.values():
            type_ = field.type
            if isinstance(type_, (ArrayType, VarArrayType)):
                type_ = type_.element
            if not isinstance(type_, EnumType):
                continue
            where = f"{packet.name}.{field.name}"
            other, other_where = known.setdefault(type_.name.lower(), (type_, where))
            if other.values != type_.values or other.name != type_.name:
                raise ValueError(
                    f"{other_where} and {where} have different enums "
                    f"named {other.name!r} and {type_.name!r}"
                )
            if other.base != type_.base:
                raise ValueError(
                    f"enum {type_.name!r} must have one size: "
                    f"it is {other.base.name} in {other_where} and {type_.base.name} in {where}"
                )


class Protocol:
    """The packets of a protocol, from which the C code is generated."""

    def __init__(self, name: str, packets: Sequence[Packet]) -> None:
        _check_name(name, "protocol name")
        if not isinstance(packets, Sequence) or not packets:
            raise ValueError(f"protocol {name!r}: packets must be a list with at least one Packet")
        structs: dict[str, StructType] = {}
        for packet in packets:
            if not isinstance(packet, Packet):
                raise ValueError(f"protocol {name!r}: {packet!r} is not a Packet")
            if not packet._fields:
                raise ValueError(f"protocol {name!r}: packet {packet.name!r} has no fields")
            # C names are built in one case, so names must differ by more than case.
            key = packet.name.lower()
            if key in structs:
                raise ValueError(f"protocol {name!r}: more than one packet named {packet.name!r}")
            structs[key] = StructType(packet.name, list(packet._fields.values()))

        try:
            _check_enums(packets)
        except ValueError as error:
            raise ValueError(f"protocol {name!r}: {error}") from None

        for packet in packets:
            packet._complete = True
        self.name = name
        self._structs = list(structs.values())

    def generate(self, folder: str | Path = "output") -> None:
        """Write ``<name>_proto.h`` in ``folder``, which is created if missing.

        A file that already has the same content is not written again, so that it
        does not cause a new compilation.
        """
        content = self.generate_header().encode("utf-8")  # bytes keep LF on every system
        path = Path(folder) / f"{self.name}_proto.h".lower()
        if path.is_file() and path.read_bytes() == content:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def generate_header(self) -> str:
        """Return the text of ``<name>_proto.h``, with the types of all the packets."""
        return cgen.generate_header(self.name, self._structs)

"""Python front-end: describes packets step by step and fills the internal model."""

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Literal

from pycframe import cgen, codec, types
from pycframe.types import (
    ArrayType,
    BaseType,
    BitfieldType,
    Bits,
    CrcType,
    EnumType,
    Field,
    Scale,
    StructType,
    VarArrayType,
    _check_c_name,
    _check_const,
    _check_crc,
    _check_id_place,
    check_ids,
)

Endian = Literal["little", "big"]
PhysType = Literal["float", "double"]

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


def _check_endian(endian: object) -> None:
    if endian not in ("little", "big"):
        raise ValueError(f"endian must be 'little' or 'big', not {endian!r}")


def _value(
    name: str,
    type_: BaseType | EnumType | StructType,
    endian: Endian | None = None,
    const: int | None = None,
    factor: float | None = None,
    offset: float | None = None,
    phys_type: PhysType | None = None,
) -> list[Field]:
    _check_name(name, "field name")
    if endian is not None:
        _check_endian(endian)
    if const is not None:
        _check_const(type_, const)
    scale = _scale(factor, offset, phys_type)
    return [Field(name, type_, endian, const, scale=scale)]


def _scale(factor: float | None, offset: float | None, phys_type: PhysType | None) -> Scale | None:
    if factor is None and offset is None:
        if phys_type is not None:
            raise ValueError("phys_type needs a factor or an offset")
        return None
    if phys_type is None:
        raise ValueError("a factor or an offset needs phys_type, 'float' or 'double'")
    return Scale(phys_type, 1.0 if factor is None else factor, 0.0 if offset is None else offset)


def _array(
    name: str,
    element: BaseType | EnumType | StructType,
    length: int,
    var_length: bool,
    endian: Endian | None = None,
    factor: float | None = None,
    offset: float | None = None,
    phys_type: PhysType | None = None,
) -> list[Field]:
    _check_name(name, "field name")
    if endian is not None:
        _check_endian(endian)
    scale = _scale(factor, offset, phys_type)
    fixed = Field(name, ArrayType(element, length), endian, scale=scale)
    if not isinstance(var_length, bool):
        raise ValueError(f"var_length must be True or False, not {var_length!r}")
    if not var_length:
        return [fixed]
    length_type = next((t for t in _LENGTH_TYPES if length <= t.max_value), None)
    if length_type is None:
        raise ValueError(f"array length {length} does not fit in {_LENGTH_TYPES[-1].name}")
    # The length has the byte order of its array, if it takes more than one byte.
    length_endian = endian if length_type.size > 1 else None
    counter = Field(f"{name}_length", length_type, length_endian)
    array = VarArrayType(element, counter.name, length)
    return [counter, Field(name, array, endian, scale=scale)]


def _enum_value(name: str, enum: Enum, base: BaseType, endian: Endian | None = None) -> list[Field]:
    return _value(name, _enum_type(enum, base), endian)


def _enum_array(
    name: str,
    enum: Enum,
    base: BaseType,
    length: int,
    var_length: bool,
    endian: Endian | None = None,
) -> list[Field]:
    return _array(name, _enum_type(enum, base), length, var_length, endian)


def _named_bits(name: str, width: int) -> Bits:
    _check_name(name, "bit group name")
    return Bits(name, width)


class Bitfield:
    """The groups of bits of a field, added one at a time.

    It is created by the ``bitfield_`` methods of a packet. The groups must fill
    the integer exactly: unused bits are declared with ``reserved()``.
    """

    def __init__(
        self,
        packet: "Packet",
        name: str,
        base: BaseType,
        bit_order: Literal["lsb", "msb"],
        endian: Endian | None,
    ) -> None:
        self.name = name
        self._packet = packet
        self._base = base
        self._bit_order = bit_order
        self._endian = endian
        self._groups: list[Bits] = []

    def bit(self, name: str) -> None:
        """Add a single bit."""
        self._add(_named_bits, name, 1)

    def bits(self, name: str, width: int) -> None:
        """Add a group of ``width`` bits, holding an unsigned value."""
        self._add(_named_bits, name, width)

    def reserved(self, width: int, value: int = 0) -> None:
        """Add bits with no meaning, always written as ``value``."""
        self._add(Bits.reserved, width, value)

    @property
    def _label(self) -> str:
        return f"packet {self._packet.name!r}, field {self.name!r}"

    @property
    def _bits_left(self) -> int:
        return self._base.size * 8 - sum(group.width for group in self._groups)

    def _add(self, make_group: Callable[..., Bits], *arguments: object) -> None:
        if self._packet._complete:
            raise ValueError(f"{self._label}: the packet is complete, it is already used")
        try:
            group = make_group(*arguments)
        except ValueError as error:
            raise ValueError(f"{self._label}: {error}") from None
        if group.name is not None and any(group.name == other.name for other in self._groups):
            raise ValueError(f"{self._label}: there is already a bit group named {group.name!r}")
        if group.width > self._bits_left:
            what = "reserved bits" if group.name is None else f"bit group {group.name!r}"
            raise ValueError(
                f"{self._label}: {what}: width is {group.width}, "
                f"but {self._bits_left} of {self._base.size * 8} bits are left"
            )
        self._groups.append(group)

    def _to_field(self) -> Field:
        left = self._bits_left
        if left:
            raise ValueError(
                f"{self._label}: {left} of {self._base.size * 8} bits are not declared, "
                f"add them or use reserved({left})"
            )
        type_ = BitfieldType(self._base, self._groups, self._bit_order)
        return Field(self.name, type_, self._endian)


class Packet:
    """A packet built one field at a time, in the order of the wire.

    There is one method for each base type, one for the enums stored in each
    integer type, and one for the arrays of each of them. The groups of a bitfield
    are added to the object returned by its method. With
    ``var_length=True`` the length of an array is the maximum: a field named
    ``<name>_length``, right before the array, holds the number of valid elements.

    Fields of more than one byte follow the byte order of the protocol, unless
    ``endian`` is given. An integer with ``const`` has always that value: another one
    is an error of the functions that pack and unpack the packet. The ``reserved_``
    methods add bytes with no meaning, without a name and a member in the C struct.

    The ``crc_`` methods add the CRC of all the bytes before it in this packet, or of
    those from the field ``start``. It has no member in the C struct either: pack
    computes it and unpack checks it. Simple checksums are added in the same way.

    The ``id_`` methods add a constant that is different in every message, so that the
    received ones can be recognized. A packet with an ID can only be a message.

    An integer, or an array of them, can have a scale: ``factor``, ``offset`` or both,
    with ``phys_type``, the C type of the physical value ``raw * factor + offset``. The
    struct still holds the raw value: two C functions convert it.

    A packet is complete when it is used, in a protocol or as a field of another
    packet: later fields are an error.
    """

    def __init__(self, name: str) -> None:
        _check_name(name, "packet name")
        self.name = name
        self._fields: list[Field | Bitfield] = []
        self._complete = False

    def u8(
        self,
        name: str,
        *,
        const: int | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an unsigned integer of 8 bits."""
        self._add(_value, name, types.u8, None, const, factor, offset, phys_type)

    def u16(
        self,
        name: str,
        *,
        const: int | None = None,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an unsigned integer of 16 bits."""
        self._add(_value, name, types.u16, endian, const, factor, offset, phys_type)

    def u32(
        self,
        name: str,
        *,
        const: int | None = None,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an unsigned integer of 32 bits."""
        self._add(_value, name, types.u32, endian, const, factor, offset, phys_type)

    def u64(
        self,
        name: str,
        *,
        const: int | None = None,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an unsigned integer of 64 bits."""
        self._add(_value, name, types.u64, endian, const, factor, offset, phys_type)

    def i8(
        self,
        name: str,
        *,
        const: int | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add a signed integer of 8 bits."""
        self._add(_value, name, types.i8, None, const, factor, offset, phys_type)

    def i16(
        self,
        name: str,
        *,
        const: int | None = None,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add a signed integer of 16 bits."""
        self._add(_value, name, types.i16, endian, const, factor, offset, phys_type)

    def i32(
        self,
        name: str,
        *,
        const: int | None = None,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add a signed integer of 32 bits."""
        self._add(_value, name, types.i32, endian, const, factor, offset, phys_type)

    def i64(
        self,
        name: str,
        *,
        const: int | None = None,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add a signed integer of 64 bits."""
        self._add(_value, name, types.i64, endian, const, factor, offset, phys_type)

    def f32(self, name: str, *, endian: Endian | None = None) -> None:
        """Add a floating point number of 32 bits."""
        self._add(_value, name, types.f32, endian)

    def f64(self, name: str, *, endian: Endian | None = None) -> None:
        """Add a floating point number of 64 bits."""
        self._add(_value, name, types.f64, endian)

    def bool8(self, name: str) -> None:
        """Add a boolean, one byte on the wire."""
        self._add(_value, name, types.bool8)

    def array_u8(
        self,
        name: str,
        length: int,
        *,
        var_length: bool = False,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an array of unsigned integers of 8 bits."""
        self._add(_array, name, types.u8, length, var_length, None, factor, offset, phys_type)

    def array_u16(
        self,
        name: str,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an array of unsigned integers of 16 bits."""
        self._add(_array, name, types.u16, length, var_length, endian, factor, offset, phys_type)

    def array_u32(
        self,
        name: str,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an array of unsigned integers of 32 bits."""
        self._add(_array, name, types.u32, length, var_length, endian, factor, offset, phys_type)

    def array_u64(
        self,
        name: str,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an array of unsigned integers of 64 bits."""
        self._add(_array, name, types.u64, length, var_length, endian, factor, offset, phys_type)

    def array_i8(
        self,
        name: str,
        length: int,
        *,
        var_length: bool = False,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an array of signed integers of 8 bits."""
        self._add(_array, name, types.i8, length, var_length, None, factor, offset, phys_type)

    def array_i16(
        self,
        name: str,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an array of signed integers of 16 bits."""
        self._add(_array, name, types.i16, length, var_length, endian, factor, offset, phys_type)

    def array_i32(
        self,
        name: str,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an array of signed integers of 32 bits."""
        self._add(_array, name, types.i32, length, var_length, endian, factor, offset, phys_type)

    def array_i64(
        self,
        name: str,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
        factor: float | None = None,
        offset: float | None = None,
        phys_type: PhysType | None = None,
    ) -> None:
        """Add an array of signed integers of 64 bits."""
        self._add(_array, name, types.i64, length, var_length, endian, factor, offset, phys_type)

    def array_f32(
        self, name: str, length: int, *, var_length: bool = False, endian: Endian | None = None
    ) -> None:
        """Add an array of floating point numbers of 32 bits."""
        self._add(_array, name, types.f32, length, var_length, endian)

    def array_f64(
        self, name: str, length: int, *, var_length: bool = False, endian: Endian | None = None
    ) -> None:
        """Add an array of floating point numbers of 64 bits."""
        self._add(_array, name, types.f64, length, var_length, endian)

    def array_bool8(self, name: str, length: int, *, var_length: bool = False) -> None:
        """Add an array of booleans, one byte each on the wire."""
        self._add(_array, name, types.bool8, length, var_length)

    def enum_u8(self, name: str, enum: Enum) -> None:
        """Add an enum stored in an unsigned integer of 8 bits."""
        self._add(_enum_value, name, enum, types.u8)

    def enum_u16(self, name: str, enum: Enum, *, endian: Endian | None = None) -> None:
        """Add an enum stored in an unsigned integer of 16 bits."""
        self._add(_enum_value, name, enum, types.u16, endian)

    def enum_u32(self, name: str, enum: Enum, *, endian: Endian | None = None) -> None:
        """Add an enum stored in an unsigned integer of 32 bits."""
        self._add(_enum_value, name, enum, types.u32, endian)

    def enum_u64(self, name: str, enum: Enum, *, endian: Endian | None = None) -> None:
        """Add an enum stored in an unsigned integer of 64 bits."""
        self._add(_enum_value, name, enum, types.u64, endian)

    def enum_i8(self, name: str, enum: Enum) -> None:
        """Add an enum stored in a signed integer of 8 bits."""
        self._add(_enum_value, name, enum, types.i8)

    def enum_i16(self, name: str, enum: Enum, *, endian: Endian | None = None) -> None:
        """Add an enum stored in a signed integer of 16 bits."""
        self._add(_enum_value, name, enum, types.i16, endian)

    def enum_i32(self, name: str, enum: Enum, *, endian: Endian | None = None) -> None:
        """Add an enum stored in a signed integer of 32 bits."""
        self._add(_enum_value, name, enum, types.i32, endian)

    def enum_i64(self, name: str, enum: Enum, *, endian: Endian | None = None) -> None:
        """Add an enum stored in a signed integer of 64 bits."""
        self._add(_enum_value, name, enum, types.i64, endian)

    def array_enum_u8(
        self, name: str, enum: Enum, length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of enums stored in unsigned integers of 8 bits."""
        self._add(_enum_array, name, enum, types.u8, length, var_length)

    def array_enum_u16(
        self,
        name: str,
        enum: Enum,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
    ) -> None:
        """Add an array of enums stored in unsigned integers of 16 bits."""
        self._add(_enum_array, name, enum, types.u16, length, var_length, endian)

    def array_enum_u32(
        self,
        name: str,
        enum: Enum,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
    ) -> None:
        """Add an array of enums stored in unsigned integers of 32 bits."""
        self._add(_enum_array, name, enum, types.u32, length, var_length, endian)

    def array_enum_u64(
        self,
        name: str,
        enum: Enum,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
    ) -> None:
        """Add an array of enums stored in unsigned integers of 64 bits."""
        self._add(_enum_array, name, enum, types.u64, length, var_length, endian)

    def array_enum_i8(
        self, name: str, enum: Enum, length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of enums stored in signed integers of 8 bits."""
        self._add(_enum_array, name, enum, types.i8, length, var_length)

    def array_enum_i16(
        self,
        name: str,
        enum: Enum,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
    ) -> None:
        """Add an array of enums stored in signed integers of 16 bits."""
        self._add(_enum_array, name, enum, types.i16, length, var_length, endian)

    def array_enum_i32(
        self,
        name: str,
        enum: Enum,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
    ) -> None:
        """Add an array of enums stored in signed integers of 32 bits."""
        self._add(_enum_array, name, enum, types.i32, length, var_length, endian)

    def array_enum_i64(
        self,
        name: str,
        enum: Enum,
        length: int,
        *,
        var_length: bool = False,
        endian: Endian | None = None,
    ) -> None:
        """Add an array of enums stored in signed integers of 64 bits."""
        self._add(_enum_array, name, enum, types.i64, length, var_length, endian)

    def bitfield_u8(self, name: str, *, bit_order: Literal["lsb", "msb"] = "lsb") -> Bitfield:
        """Add groups of bits stored in an unsigned integer of 8 bits."""
        return self._add_bitfield(name, types.u8, bit_order)

    def bitfield_u16(
        self, name: str, *, bit_order: Literal["lsb", "msb"] = "lsb", endian: Endian | None = None
    ) -> Bitfield:
        """Add groups of bits stored in an unsigned integer of 16 bits."""
        return self._add_bitfield(name, types.u16, bit_order, endian)

    def bitfield_u32(
        self, name: str, *, bit_order: Literal["lsb", "msb"] = "lsb", endian: Endian | None = None
    ) -> Bitfield:
        """Add groups of bits stored in an unsigned integer of 32 bits."""
        return self._add_bitfield(name, types.u32, bit_order, endian)

    def bitfield_u64(
        self, name: str, *, bit_order: Literal["lsb", "msb"] = "lsb", endian: Endian | None = None
    ) -> Bitfield:
        """Add groups of bits stored in an unsigned integer of 64 bits."""
        return self._add_bitfield(name, types.u64, bit_order, endian)

    def reserved_u8(self, value: int = 0) -> None:
        """Add a byte with no meaning, always written as ``value``."""
        self._add_reserved(types.u8, value)

    def reserved_u16(self, value: int = 0, *, endian: Endian | None = None) -> None:
        """Add 2 bytes with no meaning, always written as ``value``."""
        self._add_reserved(types.u16, value, endian)

    def reserved_u32(self, value: int = 0, *, endian: Endian | None = None) -> None:
        """Add 4 bytes with no meaning, always written as ``value``."""
        self._add_reserved(types.u32, value, endian)

    def reserved_u64(self, value: int = 0, *, endian: Endian | None = None) -> None:
        """Add 8 bytes with no meaning, always written as ``value``."""
        self._add_reserved(types.u64, value, endian)

    def id_u8(self, name: str, value: int) -> None:
        """Add the ID of the message, stored in an unsigned integer of 8 bits."""
        self._add(_id, name, self, types.u8, value)

    def id_u16(self, name: str, value: int, *, endian: Endian | None = None) -> None:
        """Add the ID of the message, stored in an unsigned integer of 16 bits."""
        self._add(_id, name, self, types.u16, value, endian)

    def id_u32(self, name: str, value: int, *, endian: Endian | None = None) -> None:
        """Add the ID of the message, stored in an unsigned integer of 32 bits."""
        self._add(_id, name, self, types.u32, value, endian)

    def crc_u8(self, name: str, algorithm: str, *, start: str | None = None) -> None:
        """Add a CRC of 8 bits, ``"smbus"``, or a simple checksum.

        The checksums are ``"xor"``, ``"sum"``, ``"sum_ones"`` (the sum with every bit
        inverted) and ``"sum_twos"`` (the sum with the sign changed).
        """
        self._add(_crc, name, self, types.u8, algorithm, start)

    def crc_u16(
        self,
        name: str,
        algorithm: str,
        *,
        start: str | None = None,
        endian: Endian | None = None,
    ) -> None:
        """Add a CRC of 16 bits: ``"modbus"``, ``"ccitt_false"`` or ``"xmodem"``."""
        self._add(_crc, name, self, types.u16, algorithm, start, endian)

    def crc_u32(
        self,
        name: str,
        algorithm: str,
        *,
        start: str | None = None,
        endian: Endian | None = None,
    ) -> None:
        """Add a CRC of 32 bits: ``"crc32"``."""
        self._add(_crc, name, self, types.u32, algorithm, start, endian)

    def struct(self, name: str, packet: "Packet") -> None:
        """Add another packet, stored in a struct of its own type."""
        self._add(_struct_value, name, self, packet)
        packet._complete = True

    def array_struct(
        self, name: str, packet: "Packet", length: int, *, var_length: bool = False
    ) -> None:
        """Add an array of another packet."""
        self._add(_struct_array, name, self, packet, length, var_length)
        packet._complete = True

    def _add_bitfield(
        self,
        name: str,
        base: BaseType,
        bit_order: Literal["lsb", "msb"],
        endian: Endian | None = None,
    ) -> Bitfield:
        self._add(_bitfield, name, self, base, bit_order, endian)
        return self._fields[-1]

    def _add_reserved(self, base: BaseType, value: int, endian: Endian | None = None) -> None:
        self._extend(f"reserved_{base.name}", _reserved, base, value, endian)

    def _add(
        self, make_fields: Callable[..., list[Field | Bitfield]], name: str, *arguments: object
    ) -> None:
        self._extend(f"field {name!r}", make_fields, name, *arguments)

    def _extend(
        self, what: str, make_fields: Callable[..., list[Field | Bitfield]], *arguments: object
    ) -> None:
        label = f"packet {self.name!r}, {what}"
        if self._complete:
            raise ValueError(f"{label}: the packet is complete, it is already used")
        try:
            fields = make_fields(*arguments)
        except ValueError as error:
            raise ValueError(f"{label}: {error}") from None
        names = {field.name for field in self._fields if field.name is not None}
        for field in fields:
            if field.name in names:
                raise ValueError(f"{label}: the packet already has a field named {field.name!r}")
        self._fields += fields

    def _to_struct(self) -> StructType:
        if not self._fields:
            raise ValueError(f"packet {self.name!r} has no fields")
        return StructType(
            self.name, [f._to_field() if isinstance(f, Bitfield) else f for f in self._fields]
        )


def _bitfield(
    name: str,
    packet: Packet,
    base: BaseType,
    bit_order: Literal["lsb", "msb"],
    endian: Endian | None,
) -> list[Bitfield]:
    _check_name(name, "field name")
    if bit_order not in ("lsb", "msb"):
        raise ValueError(f"bit_order must be 'lsb' or 'msb', not {bit_order!r}")
    if endian is not None:
        _check_endian(endian)
    return [Bitfield(packet, name, base, bit_order, endian)]


def _reserved(base: BaseType, value: int, endian: Endian | None) -> list[Field]:
    if endian is not None:
        _check_endian(endian)
    return [Field(None, BitfieldType(base, [Bits.reserved(base.size * 8, value)]), endian)]


def _id(
    name: str, packet: Packet, base: BaseType, value: int, endian: Endian | None = None
) -> list[Field]:
    _check_const(base, value, "ID")
    _check_id_place(field for field in packet._fields if isinstance(field, Field))
    return [replace(field, is_id=True) for field in _value(name, base, endian, value)]


def _crc(
    name: str,
    packet: Packet,
    base: BaseType,
    algorithm: str,
    start: str | None,
    endian: Endian | None = None,
) -> list[Field]:
    _check_name(name, "field name")
    if endian is not None:
        _check_endian(endian)
    type_ = CrcType(base, algorithm, start)
    _check_crc(type_, [field.name for field in packet._fields])
    return [Field(name, type_, endian)]


def _struct_type(owner: Packet, packet: Packet) -> StructType:
    if not isinstance(packet, Packet):
        raise ValueError(f"{packet!r} is not a Packet")
    # A longer cycle is not possible: the packets already used are complete.
    if packet is owner:
        raise ValueError("a packet cannot contain itself")
    struct = packet._to_struct()
    struct.check_can_be_nested()
    return struct


def _struct_value(name: str, owner: Packet, packet: Packet) -> list[Field]:
    return _value(name, _struct_type(owner, packet))


def _struct_array(
    name: str, owner: Packet, packet: Packet, length: int, var_length: bool
) -> list[Field]:
    return _array(name, _struct_type(owner, packet), length, var_length)


def _element(field: Field) -> object:
    """Return the type of the field, or of its elements if it is an array."""
    type_ = field.type
    return type_.element if isinstance(type_, (ArrayType, VarArrayType)) else type_


def _with_nested(structs: Iterable[StructType]) -> Iterator[StructType]:
    for struct in structs:
        nested = [_element(field) for field in struct.fields]
        yield from _with_nested(type_ for type_ in nested if isinstance(type_, StructType))
        yield struct


def _check_structs(structs: Iterable[StructType]) -> None:
    """Check that packets with the same name are equal."""
    known: dict[str, StructType] = {}
    for struct in structs:
        # C names are built in one case, so names must differ by more than case.
        if known.setdefault(struct.name.lower(), struct) != struct:
            raise ValueError(f"two different packets have the same name {struct.name!r} in C")


def _check_enums(structs: Iterable[StructType]) -> None:
    """Check that fields with the same enum name have the same enum and size."""
    known: dict[str, tuple[EnumType, str]] = {}
    for struct in structs:
        for field in struct.fields:
            type_ = _element(field)
            if not isinstance(type_, EnumType):
                continue
            where = f"{struct.name}.{field.name}"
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
    """The messages of a protocol, from which the C code is generated.

    The packets used as fields do not need to be listed. ``endian`` is the byte
    order of the fields that do not have their own.
    """

    def __init__(self, name: str, packets: Sequence[Packet], *, endian: Endian = "little") -> None:
        _check_name(name, "protocol name")
        if not isinstance(packets, Sequence) or not packets:
            raise ValueError(f"protocol {name!r}: packets must be a list with at least one Packet")
        if endian not in ("little", "big"):
            raise ValueError(f"protocol {name!r}: endian must be 'little' or 'big', not {endian!r}")
        structs: dict[str, StructType] = {}
        for packet in packets:
            if not isinstance(packet, Packet):
                raise ValueError(f"protocol {name!r}: {packet!r} is not a Packet")
            # C names are built in one case, so names must differ by more than case.
            key = packet.name.lower()
            if key in structs:
                raise ValueError(f"protocol {name!r}: more than one packet named {packet.name!r}")
            structs[key] = packet._to_struct()

        try:
            used = list(_with_nested(structs.values()))
            _check_structs(used)
            _check_enums(used)
            check_ids(structs.values(), endian)
        except ValueError as error:
            raise ValueError(f"protocol {name!r}: {error}") from None

        for packet in packets:
            packet._complete = True
        self.name = name
        self.endian = endian
        self._structs = list(structs.values())

    def generate(self, folder: str | Path = "output", *, pack_unpack: bool = False) -> None:
        """Write ``<name>_proto.h`` in ``folder``, which is created if missing.

        With ``pack_unpack=True`` the header also declares the functions that pack
        and unpack the messages. They are written in ``<name>_proto.c``, together
        with the runtime they need: ``pcf_runtime.h`` and, if there is a CRC,
        ``pcf_runtime.c``. If there are messages with an ID, ``<name>_unpack()``
        recognizes and unpacks any of them.

        A file that already has the same content is not written again, so that it
        does not cause a new compilation.
        """
        if not isinstance(pack_unpack, bool):
            raise ValueError(f"pack_unpack must be True or False, not {pack_unpack!r}")
        # All the texts are ready before the first file is written.
        base = f"{self.name}_proto".lower()
        if pack_unpack:
            source = codec.generate_source(self.name, self._structs, self.endian)
            header = cgen.generate_header(self.name, self._structs, self._structs)
            texts = {f"{base}.h": header, f"{base}.c": source, **codec.runtime(self._structs)}
        else:
            texts = {f"{base}.h": self.generate_header()}

        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in texts.items():
            path, content = folder / name, text.encode("utf-8")  # bytes keep LF on every system
            if not path.is_file() or path.read_bytes() != content:
                path.write_bytes(content)

    def generate_header(self) -> str:
        """Return the text of ``<name>_proto.h`` without pack/unpack functions."""
        return cgen.generate_header(self.name, self._structs)

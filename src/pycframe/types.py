"""Types of the internal model.

A type only describes a value: its size on the wire and the C type that holds
it. Endianness is not part of the type: it belongs to the message or to the
field.
"""

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from types import MappingProxyType
from typing import Literal

_C_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

_C99_KEYWORDS = frozenset(
    [
        "auto",
        "break",
        "case",
        "char",
        "const",
        "continue",
        "default",
        "do",
        "double",
        "else",
        "enum",
        "extern",
        "float",
        "for",
        "goto",
        "if",
        "inline",
        "int",
        "long",
        "register",
        "restrict",
        "return",
        "short",
        "signed",
        "sizeof",
        "static",
        "struct",
        "switch",
        "typedef",
        "union",
        "unsigned",
        "void",
        "volatile",
        "while",
        "_Bool",
        "_Complex",
        "_Imaginary",
    ]
)


def _check_c_name(name: str, what: str) -> None:
    if not _C_IDENTIFIER.fullmatch(name) or name in _C99_KEYWORDS:
        raise ValueError(f"{what} {name!r} is not a valid C identifier")


class Kind(Enum):
    """Family a base type belongs to."""

    UNSIGNED = auto()
    SIGNED = auto()
    FLOAT = auto()
    BOOL = auto()


class _FixedSize:
    """Size limits of the types that always take ``size`` bytes."""

    @property
    def min_size(self) -> int:
        """Smallest number of bytes on the wire."""
        return self.size

    @property
    def max_size(self) -> int:
        """Largest number of bytes on the wire."""
        return self.size


@dataclass(frozen=True)
class BaseType(_FixedSize):
    """A scalar type with a fixed size on the wire."""

    name: str
    kind: Kind
    size: int  # bytes on the wire
    c_type: str

    @property
    def min_value(self) -> int | None:
        """Smallest value of an integer type, None for the other kinds."""
        if self.kind is Kind.UNSIGNED:
            return 0
        if self.kind is Kind.SIGNED:
            return -(1 << (self.size * 8 - 1))
        return None

    @property
    def max_value(self) -> int | None:
        """Largest value of an integer type, None for the other kinds."""
        if self.kind is Kind.UNSIGNED:
            return (1 << (self.size * 8)) - 1
        if self.kind is Kind.SIGNED:
            return (1 << (self.size * 8 - 1)) - 1
        return None


u8 = BaseType("u8", Kind.UNSIGNED, 1, "uint8_t")
u16 = BaseType("u16", Kind.UNSIGNED, 2, "uint16_t")
u32 = BaseType("u32", Kind.UNSIGNED, 4, "uint32_t")
u64 = BaseType("u64", Kind.UNSIGNED, 8, "uint64_t")

i8 = BaseType("i8", Kind.SIGNED, 1, "int8_t")
i16 = BaseType("i16", Kind.SIGNED, 2, "int16_t")
i32 = BaseType("i32", Kind.SIGNED, 4, "int32_t")
i64 = BaseType("i64", Kind.SIGNED, 8, "int64_t")

f32 = BaseType("f32", Kind.FLOAT, 4, "float")
f64 = BaseType("f64", Kind.FLOAT, 8, "double")

bool8 = BaseType("bool8", Kind.BOOL, 1, "bool")


@dataclass(frozen=True)
class EnumType(_FixedSize):
    """An integer restricted to a set of named values.

    The base type is always explicit because the protocol fixes the size on the
    wire. The C struct uses the same fixed-width integer, never a C enum, whose
    size depends on the compiler.
    """

    name: str
    base: BaseType
    values: Mapping[str, int]

    def __post_init__(self) -> None:
        _check_c_name(self.name, "enum name")
        if self.base.kind not in (Kind.UNSIGNED, Kind.SIGNED):
            raise ValueError(f"enum {self.name!r}: base type {self.base.name} is not an integer")
        if not self.values:
            raise ValueError(f"enum {self.name!r} has no values")

        names_by_constant: dict[str, str] = {}
        names_by_value: dict[int, str] = {}
        for name, value in self.values.items():
            _check_c_name(name, f"enum {self.name!r}: value name")
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"enum {self.name!r}: {name} = {value!r} is not an integer")
            if not self.base.min_value <= value <= self.base.max_value:
                raise ValueError(
                    f"enum {self.name!r}: {name} = {value} does not fit in {self.base.name}"
                )
            # Generated constants are uppercase, so names must differ by more than case.
            other = names_by_constant.setdefault(name.upper(), name)
            if other != name:
                raise ValueError(f"enum {self.name!r}: {other} and {name} give the same C constant")
            other = names_by_value.setdefault(value, name)
            if other != name:
                raise ValueError(
                    f"enum {self.name!r}: {other} and {name} have the same value {value}"
                )

        # Read-only copy: later changes to the caller's dict have no effect.
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))

    @property
    def size(self) -> int:
        """Bytes on the wire."""
        return self.base.size

    @property
    def c_type(self) -> str:
        """C type of the struct field."""
        return self.base.c_type


def _has_fixed_size(type_: object) -> bool:
    return type_.min_size == type_.max_size


def _check_array(element: object, length: object, what: str) -> None:
    if not isinstance(element, (BaseType, EnumType, StructType)):
        raise ValueError(f"array element must be a base type, an enum or a struct, not {element!r}")
    if not isinstance(length, int) or isinstance(length, bool):
        raise ValueError(f"array {what} {length!r} is not an integer")
    if length < 1:
        raise ValueError(f"array {what} must be at least 1, not {length}")


@dataclass(frozen=True)
class ArrayType:
    """A fixed number of elements of the same type, in one dimension."""

    element: "BaseType | EnumType | StructType"
    length: int

    def __post_init__(self) -> None:
        _check_array(self.element, self.length, "length")

    @property
    def min_size(self) -> int:
        """Smallest number of bytes on the wire."""
        return self.element.min_size * self.length

    @property
    def max_size(self) -> int:
        """Largest number of bytes on the wire."""
        return self.element.max_size * self.length

    @property
    def size(self) -> int | None:
        """Bytes on the wire, None if the elements have a variable size."""
        return self.max_size if _has_fixed_size(self.element) else None


@dataclass(frozen=True)
class VarArrayType:
    """An array whose current length is held by another field of the message.

    Only the valid elements are on the wire. The C struct reserves room for
    ``max_length`` elements.
    """

    element: "BaseType | EnumType | StructType"
    count: str  # earlier field of the same struct that holds the length
    max_length: int  # always in elements, whatever count_unit is
    count_unit: Literal["elements", "bytes"] = "elements"

    def __post_init__(self) -> None:
        _check_array(self.element, self.max_length, "max_length")
        _check_c_name(self.count, "array count field")
        if self.count_unit not in ("elements", "bytes"):
            raise ValueError(
                f"array count_unit must be 'elements' or 'bytes', not {self.count_unit!r}"
            )
        if self.count_unit == "bytes" and not _has_fixed_size(self.element):
            raise ValueError("array count_unit 'bytes' needs elements with a fixed size")

    @property
    def min_size(self) -> int:
        """Bytes on the wire when the array is empty."""
        return 0

    @property
    def max_size(self) -> int:
        """Bytes on the wire when the array is full."""
        return self.element.max_size * self.max_length


@dataclass(frozen=True)
class Bits:
    """A group of adjacent bits inside a bitfield.

    A group without a name is reserved: ``reserved_value`` is written on pack
    and the bits are ignored on unpack.
    """

    name: str | None
    width: int
    reserved_value: int = 0

    def __post_init__(self) -> None:
        if self.name is not None:
            _check_c_name(self.name, "bit group name")
        label = "reserved bits" if self.name is None else f"bit group {self.name!r}"
        for what, number in (("width", self.width), ("reserved value", self.reserved_value)):
            if not isinstance(number, int) or isinstance(number, bool):
                raise ValueError(f"{label}: {what} {number!r} is not an integer")
        if not 1 <= self.width <= 64:
            raise ValueError(f"{label}: width must be between 1 and 64, not {self.width}")
        if self.name is not None and self.reserved_value != 0:
            raise ValueError(f"{label}: only reserved bits can have a reserved value")
        if not 0 <= self.reserved_value < (1 << self.width):
            raise ValueError(
                f"{label}: value {self.reserved_value} does not fit in {self.width} bits"
            )

    @classmethod
    def reserved(cls, width: int, value: int = 0) -> "Bits":
        """Bits with no meaning, always written as ``value``."""
        return cls(None, width, value)

    @property
    def c_type(self) -> str | None:
        """C type of the struct member, None for reserved bits."""
        if self.name is None:
            return None
        if self.width == 1:
            return bool8.c_type
        return next(t.c_type for t in (u8, u16, u32, u64) if self.width <= t.size * 8)


@dataclass(frozen=True)
class BitfieldType(_FixedSize):
    """Groups of bits packed into an unsigned integer.

    ``bit_order`` tells where the first group goes: "lsb" starts from bit 0,
    "msb" from the most significant bit of the base type.
    """

    base: BaseType
    bits: Sequence[Bits]
    bit_order: Literal["lsb", "msb"] = "lsb"

    def __post_init__(self) -> None:
        if not isinstance(self.base, BaseType) or self.base.kind is not Kind.UNSIGNED:
            raise ValueError(f"bitfield base must be an unsigned integer, not {self.base!r}")
        if self.bit_order not in ("lsb", "msb"):
            raise ValueError(f"bit_order must be 'lsb' or 'msb', not {self.bit_order!r}")

        # Read-only copy: later changes to the caller's list have no effect.
        object.__setattr__(self, "bits", tuple(self.bits))

        names: set[str] = set()
        for group in self.bits:
            if not isinstance(group, Bits):
                raise ValueError(f"bitfield elements must be Bits, not {group!r}")
            if group.name is None:
                continue
            if group.name in names:
                raise ValueError(f"bitfield has more than one group named {group.name!r}")
            names.add(group.name)

        declared = sum(group.width for group in self.bits)
        available = self.base.size * 8
        if declared != available:
            raise ValueError(
                f"bitfield declares {declared} bits, but {self.base.name} has {available}"
            )

    @property
    def size(self) -> int:
        """Bytes on the wire."""
        return self.base.size

    @property
    def is_reserved(self) -> bool:
        """Tell if every bit is reserved."""
        return all(group.name is None for group in self.bits)

    @property
    def shifts(self) -> tuple[int, ...]:
        """Position of the lowest bit of each group, in the order of ``bits``."""
        shifts = []
        used = 0
        for group in self.bits:
            if self.bit_order == "lsb":
                shifts.append(used)
            else:
                shifts.append(self.base.size * 8 - used - group.width)
            used += group.width
        return tuple(shifts)


# Size of the result of each CRC or simple checksum, computed by the C runtime.
CRC_ALGORITHMS: Mapping[str, BaseType] = MappingProxyType(
    {
        "smbus": u8,
        "xor": u8,
        "sum": u8,
        "sum_ones": u8,
        "sum_twos": u8,
        "modbus": u16,
        "ccitt_false": u16,
        "xmodem": u16,
        "crc32": u32,
    }
)


@dataclass(frozen=True)
class CrcType(_FixedSize):
    """The CRC, or simple checksum, of the bytes before it in the same struct.

    ``start`` is the first field covered, None for the beginning of the struct.
    The C struct has no member for it: pack computes the value, unpack checks it.
    """

    base: BaseType
    algorithm: str
    start: str | None = None

    def __post_init__(self) -> None:
        names = [name for name, base in CRC_ALGORITHMS.items() if base == self.base]
        if not names:
            raise ValueError(f"no CRC algorithm gives {self.base!r}")
        if self.algorithm not in names:
            raise ValueError(
                f"CRC algorithm {self.algorithm!r} is not one of those of "
                f"{self.base.name}: {', '.join(names)}"
            )

    @property
    def size(self) -> int:
        """Bytes on the wire."""
        return self.base.size


def _check_crc(crc: CrcType, previous: Sequence[str | None]) -> None:
    """Check a CRC against the names of the fields before it."""
    if not previous:
        raise ValueError("a CRC needs at least one field before it")
    if crc.start is not None and crc.start not in previous:
        raise ValueError(f"CRC start {crc.start!r} is not an earlier field")


def _check_const(type_: object, const: object, what: str = "const") -> None:
    """Check the fixed value of a field."""
    if not isinstance(type_, BaseType) or type_.kind not in (Kind.UNSIGNED, Kind.SIGNED):
        raise ValueError(f"only an integer can have a {what} value")
    if not isinstance(const, int) or isinstance(const, bool):
        raise ValueError(f"{what} {const!r} is not an integer")
    if not type_.min_value <= const <= type_.max_value:
        raise ValueError(f"{what} {const} does not fit in {type_.name}")


def _check_id_place(previous: "Iterable[Field]") -> None:
    """Check that an ID can be added after these fields."""
    for field in previous:
        if field.is_id:
            raise ValueError(f"there is already an ID, {field.name!r}")
        if not _has_fixed_size(field.type):
            raise ValueError(f"an ID cannot come after {field.name!r}, which has a variable size")


# Smallest and largest absolute value of the C types, without the subnormal numbers.
_PHYS_LIMITS = {
    "float": (1.1754943508222875e-38, 3.4028234663852886e38),
    "double": (2.2250738585072014e-308, 1.7976931348623157e308),
}


@dataclass(frozen=True)
class Scale:
    """How to turn the raw integer of a field into a physical value and back.

    The physical value is ``raw * factor + offset``. ``phys_type`` is the C type that
    holds it: a float has 24 bits of precision, not enough for every integer of 32 bits.
    """

    phys_type: Literal["float", "double"]
    factor: float = 1.0
    offset: float = 0.0

    def __post_init__(self) -> None:
        if self.phys_type not in ("float", "double"):
            raise ValueError(f"phys_type must be 'float' or 'double', not {self.phys_type!r}")
        smallest, largest = _PHYS_LIMITS[self.phys_type]
        for what in ("factor", "offset"):
            number = getattr(self, what)
            if not isinstance(number, (int, float)) or isinstance(number, bool):
                raise ValueError(f"{what} {number!r} is not a number")
            if isinstance(number, float) and not math.isfinite(number):
                raise ValueError(f"{what} {number} is not a finite number")
            if number != 0 and not smallest <= abs(number) <= largest:
                raise ValueError(f"{what} {number} does not fit in a {self.phys_type}")
            object.__setattr__(self, what, float(number))
        if self.factor == 0:
            raise ValueError("factor cannot be 0")


@dataclass(frozen=True)
class Field:
    """A named value inside a struct.

    ``endian`` overrides the default of the protocol; None keeps it. In an
    array it applies to each element. ``const`` is the only value an integer
    can have on the wire; None accepts all of them. Only a bitfield with nothing
    but reserved bits can have None as name: it has no member in the C struct.
    ``is_id`` tells that the constant is the ID of the message. ``scale`` belongs to an
    integer, or to each element of an array of integers.
    """

    name: str | None
    type: "BaseType | EnumType | ArrayType | VarArrayType | BitfieldType | CrcType | StructType"
    endian: Literal["little", "big"] | None = None
    const: int | None = None
    is_id: bool = False
    scale: Scale | None = None

    def __post_init__(self) -> None:
        if self.name is not None:
            _check_c_name(self.name, "field name")
        elif not isinstance(self.type, BitfieldType) or not self.type.is_reserved:
            raise ValueError("only a field with nothing but reserved bits can have no name")
        if not isinstance(
            self.type,
            (BaseType, EnumType, ArrayType, VarArrayType, BitfieldType, CrcType, StructType),
        ):
            raise ValueError(f"field {self.name!r}: {self.type!r} is not a type")
        if self.const is not None:
            try:
                _check_const(self.type, self.const)
            except ValueError as error:
                raise ValueError(f"field {self.name!r}: {error}") from None
        if self.is_id and self.const is None:
            raise ValueError(f"field {self.name!r}: an ID needs a const value")
        if self.scale is not None:
            is_array = isinstance(self.type, (ArrayType, VarArrayType))
            scaled = self.type.element if is_array else self.type
            if not isinstance(scaled, BaseType) or scaled.min_value is None:
                raise ValueError(f"field {self.name!r}: only integers can have a scale")
        if self.endian is None:
            return
        if self.endian not in ("little", "big"):
            raise ValueError(
                f"field {self.name!r}: endian must be 'little' or 'big', not {self.endian!r}"
            )
        is_array = isinstance(self.type, (ArrayType, VarArrayType))
        scalar = self.type.element if is_array else self.type
        if isinstance(scalar, StructType):
            raise ValueError(
                f"field {self.name!r}: endian cannot be set on a struct, set it on its fields"
            )
        if scalar.size == 1:
            raise ValueError(f"field {self.name!r}: endian has no effect on one-byte values")


@dataclass(frozen=True)
class StructType:
    """An ordered list of fields.

    The same struct can be a message, a field of another struct or an array
    element: being a message is a role given by the protocol.
    """

    name: str
    fields: Sequence[Field]

    def __post_init__(self) -> None:
        _check_c_name(self.name, "struct name")

        # Read-only copy: later changes to the caller's list have no effect.
        object.__setattr__(self, "fields", tuple(self.fields))
        if not self.fields:
            raise ValueError(f"struct {self.name!r} has no fields")

        previous: dict[str, Field] = {}
        for i, field in enumerate(self.fields):
            if not isinstance(field, Field):
                raise ValueError(f"struct {self.name!r}: {field!r} is not a Field")
            try:
                self._check_place(field, self.fields[:i])
            except ValueError as error:
                raise ValueError(f"struct {self.name!r}, field {field.name!r}: {error}") from None
            if field.name is None:
                continue
            if field.name in previous:
                raise ValueError(
                    f"struct {self.name!r} has more than one field named {field.name!r}"
                )
            if isinstance(field.type, VarArrayType):
                self._check_count(field, previous)
            previous[field.name] = field

    @staticmethod
    def _check_place(field: Field, previous: Sequence[Field]) -> None:
        """Check what depends on the fields before this one, or inside it."""
        type_ = field.type
        if isinstance(type_, CrcType):
            _check_crc(type_, [other.name for other in previous])
        if field.is_id:
            _check_id_place(previous)
        if isinstance(type_, (ArrayType, VarArrayType)):
            type_ = type_.element
        if isinstance(type_, StructType):
            type_.check_can_be_nested()

    def check_can_be_nested(self) -> None:
        """Raise an error if the struct has an ID, which only messages can have."""
        if self.id is not None:
            raise ValueError(f"{self.name!r} has an ID, so it can only be a message")

    @property
    def id(self) -> Field | None:
        """The field with the ID of the message, None if there is not one."""
        return next((field for field in self.fields if field.is_id), None)

    @property
    def id_offset(self) -> int:
        """Position of the ID on the wire, always the same."""
        return sum(field.type.min_size for field in self.fields[: self.fields.index(self.id)])

    def _check_count(self, field: Field, previous: Mapping[str, Field]) -> None:
        array = field.type
        label = f"struct {self.name!r}: count field {array.count!r} of array {field.name!r}"
        count = previous.get(array.count)
        if count is None:
            raise ValueError(f"{label} must be an earlier field of the same struct")
        if not isinstance(count.type, BaseType) or count.type.kind is not Kind.UNSIGNED:
            raise ValueError(f"{label} must be an unsigned integer")
        if count.const is not None:
            raise ValueError(f"{label} cannot have a const value")
        largest = array.max_size if array.count_unit == "bytes" else array.max_length
        if largest > count.type.max_value:
            raise ValueError(
                f"{label} is {count.type.name}, which cannot hold {largest} {array.count_unit}"
            )

    @property
    def min_size(self) -> int:
        """Smallest number of bytes on the wire."""
        return sum(field.type.min_size for field in self.fields)

    @property
    def max_size(self) -> int:
        """Largest number of bytes on the wire."""
        return sum(field.type.max_size for field in self.fields)

    @property
    def size(self) -> int | None:
        """Bytes on the wire, None if the struct has a variable size."""
        return self.max_size if _has_fixed_size(self) else None


def check_ids(messages: Iterable[StructType], endian: Literal["little", "big"]) -> None:
    """Check that the messages can be told apart by their IDs. Some can have none.

    ``endian`` is the byte order of the fields that do not have their own.
    """
    first: StructType | None = None
    known: dict[int, str] = {}
    for message in messages:
        field = message.id
        if field is None:
            continue
        first = first or message
        places = [
            {
                "name": repr(struct.id.name),
                "position": struct.id_offset,
                "type": struct.id.type.name,
                "byte order": struct.id.type.size > 1 and (struct.id.endian or endian),
            }
            for struct in (first, message)
        ]
        for what, expected in places[0].items():
            if places[1][what] != expected:
                raise ValueError(
                    f"the IDs of {first.name!r} and {message.name!r} must have the same {what}, "
                    f"not {expected} and {places[1][what]}"
                )
        other = known.setdefault(field.const, message.name)
        if other != message.name:
            raise ValueError(f"{other!r} and {message.name!r} have the same ID {field.const}")

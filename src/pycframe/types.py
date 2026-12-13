"""Types of the internal model.

A type only describes a value: its size on the wire and the C type that holds
it. Endianness is not part of the type: it belongs to the message or to the
field.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, auto
from types import MappingProxyType
from typing import Literal

_C_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

_C99_KEYWORDS = frozenset(
    """
    auto break case char const continue default do double else enum extern
    float for goto if inline int long register restrict return short signed
    sizeof static struct switch typedef union unsigned void volatile while
    _Bool _Complex _Imaginary
    """.split()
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


@dataclass(frozen=True)
class BaseType:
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
class EnumType:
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
                raise ValueError(
                    f"enum {self.name!r}: {other} and {name} give the same C constant"
                )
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


def _check_array(element: object, length: object, what: str) -> None:
    if not isinstance(element, (BaseType, EnumType)):
        raise ValueError(f"array element must be a base type or an enum, not {element!r}")
    if not isinstance(length, int) or isinstance(length, bool):
        raise ValueError(f"array {what} {length!r} is not an integer")
    if length < 1:
        raise ValueError(f"array {what} must be at least 1, not {length}")


@dataclass(frozen=True)
class ArrayType:
    """A fixed number of elements of the same type, in one dimension."""

    element: BaseType | EnumType
    length: int

    def __post_init__(self) -> None:
        _check_array(self.element, self.length, "length")

    @property
    def size(self) -> int:
        """Bytes on the wire."""
        return self.element.size * self.length


@dataclass(frozen=True)
class VarArrayType:
    """An array whose current length is held by another field of the message.

    Only the valid elements are on the wire. The C struct reserves room for
    ``max_length`` elements.
    """

    element: BaseType | EnumType
    count: str  # name of the field that holds the length
    max_length: int  # always in elements, whatever count_unit is
    count_unit: Literal["elements", "bytes"] = "elements"

    def __post_init__(self) -> None:
        _check_array(self.element, self.max_length, "max_length")
        _check_c_name(self.count, "array count field")
        if self.count_unit not in ("elements", "bytes"):
            raise ValueError(
                f"array count_unit must be 'elements' or 'bytes', not {self.count_unit!r}"
            )

    @property
    def min_size(self) -> int:
        """Bytes on the wire when the array is empty."""
        return 0

    @property
    def max_size(self) -> int:
        """Bytes on the wire when the array is full."""
        return self.element.size * self.max_length

"""Base types of the internal model.

A base type only describes a scalar value: its size on the wire and the C type
that holds it. Endianness is not part of the type: it belongs to the message or
to the field.
"""

from dataclasses import dataclass
from enum import Enum, auto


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

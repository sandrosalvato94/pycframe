"""Tests of the generated header, checked by a C compiler.

Every check is made at compile time and no executable is created: antivirus
programs often stop new unsigned executables. The padding of the target can
differ, so the total size of a struct is never checked.
"""

import shutil
import subprocess
from itertools import pairwise

import pytest

from pycframe import types
from pycframe.cgen import generate_header
from pycframe.types import (
    ArrayType,
    BitfieldType,
    Bits,
    EnumType,
    Field,
    Kind,
    StructType,
    VarArrayType,
)

COMPILER = next(filter(None, map(shutil.which, ("gcc", "clang"))), None)
FLAGS = ["-std=c99", "-Wall", "-Wextra", "-Wpedantic", "-Werror", "-fsyntax-only"]

pytestmark = pytest.mark.skipif(COMPILER is None, reason="no C compiler (gcc or clang) on the PATH")

BASE_TYPES = [
    types.u8,
    types.u16,
    types.u32,
    types.u64,
    types.i8,
    types.i16,
    types.i32,
    types.i64,
    types.f32,
    types.f64,
    types.bool8,
]
INTEGERS = [t for t in BASE_TYPES if t.kind in (Kind.UNSIGNED, Kind.SIGNED)]

# The generated header comes first, and twice: it must not rely on other
# includes and must be protected against multiple inclusion.
SOURCE = """\
#include "app_proto.h"
#include "app_proto.h"
#include <stddef.h>

#define JOIN_(a, b) a##b
#define JOIN(a, b) JOIN_(a, b)

/* Does not compile if the constant condition is false. */
#define CHECK(condition) extern char check[(condition) ? 1 : -1]

/* Does not compile if the object has a different type. */
#define CHECK_TYPE(type, object) type *JOIN(pointer_, __LINE__) = &(object)

"""


@pytest.fixture
def compile_c(tmp_path):
    def compile_(structs, checks):
        header = generate_header("app", structs)
        (tmp_path / "app_proto.h").write_text(header, encoding="utf-8")
        (tmp_path / "checks.c").write_text(SOURCE + checks + "\n", encoding="utf-8")
        command = [COMPILER, *FLAGS, "checks.c"]
        return subprocess.run(command, check=False, cwd=tmp_path, capture_output=True, text=True)

    return compile_


@pytest.fixture
def check_c(compile_c):
    def check(structs, checks):
        result = compile_c(structs, checks)
        assert result.returncode == 0, result.stderr

    return check


def test_wrong_definitions_do_not_compile(compile_c):
    # Proves that CHECK and CHECK_TYPE, used by the other tests, detect errors.
    structs = [StructType("msg", [Field("a", types.u16)])]
    msg = "extern app_msg_t msg;\n"
    assert compile_c(structs, msg + "CHECK(sizeof msg.a == 2);").returncode == 0
    assert compile_c(structs, msg + "CHECK(sizeof msg.a == 4);").returncode != 0
    assert compile_c(structs, msg + "CHECK_TYPE(uint16_t, msg.a);").returncode == 0
    assert compile_c(structs, msg + "CHECK_TYPE(int16_t, msg.a);").returncode != 0


def test_base_types(check_c):
    fields = [Field(f"f_{t.name}", t) for t in BASE_TYPES]
    lines = ["extern app_msg_t msg;"]
    for t in BASE_TYPES:
        lines.append(f"CHECK_TYPE({t.c_type}, msg.f_{t.name});")
        lines.append(f"CHECK(sizeof msg.f_{t.name} == {t.size});")
    check_c([StructType("msg", fields)], "\n".join(lines))


def test_members_keep_the_order_of_the_fields(check_c):
    names = ["zeta", "alpha", "mid", "beta"]
    kinds = [types.u8, types.u32, types.u16, types.u64]
    struct = StructType("msg", [Field(n, t) for n, t in zip(names, kinds)])
    lines = [
        f"CHECK(offsetof(app_msg_t, {a}) < offsetof(app_msg_t, {b}));"
        for a, b in pairwise(names)
    ]
    check_c([struct], "\n".join(lines))


def test_integer_limits(check_c):
    # The limits come from stdint.h, not from the model.
    enums = [
        EnumType(f"e_{t.name}", t, {"LOW": t.min_value, "HIGH": t.max_value}) for t in INTEGERS
    ]
    fields = [Field(f"f_{t.name}", e) for t, e in zip(INTEGERS, enums)]
    lines = []
    for t in INTEGERS:
        bits = t.size * 8
        unsigned = t.kind is Kind.UNSIGNED
        limits = ("0", f"UINT{bits}_MAX") if unsigned else (f"INT{bits}_MIN", f"INT{bits}_MAX")
        for name, limit in zip(("LOW", "HIGH"), limits):
            constant = f"APP_E_{t.name.upper()}_{name}"
            lines.append(f"CHECK({constant} == {limit});")
            lines.append(f"CHECK(sizeof {constant} == {t.size});")
    check_c([StructType("msg", fields)], "\n".join(lines))


def test_enum_constants(check_c):
    small = EnumType("small", types.i8, {"NEGATIVE": -5, "zero": 0, "POSITIVE": 7})
    large = EnumType("large", types.i64, {"NEGATIVE": -5_000_000_000, "POSITIVE": 5_000_000_000})
    struct = StructType("msg", [Field("small", small), Field("large", large)])
    check_c(
        [struct],
        """
        app_msg_t msg = { APP_SMALL_NEGATIVE, APP_LARGE_NEGATIVE };
        CHECK_TYPE(int8_t, msg.small);
        CHECK_TYPE(int64_t, msg.large);
        CHECK(APP_SMALL_NEGATIVE == -5);
        CHECK(APP_SMALL_ZERO == 0);
        CHECK(APP_SMALL_POSITIVE == 7);
        CHECK(APP_LARGE_NEGATIVE == -5000000000LL);
        CHECK(APP_LARGE_POSITIVE == 5000000000LL);

        int handle(const app_msg_t *received);
        int handle(const app_msg_t *received)
        {
            switch (received->small) {
            case APP_SMALL_NEGATIVE: return 1;
            case APP_SMALL_POSITIVE: return 2;
            default: return 0;
            }
        }
        """,
    )


def test_arrays(check_c):
    mode = EnumType("mode", types.u16, {"IDLE": 0})
    struct = StructType(
        "msg",
        [
            Field("fixed", ArrayType(types.i16, 5)),
            Field("modes", ArrayType(mode, 3)),
            Field("n", types.u8),
            Field("samples", VarArrayType(types.u32, "n", 9)),
            Field("n_bytes", types.u8),
            Field("words", VarArrayType(types.u16, "n_bytes", 6, "bytes")),
        ],
    )
    check_c(
        [struct],
        """
        extern app_msg_t msg;
        CHECK_TYPE(int16_t, msg.fixed[0]);
        CHECK_TYPE(uint16_t, msg.modes[0]);
        CHECK_TYPE(uint32_t, msg.samples[0]);
        CHECK_TYPE(uint16_t, msg.words[0]);
        CHECK(sizeof msg.fixed == 5 * sizeof(int16_t));
        CHECK(sizeof msg.modes == 3 * sizeof(uint16_t));
        CHECK(sizeof msg.samples == 9 * sizeof(uint32_t));
        CHECK(sizeof msg.words == 6 * sizeof(uint16_t));
        """,
    )


def test_bit_groups(check_c):
    first = BitfieldType(
        types.u64,
        [Bits("one", 1), Bits("two", 2), Bits("nine", 9), Bits.reserved(4), Bits("rest", 48)],
    )
    second = BitfieldType(types.u8, [Bits("one", 1), Bits("seven", 7)])
    struct = StructType("msg", [Field("first", first), Field("second", second)])
    check_c(
        [struct],
        """
        extern app_msg_t msg;
        CHECK_TYPE(bool, msg.first.one);
        CHECK_TYPE(uint8_t, msg.first.two);
        CHECK_TYPE(uint16_t, msg.first.nine);
        CHECK_TYPE(uint64_t, msg.first.rest);
        CHECK_TYPE(bool, msg.second.one);
        CHECK_TYPE(uint8_t, msg.second.seven);
        """,
    )


def test_nested_structs(check_c):
    reading = StructType("reading", [Field("channel", types.u8), Field("value", types.i16)])
    log = StructType("log", [Field("n", types.u8), Field("items", VarArrayType(reading, "n", 4))])
    outer = StructType("outer", [Field("last", reading), Field("logs", ArrayType(log, 2))])
    check_c(
        [outer],
        """
        extern app_outer_t msg;
        CHECK_TYPE(app_reading_t, msg.last);
        CHECK_TYPE(app_log_t, msg.logs[0]);
        CHECK_TYPE(app_reading_t, msg.logs[0].items[0]);
        CHECK_TYPE(int16_t, msg.logs[1].items[3].value);
        CHECK(sizeof msg.logs == 2 * sizeof(app_log_t));
        CHECK(sizeof msg.logs[0].items == 4 * sizeof(app_reading_t));
        """,
    )

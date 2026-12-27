"""Tests of the generated headers included from C++.

Every check is made at compile time, by a C++ compiler. A function already declared
for C++ cannot be declared again for C: so the declarations of this file, all inside
``extern "C"``, compile only if the ones of the headers are for C too.
"""

import shutil
import subprocess

import pytest
from run_c import IN_CI

from pycframe import Packet, Protocol

COMPILER = next(filter(None, map(shutil.which, ("g++", "clang++"))), None)
FLAGS = ["-std=c++11", "-Wall", "-Wextra", "-Wpedantic", "-Werror", "-fsyntax-only"]

LINKAGE = "#ifdef __cplusplus\n"

# The header comes twice, as in the tests for C. Then one function of each kind.
SOURCE = """\
#include "app_proto.h"
#include "app_proto.h"

extern "C" {
uint8_t pcf_crc8_xor(const uint8_t *data, size_t length);
pcf_status_t app_status_pack(const app_status_t *msg,
                             uint8_t *buf, size_t buf_len, size_t *out_len);
pcf_status_t app_status_unpack(app_status_t *msg,
                               const uint8_t *buf, size_t buf_len, size_t *consumed);
float app_status_voltage_to_phys(uint16_t raw);
pcf_status_t app_status_voltage_from_phys(float phys, uint16_t *raw);
pcf_status_t app_unpack(app_message_t *msg,
                        const uint8_t *buf, size_t buf_len, size_t *consumed);
}

int use(app_message_t *message, const uint8_t *buf)
{
    size_t consumed;
    int result = 0;

    if (app_unpack(message, buf, APP_STATUS_MAX_SIZE, &consumed) == PCF_OK) {
        result = (message->kind == APP_STATUS_KIND) && message->data.status.flags.ready;
    }
    return result;
}
"""


def app_protocol():
    status = Packet("status")
    status.id_u8("kind", 1)
    status.u16("voltage", factor=0.01, phys_type="float")
    flags = status.bitfield_u8("flags")
    flags.bit("ready")
    flags.reserved(7)
    status.array_u64("data", 4, var_length=True)
    status.crc_u8("check", "xor")
    return Protocol("app", [status])


@pytest.fixture
def compile_cpp(tmp_path):
    if COMPILER is None and IN_CI:
        pytest.fail("no C++ compiler (g++ or clang++) on the PATH")
    if COMPILER is None:
        pytest.skip("no C++ compiler (g++ or clang++) on the PATH")
    app_protocol().generate(tmp_path, pack_unpack=True)

    def compile_():
        (tmp_path / "check.cpp").write_text(SOURCE, encoding="utf-8")
        command = [COMPILER, *FLAGS, "check.cpp"]
        return subprocess.run(command, check=False, cwd=tmp_path, capture_output=True, text=True)

    return compile_


def test_functions_are_declared_for_c(compile_cpp):
    result = compile_cpp()
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", ["app_proto.h", "pcf_runtime.h"])
def test_other_declarations_do_not_compile(tmp_path, compile_cpp, name):
    # Proves that the test before this one detects a header without extern "C".
    path = tmp_path / name
    text = path.read_text(encoding="utf-8")
    assert text.count(LINKAGE) == 2
    path.write_text(text.replace(LINKAGE, "#if 0\n"), encoding="utf-8")
    result = compile_cpp()
    assert result.returncode != 0
    assert "linkage" in result.stderr


def test_header_alone_has_only_types(tmp_path):
    # Types and constants are the same in C and in C++.
    assert "__cplusplus" not in app_protocol().generate_header()

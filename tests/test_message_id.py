"""Tests of the messages recognized by their ID."""

import re
from pathlib import Path

import pytest
from run_c import run_c
from test_codec import c_bytes, write_main

from pycframe import Packet, Protocol
from pycframe.cgen import generate_header
from pycframe.codec import generate_source
from pycframe.types import ArrayType, Field, StructType, VarArrayType, u8, u16

EXPECTED = Path(__file__).parent / "data" / "message_id"


def robot_protocol():
    status = Packet("status")
    status.u8("sync", const=0xAA)
    status.id_u8("opcode", 0x21)
    status.u32("rpm")
    status.crc_u8("crc", "sum")
    log = Packet("log")
    log.u8("sync", const=0xAA)
    log.id_u8("opcode", 0x22)
    log.array_u8("data", 16, var_length=True)
    ack = Packet("ack")
    ack.u8("code")
    stop = Packet("stop")
    stop.reserved_u8(0xAA)
    stop.id_u8("opcode", 0)
    nak = Packet("nak")
    nak.u8("code")
    return Protocol("robot", [status, log, ack, stop, nak])


def with_id(name, method="id_u8", id_name="opcode", value=1, before=(), **options):
    packet = Packet(name)
    for field in before:
        packet.u8(field)
    getattr(packet, method)(id_name, value, **options)
    return packet


@pytest.mark.parametrize("name", ["robot_proto.h", "robot_proto.c"])
def test_complete_files(tmp_path, name):
    robot_protocol().generate(tmp_path, pack_unpack=True)
    assert (tmp_path / name).read_bytes() == (EXPECTED / name).read_bytes()


def test_messages_are_recognized(tmp_path):
    robot_protocol().generate(tmp_path, pack_unpack=True)
    status, log = c_bytes("AA 21 04030201 D5"), c_bytes("AA 22 02 0708")
    body = f"""\
    static const uint8_t status[7] = {{{status}}};
    static const uint8_t log[5] = {{{log}}};
    static const uint8_t stop[2] = {{0xAAu, 0x00u}};
    static robot_message_t msg, old;
    uint8_t bad[7];
    size_t length = 0u;

    memset(&old, 0x55, sizeof old);
    msg = old;
    CHECK(robot_unpack(&msg, status, 7u, &length) == PCF_OK && length == 7u);
    CHECK(msg.opcode == ROBOT_STATUS_OPCODE && msg.opcode == 0x21u);
    CHECK(msg.data.status.rpm == 0x01020304u && msg.data.status.opcode == 0x21u);
    CHECK(robot_unpack(&msg, log, 5u, &length) == PCF_OK && length == 5u);
    CHECK(msg.opcode == ROBOT_LOG_OPCODE && msg.data.log.data_length == 2u);
    CHECK(msg.data.log.data[0] == 7u && msg.data.log.data[1] == 8u);
    CHECK(robot_unpack(&msg, stop, 2u, &length) == PCF_OK && length == 2u);
    CHECK(msg.opcode == ROBOT_STOP_OPCODE && msg.data.stop.opcode == 0u);

    /* After an error nothing is written. */
    CHECK_ERROR(status, 0u, PCF_ERR_BUF_TOO_SMALL);
    CHECK_ERROR(status, 1u, PCF_ERR_BUF_TOO_SMALL);
    CHECK_ERROR(status, 2u, PCF_ERR_BUF_TOO_SMALL);
    CHECK_ERROR(status, 6u, PCF_ERR_BUF_TOO_SMALL);
    CHECK_ERROR(log, 4u, PCF_ERR_BUF_TOO_SMALL);
    memcpy(bad, status, sizeof bad);
    bad[6] ^= 1u;
    CHECK_ERROR(bad, 7u, PCF_ERR_BAD_CRC);
    bad[1] = 0x23u;
    CHECK_ERROR(bad, 7u, PCF_ERR_UNKNOWN_ID);
    CHECK_ERROR(bad, 2u, PCF_ERR_UNKNOWN_ID);
    memcpy(bad, log, sizeof log);
    bad[0] = 0u;
    CHECK_ERROR(bad, 5u, PCF_ERR_BAD_CONST);

    CHECK(robot_unpack(NULL, log, 5u, &length) == PCF_ERR_NULL_PTR);
    CHECK(robot_unpack(&msg, NULL, 5u, &length) == PCF_ERR_NULL_PTR);
    CHECK(robot_unpack(&msg, log, 5u, NULL) == PCF_ERR_NULL_PTR);
"""
    includes = """\
#include "robot_proto.h"
#define CHECK_ERROR(bytes, size, error) \\
    do { \\
        msg = old; \\
        length = 99u; \\
        CHECK(robot_unpack(&msg, bytes, size, &length) == error); \\
        CHECK(length == 99u && memcmp(&msg, &old, sizeof msg) == 0); \\
    } while (0)
"""
    write_main(tmp_path, includes, body)
    run_c(tmp_path)


@pytest.mark.parametrize("endian", ["little", "big"])
def test_types_and_byte_orders(tmp_path, endian):
    # One protocol for each kind of ID, at the beginning or after other bytes.
    wires = [
        ("id_u8", None, "01", "02"),
        ("id_u16", None, *(("02 01", "01 02") if endian == "little" else ("01 02", "02 01"))),
        ("id_u16", "big", "01 02", "02 01"),
        ("id_u32", "little", "04 03 02 01", "01 02 03 04"),
        ("id_u32", "big", "01 02 03 04", "04 03 02 01"),
    ]
    numbers = {"id_u8": (1, 2), "id_u16": (0x0102, 0x0201), "id_u32": (0x01020304, 0x04030201)}
    includes, lines = ["#include <stdlib.h>"], ["size_t length = 0u;"]
    for i, (method, order, *both) in enumerate(wires):
        before = ("a", "b", "c")[:i]
        options = {} if order is None else {"endian": order}
        packets = [
            with_id(name, method, value=value, before=before, **options)
            for name, value in zip(("one", "two"), numbers[method])
        ]
        Protocol(f"p{i}", packets, endian=endian).generate(tmp_path, pack_unpack=True)
        includes.append(f'#include "p{i}_proto.h"')
        for name, id_bytes, value in zip(("one", "two"), both, numbers[method]):
            wire = "77" * len(before) + id_bytes
            size = len(bytes.fromhex(wire))
            lines += [
                "{",
                f"    static const uint8_t wire[{size}] = {{{c_bytes(wire)}}};",
                f"    p{i}_message_t msg;",
                f"    CHECK(p{i}_unpack(&msg, wire, {size}u, &length) == PCF_OK);",
                f"    CHECK(length == {size}u && msg.opcode == {value}u);",
                f"    CHECK(msg.data.{name}.opcode == {value}u);",
                # On the heap, so that the sanitizers of GCC see a read after the end.
                f"    for (size_t size = 1u; size < {size}u; size++) {{",
                "        uint8_t *cut = malloc(size);",
                "        memcpy(cut, wire, size);",
                f"        CHECK(p{i}_unpack(&msg, cut, size, &length) == PCF_ERR_BUF_TOO_SMALL);",
                "        free(cut);",
                "    }",
                "}",
            ]
    write_main(tmp_path, "\n".join(includes), "\n".join(f"    {line}" for line in lines))
    run_c(tmp_path)


def test_id_is_a_constant():
    packet = with_id("msg", "id_u16", value=0x0102, endian="big")
    protocol = Protocol("app", [packet])
    assert protocol._structs[0].fields == (Field("opcode", u16, "big", 0x0102, is_id=True),)
    assert "#define APP_MSG_OPCODE ((uint16_t)258u)" in protocol.generate_header()
    assert "app_message_t" not in protocol.generate_header()


def test_messages_without_an_id(tmp_path):
    plain = Packet("plain")
    plain.u8("a")
    Protocol("app", [plain]).generate(tmp_path / "none", pack_unpack=True)
    Protocol("app", [with_id("msg")]).generate(tmp_path / "all", pack_unpack=True)
    for name in ("app_proto.h", "app_proto.c"):
        assert "app_unpack(" not in (tmp_path / "none" / name).read_text(encoding="utf-8")
    header = (tmp_path / "all" / "app_proto.h").read_text(encoding="utf-8")
    assert "app_unpack(" in header
    assert "Without an ID" not in header


@pytest.mark.parametrize(
    ("add", "message"),
    [
        (lambda p: p.id_u8("b", 256), "ID 256 does not fit in u8"),
        (lambda p: p.id_u8("b", None), "ID None is not an integer"),
        (lambda p: p.id_u16("b", -1), "ID -1 does not fit in u16"),
        (lambda p: p.id_u8("2x", 1), "'2x' is not a valid C identifier"),
        (lambda p: p.id_u8("a", 1), "already has a field named 'a'"),
        (lambda p: p.id_u32("b", 1, endian="msb"), "endian must be 'little' or 'big'"),
    ],
)
def test_wrong_ids(add, message):
    packet = Packet("msg")
    packet.u8("a")
    packet.bitfield_u8("flags").reserved(8)
    with pytest.raises(ValueError, match=r"^packet 'msg', field ") as error:
        add(packet)
    assert message in str(error.value)
    packet.id_u8("b", 1)  # the refused ID leaves nothing behind
    with pytest.raises(ValueError, match="field 'c': there is already an ID, 'b'"):
        packet.id_u8("c", 2)


def test_id_has_always_the_same_position():
    packet = Packet("msg")
    packet.array_u8("text", 4, var_length=True)
    with pytest.raises(ValueError, match="an ID cannot come after 'text', which has a variable"):
        packet.id_u8("opcode", 1)


@pytest.mark.parametrize("method", ["struct", "array_struct"])
def test_packet_with_an_id_is_not_nested(method):
    outer, inner = Packet("outer"), with_id("inner")
    with pytest.raises(ValueError, match="field 'a': 'inner' has an ID, so it can only be a mess"):
        getattr(outer, method)("a", inner, *([2] if method == "array_struct" else []))
    inner.u8("still_open")


@pytest.mark.parametrize(
    ("other", "message"),
    [
        (with_id("two", id_name="code", value=2), "the same name, not 'opcode' and 'code'"),
        (with_id("two", value=2, before=("a",)), "the same position, not 0 and 1"),
        (with_id("two", "id_u16", value=2), "the same type, not u8 and u16"),
        (with_id("two"), "'one' and 'two' have the same ID 1"),
    ],
)
def test_ids_that_cannot_be_told_apart(other, message):
    plain = Packet("plain")
    plain.u8("a")
    with pytest.raises(ValueError, match=f"^protocol 'app': .*{re.escape(message)}$"):
        Protocol("app", [plain, with_id("one"), other])


def test_ids_have_the_same_byte_order():
    def protocol(first, second, endian):
        packets = [
            with_id(name, "id_u16", value=value, endian=order)
            for name, value, order in (("one", 1, first), ("two", 2, second))
        ]
        return Protocol("app", packets, endian=endian)

    protocol(None, "little", "little")  # the same, written in two ways
    protocol("big", None, "big")
    for orders in ((None, "big", "little"), ("little", None, "big"), ("little", "big", "big")):
        with pytest.raises(ValueError, match="the same byte order, not (little|big) and "):
            protocol(*orders)


@pytest.mark.parametrize(
    ("packet", "message"),
    [
        (with_id("Message"), "struct name 'Message' is reserved when messages have an ID"),
        (with_id("msg", id_name="data"), "an ID cannot be named 'data'"),
        (with_id("true"), "message name 'true' is a C macro"),
        (with_id("NULL"), "message name 'NULL' is a C macro"),
    ],
)
def test_names_that_clash_in_the_common_struct(tmp_path, packet, message):
    protocol = Protocol("app", [packet])
    assert protocol.generate_header()
    with pytest.raises(ValueError, match=message):
        protocol.generate(tmp_path / "output", pack_unpack=True)
    assert not (tmp_path / "output").exists()


def test_model_rejects_bad_ids():
    id_ = Field("id", u8, const=1, is_id=True)
    inner = StructType("inner", [id_])
    data = Field("data", VarArrayType(u8, "n", 4))
    with pytest.raises(ValueError, match="field 'id': an ID needs a const value"):
        Field("id", u8, is_id=True)
    for fields, message in (
        ([id_, Field("b", u8, const=2, is_id=True)], "field 'b': there is already an ID, 'id'"),
        ([Field("n", u8), data, id_], "field 'id': an ID cannot come after 'data'"),
        ([Field("a", inner)], "field 'a': 'inner' has an ID"),
        ([Field("a", ArrayType(inner, 2))], "field 'a': 'inner' has an ID"),
    ):
        with pytest.raises(ValueError, match=f"^struct 'msg', {message}"):
            StructType("msg", fields)
    twins = [inner, StructType("twin", [id_])]
    assert generate_header("app", twins)
    with pytest.raises(ValueError, match="'inner' and 'twin' have the same ID 1"):
        generate_source("app", twins, "little")


def test_every_function_has_one_return(tmp_path):
    robot_protocol().generate(tmp_path, pack_unpack=True)
    source = (tmp_path / "robot_proto.c").read_text(encoding="utf-8")
    for function in source.split("\n}\n"):
        assert function.count("return") <= 1

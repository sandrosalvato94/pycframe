"""Tests of the functions that convert raw values into physical ones and back."""

import re
from pathlib import Path

import pytest
from run_c import run_c
from test_codec import write_main

from pycframe import Packet, Protocol, types
from pycframe.types import ArrayType, Field, Scale, VarArrayType

EXPECTED = Path(__file__).parent / "data" / "scaling"
INTEGERS = ["u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64"]


def sensor_protocol():
    reading = Packet("reading")
    reading.u8("channel")
    reading.i16("value", factor=-0.5, phys_type="float")
    status = Packet("status")
    status.u16("voltage", factor=0.01, phys_type="float")
    status.u8("temperature", offset=-40, phys_type="float")
    status.u32("energy", factor=0.001, offset=100, phys_type="double")
    status.array_i32("currents", 3, factor=0.1, phys_type="float")
    status.array_u16("levels", 4, var_length=True, factor=2, offset=1.5, phys_type="double")
    status.struct("last", reading)
    status.array_struct("log", reading, 2)
    status.u8("code")
    return Protocol("sensor", [status])


@pytest.mark.parametrize("name", ["sensor_proto.h", "sensor_proto.c"])
def test_complete_files(tmp_path, name):
    sensor_protocol().generate(tmp_path, pack_unpack=True)
    assert (tmp_path / name).read_bytes() == (EXPECTED / name).read_bytes()


def test_values(tmp_path):
    sensor_protocol().generate(tmp_path, pack_unpack=True)
    body = """\
    static sensor_status_t msg;

    CHECK(NEAR(sensor_status_voltage_to_phys(1234u), 12.34));
    CHECK(NEAR(sensor_status_temperature_to_phys(0u), -40.0));
    CHECK(NEAR(sensor_status_temperature_to_phys(65u), 25.0));
    CHECK(NEAR(sensor_status_energy_to_phys(4000000001u), 4000100.001));
    CHECK(NEAR(sensor_status_currents_to_phys(-15), -1.5));
    CHECK(NEAR(sensor_status_levels_to_phys(3u), 7.5));
    CHECK(NEAR(sensor_reading_value_to_phys(-3), 1.5));

    CHECK(sensor_status_voltage_from_phys(12.34f, &msg.voltage) == PCF_OK);
    CHECK(msg.voltage == 1234u);
    CHECK(sensor_status_voltage_from_phys(12.339f, &msg.voltage) == PCF_OK);
    CHECK(msg.voltage == 1234u);
    CHECK(sensor_status_voltage_from_phys(12.334f, &msg.voltage) == PCF_OK);
    CHECK(msg.voltage == 1233u);
    CHECK(sensor_status_temperature_from_phys(25.4f, &msg.temperature) == PCF_OK);
    CHECK(msg.temperature == 65u);
    CHECK(sensor_status_energy_from_phys(4000100.001, &msg.energy) == PCF_OK);
    CHECK(msg.energy == 4000000001u);
    CHECK(sensor_status_currents_from_phys(-1.5f, &msg.currents[2]) == PCF_OK);
    CHECK(msg.currents[2] == -15);
    CHECK(sensor_status_levels_from_phys(7.5, &msg.levels[1]) == PCF_OK);
    CHECK(msg.levels[1] == 3u);
    CHECK(sensor_reading_value_from_phys(1.5f, &msg.log[1].value) == PCF_OK);
    CHECK(msg.log[1].value == -3);

    /* After an error nothing is written. */
    CHECK(sensor_status_voltage_from_phys(700.0f, &msg.voltage) == PCF_ERR_OUT_OF_RANGE);
    CHECK(sensor_status_voltage_from_phys(-0.1f, &msg.voltage) == PCF_ERR_OUT_OF_RANGE);
    CHECK(msg.voltage == 1233u);
    CHECK(sensor_status_voltage_from_phys(1.0f, NULL) == PCF_ERR_NULL_PTR);
"""
    includes = """\
#include "sensor_proto.h"
#define NEAR(a, b) ((((double)(a) - (b)) < 1e-5) && (((b) - (double)(a)) < 1e-5))
"""
    write_main(tmp_path, includes, body)
    run_c(tmp_path)


def test_rounding_and_limits_of_every_type(tmp_path):
    packet = Packet("msg")
    lines = []
    for name in INTEGERS:
        type_ = getattr(types, name)
        c_type, bits = type_.c_type, type_.size * 8
        limit = c_type.removesuffix("_t").upper()
        low, high = ("0" if name[0] == "u" else f"{limit}_MIN"), f"{limit}_MAX"
        for phys, digits in (("float", 24), ("double", 53)):
            for kind, factor, offset in (("plain", 1, 0), ("scaled", 0.01, -40)):
                field = f"{name}_{phys}_{kind}"
                getattr(packet, name)(field, factor=factor, offset=offset, phys_type=phys)
            plain, scaled = (f"app_msg_{name}_{phys}_{kind}" for kind in ("plain", "scaled"))
            lines += ["{", f"    {c_type} raw = 77;", f"    {phys} phys;"]
            for wrong in ("NAN", "INFINITY", "-INFINITY", "1e30", "-1e30"):
                lines += [
                    f"    phys = ({phys}){wrong};",
                    f"    CHECK({plain}_from_phys(phys, &raw) == PCF_ERR_OUT_OF_RANGE);",
                    f"    CHECK({scaled}_from_phys(phys, &raw) == PCF_ERR_OUT_OF_RANGE);",
                    "    CHECK(raw == 77);",
                ]
            lines += [
                f"    CHECK({plain}_from_phys(({phys}){low}, &raw) == PCF_OK && raw == {low});",
                # The first number after the maximum is a power of two, always exact.
                f"    phys = ({phys})({high} / 2 + 1) * 2;",
                f"    CHECK({plain}_from_phys(phys, &raw) == PCF_ERR_OUT_OF_RANGE);",
            ]
            if bits < digits:
                for shift, inside in ((".25", True), (".75", False)):
                    status = "PCF_OK" if inside else "PCF_ERR_OUT_OF_RANGE"
                    for number in (f"{high} + 0{shift}", f"{low} - 0{shift}"):
                        lines.append(f"    phys = ({phys}){number};")
                        lines.append(f"    CHECK({plain}_from_phys(phys, &raw) == {status});")
            if bits <= 16:  # every value, there and back
                lines += [
                    f"    for (int32_t i = {low}; i <= (int32_t){high}; i++) {{",
                    f"        phys = {scaled}_to_phys(({c_type})i);",
                    f"        CHECK({scaled}_from_phys(phys, &raw) == PCF_OK);",
                    f"        CHECK(raw == ({c_type})i);",
                    "    }",
                ]
            else:  # the largest odd numbers of the type, where adding 0.5 is wrong
                top = 2 ** min(digits, bits - 1) - 1
                lines += [
                    f"    phys = ({phys})INT64_C({top});",
                    f"    CHECK({plain}_from_phys(phys, &raw) == PCF_OK && raw == INT64_C({top}));",
                ]
            lines.append("}")
    # Half goes to the larger absolute value, and the number just before it does not.
    for name, phys, raw in (
        ("u8", "1.5f", 2),
        ("u8", "0.49999997f", 0),
        ("u8", "-0.4f", 0),
        ("i8", "-1.5f", -2),
        ("i8", "-1.4f", -1),
        ("i8", "-0.49999997f", 0),
    ):
        function = f"app_msg_{name}_float_plain_from_phys"
        c_type = getattr(types, name).c_type
        check = f"CHECK({function}({phys}, &raw) == PCF_OK && raw == {raw});"
        lines.append(f"{{ {c_type} raw; {check} }}")
    Protocol("app", [packet]).generate(tmp_path, pack_unpack=True)
    includes = '#include <math.h>\n#include "app_proto.h"'
    write_main(tmp_path, includes, "\n".join(f"    {line}" for line in lines))
    run_c(tmp_path)


@pytest.mark.parametrize("name", INTEGERS)
def test_every_integer_method_has_a_scale(name):
    type_ = getattr(types, name)
    packet = Packet("msg")
    getattr(packet, name)("a", factor=0.5, phys_type="float")
    getattr(packet, f"array_{name}")("b", 3, offset=-1, phys_type="double")
    getattr(packet, f"array_{name}")("c", 3, var_length=True, factor=2, offset=1, phys_type="float")
    protocol = Protocol("app", [packet])
    assert protocol._structs[0].fields == (
        Field("a", type_, scale=Scale("float", 0.5)),
        Field("b", ArrayType(type_, 3), scale=Scale("double", offset=-1)),
        Field("c_length", types.u8),
        Field("c", VarArrayType(type_, "c_length", 3), scale=Scale("float", 2, 1)),
    )
    assert "phys" not in protocol.generate_header()  # the functions need the runtime


def test_scale_does_not_change_the_message(tmp_path):
    for name, options in (("plain", {}), ("scaled", {"factor": 3, "phys_type": "float"})):
        packet = Packet("msg")
        packet.u16("a", **options)
        packet.array_u8("b", 4, var_length=True, **options)
        Protocol("app", [packet]).generate(tmp_path / name, pack_unpack=True)
    plain, scaled = (
        (tmp_path / name / "app_proto.c").read_text(encoding="utf-8")
        for name in ("plain", "scaled")
    )
    assert scaled.startswith(plain)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"factor": 2}, "a factor or an offset needs phys_type, 'float' or 'double'"),
        ({"offset": 0}, "a factor or an offset needs phys_type"),
        ({"phys_type": "float"}, "phys_type needs a factor or an offset"),
        ({"factor": 2, "phys_type": "f32"}, "phys_type must be 'float' or 'double', not 'f32'"),
        ({"factor": 0, "phys_type": "float"}, "factor cannot be 0"),
        ({"factor": "2", "phys_type": "float"}, "factor '2' is not a number"),
        ({"offset": True, "phys_type": "float"}, "offset True is not a number"),
        ({"factor": float("nan"), "phys_type": "float"}, "factor nan is not a finite number"),
        ({"offset": float("inf"), "phys_type": "double"}, "offset inf is not a finite number"),
        ({"factor": 1e-39, "phys_type": "float"}, "factor 1e-39 does not fit in a float"),
        ({"offset": -1e39, "phys_type": "float"}, r"offset -1e\+39 does not fit in a float"),
        ({"factor": 1e-310, "phys_type": "double"}, "factor 1e-310 does not fit in a double"),
        ({"offset": 10**308 * 2, "phys_type": "double"}, "offset 20+ does not fit in a double"),
    ],
)
def test_wrong_scales(options, message):
    packet = Packet("msg")
    for method, arguments in (("u16", ()), ("array_i32", (2,))):
        with pytest.raises(ValueError, match=f"^packet 'msg', field 'a': {message}"):
            getattr(packet, method)("a", *arguments, **options)
    packet.u16("a", factor=1e-39, offset=-1e39, phys_type="double")


@pytest.mark.parametrize("type_", [types.f32, types.bool8, ArrayType(types.f64, 2)])
def test_only_integers_have_a_scale(type_):
    with pytest.raises(ValueError, match="field 'a': only integers can have a scale"):
        Field("a", type_, scale=Scale("float", 2))


def test_names_that_give_the_same_function(tmp_path):
    first, second = Packet("status"), Packet("status_x")
    first.u8("x_y", factor=2, phys_type="float")
    second.u8("y", factor=2, phys_type="float")
    protocol = Protocol("app", [first, second])
    message = "status.x_y and status_x.y give the same C function app_status_x_y_to_phys"
    with pytest.raises(ValueError, match=re.escape(message)):
        protocol.generate(tmp_path / "output", pack_unpack=True)
    assert not (tmp_path / "output").exists()
    protocol.generate(tmp_path / "output")


def test_every_function_has_one_return(tmp_path):
    sensor_protocol().generate(tmp_path, pack_unpack=True)
    source = (tmp_path / "sensor_proto.c").read_text(encoding="utf-8")
    for function in source.split("\n}\n"):
        assert function.count("return") <= 1

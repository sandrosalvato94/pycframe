# Describing the messages

This page explains how to describe the messages of a protocol in Python. What the
description becomes in C is in [generated-code.md](generated-code.md); every method,
with its arguments, is listed in [reference.md](reference.md).

- [The three classes](#the-three-classes)
- [Numbers and booleans](#numbers-and-booleans)
- [Arrays](#arrays)
- [Enums](#enums)
- [Bitfields](#bitfields)
- [Reserved bytes](#reserved-bytes)
- [Constants](#constants)
- [Nested packets](#nested-packets)
- [Byte order](#byte-order)
- [CRC and checksums](#crc-and-checksums)
- [Message IDs](#message-ids)
- [Physical values](#physical-values)
- [Errors in the description](#errors-in-the-description)

## The three classes

A description uses three classes:

```python
from pycframe import Enum, Packet, Protocol
```

- A **`Packet`** is a sequence of fields. Each method adds one field, and the fields are
  on the wire in the order of the calls, one after the other and without padding.
- An **`Enum`** is a set of named values, used by the fields that can only have those.
- A **`Protocol`** has a name and the list of its messages, and generates the C code.

```python
from pycframe import Packet, Protocol

status = Packet("status")
status.u32("rpm")
status.bool8("ready")

motor = Protocol("motor", [status])
motor.generate()
```

`generate()` writes `output/motor_proto.h`. With `generate(pack_unpack=True)` it also
writes the functions that pack and unpack the messages: see
[generated-code.md](generated-code.md#files).

The names of packets, fields, enums and protocols become part of C names: they must be
valid C identifiers, and cannot be C keywords. Every generated name starts with the
name of the protocol, so `rpm` in the packet `status` of the protocol `motor` is the
member `rpm` of the type `motor_status_t`.

A packet is complete as soon as it is used, in a `Protocol` or inside another packet:
after that, adding a field is an error.

## Numbers and booleans

There is one method for each type. The size on the wire is always the one in the name.

| Method | On the wire | In the C struct |
|--------|-------------|-----------------|
| `u8`, `u16`, `u32`, `u64` | Unsigned integer of 1, 2, 4 or 8 bytes | `uint8_t` .. `uint64_t` |
| `i8`, `i16`, `i32`, `i64` | Signed integer, two's complement | `int8_t` .. `int64_t` |
| `f32`, `f64` | IEEE 754 floating point number of 4 or 8 bytes | `float`, `double` |
| `bool8` | One byte: 0 is false, any other value is true | `bool` |

```python
from pycframe import Packet, Protocol

status = Packet("status")
status.u32("rpm")
status.i16("torque")
status.f32("voltage")
status.bool8("ready")

Protocol("motor", [status]).generate()
```

```c
typedef struct {
    uint32_t rpm;
    int16_t torque;
    float voltage;
    bool ready;
} motor_status_t;
```

## Arrays

Every method above has a version for arrays, with the number of elements:
`array_u8(name, length)`, `array_i16(name, length)`, `array_f32(name, length)`,
`array_bool8(name, length)` and so on. An array has one dimension and at least one
element.

With `var_length=True` the array has a variable length, and `length` is its maximum.
PyCFrame then adds a field named `<name>_length` right before the array, with the
number of valid elements. It is the smallest unsigned integer that can hold the
maximum: `u8` up to 255 elements, `u16` up to 65535, otherwise `u32`.

```python
from pycframe import Packet, Protocol

log = Packet("log")
log.array_i16("samples", 4)
log.array_u8("data", 16, var_length=True)

Protocol("motor", [log]).generate()
```

```c
typedef struct {
    int16_t samples[4];
    uint8_t data_length;
    uint8_t data[16];
} motor_log_t;
```

On the wire `samples` always takes 8 bytes. `data` takes one byte for the length and
then only the valid elements: from 1 to 17 bytes in all. The C struct has room for the
maximum.

## Enums

An `Enum` is defined once, with its values, and then used by any number of fields.
The field chooses the integer that holds the value: `enum_u8(name, enum)`,
`enum_u16`, `enum_i8` and so on, for every integer type. The arrays are
`array_enum_u8(name, enum, length)` and the others.

```python
from pycframe import Enum, Packet, Protocol

direction = Enum("direction", {"FORWARD": 0, "REVERSE": 1})

command = Packet("command")
command.enum_u8("left", direction)
command.enum_u8("right", direction)
command.array_enum_u8("history", direction, 10, var_length=True)

Protocol("motor", [command]).generate()
```

In C the fields are integers, and each value is a constant:

```c
#define MOTOR_DIRECTION_FORWARD ((uint8_t)0u)
#define MOTOR_DIRECTION_REVERSE ((uint8_t)1u)

typedef struct {
    uint8_t left;
    uint8_t right;
    uint8_t history_length;
    uint8_t history[10];
} motor_command_t;
```

The rules:

- The values are integers, all different, and must fit in the integer of the field.
- The names of the values must differ by more than upper and lower case.
- An enum has **one size in the whole protocol**, because its constants have a type:
  `direction` cannot be `enum_u8` in one field and `enum_u16` in another.
- Two different enums cannot have the same name in one protocol.

The functions that pack and unpack a message refuse a value that is not one of the
enum.

## Bitfields

A bitfield divides an unsigned integer into groups of bits. The method
`bitfield_u8`, `bitfield_u16`, `bitfield_u32` or `bitfield_u64` returns an object, and
the groups are added to it one at a time:

- `bit(name)` adds a single bit;
- `bits(name, width)` adds a group of `width` bits, holding an unsigned value;
- `reserved(width, value=0)` adds bits with no meaning.

```python
from pycframe import Packet, Protocol

report = Packet("report")
flags = report.bitfield_u8("flags")
flags.bit("ready")
flags.bits("mode", 3)
flags.reserved(4)

Protocol("motor", [report]).generate()
```

The groups must fill the integer exactly: the bits that are not used are declared
with `reserved()`. A group that does not fit is an error at once; missing bits are
found when the packet is used.

The first group starts from bit 0, the least significant one. With
`bitfield_u8("flags", bit_order="msb")` it starts from the most significant bit
instead:

| Group | `bit_order="lsb"` (default) | `bit_order="msb"` |
|-------|-----------------------------|-------------------|
| `ready` | bit 0 | bit 7 |
| `mode` | bits 1 to 3 | bits 4 to 6 |
| reserved | bits 4 to 7 | bits 0 to 3 |

In C the field is a struct with one member for each group: `bool` for a single bit,
otherwise the smallest unsigned integer that holds the group. Reserved bits have no
member.

```c
typedef struct {
    struct {
        bool ready;
        uint8_t mode;
    } flags;
} motor_report_t;
```

Different bitfields of the same packet can have groups with the same name. Reserved
bits are written with their value, 0 if not given, and ignored when a message is
unpacked.

## Reserved bytes

Bytes with no meaning, such as the padding before a larger field, are added with
`reserved_u8`, `reserved_u16`, `reserved_u32` or `reserved_u64`. They have no name.

```python
from pycframe import Packet, Protocol

report = Packet("report")
report.u8("mode")
report.reserved_u8()
report.reserved_u16(0x1234, endian="big")
report.u32("rpm")

Protocol("motor", [report]).generate()
```

```c
typedef struct {
    uint8_t mode;
    uint32_t rpm;
} motor_report_t;
```

The message takes 8 bytes: the C struct has no member for the 3 reserved ones. Their
value, 0 if not given, is always written, and ignored when a message is unpacked.

## Constants

An integer with `const` has always the same value, such as a synchronization byte or
the version of the protocol:

```python
from pycframe import Packet, Protocol

hello = Packet("hello")
hello.u8("sync", const=0xAA)
hello.u16("version", const=0x0102)
hello.u32("serial")

Protocol("motor", [hello]).generate()
```

The header has a constant for each of them, and the field is also a member of the
struct:

```c
#define MOTOR_HELLO_SYNC ((uint8_t)170u)
#define MOTOR_HELLO_VERSION ((uint16_t)258u)

typedef struct {
    uint8_t sync;
    uint16_t version;
    uint32_t serial;
} motor_hello_t;
```

The application sets the member to the constant before packing. Both pack and unpack
refuse any other value. Only single integers can have `const`: not arrays, floating
point numbers or booleans.

## Nested packets

A packet can be a field of other packets, alone with `struct(name, packet)` or in an
array with `array_struct(name, packet, length)`:

```python
from pycframe import Packet, Protocol

reading = Packet("reading")
reading.u8("channel")
reading.i16("value")

report = Packet("report")
report.struct("last", reading)
report.array_struct("log", reading, 10, var_length=True)

Protocol("motor", [report]).generate()
```

```c
typedef struct {
    uint8_t channel;
    int16_t value;
} motor_reading_t;

typedef struct {
    motor_reading_t last;
    uint8_t log_length;
    motor_reading_t log[10];
} motor_report_t;
```

Only the messages are listed in `Protocol`: the packets they contain are generated as
well. The same packet can be used in several places, and can be both a message and a
field. A packet cannot contain itself, and two different packets cannot have the same
name in one protocol.

A nested packet can contain arrays and other packets. The functions that pack and
unpack support up to three levels of arrays, one inside the other; the header alone
has no limit.

## Byte order

The fields of more than one byte are little-endian by default. Another order is given
for the whole protocol, or for a single field:

```python
from pycframe import Packet, Protocol

report = Packet("report")
report.u16("voltage")
report.u16("legacy_id", endian="little")
report.array_u32("counters", 300, var_length=True, endian="little")

Protocol("motor", [report], endian="big").generate()
```

Here `voltage` is big-endian, as the protocol, and the other two fields are
little-endian. In an array the order applies to each element and to the field with its
length, when it takes more than one byte: `counters_length` is a little-endian `u16`.

The byte order belongs to the message on the wire. It changes the functions that pack
and unpack, not the types in C. The methods for one-byte values have no `endian`, and
neither have `struct` and `array_struct`: the fields of a nested packet have their
own.

## CRC and checksums

A CRC, or a simple checksum, is a field, added where it is on the wire. The method
gives its size, `crc_u8`, `crc_u16` or `crc_u32`, and the second argument is the
algorithm:

```python
from pycframe import Packet, Protocol

status = Packet("status")
status.u8("sync", const=0xAA)
status.u8("mode")
status.u32("rpm")
status.crc_u16("crc", "modbus", start="mode")

Protocol("motor", [status]).generate(pack_unpack=True)
```

A CRC covers all the bytes before it in the same packet. With `start` it covers those
from that field on: here `mode` and `rpm`, without `sync`. It always comes after the
bytes it covers, and needs at least one field before it.

| Method | Algorithm | What it is |
|--------|-----------|------------|
| `crc_u8` | `"smbus"` | CRC-8 of SMBus |
| `crc_u8` | `"xor"` | XOR of the bytes |
| `crc_u8` | `"sum"` | Sum of the bytes, lowest 8 bits |
| `crc_u8` | `"sum_ones"` | The sum with every bit inverted |
| `crc_u8` | `"sum_twos"` | The sum with the sign changed: added to the bytes it gives 0 |
| `crc_u16` | `"modbus"` | CRC-16 of Modbus RTU |
| `crc_u16` | `"ccitt_false"` | CRC-16/CCITT-FALSE |
| `crc_u16` | `"xmodem"` | CRC-16/XMODEM |
| `crc_u32` | `"crc32"` | CRC-32 of Ethernet and zip |

Their parameters and check values are in
[reference.md](reference.md#crc-and-checksum-algorithms).

The C struct has no member for a CRC: pack computes it, and unpack checks it. A CRC of
more than one byte follows the byte order of the protocol, or its own `endian`. Modbus
RTU sends the CRC with the low byte first, whatever the order of the other fields:

```python
from pycframe import Packet, Protocol

request = Packet("request")
request.u8("unit")
request.u8("function")
request.u16("address")
request.u16("count")
request.crc_u16("crc", "modbus", endian="little")

Protocol("motor", [request], endian="big").generate(pack_unpack=True)
```

A nested packet can have its own CRC, which covers the bytes of that packet only,
also when there is an array of them. A message can have more than one CRC.

## Message IDs

The ID of a message is a constant that is different in every message, so that the
receiver can tell which one has arrived. It is added with `id_u8`, `id_u16` or
`id_u32`, and its name is free:

```python
from pycframe import Packet, Protocol

status = Packet("status")
status.u8("sync", const=0xAA)
status.id_u8("opcode", 0x21)
status.u32("rpm")

command = Packet("command")
command.u8("sync", const=0xAA)
command.id_u8("opcode", 0x22)
command.u8("mode")

Protocol("motor", [status, command]).generate(pack_unpack=True)
```

With `pack_unpack=True` PyCFrame then generates one function that unpacks any of these
messages: see [generated-code.md](generated-code.md#recognizing-a-message).

The rules:

- In one protocol all the IDs have the same name, type, byte order and position on
  the wire, and different values.
- The ID comes before any part of variable size, so that its position is always the
  same.
- A packet has one ID at most, and a packet with an ID can only be a message, not a
  field of another packet.
- A message can also have no ID: it is packed and unpacked with its own functions,
  but it is not recognized by the common one.
- With IDs and `pack_unpack=True`, the ID cannot be named `data` and no packet can be
  named `message`: both names are used by the generated code.

## Physical values

An integer can be the raw value of a physical one: `raw * factor + offset`. The field
then has `factor`, `offset` or both, and `phys_type`, the C type of the physical
value:

```python
from pycframe import Packet, Protocol

status = Packet("status")
status.u16("voltage", factor=0.01, phys_type="float")
status.u8("temperature", offset=-40, phys_type="float")
status.u32("energy", factor=0.001, phys_type="double")
status.array_i16("currents", 3, factor=0.1, phys_type="float")

Protocol("motor", [status]).generate(pack_unpack=True)
```

The message and the struct do not change: they hold the raw integer. With
`pack_unpack=True` there are two more functions for each of these fields, which
convert a raw value into the physical one and back: see
[generated-code.md](generated-code.md#physical-values). For an array they convert one
element.

`phys_type` is `"float"` or `"double"` and must always be given. A `float` is faster
on many microcontrollers, but has only 24 bits of precision: it is enough for integers
of 8 and 16 bits, while with those of 32 bits it can lose some units when the raw
value reaches a few million. There a `double` is needed.

Only integers and arrays of integers can have a scale. The factor cannot be 0.

## Errors in the description

A wrong description always raises `ValueError`, with a message that names the packet
and the field. Most errors are found by the method that adds the field:

```python
from pycframe import Packet, Protocol

status = Packet("status")
status.u32("rpm")
try:
    status.u8("mode", const=300)
except ValueError as error:
    print(error)  # packet 'status', field 'mode': const 300 does not fit in u8

Protocol("motor", [status]).generate()
```

The checks that need the whole protocol are made by `Protocol()`, and a few names that
clash only in C by `generate()`. In every case the files are written only if the whole
description is valid.

# The generated C code

This page explains what PyCFrame generates and how to use it in a firmware. How to
describe the messages is in [messages.md](messages.md); the tables with every name
and status code are in [reference.md](reference.md).

- [Files](#files)
- [Types and constants](#types-and-constants)
- [Packing a message](#packing-a-message)
- [Unpacking a message](#unpacking-a-message)
- [Errors](#errors)
- [Recognizing a message](#recognizing-a-message)
- [Physical values](#physical-values)
- [CRC functions](#crc-functions)
- [What the code needs](#what-the-code-needs)
- [Use from C++](#use-from-c)
- [Limits](#limits)

## Files

`Protocol.generate()` writes in the folder `output`, inside the current one, and
creates it if missing. Another folder is given as the first argument:
`motor.generate("src/generated")`.

| File | Written | Content |
|------|---------|---------|
| `<protocol>_proto.h` | Always | Types and constants; with pack/unpack, also the declarations of the functions |
| `<protocol>_proto.c` | With `pack_unpack=True` | The functions of the messages |
| `pcf_runtime.h` | With `pack_unpack=True` | Status codes and the functions shared by all the protocols |
| `pcf_runtime.c` | With `pack_unpack=True`, if the protocol has a CRC or a checksum | The CRC functions |

The two files of the runtime do not depend on the protocol: several protocols in the
same firmware share one copy.

The files are C99 and are compiled with the firmware, for example:

```sh
gcc -std=c99 -c motor_proto.c pcf_runtime.c
```

They are generated again whenever the description changes, and are not meant to be
edited. A file whose content has not changed is not written again, so that `make`
does not compile it for nothing. `Protocol.generate_header()` returns the text of the
header with types and constants, without writing any file.

## Types and constants

Without `pack_unpack=True` the header has only types and constants. It includes
`stdbool.h` and `stdint.h` and nothing else, so it can be used alone, for example to
share the structs between tasks while the bytes are handled by other code.

Each packet becomes a `typedef struct` named `<protocol>_<packet>_t`, with one member
for each field, in the same order:

| In the description | In the struct |
|--------------------|---------------|
| Integer, floating point number, boolean | Member of the C type with the same size |
| Enum | Integer of the size chosen by the field, with one constant for each value |
| Array | C array; with `var_length=True`, the member `<name>_length` and an array of the maximum length |
| Bitfield | Struct with one member for each group of bits |
| Nested packet | Member of the type of that packet |
| Constant | Member, with the constant `<PROTOCOL>_<PACKET>_<FIELD>` |
| Reserved bytes and bits, CRC | No member |

PyCFrame uses neither C enums nor C bitfields, because their size and layout depend
on the compiler. The struct is the form of the message in memory, not on the wire: the
compiler can add padding between its members, and it must never be copied to a
buffer as it is.

## Packing a message

With `pack_unpack=True` each message of the protocol has two constants with its size
on the wire and two functions:

```python
from pycframe import Packet, Protocol

status = Packet("status")
status.u32("rpm")
status.bool8("ready")
status.array_u8("data", 16, var_length=True)

Protocol("motor", [status]).generate(pack_unpack=True)
```

```c
#define MOTOR_STATUS_MIN_SIZE (6u)
#define MOTOR_STATUS_MAX_SIZE (22u)

pcf_status_t motor_status_pack(const motor_status_t *msg,
                               uint8_t *buf, size_t buf_len, size_t *out_len);
pcf_status_t motor_status_unpack(motor_status_t *msg,
                                 const uint8_t *buf, size_t buf_len, size_t *consumed);
```

`motor_status_pack()` writes the message in `buf`, which has room for `buf_len` bytes,
and stores the number of bytes written in `out_len`:

```c
motor_status_t status = { 1500u, true, 2u, { 0x10u, 0x20u } };
uint8_t buf[MOTOR_STATUS_MAX_SIZE];
size_t length;

if (motor_status_pack(&status, buf, sizeof buf, &length) == PCF_OK) {
    /* send the first length bytes of buf */
}
```

Here `length` is 8, and the bytes are:

| Bytes | Field | Value |
|-------|-------|-------|
| `DC 05 00 00` | `rpm` | 1500, little-endian |
| `01` | `ready` | true |
| `02` | `data_length` | 2 |
| `10 20` | `data` | the 2 valid elements |

A buffer of `MOTOR_STATUS_MAX_SIZE` bytes is always enough. A smaller one is enough
too, if it has room for the message being packed: of a variable-length array only the
valid elements are written.

Pack checks the message before it writes anything. It refuses a variable-length array
longer than its maximum, an enum with a value that is not one of its own, a constant
with another value, and a group of bits with a value too large for its width.
Reserved bits and bytes are written with their declared value, and the CRCs are
computed.

## Unpacking a message

`motor_status_unpack()` reads a message from the first bytes of `buf`, fills the
struct and stores the number of bytes read in `consumed`:

```c
motor_status_t status;
size_t consumed;

if (motor_status_unpack(&status, buf, length, &consumed) == PCF_OK) {
    /* use status: the message took the first consumed bytes of buf */
}
```

`buf_len` is the number of bytes received. It can be larger than the message: the
bytes after it are not read, and `consumed` tells where the next message starts. If
the bytes are fewer than the message needs, the result is `PCF_ERR_BUF_TOO_SMALL`.

Unpack checks the whole message before it writes the struct: lengths, enums,
constants and CRCs. Then:

- in a `bool8` every byte other than 0 is `true`;
- reserved bits and bytes are ignored, whatever their value;
- of a variable-length array only the received elements are written: the others keep
  the value they had.

PyCFrame does not find where a message starts in a stream of bytes. Framing, byte
stuffing and timeouts belong to the code that receives the bytes, which then passes a
whole message to these functions.

## Errors

Every function that can fail returns a `pcf_status_t`, and `PCF_OK` is 0.

**After an error nothing has been written**: neither the buffer, nor the struct, nor
the length. A message is packed or unpacked completely, or not at all.

| Status | Returned by | Meaning |
|--------|-------------|---------|
| `PCF_ERR_NULL_PTR` | All | A pointer is `NULL` |
| `PCF_ERR_BUF_TOO_SMALL` | Pack, unpack | The buffer has no room for the message, or the bytes received are fewer than the message needs |
| `PCF_ERR_BAD_CONST` | Pack, unpack | A constant field, or the ID, has another value |
| `PCF_ERR_BAD_CRC` | Unpack | A CRC or checksum is wrong |
| `PCF_ERR_LEN_OVERFLOW` | Pack, unpack | A variable-length array is longer than its maximum |
| `PCF_ERR_BAD_ENUM` | Pack, unpack | An enum has a value that is not one of its own |
| `PCF_ERR_UNKNOWN_ID` | `<protocol>_unpack()` | No message has the ID received |
| `PCF_ERR_BAD_BITS` | Pack | A group of bits has a value too large for its width |
| `PCF_ERR_OUT_OF_RANGE` | `_from_phys()` | The physical value does not fit in the field |

A corrupted message does not always give `PCF_ERR_BAD_CRC`: if the wrong byte is a
length, for example, the error can be `PCF_ERR_LEN_OVERFLOW` or
`PCF_ERR_BUF_TOO_SMALL`. When a message has more than one error, which one is
reported is not specified.

`pcf_status_t` also has `PCF_ERR_BAD_LEN` and `PCF_ERR_GENERIC`, which no generated
function returns in this version.

## Recognizing a message

When the messages have an [ID](messages.md#message-ids), the receiver does not know
which one has arrived. PyCFrame then generates a type that can hold any of them and a
function that fills it:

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

```c
typedef struct {
    uint8_t opcode;
    union {
        motor_status_t status;
        motor_command_t command;
    } data;
} motor_message_t;

pcf_status_t motor_unpack(motor_message_t *msg,
                          const uint8_t *buf, size_t buf_len, size_t *consumed);
```

`motor_unpack()` reads the ID, unpacks the message that has it with all its checks,
and stores the ID in the member with the name chosen in the description:

```c
motor_message_t message;
size_t consumed;

if (motor_unpack(&message, buf, length, &consumed) == PCF_OK) {
    switch (message.opcode) {
    case MOTOR_STATUS_OPCODE:
        /* use message.data.status */
        break;
    case MOTOR_COMMAND_OPCODE:
        /* use message.data.command */
        break;
    default:
        break;
    }
}
```

`data` is a `union`: only the member of the message received has a meaning. An ID
that no message has gives `PCF_ERR_UNKNOWN_ID`.

To send a message, the application sets the ID to its constant and calls the pack
function of that message, as for any other [constant](messages.md#constants). A
message without an ID is not recognized by `motor_unpack()`; a comment in the header
lists these messages.

## Physical values

A field with a [scale](messages.md#physical-values) has two functions, named after
the packet and the field:

```python
from pycframe import Packet, Protocol

status = Packet("status")
status.u16("voltage", factor=0.01, phys_type="float")
status.u8("temperature", offset=-40, phys_type="float")

Protocol("motor", [status]).generate(pack_unpack=True)
```

```c
float motor_status_voltage_to_phys(uint16_t raw);
pcf_status_t motor_status_voltage_from_phys(float phys, uint16_t *raw);
```

`_to_phys()` returns `raw * factor + offset`. `_from_phys()` does the opposite and
stores the nearest raw value through the pointer:

```c
motor_status_t status = { 0 };
float volts;

if (motor_status_voltage_from_phys(12.34f, &status.voltage) == PCF_OK) {
    volts = motor_status_voltage_to_phys(status.voltage);
}
```

Here `status.voltage` becomes 1234. A value exactly between two raw ones goes to the
one farther from zero. A physical value that does not fit in the field, or that is
not a number (NaN), gives `PCF_ERR_OUT_OF_RANGE`, and nothing is written.

Pack and unpack never use floating point for these fields: they handle the raw
integer. The conversion functions are called by the application, only where it needs
the physical value. For an array they convert one element.

## CRC functions

A protocol with a [CRC or a checksum](messages.md#crc-and-checksums) also has
`pcf_runtime.c`, to be compiled once. Pack and unpack call its functions, which the
application can use too, on any bytes:

```python
from pycframe import Packet, Protocol

status = Packet("status")
status.u32("rpm")
status.crc_u16("crc", "modbus")

Protocol("motor", [status]).generate(pack_unpack=True)
```

```c
uint16_t pcf_crc16_modbus(const uint8_t *data, size_t length);
```

`pcf_runtime.c` contains all the algorithms, each computed four bits at a time with a
table of 16 values. The ones that the firmware does not use can be left out, to save
memory, by defining a macro for all the files, such as `PCF_NO_CRC32`: the list is in
[reference.md](reference.md#crc-and-checksum-algorithms). Leaving out an algorithm
that the protocol uses stops the compiler, because `motor_proto.c` contains:

```c
#ifdef PCF_NO_CRC16_MODBUS
#error "motor_proto.c uses pcf_crc16_modbus(): do not define PCF_NO_CRC16_MODBUS"
#endif
```

## What the code needs

The generated code is written for microcontrollers:

- no dynamic memory, no recursion and no global variables that change: the functions
  can be called from several tasks at the same time, on different structs and
  buffers;
- every value is written and read one byte at a time, with shifts and masks, so the
  result does not depend on the byte order and on the padding of the processor;
- the code follows the main rules of MISRA C:2012, such as a single `return` in each
  function, but compliance is neither claimed nor checked by a tool.

It needs a C99 compiler with `stdint.h`, `stdbool.h`, `stddef.h` and `string.h`
(`memcpy` is used for floating point numbers), and bytes of 8 bits. The fields `f32`
and `f64` need a `float` of 32 bits and a `double` of 64 bits in the IEEE 754 format.

## Use from C++

The headers can be included from C++: with `pack_unpack=True` the functions are
declared inside `extern "C"`. The `.c` files are compiled as C.

## Limits

- The functions that pack and unpack support up to three levels of arrays, one
  inside the other. A deeper description is an error of `generate(pack_unpack=True)`.
- With `pack_unpack=True` the protocol cannot be named `pcf`, the prefix of the
  runtime. Longer names that begin with `pcf_` are accepted, but can clash with a
  name of the runtime: avoid them.
- A field cannot be named `bool`, `true` or `false`, nor, with `pack_unpack=True`,
  `NULL` or `offsetof`. Names of other macros of the standard headers, such as
  `INT8_MAX`, are not detected: the header would not compile.
- The code is tested with GCC on a PC, with the options
  `-std=c99 -Wall -Wextra -Wpedantic -Wconversion -Werror`. It has not been tried on
  a microcontroller yet.

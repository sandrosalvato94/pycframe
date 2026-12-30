# Reference

The tables of this page list every method, generated name, status code and
algorithm. The explanations are in [messages.md](messages.md) and
[generated-code.md](generated-code.md).

- [Python classes](#python-classes)
- [Methods of Packet](#methods-of-packet)
- [Generated names](#generated-names)
- [Status codes](#status-codes)
- [CRC and checksum algorithms](#crc-and-checksum-algorithms)

## Python classes

```python
from pycframe import Enum, Packet, Protocol
```

| Call | Meaning |
|------|---------|
| `Enum(name, values)` | Named integer values; `values` is a dict such as `{"FORWARD": 0, "REVERSE": 1}` |
| `Packet(name)` | A packet without fields, to which the methods below add them |
| `Protocol(name, packets, endian="little")` | A protocol with its messages; `endian` is `"little"` or `"big"` |
| `protocol.generate(folder="output", pack_unpack=False)` | Writes the files in `folder` |
| `protocol.generate_header()` | Returns the text of the header with types and constants |
| `pycframe.__version__` | The version of PyCFrame, a string |

Every wrong argument raises `ValueError`.

## Methods of Packet

In these tables `<int>` is one of `u8`, `u16`, `u32`, `u64`, `i8`, `i16`, `i32` and
`i64`. The arguments after the `*` are given by name. The methods for values of one
byte have no `endian`.

### Single values

| Method | Adds |
|--------|------|
| `<int>(name, *, const=None, endian=None, factor=None, offset=None, phys_type=None)` | An integer |
| `f32(name, *, endian=None)`, `f64(name, *, endian=None)` | A floating point number |
| `bool8(name)` | A boolean of one byte |
| `enum_<int>(name, enum, *, endian=None)` | An enum stored in that integer |
| `struct(name, packet)` | Another packet |

### Arrays

| Method | Adds |
|--------|------|
| `array_<int>(name, length, *, var_length=False, endian=None, factor=None, offset=None, phys_type=None)` | An array of integers |
| `array_f32(name, length, *, var_length=False, endian=None)`, `array_f64(...)` | An array of floating point numbers |
| `array_bool8(name, length, *, var_length=False)` | An array of booleans |
| `array_enum_<int>(name, enum, length, *, var_length=False, endian=None)` | An array of enums |
| `array_struct(name, packet, length, *, var_length=False)` | An array of another packet |

With `var_length=True`, `length` is the maximum and a field `<name>_length` is added
before the array.

### Special fields

| Method | Adds |
|--------|------|
| `bitfield_u8(name, *, bit_order="lsb")` | A bitfield of 8 bits; returns the object for its groups |
| `bitfield_u16(name, *, bit_order="lsb", endian=None)`, `bitfield_u32(...)`, `bitfield_u64(...)` | A bitfield of 16, 32 or 64 bits |
| `reserved_u8(value=0)` | A byte with no meaning |
| `reserved_u16(value=0, *, endian=None)`, `reserved_u32(...)`, `reserved_u64(...)` | 2, 4 or 8 bytes with no meaning |
| `crc_u8(name, algorithm, *, start=None)` | A CRC or checksum of 8 bits |
| `crc_u16(name, algorithm, *, start=None, endian=None)`, `crc_u32(...)` | A CRC of 16 or 32 bits |
| `id_u8(name, value)` | The ID of the message, of 8 bits |
| `id_u16(name, value, *, endian=None)`, `id_u32(...)` | The ID of the message, of 16 or 32 bits |

### Groups of a bitfield

The object returned by the `bitfield_` methods has:

| Method | Adds |
|--------|------|
| `bit(name)` | A single bit |
| `bits(name, width)` | A group of `width` bits |
| `reserved(width, value=0)` | Bits with no meaning, written as `value` |

### Arguments

| Argument | Values | Meaning |
|----------|--------|---------|
| `const` | An integer that fits in the field | The only value the field can have |
| `endian` | `"little"`, `"big"` or `None` | Byte order of the field; `None` is the one of the protocol |
| `var_length` | `True` or `False` | Array of variable length, up to `length` elements |
| `factor`, `offset` | Numbers; the factor is not 0 | The physical value is `raw * factor + offset` |
| `phys_type` | `"float"` or `"double"` | C type of the physical value; needed with `factor` or `offset` |
| `bit_order` | `"lsb"` or `"msb"` | Where the first group of bits starts |
| `algorithm` | See [below](#crc-and-checksum-algorithms) | Name of the CRC or checksum |
| `start` | The name of an earlier field, or `None` | First field covered by the CRC; `None` is the first of the packet |

## Generated names

Every name starts with the name of the protocol. Types and functions are lowercase,
constants are uppercase. The examples are for a protocol named `motor`.

| What | Name | Example |
|------|------|---------|
| Files | `<protocol>_proto.h`, `<protocol>_proto.c` | `motor_proto.h` |
| Type of a packet | `<protocol>_<packet>_t` | `motor_status_t` |
| Value of an enum | `<PROTOCOL>_<ENUM>_<VALUE>` | `MOTOR_DIRECTION_FORWARD` |
| Constant field, ID | `<PROTOCOL>_<PACKET>_<FIELD>` | `MOTOR_STATUS_OPCODE` |
| Sizes of a message | `<PROTOCOL>_<MESSAGE>_MIN_SIZE`, `..._MAX_SIZE` | `MOTOR_STATUS_MAX_SIZE` |
| Pack and unpack | `<protocol>_<message>_pack()`, `..._unpack()` | `motor_status_pack()` |
| Physical values | `<protocol>_<packet>_<field>_to_phys()`, `..._from_phys()` | `motor_status_voltage_to_phys()` |
| Any message with an ID | `<protocol>_message_t`, `<protocol>_unpack()` | `motor_unpack()` |
| Runtime | `pcf_...`, `PCF_...` | `pcf_status_t`, `PCF_OK` |

Names that would give the same C name are errors, found by `Protocol()` or by
`generate()`.

### C types

| Field | C type |
|-------|--------|
| `u8`, `u16`, `u32`, `u64` | `uint8_t`, `uint16_t`, `uint32_t`, `uint64_t` |
| `i8`, `i16`, `i32`, `i64` | `int8_t`, `int16_t`, `int32_t`, `int64_t` |
| `f32`, `f64` | `float`, `double` |
| `bool8` | `bool` |
| `enum_<int>` | The type of `<int>` |
| `<name>_length` of an array | `uint8_t`, `uint16_t` or `uint32_t`, the smallest that holds the maximum |
| Single bit of a bitfield | `bool` |
| Group of bits | `uint8_t`, `uint16_t`, `uint32_t` or `uint64_t`, the smallest that holds the group |

## Status codes

`pcf_status_t` is declared in `pcf_runtime.h`. The values are in this order, from 0.

| Value | Name | Meaning |
|-------|------|---------|
| 0 | `PCF_OK` | No error |
| 1 | `PCF_ERR_NULL_PTR` | A pointer is `NULL` |
| 2 | `PCF_ERR_BUF_TOO_SMALL` | Buffer too small to pack, or too few bytes to unpack |
| 3 | `PCF_ERR_BAD_CONST` | A constant field or an ID has another value |
| 4 | `PCF_ERR_BAD_CRC` | Wrong CRC or checksum |
| 5 | `PCF_ERR_LEN_OVERFLOW` | Variable-length array longer than its maximum |
| 6 | `PCF_ERR_BAD_LEN` | Not returned in this version |
| 7 | `PCF_ERR_BAD_ENUM` | Value that is not one of the enum |
| 8 | `PCF_ERR_UNKNOWN_ID` | No message has the ID received |
| 9 | `PCF_ERR_BAD_BITS` | Value too large for its group of bits |
| 10 | `PCF_ERR_OUT_OF_RANGE` | Physical value that does not fit in its field |
| 11 | `PCF_ERR_GENERIC` | Not returned in this version |

Which functions return each code is in [generated-code.md](generated-code.md#errors).

## CRC and checksum algorithms

| Algorithm | Method | C function | Macro that leaves it out |
|-----------|--------|------------|--------------------------|
| `"smbus"` | `crc_u8` | `pcf_crc8_smbus()` | `PCF_NO_CRC8_SMBUS` |
| `"xor"` | `crc_u8` | `pcf_crc8_xor()` | `PCF_NO_CRC8_XOR` |
| `"sum"` | `crc_u8` | `pcf_crc8_sum()` | `PCF_NO_CRC8_SUM` |
| `"sum_ones"` | `crc_u8` | `pcf_crc8_sum_ones()` | `PCF_NO_CRC8_SUM_ONES` |
| `"sum_twos"` | `crc_u8` | `pcf_crc8_sum_twos()` | `PCF_NO_CRC8_SUM_TWOS` |
| `"modbus"` | `crc_u16` | `pcf_crc16_modbus()` | `PCF_NO_CRC16_MODBUS` |
| `"ccitt_false"` | `crc_u16` | `pcf_crc16_ccitt_false()` | `PCF_NO_CRC16_CCITT_FALSE` |
| `"xmodem"` | `crc_u16` | `pcf_crc16_xmodem()` | `PCF_NO_CRC16_XMODEM` |
| `"crc32"` | `crc_u32` | `pcf_crc32()` | `PCF_NO_CRC32` |

Every C function takes a pointer to the bytes and their number, and returns the
result: `uint16_t pcf_crc16_modbus(const uint8_t *data, size_t length)`.

### Parameters of the CRCs

The check value is the result for the 9 bytes of the text `123456789`.

| Algorithm | Bits | Polynomial | Initial value | Reflected | Final XOR | Check value |
|-----------|------|------------|---------------|-----------|-----------|-------------|
| `"smbus"` | 8 | `0x07` | `0x00` | No | `0x00` | `0xF4` |
| `"modbus"` | 16 | `0x8005` | `0xFFFF` | Yes | `0x0000` | `0x4B37` |
| `"ccitt_false"` | 16 | `0x1021` | `0xFFFF` | No | `0x0000` | `0x29B1` |
| `"xmodem"` | 16 | `0x1021` | `0x0000` | No | `0x0000` | `0x31C3` |
| `"crc32"` | 32 | `0x04C11DB7` | `0xFFFFFFFF` | Yes | `0xFFFFFFFF` | `0xCBF43926` |

### Checksums

| Algorithm | Result | Check value |
|-----------|--------|-------------|
| `"xor"` | XOR of all the bytes | `0x31` |
| `"sum"` | Sum of all the bytes, lowest 8 bits | `0xDD` |
| `"sum_ones"` | The sum with every bit inverted | `0x22` |
| `"sum_twos"` | The sum with the sign changed | `0x23` |

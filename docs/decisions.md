# PyCFrame — Design Decisions

This document records the design decisions taken for PyCFrame, a Python tool
that generates C modules to pack and unpack application-level serial protocol
messages from a single message-format description.

Each entry states what was decided, and holds until a later one explicitly
replaces it. Deferred topics and open decisions are listed at the end. The
working rules of the project are in [workflow.md](workflow.md).

IDs are numbered in chronological order from `D-049` on. Earlier IDs were
assigned in blocks by topic and are kept as they are (see `D-050`).

## 1. Project and repository

| ID | Date | Decision |
|----|------|----------|
| D-001 | 2026-12-12 | Project name: **PyCFrame**. Repository and package name: `pycframe`. |
| D-002 | 2026-12-12 | Public repository on GitHub, MIT license. |
| D-003 | 2026-12-12 | Branching model: **GitFlow** (`main`, `develop`, `feature/*`, `release/*`, `hotfix/*`). `develop` is the default branch on GitHub. |
| D-049 | 2026-12-25 | The working rules are in `docs/workflow.md` and apply from this date. The history already published is not rewritten. |
| D-050 | 2026-12-25 | Existing IDs are kept, so that references to them stay valid. Numbering is single and chronological from `D-049` on. |
| D-051 | 2026-12-25 | Line endings are **LF everywhere**, enforced by `.gitattributes` (`* text=auto eol=lf`). |
| D-099 | 2026-12-27 | A version can be tried before its release as a **candidate**: the branch `release/X.Y.Z` is pushed and stays open, with the version `X.Y.ZrcN`. There is no tag and `main` does not change; users install it from the branch. Corrections are made there and merged into `develop`. |
| D-102 | 2026-12-28 | When the corrections of a candidate are merged into `develop`, `develop` **keeps the version of the candidate** (`X.Y.ZrcN`) instead of `X.Y.Z.dev0`, until the release: the two branches stay equal and the next merges have no conflicts. After the release `develop` moves to the following version with `.dev0`, as before. This extends D-099. |
| D-103 | 2026-12-30 | The manual for the users is in **Markdown pages in `docs/`**, read on GitHub, without a tool that builds a site: `messages.md` (how to describe the messages), `generated-code.md` (the C code and its use) and `reference.md` (tables). `README.md` keeps the presentation, the quick start and the links to them. The examples of all these pages are run by the tests, and their links are checked. |

## 2. Message description

| ID | Date | Decision |
|----|------|----------|
| D-010 | 2026-12-12 | Messages are described as **Python classes** (first front-end). The detailed class design is still open. |
| D-011 | 2026-12-12 | A **YAML** front-end is kept possible for the future. The C generator must not depend on the Python classes directly: front-ends fill a neutral internal model, and the C back-end reads only that model. |
| D-012 | 2026-12-13 | Base types of the internal model are named `u8`..`u64`, `i8`..`i64`, `f32`, `f64` and `bool8` (one byte on the wire). They are immutable and carry no endianness. |
| D-013 | 2026-12-13 | An enum always declares its integer base type, which fixes its size on the wire. Values must fit the base type and be unique; names must be valid C identifiers and differ by more than case. |
| D-014 | 2026-12-13 | Fixed-size arrays have one dimension and at least one element. Elements are base types, enums or structs (see D-025). |
| D-015 | 2026-12-13 | Variable-length arrays follow the same element rules. Their length comes from another field, expressed **in elements (default) or in bytes**; the declared maximum is always in elements. Only valid elements are on the wire, while the C struct reserves room for the maximum. |
| D-016 | 2026-12-13 | A bitfield is a list of bit groups inside an unsigned base type (`u8`..`u64`), which they must fill exactly; unused bits are declared as reserved. The first group starts from bit 0 (`"lsb"`, default) or from the most significant bit (`"msb"`). Reserved bits are written as 0, or as a declared value, and ignored on unpack. |
| D-017 | 2026-12-23 | One struct type covers messages, nested structs and shared headers. **Being a message is a role given by the protocol**, which lists its messages. IDs and CRCs will be fields, not attributes of the struct. |
| D-018 | 2026-12-23 | Endianness has two levels: an explicit default on the **protocol** and an optional override on the **field**. In an array the override applies to each element. It is an error on structs, arrays of structs and one-byte values. |
| D-019 | 2026-12-23 | The length of a variable-length array comes from an **earlier field of the same struct**. That field is a plain unsigned integer able to hold the declared maximum; bit groups cannot be used in v1. |
| D-025 | 2026-12-23 | Array elements can be **any struct**, including structs with a variable size. In that case the length must be in elements, not in bytes. |
| D-059 | 2026-12-25 | Messages are described **step by step with the class `Packet`**, with one method for each base type (`packet.u8("a")`) and an explicit name (`Packet("status")`), instead of one Python class for each message. `Packet` fills the internal model of D-011. This replaces D-010. |
| D-060 | 2026-12-25 | In `Packet`, arrays have one method for each base type: `array_u8(name, length, var_length=False)`. `length` is always a number. With `var_length=True` it is the maximum, and a field `<name>_length`, of the smallest type that holds it, is added right before the array. The internal model still accepts any earlier field, as in D-019. This extends D-015. |
| D-061 | 2026-12-25 | A class `Protocol` holds the name of the protocol and its packets, and generates the header (`Protocol("motor", [status]).generate_header()`). A packet is complete when it becomes part of a protocol: later fields are an error. This extends D-017. |
| D-063 | 2026-12-25 | In `Packet`, enums are defined once with the class `Enum` (`Enum("direction", {"FORWARD": 0})`) and used by any number of fields. The field chooses the integer type: `enum_u8(name, enum)`, `array_enum_u8(name, enum, length, var_length=False)`. An enum has **one size in the whole protocol**, because its C constants have a type. This extends D-059. |
| D-064 | 2026-12-25 | In `Packet`, bitfields are built **step by step from the field**: `flags = packet.bitfield_u8("flags", bit_order="lsb")`, then `flags.bit(name)`, `flags.bits(name, width)` and `flags.reserved(width, value=0)`. A group that does not fit is an error at once; missing bits are found when the packet becomes part of a protocol. This extends D-059. |
| D-065 | 2026-12-25 | In `Packet`, a nested packet is defined on its own and then used as a field: `struct(name, packet)`, `array_struct(name, packet, length, var_length=False)`. It is **complete as soon as it is used**, so that it cannot change later or contain itself. Only the messages are listed in `Protocol`; different packets with the same name are an error. This extends D-059 and D-061. |
| D-066 | 2026-12-25 | The default byte order is given by `Protocol(name, packets, endian="little")` and is **little-endian when omitted**. The methods of `Packet` for values of more than one byte have an optional `endian`; `Packet` itself has none. The automatic length of an array has the byte order of the array. This replaces the explicit default of D-018 and extends D-060. |
| D-080 | 2026-12-26 | In `Packet`, an integer field has a fixed value with the parameter `const`: `u8("sync", const=0xAA)`. The header has a constant for it, `<PROTOCOL>_<MESSAGE>_<FIELD>`, also without pack/unpack, and the field **is also a member of the struct**. Both pack and unpack refuse another value with `PCF_ERR_BAD_CONST`. This extends D-022 and D-059. |
| D-082 | 2026-12-27 | In `Packet`, bytes with no meaning are added with one method for each unsigned type, **without a name**: `reserved_u8(value=0)`, `reserved_u16(value=0, endian=None)`, `reserved_u32`, `reserved_u64`. As with reserved bits, they are written with the declared value, ignored on unpack and have no member in the struct. In the internal model they are a bitfield with nothing but reserved bits, the only field that can have no name. Such a bitfield is packed as a constant, without the variable `bits`. This extends D-016, D-022 and D-046. |
| D-083 | 2026-12-27 | In `Packet`, a CRC is a field with one method for each size and the **name of the algorithm**: `crc_u16("crc", "modbus")`. Only the algorithms of PyCFrame can be used; an object with the parameters of any other one could be accepted later in the same place. This extends D-017 and D-059. |
| D-084 | 2026-12-27 | A CRC covers **all the bytes before it**, or those from the field given with `start`: `crc_u16("crc", "modbus", start="mode")`. A CRC placed before its data is not supported. This extends D-083. |
| D-085 | 2026-12-27 | A CRC has **no member in the C struct**: pack computes it, unpack checks it and gives `PCF_ERR_BAD_CRC`. This is the default: an option that adds the member will come only if a protocol needs it. This extends D-083. |
| D-089 | 2026-12-27 | A **nested packet can have its own CRC**, also in an array. It covers the bytes from the beginning of that nested packet, or from its `start`. This extends D-065 and D-084. |
| D-090 | 2026-12-27 | Simple checksums are added with the **same methods as the CRCs**: `crc_u8("check", "xor")`. They have the same `start`, the same error and no member in the C struct. This extends D-083. |
| D-092 | 2026-12-27 | In `Packet`, the ID of a message is a field with its own methods: `id_u8("opcode", 0x21)`, `id_u16`, `id_u32`. It is a constant as in D-080, and its **name is free**. The IDs of a protocol have the same name, type, byte order and position, always before any part of variable size. A packet with an ID can only be a message, not a field of another one. This extends D-017 and D-023. |
| D-095 | 2026-12-27 | A protocol can also have **messages without an ID**. They are left out of `<protocol>_unpack()`, and a comment in the header lists them. This extends D-092. |
| D-096 | 2026-12-27 | In `Packet`, the scaling of D-024 is given on the field, with `factor` and `offset`: `u16("voltage", factor=0.01, phys_type="float")`. It is for integers and arrays of integers, where it applies to each element. This extends D-024 and D-059. |
| D-097 | 2026-12-27 | The C type of the physical value is **always given** with `phys_type`, `"float"` or `"double"`: there is no default. A `float` has 24 bits of precision, so it can be wrong for integers of 32 and 64 bits; it is accepted for them, as a choice of the user. This extends D-096. |

```
Python packets ─┐
                ├─►  Internal model  ─►  C generator (.h / .c)
YAML (future) ──┘
```

## 3. Scope of v1

| ID | Date | Decision |
|----|------|----------|
| D-020 | 2026-12-12 | **Types**: Integers `u8`..`u64` / `i8`..`i64`, `float32` / `float64`, enums, bool |
| D-021 | 2026-12-12 | **Structures**: Fixed-size arrays; variable-length arrays (length taken from another field, with a declared maximum); nested structs and shared headers |
| D-022 | 2026-12-12 | **Encoding**: Endianness (default with per-field override); bitfields (including fields that cross byte boundaries, configurable bit order); constants and magic values (written on pack, checked on unpack); padding and reserved fields |
| D-023 | 2026-12-12 | **Message level**: CRC / checksum; dispatch by message ID; physical scaling (`raw × factor + offset`) |
| D-024 | 2026-12-12 | **Scaling**: The C struct holds the **raw** integer value. The generator emits `_to_phys()` / `_from_phys()` conversion functions, so no FPU is needed for pack/unpack. |
| D-086 | 2026-12-27 | **CRC algorithms** of v1: `smbus` (8 bits), `modbus`, `ccitt_false` and `xmodem` (16 bits), `crc32` (32 bits). Each one is tested with its published check value. This extends D-023. |
| D-091 | 2026-12-27 | **Simple checksums** of v1, all of 8 bits: `xor`, `sum`, `sum_ones` (ones' complement) and `sum_twos` (two's complement). In C they follow the names of the CRCs, such as `pcf_crc8_xor()` and `PCF_NO_CRC8_XOR`. This extends D-023 and D-087. |

## 4. Generated C code

| ID | Date | Decision |
|----|------|----------|
| D-030 | 2026-12-12 | Language standard: **C99** (`stdint.h`, `stdbool.h`). |
| D-031 | 2026-12-12 | API: functions return a `pcf_status_t`; lengths are returned through an output parameter. Each message also gets `*_MIN_SIZE` and `*_MAX_SIZE` constants for static buffer sizing. |
| D-032 | 2026-12-12 | Status codes (see below). `PCF_ERR_BAD_LEN` added on 2026-12-13. |
| D-033 | 2026-12-12 | Embedded constraints: no dynamic allocation (`malloc` / `free`); no `memcpy` of structs onto the buffer (every field is serialized byte by byte, independent of CPU padding and endianness); no recursion; no mutable global state (reentrant code). |
| D-034 | 2026-12-12 | Coding rules: **inspired by MISRA C:2012**. The main rules are followed; compliance is not guaranteed and not checked automatically. |
| D-035 | 2026-12-12 | File layout: one `.h` / `.c` pair **per protocol**, holding all its messages (e.g. `telemetry_proto.h` / `telemetry_proto.c`). |
| D-036 | 2026-12-12 | A separate, hand-written runtime `pcf_runtime.h` / `pcf_runtime.c` (status codes, CRC routines, endianness helpers), written once and shared by all protocols. It is not regenerated. |
| D-037 | 2026-12-12 | Naming scheme (see below). |
| D-038 | 2026-12-13 | Enum fields are stored in the C struct as the **fixed-width integer** of their base type (e.g. `uint8_t`), with one constant per value. No C `enum` is used for them, because its size depends on the compiler. |
| D-039 | 2026-12-13 | Bit groups are stored in the C struct as **separate members**: `bool` for one bit, otherwise the smallest unsigned integer that fits. Pack and unpack use shifts and masks. C bitfields are not used, because their layout depends on the compiler. |
| D-046 | 2026-12-23 | The bit groups of a bitfield field are members of a **sub-struct named after the field** (`msg.flags.ready`), so different fields can use the same group names. A field with only reserved bits has no member. |
| D-047 | 2026-12-23 | `generate_header(protocol, structs)` returns the text of `<protocol>_proto.h`: enum constants and one typedef for each struct, nested structs included. **It can be used without pack/unpack** and does not need the runtime. Pack/unpack declarations will be added to the same file **only on explicit request**; the default output stays without them. A firmware that needs both uses the complete header. The signature is **provisional**: it may change when the model describes the protocol (default endianness, messages, prefix). |
| D-048 | 2026-12-23 | The generated C is tested in two ways: the text of a complete example is compared with an expected file, and headers are **checked by GCC or Clang at compile time** (`-std=c99 -Wall -Wextra -Wpedantic -Werror -fsyntax-only`). No executable is created, because antivirus programs often stop new unsigned ones. Without a compiler these tests are skipped. The total size of a struct is not checked, because padding depends on the target. |
| D-062 | 2026-12-25 | `Protocol.generate()` writes the generated files, by default in the folder **`output`**, relative to the current one and created if missing. Nothing is written if the description has errors, an unchanged file is not written again, and line endings are always LF. `generate_header()` still returns the text. |
| D-067 | 2026-12-25 | The generated pack/unpack functions are tested by **running them**, against bytes written by hand. On the Windows development machine the test program is built and run inside **WSL**, and these tests are skipped without it; in CI it is built and run directly, and a missing compiler is a failure. This extends D-048. |
| D-068 | 2026-12-25 | Pack/unpack is requested with `Protocol.generate(pack_unpack=True)`, for the messages listed in the protocol. It writes `<protocol>_proto.c` and copies the runtime of D-036 in the same folder. This extends D-047 and D-062. |
| D-069 | 2026-12-25 | Generated functions and runtime have a **single return**, as MISRA C:2012 advises. After an error nothing is written: neither the buffer, nor the struct, nor the length. This extends D-034. |
| D-070 | 2026-12-25 | On unpack, every byte of a `bool8` other than 0 is `true`. |
| D-071 | 2026-12-25 | With pack/unpack, the protocol name `pcf` is reserved for the runtime, and an enum value that gives the same constant as a message size is an error. |
| D-072 | 2026-12-25 | The value of an enum is checked **by both pack and unpack**, before anything is written: an unexpected value gives `PCF_ERR_BAD_ENUM` for the whole message. A device that adds a value needs the others to be updated. |
| D-073 | 2026-12-25 | Arrays are packed and unpacked with a **`for` loop**, whatever their length: the size of the code does not depend on it, and variable-length arrays can use the same form. The enums of an array are all checked before anything is written. |
| D-074 | 2026-12-25 | The functions of the runtime for byte order and floating point are **`static inline`** in `pcf_runtime.h`, so that the compiler can avoid a call for every value: in the measures on a PC the code is faster and smaller. `pcf_runtime.c` is not generated until it has something to hold, such as the CRC routines. This replaces the split of D-036 for these functions and extends D-068. |
| D-075 | 2026-12-26 | Pack and unpack move along the buffer with an **index in every function**, also in messages of fixed size. When a message has values to check, unpack makes **two passes**: the first only checks, the second writes the struct, which is therefore intact after an error (D-069). |
| D-076 | 2026-12-26 | Of a variable-length array only the valid elements are on the wire. A length above the maximum gives `PCF_ERR_LEN_OVERFLOW` in both functions. Pack needs only the bytes of the message, not the maximum size. Unpack does not touch the elements after the received length. |
| D-077 | 2026-12-26 | Pack refuses a group of bits with a value too large for its width, with the new status code **`PCF_ERR_BAD_BITS`**, instead of sending only the lowest bits. The code comes before `PCF_ERR_GENERIC`. This extends D-032. |
| D-078 | 2026-12-26 | The fields of a nested packet are packed and unpacked **inside the functions of the message**, without functions for each struct. Arrays can be nested up to **three levels**, with the indexes `i`, `j` and `k`; the header has no limit. When the elements of an array have different sizes, pack computes the size of the message with a loop before it checks the buffer. |
| D-079 | 2026-12-26 | The package description names both the data types and the pack/unpack functions, now that both are generated: "Generate C99 data types and pack/unpack functions from a Python description of serial protocol messages." This replaces D-058. |
| D-087 | 2026-12-27 | The CRCs are in `pcf_runtime.c`, which is generated only if the protocol has one. It contains **all the algorithms**; each one is left out by defining a macro, such as `PCF_NO_CRC32`. A protocol that uses an algorithm left out stops the compiler with an `#error`. This extends D-036 and D-074. |
| D-088 | 2026-12-27 | The CRCs are computed four bits at a time, with **tables of 16 values** (144 bytes in total): on a PC they take about one eighth of the time of one bit at a time, while tables of 256 values take half of it again but 2304 bytes. |
| D-093 | 2026-12-27 | With at least one ID, pack/unpack also generates `<protocol>_message_t`, with the ID and a **`union` of the messages** named `data`, and `<protocol>_unpack()`, which reads the ID and calls the unpack function of that message. An unknown ID gives `PCF_ERR_UNKNOWN_ID`. The `union` is an exception to the advice of MISRA C:2012 (D-034). This replaces the `telemetry_dispatch()` of D-037. |
| D-094 | 2026-12-27 | In `<protocol>_message_t` the ID has the **name chosen by the user** (`message.opcode`), which therefore cannot be `data`. No packet can be named `message` when there are IDs. This extends D-093. |
| D-098 | 2026-12-27 | `_to_phys()` returns the physical value. `_from_phys()` returns a status and writes the **nearest raw value** through a pointer; a value that does not fit in the field, or NaN, gives the new status code **`PCF_ERR_OUT_OF_RANGE`** and nothing is written. The code comes before `PCF_ERR_GENERIC`. Both are generated only with pack/unpack. This extends D-024 and D-032. |
| D-101 | 2026-12-27 | With pack/unpack, the generated header and `pcf_runtime.h` declare their functions inside **`extern "C"`**, under `#ifdef __cplusplus`, so that a C++ program can call them. The `.c` files are still compiled as C99. The header without pack/unpack has only types and constants, and does not change. This extends D-047 and D-068. |

### API shape (D-031)

```c
pcf_status_t telemetry_status_pack  (const telemetry_status_t *msg,
                                     uint8_t *buf, size_t buf_len,
                                     size_t *out_len);

pcf_status_t telemetry_status_unpack(telemetry_status_t *msg,
                                     const uint8_t *buf, size_t buf_len,
                                     size_t *consumed);
```

### Status codes (D-032)

```c
typedef enum {
    PCF_OK = 0,
    PCF_ERR_NULL_PTR,        /* NULL pointer passed to the API */
    PCF_ERR_BUF_TOO_SMALL,   /* buffer too small (pack) or truncated data (unpack) */
    PCF_ERR_BAD_CONST,       /* sync / magic / ID mismatch */
    PCF_ERR_BAD_CRC,         /* wrong CRC / checksum */
    PCF_ERR_LEN_OVERFLOW,    /* variable-length array above its maximum */
    PCF_ERR_BAD_LEN,         /* byte length not a multiple of the element size */
    PCF_ERR_BAD_ENUM,        /* value not allowed for an enum */
    PCF_ERR_UNKNOWN_ID,      /* dispatch: unknown message ID */
    PCF_ERR_BAD_BITS,        /* value too large for its group of bits (D-077) */
    PCF_ERR_OUT_OF_RANGE,    /* physical value that does not fit in its field (D-098) */
    PCF_ERR_GENERIC          /* unclassified error */
} pcf_status_t;
```

No generated function returns `PCF_ERR_BAD_LEN` or `PCF_ERR_GENERIC` yet. The first
one is for the arrays with a length in bytes, which pack/unpack does not support (see
the deferred topics); the second one has no use so far.

### Naming scheme (D-037)

Pattern: `<protocol>_<message>_<action>`. Types and functions are lowercase,
constants are uppercase. The protocol prefix is configurable (e.g. `tlm_`
instead of `telemetry_`): this is not available yet, see the deferred topics.
Runtime symbols use the `pcf_` / `PCF_` prefix.

The examples follow the later decisions: the constant of an ID has the name of its
field (D-092), `telemetry_unpack()` replaces `telemetry_dispatch()` (D-093), and the
functions of the CRCs have the names of their algorithms (D-086, D-091).

| Kind | Example |
|------|---------|
| Type | `telemetry_status_t` |
| Functions | `telemetry_status_pack()`, `telemetry_status_unpack()` |
| Scaling | `telemetry_status_voltage_to_phys()`, `telemetry_status_voltage_from_phys()` |
| Constants | `TELEMETRY_STATUS_MIN_SIZE`, `TELEMETRY_STATUS_MAX_SIZE`, `TELEMETRY_STATUS_OPCODE` |
| Any message | `telemetry_message_t`, `telemetry_unpack()` |
| Runtime | `pcf_status_t`, `PCF_OK`, `pcf_crc16_ccitt_false()` |

## 5. Python project

| ID | Date | Decision |
|----|------|----------|
| D-040 | 2026-12-12 | Development on **Python 3.13**; minimum supported version **3.11**. |
| D-041 | 2026-12-12 | Environment and dependencies: **venv + pip**, configured in `pyproject.toml`. |
| D-042 | 2026-12-12 | **`src/` layout**: package in `src/pycframe/`, tests in `tests/`, so tests run against the installed package. |
| D-043 | 2026-12-12 | Build backend: **setuptools**. |
| D-044 | 2026-12-13 | Test framework: **pytest** (development dependency only). |
| D-045 | 2026-12-23 | The version number is written by hand **only in `pyproject.toml`**. `pycframe.__version__` reads it at runtime with `importlib.metadata`, so the package must be reinstalled after a version change. |
| D-052 | 2026-12-25 | Development dependencies are listed in `requirements-dev.txt` with exact versions, not in `pyproject.toml`. This extends D-041 and D-044. |
| D-053 | 2026-12-25 | Linter and formatter: **Ruff**, with its default rules and lines up to 100 characters. It runs only in CI, recognized by the environment variable `CI=true`. |
| D-054 | 2026-12-25 | Coverage of lines and branches is shown by **pytest-cov** at every test run, with no minimum threshold. |
| D-055 | 2026-12-25 | `scripts/check.py` runs linter, format check and tests, never modifies files and runs every check even if one fails. |
| D-056 | 2026-12-25 | Continuous integration: **GitHub Actions** runs `scripts/check.py` at every push to `develop` and `main`, on Ubuntu and Windows, with Python 3.11 and 3.13. Every combination runs to the end, even if another one fails. |
| D-057 | 2026-12-25 | An invalid description always raises `ValueError`, even when a value has the wrong type, so that users handle one exception only. The Ruff rule `TRY004`, which asks for `TypeError`, is excluded. This extends D-053. |
| D-081 | 2026-12-26 | On the Windows development machine every check (Ruff, installation, tests) runs **inside WSL, with Python 3.13 for Linux**: `wsl -e bash scripts/check.sh` runs `scripts/check.py` on a copy of the project in the Linux file system. Python for Windows, started from a tool that runs its commands in a sandbox, can crash Windows 10 (0x50 in `bindflt.sys`); newly created executables and the antivirus were not the cause. Windows is still covered by CI. This replaces the part of D-053 that runs Ruff only in CI, and extends D-055 and D-067. |
| D-058 | 2026-12-25 | The package description in `pyproject.toml` states only what PyCFrame does today: the C99 data types. It will be updated when pack/unpack is generated. |
| D-100 | 2026-12-27 | Continuous integration also runs at every push to the **`release/*`** branches, so that a candidate is tried on every system with its own version. This extends D-056. |

## 6. Deferred

| Topic | Note |
|-------|------|
| `char` and strings | After v1. Semantics to be defined if needed. |
| Conditional fields / discriminated unions | After v1. |
| Framing and byte stuffing (SLIP, COBS, DLE) | After v1. |
| Fields named like a `stdint.h` macro | They are not detected by `generate_header`, and the header does not compile. |
| Protocol names that begin with `pcf_` | Only the name `pcf` is refused (D-071). With pack/unpack, a name such as `pcf_err` can give a constant of the runtime, such as `PCF_ERR_BAD_CONST`: the code compiles and returns a wrong status. |
| Configurable protocol prefix | Decided in D-037 (`tlm_` instead of `telemetry_`), not available yet: the prefix is always the name of the protocol. |
| Array lengths in bytes | In the internal model (D-015), but `Packet` has no method for them and pack/unpack refuses them. `PCF_ERR_BAD_LEN` is kept for them. |

## 7. Open

None.

# Changelog

## 0.1.0rc2 - 2026-12-27

Second release candidate.

### Added

Description of the messages, in Python:

- Packets described one field at a time: integers, floating point numbers and booleans.
- Enums, bitfields, nested packets, and arrays of fixed or variable length.
- Byte order of a whole protocol or of a single field.
- Constant fields, and reserved bytes with no meaning.
- CRCs and simple checksums, also in nested packets.
- Message IDs, to recognize the messages received.
- Physical values, given by a factor and an offset.

Generated C99 code:

- Header with the types and the constants, which can be used alone.
- Functions that pack and unpack each message, on request. After an error nothing is
  written.
- Function that reads the ID of a message and unpacks the right one.
- Functions that convert raw values into physical ones and back.
- Runtime shared by all the protocols, without dynamic memory.
- Functions that can be called from C++ too.

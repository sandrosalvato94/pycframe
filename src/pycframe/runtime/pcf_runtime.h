/* Runtime of pycframe, shared by all the protocols. Do not edit. */

#ifndef PCF_RUNTIME_H
#define PCF_RUNTIME_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifdef __cplusplus
extern "C" {
#endif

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
    PCF_ERR_BAD_BITS,        /* value too large for its group of bits */
    PCF_ERR_OUT_OF_RANGE,    /* physical value too large or too small for its field */
    PCF_ERR_GENERIC          /* unclassified error */
} pcf_status_t;

/* CRCs and checksums, in pcf_runtime.c. Each one can be left out: see there. */

uint8_t pcf_crc8_smbus(const uint8_t *data, size_t length);
uint8_t pcf_crc8_xor(const uint8_t *data, size_t length);
uint8_t pcf_crc8_sum(const uint8_t *data, size_t length);
uint8_t pcf_crc8_sum_ones(const uint8_t *data, size_t length);
uint8_t pcf_crc8_sum_twos(const uint8_t *data, size_t length);
uint16_t pcf_crc16_modbus(const uint8_t *data, size_t length);
uint16_t pcf_crc16_ccitt_false(const uint8_t *data, size_t length);
uint16_t pcf_crc16_xmodem(const uint8_t *data, size_t length);
uint32_t pcf_crc32(const uint8_t *data, size_t length);

/* The next functions are inline so that the compiler can avoid a call for every value. */

/* Integers on the wire, one byte at a time: le = little-endian, be = big-endian. */

static inline void pcf_put_u16_le(uint8_t *buf, uint16_t value)
{
    buf[0] = (uint8_t)(value & 0xFFu);
    buf[1] = (uint8_t)((value >> 8) & 0xFFu);
}

static inline uint16_t pcf_get_u16_le(const uint8_t *buf)
{
    return (uint16_t)((uint32_t)buf[0] | ((uint32_t)buf[1] << 8));
}

static inline void pcf_put_u16_be(uint8_t *buf, uint16_t value)
{
    buf[0] = (uint8_t)((value >> 8) & 0xFFu);
    buf[1] = (uint8_t)(value & 0xFFu);
}

static inline uint16_t pcf_get_u16_be(const uint8_t *buf)
{
    return (uint16_t)(((uint32_t)buf[0] << 8) | (uint32_t)buf[1]);
}

static inline void pcf_put_u32_le(uint8_t *buf, uint32_t value)
{
    buf[0] = (uint8_t)(value & 0xFFu);
    buf[1] = (uint8_t)((value >> 8) & 0xFFu);
    buf[2] = (uint8_t)((value >> 16) & 0xFFu);
    buf[3] = (uint8_t)((value >> 24) & 0xFFu);
}

static inline uint32_t pcf_get_u32_le(const uint8_t *buf)
{
    return (uint32_t)buf[0] | ((uint32_t)buf[1] << 8) |
           ((uint32_t)buf[2] << 16) | ((uint32_t)buf[3] << 24);
}

static inline void pcf_put_u32_be(uint8_t *buf, uint32_t value)
{
    buf[0] = (uint8_t)((value >> 24) & 0xFFu);
    buf[1] = (uint8_t)((value >> 16) & 0xFFu);
    buf[2] = (uint8_t)((value >> 8) & 0xFFu);
    buf[3] = (uint8_t)(value & 0xFFu);
}

static inline uint32_t pcf_get_u32_be(const uint8_t *buf)
{
    return ((uint32_t)buf[0] << 24) | ((uint32_t)buf[1] << 16) |
           ((uint32_t)buf[2] << 8) | (uint32_t)buf[3];
}

static inline void pcf_put_u64_le(uint8_t *buf, uint64_t value)
{
    buf[0] = (uint8_t)(value & 0xFFu);
    buf[1] = (uint8_t)((value >> 8) & 0xFFu);
    buf[2] = (uint8_t)((value >> 16) & 0xFFu);
    buf[3] = (uint8_t)((value >> 24) & 0xFFu);
    buf[4] = (uint8_t)((value >> 32) & 0xFFu);
    buf[5] = (uint8_t)((value >> 40) & 0xFFu);
    buf[6] = (uint8_t)((value >> 48) & 0xFFu);
    buf[7] = (uint8_t)((value >> 56) & 0xFFu);
}

static inline uint64_t pcf_get_u64_le(const uint8_t *buf)
{
    return (uint64_t)buf[0] | ((uint64_t)buf[1] << 8) |
           ((uint64_t)buf[2] << 16) | ((uint64_t)buf[3] << 24) |
           ((uint64_t)buf[4] << 32) | ((uint64_t)buf[5] << 40) |
           ((uint64_t)buf[6] << 48) | ((uint64_t)buf[7] << 56);
}

static inline void pcf_put_u64_be(uint8_t *buf, uint64_t value)
{
    buf[0] = (uint8_t)((value >> 56) & 0xFFu);
    buf[1] = (uint8_t)((value >> 48) & 0xFFu);
    buf[2] = (uint8_t)((value >> 40) & 0xFFu);
    buf[3] = (uint8_t)((value >> 32) & 0xFFu);
    buf[4] = (uint8_t)((value >> 24) & 0xFFu);
    buf[5] = (uint8_t)((value >> 16) & 0xFFu);
    buf[6] = (uint8_t)((value >> 8) & 0xFFu);
    buf[7] = (uint8_t)(value & 0xFFu);
}

static inline uint64_t pcf_get_u64_be(const uint8_t *buf)
{
    return ((uint64_t)buf[0] << 56) | ((uint64_t)buf[1] << 48) |
           ((uint64_t)buf[2] << 40) | ((uint64_t)buf[3] << 32) |
           ((uint64_t)buf[4] << 24) | ((uint64_t)buf[5] << 16) |
           ((uint64_t)buf[6] << 8) | (uint64_t)buf[7];
}

/* Bits of floating point numbers (IEEE 754). */

static inline uint32_t pcf_f32_to_u32(float value)
{
    uint32_t bits;

    (void)memcpy(&bits, &value, sizeof bits);
    return bits;
}

static inline float pcf_u32_to_f32(uint32_t bits)
{
    float value;

    (void)memcpy(&value, &bits, sizeof value);
    return value;
}

static inline uint64_t pcf_f64_to_u64(double value)
{
    uint64_t bits;

    (void)memcpy(&bits, &value, sizeof bits);
    return bits;
}

static inline double pcf_u64_to_f64(uint64_t bits)
{
    double value;

    (void)memcpy(&value, &bits, sizeof value);
    return value;
}

#ifdef __cplusplus
}
#endif

#endif /* PCF_RUNTIME_H */

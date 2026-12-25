/* Runtime of pycframe, shared by all the protocols. Do not edit. */

#ifndef PCF_RUNTIME_H
#define PCF_RUNTIME_H

#include <stdint.h>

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
    PCF_ERR_GENERIC          /* unclassified error */
} pcf_status_t;

/* Integers on the wire, one byte at a time: le = little-endian, be = big-endian. */
void pcf_put_u16_le(uint8_t *buf, uint16_t value);
uint16_t pcf_get_u16_le(const uint8_t *buf);
void pcf_put_u16_be(uint8_t *buf, uint16_t value);
uint16_t pcf_get_u16_be(const uint8_t *buf);
void pcf_put_u32_le(uint8_t *buf, uint32_t value);
uint32_t pcf_get_u32_le(const uint8_t *buf);
void pcf_put_u32_be(uint8_t *buf, uint32_t value);
uint32_t pcf_get_u32_be(const uint8_t *buf);
void pcf_put_u64_le(uint8_t *buf, uint64_t value);
uint64_t pcf_get_u64_le(const uint8_t *buf);
void pcf_put_u64_be(uint8_t *buf, uint64_t value);
uint64_t pcf_get_u64_be(const uint8_t *buf);

/* Bits of floating point numbers (IEEE 754). */
uint32_t pcf_f32_to_u32(float value);
float pcf_u32_to_f32(uint32_t bits);
uint64_t pcf_f64_to_u64(double value);
double pcf_u64_to_f64(uint64_t bits);

#endif /* PCF_RUNTIME_H */

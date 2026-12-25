/* Runtime of pycframe, shared by all the protocols. Do not edit. */

#include "pcf_runtime.h"

#include <string.h>

void pcf_put_u16_le(uint8_t *buf, uint16_t value)
{
    buf[0] = (uint8_t)(value & 0xFFu);
    buf[1] = (uint8_t)((value >> 8) & 0xFFu);
}

uint16_t pcf_get_u16_le(const uint8_t *buf)
{
    return (uint16_t)((uint32_t)buf[0] | ((uint32_t)buf[1] << 8));
}

void pcf_put_u16_be(uint8_t *buf, uint16_t value)
{
    buf[0] = (uint8_t)((value >> 8) & 0xFFu);
    buf[1] = (uint8_t)(value & 0xFFu);
}

uint16_t pcf_get_u16_be(const uint8_t *buf)
{
    return (uint16_t)(((uint32_t)buf[0] << 8) | (uint32_t)buf[1]);
}

void pcf_put_u32_le(uint8_t *buf, uint32_t value)
{
    buf[0] = (uint8_t)(value & 0xFFu);
    buf[1] = (uint8_t)((value >> 8) & 0xFFu);
    buf[2] = (uint8_t)((value >> 16) & 0xFFu);
    buf[3] = (uint8_t)((value >> 24) & 0xFFu);
}

uint32_t pcf_get_u32_le(const uint8_t *buf)
{
    return (uint32_t)buf[0] | ((uint32_t)buf[1] << 8) |
           ((uint32_t)buf[2] << 16) | ((uint32_t)buf[3] << 24);
}

void pcf_put_u32_be(uint8_t *buf, uint32_t value)
{
    buf[0] = (uint8_t)((value >> 24) & 0xFFu);
    buf[1] = (uint8_t)((value >> 16) & 0xFFu);
    buf[2] = (uint8_t)((value >> 8) & 0xFFu);
    buf[3] = (uint8_t)(value & 0xFFu);
}

uint32_t pcf_get_u32_be(const uint8_t *buf)
{
    return ((uint32_t)buf[0] << 24) | ((uint32_t)buf[1] << 16) |
           ((uint32_t)buf[2] << 8) | (uint32_t)buf[3];
}

void pcf_put_u64_le(uint8_t *buf, uint64_t value)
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

uint64_t pcf_get_u64_le(const uint8_t *buf)
{
    return (uint64_t)buf[0] | ((uint64_t)buf[1] << 8) |
           ((uint64_t)buf[2] << 16) | ((uint64_t)buf[3] << 24) |
           ((uint64_t)buf[4] << 32) | ((uint64_t)buf[5] << 40) |
           ((uint64_t)buf[6] << 48) | ((uint64_t)buf[7] << 56);
}

void pcf_put_u64_be(uint8_t *buf, uint64_t value)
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

uint64_t pcf_get_u64_be(const uint8_t *buf)
{
    return ((uint64_t)buf[0] << 56) | ((uint64_t)buf[1] << 48) |
           ((uint64_t)buf[2] << 40) | ((uint64_t)buf[3] << 32) |
           ((uint64_t)buf[4] << 24) | ((uint64_t)buf[5] << 16) |
           ((uint64_t)buf[6] << 8) | (uint64_t)buf[7];
}

uint32_t pcf_f32_to_u32(float value)
{
    uint32_t bits;

    (void)memcpy(&bits, &value, sizeof bits);
    return bits;
}

float pcf_u32_to_f32(uint32_t bits)
{
    float value;

    (void)memcpy(&value, &bits, sizeof value);
    return value;
}

uint64_t pcf_f64_to_u64(double value)
{
    uint64_t bits;

    (void)memcpy(&bits, &value, sizeof bits);
    return bits;
}

double pcf_u64_to_f64(uint64_t bits)
{
    double value;

    (void)memcpy(&value, &bits, sizeof value);
    return value;
}

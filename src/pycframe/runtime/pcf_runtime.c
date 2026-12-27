/* Runtime of pycframe, shared by all the protocols. Do not edit. */

#include "pcf_runtime.h"

/*
 * CRCs and simple checksums. Every CRC takes four bits at a time, with a table of 16
 * values. A function that is not needed is left out by defining the macro checked before
 * it, for all the files.
 */

#ifndef PCF_NO_CRC8_SMBUS

static const uint8_t crc8_07_table[16] = {
    0x00u, 0x07u, 0x0Eu, 0x09u, 0x1Cu, 0x1Bu, 0x12u, 0x15u,
    0x38u, 0x3Fu, 0x36u, 0x31u, 0x24u, 0x23u, 0x2Au, 0x2Du
};

uint8_t pcf_crc8_smbus(const uint8_t *data, size_t length)
{
    uint32_t crc = 0u;

    for (size_t i = 0u; i < length; i++) {
        crc ^= data[i];
        crc = ((crc << 4) & 0xFFu) ^ crc8_07_table[crc >> 4];
        crc = ((crc << 4) & 0xFFu) ^ crc8_07_table[crc >> 4];
    }

    return (uint8_t)crc;
}

#endif

#ifndef PCF_NO_CRC8_XOR

uint8_t pcf_crc8_xor(const uint8_t *data, size_t length)
{
    uint32_t result = 0u;

    for (size_t i = 0u; i < length; i++) {
        result ^= data[i];
    }

    return (uint8_t)result;
}

#endif

#if !defined(PCF_NO_CRC8_SUM) || !defined(PCF_NO_CRC8_SUM_ONES) || !defined(PCF_NO_CRC8_SUM_TWOS)

/* The next checksums are this sum, changed at the end. */
static uint32_t sum_bytes(const uint8_t *data, size_t length)
{
    uint32_t sum = 0u;

    for (size_t i = 0u; i < length; i++) {
        sum += data[i];
    }

    return sum;
}

#endif

#ifndef PCF_NO_CRC8_SUM

uint8_t pcf_crc8_sum(const uint8_t *data, size_t length)
{
    return (uint8_t)(sum_bytes(data, length) & 0xFFu);
}

#endif

#ifndef PCF_NO_CRC8_SUM_ONES

uint8_t pcf_crc8_sum_ones(const uint8_t *data, size_t length)
{
    return (uint8_t)(~sum_bytes(data, length) & 0xFFu);
}

#endif

#ifndef PCF_NO_CRC8_SUM_TWOS

uint8_t pcf_crc8_sum_twos(const uint8_t *data, size_t length)
{
    return (uint8_t)((0u - sum_bytes(data, length)) & 0xFFu);
}

#endif

#ifndef PCF_NO_CRC16_MODBUS

static const uint16_t crc16_a001_table[16] = {
    0x0000u, 0xCC01u, 0xD801u, 0x1400u, 0xF001u, 0x3C00u, 0x2800u, 0xE401u,
    0xA001u, 0x6C00u, 0x7800u, 0xB401u, 0x5000u, 0x9C01u, 0x8801u, 0x4400u
};

uint16_t pcf_crc16_modbus(const uint8_t *data, size_t length)
{
    uint32_t crc = 0xFFFFu;

    for (size_t i = 0u; i < length; i++) {
        crc ^= data[i];
        crc = (crc >> 4) ^ crc16_a001_table[crc & 0xFu];
        crc = (crc >> 4) ^ crc16_a001_table[crc & 0xFu];
    }

    return (uint16_t)crc;
}

#endif

#if !defined(PCF_NO_CRC16_CCITT_FALSE) || !defined(PCF_NO_CRC16_XMODEM)

static const uint16_t crc16_1021_table[16] = {
    0x0000u, 0x1021u, 0x2042u, 0x3063u, 0x4084u, 0x50A5u, 0x60C6u, 0x70E7u,
    0x8108u, 0x9129u, 0xA14Au, 0xB16Bu, 0xC18Cu, 0xD1ADu, 0xE1CEu, 0xF1EFu
};

/* The functions with polynomial 0x1021 differ only in the initial value. */
static uint16_t crc16_1021(uint32_t initial, const uint8_t *data, size_t length)
{
    uint32_t crc = initial;

    for (size_t i = 0u; i < length; i++) {
        crc ^= (uint32_t)data[i] << 8;
        crc = ((crc << 4) & 0xFFFFu) ^ crc16_1021_table[crc >> 12];
        crc = ((crc << 4) & 0xFFFFu) ^ crc16_1021_table[crc >> 12];
    }

    return (uint16_t)crc;
}

#endif

#ifndef PCF_NO_CRC16_CCITT_FALSE

uint16_t pcf_crc16_ccitt_false(const uint8_t *data, size_t length)
{
    return crc16_1021(0xFFFFu, data, length);
}

#endif

#ifndef PCF_NO_CRC16_XMODEM

uint16_t pcf_crc16_xmodem(const uint8_t *data, size_t length)
{
    return crc16_1021(0u, data, length);
}

#endif

#ifndef PCF_NO_CRC32

static const uint32_t crc32_table[16] = {
    0x00000000u, 0x1DB71064u, 0x3B6E20C8u, 0x26D930ACu,
    0x76DC4190u, 0x6B6B51F4u, 0x4DB26158u, 0x5005713Cu,
    0xEDB88320u, 0xF00F9344u, 0xD6D6A3E8u, 0xCB61B38Cu,
    0x9B64C2B0u, 0x86D3D2D4u, 0xA00AE278u, 0xBDBDF21Cu
};

uint32_t pcf_crc32(const uint8_t *data, size_t length)
{
    uint32_t crc = 0xFFFFFFFFu;

    for (size_t i = 0u; i < length; i++) {
        crc ^= data[i];
        crc = (crc >> 4) ^ crc32_table[crc & 0xFu];
        crc = (crc >> 4) ^ crc32_table[crc & 0xFu];
    }

    return crc ^ 0xFFFFFFFFu;
}

#endif

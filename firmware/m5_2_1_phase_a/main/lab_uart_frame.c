#include "lab_uart_frame.h"

#include <string.h>

static uint32_t crc32_ieee(const uint8_t *data, size_t length)
{
    uint32_t crc = 0xffffffffU;
    for (size_t i = 0; i < length; i++) {
        crc ^= data[i];
        for (unsigned bit = 0; bit < 8U; bit++) {
            const uint32_t mask = (uint32_t)-(int32_t)(crc & 1U);
            crc = (crc >> 1U) ^ (0xedb88320U & mask);
        }
    }
    return ~crc;
}

int lab_uart_hex_value(char value)
{
    if (value >= '0' && value <= '9') return value - '0';
    if (value >= 'a' && value <= 'f') return value - 'a' + 10;
    if (value >= 'A' && value <= 'F') return value - 'A' + 10;
    return -1;
}

lab_uart_frame_result_t lab_uart_consume_byte(char *line, size_t capacity,
                                               size_t *length, bool *too_long,
                                               bool *invalid_byte, uint8_t byte,
                                               bool *line_complete)
{
    if (line == NULL || length == NULL || too_long == NULL ||
        invalid_byte == NULL || line_complete == NULL || capacity < 2U ||
        *length >= capacity) {
        return LAB_UART_FRAME_INVALID_ARGUMENT;
    }
    *line_complete = false;
    if (byte == '\n') {
        if (*too_long) return LAB_UART_FRAME_INVALID_SIZE;
        if (*invalid_byte) return LAB_UART_FRAME_INVALID_LINE;
        if (*length > 0U && line[*length - 1U] == '\r') (*length)--;
        if (*length == 0U) return LAB_UART_FRAME_INVALID_LINE;
        line[*length] = '\0';
        *line_complete = true;
        return LAB_UART_FRAME_OK;
    }
    if (byte == '\0') {
        *invalid_byte = true;
        return LAB_UART_FRAME_INCOMPLETE;
    }
    if (*length >= capacity - 1U) {
        *too_long = true;
        return LAB_UART_FRAME_INCOMPLETE;
    }
    if (!*too_long && !*invalid_byte) line[(*length)++] = (char)byte;
    return LAB_UART_FRAME_INCOMPLETE;
}

lab_uart_frame_result_t lab_uart_decode_frame(const char *line,
                                               size_t line_capacity,
                                               char *body,
                                               size_t body_capacity)
{
    if (line == NULL || body == NULL || line_capacity == 0U ||
        body_capacity == 0U) {
        return LAB_UART_FRAME_INVALID_ARGUMENT;
    }
    const size_t line_length = strnlen(line, line_capacity);
    if (line_length == line_capacity) return LAB_UART_FRAME_INVALID_SIZE;
    if (strncmp(line, "SUPA1|", 6U) != 0) {
        return LAB_UART_FRAME_INVALID_PREFIX;
    }
    const char *crc_separator = strrchr(line + 6U, '|');
    if (crc_separator == NULL || strlen(crc_separator + 1U) != 8U) {
        return LAB_UART_FRAME_INVALID_SIZE;
    }
    const size_t body_length = (size_t)(crc_separator - (line + 6U));
    if (body_length == 0U || body_length >= body_capacity) {
        return LAB_UART_FRAME_INVALID_SIZE;
    }
    uint32_t supplied_crc = 0U;
    for (size_t i = 0; i < 8U; i++) {
        const int digit = lab_uart_hex_value(crc_separator[1U + i]);
        if (digit < 0) return LAB_UART_FRAME_INVALID_CRC_SYNTAX;
        supplied_crc = (supplied_crc << 4U) | (uint32_t)digit;
    }
    if (crc32_ieee((const uint8_t *)(line + 6U), body_length) != supplied_crc) {
        return LAB_UART_FRAME_INVALID_CRC;
    }
    memcpy(body, line + 6U, body_length);
    body[body_length] = '\0';
    return LAB_UART_FRAME_OK;
}

bool lab_uart_is_registry_device_id(const char *value)
{
    if (value == NULL || strlen(value) != 36U || value[14] != '4' ||
        (value[19] != '8' && value[19] != '9' && value[19] != 'a' &&
         value[19] != 'b')) {
        return false;
    }
    for (size_t i = 0; i < 36U; i++) {
        if (i == 8U || i == 13U || i == 18U || i == 23U) {
            if (value[i] != '-') return false;
        } else if (!((value[i] >= '0' && value[i] <= '9') ||
                     (value[i] >= 'a' && value[i] <= 'f'))) {
            return false;
        }
    }
    return true;
}

lab_uart_frame_result_t lab_uart_parse_device_identity(const char *body,
                                                        char *device_id,
                                                        size_t device_id_capacity)
{
    if (body == NULL || device_id == NULL ||
        device_id_capacity < LAB_UART_DEVICE_ID_SIZE) {
        return LAB_UART_FRAME_INVALID_ARGUMENT;
    }
    if (device_id[0] != '\0') return LAB_UART_FRAME_DUPLICATE_IDENTITY;
    if (strncmp(body, "DEVICE|", 7U) != 0) {
        return LAB_UART_FRAME_INVALID_DEVICE_ID;
    }
    const char *candidate = body + 7U;
    if (!lab_uart_is_registry_device_id(candidate)) {
        return LAB_UART_FRAME_INVALID_DEVICE_ID;
    }
    memcpy(device_id, candidate, LAB_UART_DEVICE_ID_SIZE);
    return LAB_UART_FRAME_OK;
}

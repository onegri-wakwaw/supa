#ifndef SUPA_LAB_UART_FRAME_H
#define SUPA_LAB_UART_FRAME_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define LAB_UART_LINE_SIZE 4096U
#define LAB_UART_DEVICE_ID_SIZE 37U

typedef enum {
    LAB_UART_FRAME_OK = 0,
    LAB_UART_FRAME_INVALID_ARGUMENT,
    LAB_UART_FRAME_INVALID_SIZE,
    LAB_UART_FRAME_INVALID_CRC,
    LAB_UART_FRAME_INCOMPLETE,
    LAB_UART_FRAME_INVALID_LINE,
    LAB_UART_FRAME_INVALID_PREFIX,
    LAB_UART_FRAME_INVALID_CRC_SYNTAX,
    LAB_UART_FRAME_INVALID_DEVICE_ID,
    LAB_UART_FRAME_DUPLICATE_IDENTITY,
} lab_uart_frame_result_t;

/* Consume one byte using the same bounded line rules as the firmware reader. */
lab_uart_frame_result_t lab_uart_consume_byte(char *line, size_t capacity,
                                               size_t *length, bool *too_long,
                                               bool *invalid_byte, uint8_t byte,
                                               bool *line_complete);

/* Decode one NUL-terminated SUPA1 frame line, excluding its LF terminator. */
lab_uart_frame_result_t lab_uart_decode_frame(const char *line,
                                               size_t line_capacity,
                                               char *body,
                                               size_t body_capacity);

/* Registry device IDs are canonical lowercase UUID version 4 values. */
bool lab_uart_is_registry_device_id(const char *value);

/* Parse DEVICE|<UUID>; rejects an already-populated destination. */
lab_uart_frame_result_t lab_uart_parse_device_identity(const char *body,
                                                        char *device_id,
                                                        size_t device_id_capacity);

/* Shared ASCII hex conversion used by the Lab-safe firmware parsers. */
int lab_uart_hex_value(char value);

#endif

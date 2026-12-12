#include "lab_a3_protocol.h"

#include <string.h>

static bool is_lower_hex(char c)
{
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
}

static bool is_uuid_v4(const char *value, size_t length)
{
    if (value == NULL || length != 36U || value[14] != '4' ||
        (value[19] != '8' && value[19] != '9' && value[19] != 'a' &&
         value[19] != 'b')) {
        return false;
    }
    for (size_t i = 0; i < 36U; i++) {
        if (i == 8U || i == 13U || i == 18U || i == 23U) {
            if (value[i] != '-') return false;
        } else if (!is_lower_hex(value[i])) {
            return false;
        }
    }
    return true;
}

static bool is_base64(const char *value, size_t length)
{
    if (value == NULL || length < 4U || length > LAB_A3_MAX_CERTIFICATE_B64 ||
        (length % 4U) != 0U) {
        return false;
    }
    size_t padding = 0U;
    if (value[length - 1U] == '=') padding++;
    if (value[length - 2U] == '=') padding++;
    if (padding == 1U && value[length - 1U] != '=') return false;
    if (padding == 2U && value[length - 2U] != '=') return false;
    for (size_t i = 0; i < length - padding; i++) {
        const char c = value[i];
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
              (c >= '0' && c <= '9') || c == '+' || c == '/')) {
            return false;
        }
    }
    return true;
}

static bool is_digest_hex(const char *value, size_t length)
{
    if (value == NULL || length != 64U) return false;
    for (size_t i = 0; i < length; i++) {
        if (!is_lower_hex(value[i])) return false;
    }
    return true;
}

static bool is_host(const char *value, size_t length)
{
    if (value == NULL || length == 0U || length > LAB_A3_MAX_HOST) return false;
    for (size_t i = 0; i < length; i++) {
        const char c = value[i];
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
              (c >= '0' && c <= '9') || c == '.' || c == '-')) {
            return false;
        }
    }
    return value[0] != '-' && value[0] != '.' &&
           value[length - 1U] != '-' && value[length - 1U] != '.';
}

static bool parse_port(const char *value, size_t length, unsigned *port)
{
    if (value == NULL || port == NULL || length == 0U || length > 5U) return false;
    unsigned parsed = 0U;
    for (size_t i = 0; i < length; i++) {
        if (value[i] < '0' || value[i] > '9') return false;
        parsed = (parsed * 10U) + (unsigned)(value[i] - '0');
    }
    if (parsed == 0U || parsed > 65535U) return false;
    *port = parsed;
    return true;
}

static bool next_field(const char **cursor, size_t *remaining,
                       const char **field, size_t *field_length)
{
    if (cursor == NULL || remaining == NULL || *remaining == 0U) return false;
    const char *start = *cursor;
    const char *separator = memchr(start, '|', *remaining);
    if (separator == NULL) {
        *field = start;
        *field_length = *remaining;
        *cursor += *remaining;
        *remaining = 0U;
        return true;
    }
    *field = start;
    *field_length = (size_t)(separator - start);
    const size_t consumed = *field_length + 1U;
    *cursor += consumed;
    *remaining -= consumed;
    return true;
}

static bool field_equals(const char *field, size_t length, const char *literal)
{
    const size_t literal_length = strlen(literal);
    return length == literal_length && memcmp(field, literal, length) == 0;
}

static int require_no_extra(size_t remaining)
{
    return remaining == 0U ? LAB_A3_OK : LAB_A3_ERR_INVALID;
}

void lab_a3_state_init(struct lab_a3_state *state)
{
    if (state == NULL) return;
    memset(state, 0, sizeof(*state));
}

int lab_a3_accept(struct lab_a3_state *state, const char *body, size_t body_len,
                  struct lab_a3_event *event)
{
    if (state == NULL || body == NULL || event == NULL || body_len == 0U ||
        body_len >= 4096U) {
        return LAB_A3_ERR_INVALID;
    }
    if (state->failed) return LAB_A3_ERR_STATE;
    for (size_t i = 0; i < body_len; i++) {
        if ((unsigned char)body[i] < 0x20U || (unsigned char)body[i] > 0x7eU) {
            state->failed = true;
            return LAB_A3_ERR_INVALID;
        }
    }

    memset(event, 0, sizeof(*event));
    const char *cursor = body;
    size_t remaining = body_len;
    const char *command = NULL;
    size_t command_length = 0U;
    if (!next_field(&cursor, &remaining, &command, &command_length)) {
        state->failed = true;
        return LAB_A3_ERR_INVALID;
    }

    int result = LAB_A3_ERR_INVALID;

    if (state->committed) {
        state->failed = true;
        return LAB_A3_ERR_STATE;
    }

    if (field_equals(command, command_length, "END")) {
        const char *digest = NULL;
        size_t digest_length = 0U;
        if (!next_field(&cursor, &remaining, &digest, &digest_length) ||
            require_no_extra(remaining) != LAB_A3_OK ||
            !is_digest_hex(digest, digest_length)) {
            state->failed = true;
            return LAB_A3_ERR_INVALID;
        }
        event->type = LAB_A3_EVENT_END;
        event->value = digest;
        event->value_len = digest_length;
        return LAB_A3_OK;
    }

    if (field_equals(command, command_length, "CERT")) {
        const char *label = NULL;
        const char *material = NULL;
        size_t label_length = 0U;
        size_t material_length = 0U;
        if (!next_field(&cursor, &remaining, &label, &label_length) ||
            !next_field(&cursor, &remaining, &material, &material_length) ||
            require_no_extra(remaining) != LAB_A3_OK ||
            !is_base64(material, material_length)) {
            state->failed = true;
            return LAB_A3_ERR_INVALID;
        }
        if (field_equals(label, label_length, "LEAF")) {
            if (state->leaf) return LAB_A3_ERR_DUPLICATE;
            if (state->chain_count != 0U || state->root || state->broker_ca) {
                return LAB_A3_ERR_ORDER;
            }
            state->leaf = true;
            event->type = LAB_A3_EVENT_CERT_LEAF;
        } else if (field_equals(label, label_length, "CHAIN")) {
            if (!state->leaf) return LAB_A3_ERR_ORDER;
            if (state->root || state->broker_ca) return LAB_A3_ERR_ORDER;
            if (state->chain_count >= LAB_A3_MAX_CHAIN_CERTIFICATES) {
                return LAB_A3_ERR_BOUNDS;
            }
            state->chain_count++;
            event->type = LAB_A3_EVENT_CERT_CHAIN;
        } else if (field_equals(label, label_length, "ROOT")) {
            if (!state->leaf) return LAB_A3_ERR_ORDER;
            if (state->root) return LAB_A3_ERR_DUPLICATE;
            if (state->broker_ca) return LAB_A3_ERR_ORDER;
            state->root = true;
            event->type = LAB_A3_EVENT_CERT_ROOT;
        } else if (field_equals(label, label_length, "BROKER")) {
            if (!state->root) return LAB_A3_ERR_ORDER;
            if (state->broker_ca) return LAB_A3_ERR_DUPLICATE;
            state->broker_ca = true;
            event->type = LAB_A3_EVENT_CERT_BROKER_CA;
        } else {
            state->failed = true;
            return LAB_A3_ERR_INVALID;
        }
        event->value = material;
        event->value_len = material_length;
        return LAB_A3_OK;
    }

    if (field_equals(command, command_length, "BROKER")) {
        const char *host = NULL;
        const char *port_text = NULL;
        const char *server_name = NULL;
        size_t host_length = 0U;
        size_t port_length = 0U;
        size_t server_length = 0U;
        if (!next_field(&cursor, &remaining, &host, &host_length) ||
            !next_field(&cursor, &remaining, &port_text, &port_length) ||
            !next_field(&cursor, &remaining, &server_name, &server_length) ||
            require_no_extra(remaining) != LAB_A3_OK ||
            !is_host(host, host_length) ||
            !is_host(server_name, server_length) ||
            !parse_port(port_text, port_length, &event->port)) {
            state->failed = true;
            return LAB_A3_ERR_INVALID;
        }
        if (!state->broker_ca) return LAB_A3_ERR_ORDER;
        if (state->broker) return LAB_A3_ERR_DUPLICATE;
        state->broker = true;
        event->type = LAB_A3_EVENT_BROKER;
        event->host = host;
        event->host_len = host_length;
        event->server_name = server_name;
        event->server_name_len = server_length;
        return LAB_A3_OK;
    }

    if (field_equals(command, command_length, "TOPICS")) {
        const char *tenant = NULL;
        const char *peer = NULL;
        const char *other_tenant = NULL;
        size_t tenant_length = 0U;
        size_t peer_length = 0U;
        size_t other_length = 0U;
        if (!next_field(&cursor, &remaining, &tenant, &tenant_length) ||
            !next_field(&cursor, &remaining, &peer, &peer_length) ||
            !next_field(&cursor, &remaining, &other_tenant, &other_length) ||
            require_no_extra(remaining) != LAB_A3_OK ||
            !is_uuid_v4(tenant, tenant_length) ||
            !is_uuid_v4(peer, peer_length) ||
            !is_uuid_v4(other_tenant, other_length) ||
            tenant_length > LAB_A3_MAX_TOPIC_IDENTITY ||
            peer_length > LAB_A3_MAX_TOPIC_IDENTITY ||
            other_length > LAB_A3_MAX_TOPIC_IDENTITY) {
            state->failed = true;
            return LAB_A3_ERR_INVALID;
        }
        if (!state->broker) return LAB_A3_ERR_ORDER;
        if (state->topics) return LAB_A3_ERR_DUPLICATE;
        state->topics = true;
        event->type = LAB_A3_EVENT_TOPICS;
        event->tenant_id = tenant;
        event->peer_device_id = peer;
        event->other_tenant_id = other_tenant;
        return LAB_A3_OK;
    }

    if (field_equals(command, command_length, "COMMIT")) {
        const char *digest = NULL;
        size_t digest_length = 0U;
        if (!next_field(&cursor, &remaining, &digest, &digest_length) ||
            require_no_extra(remaining) != LAB_A3_OK ||
            !is_digest_hex(digest, digest_length)) {
            state->failed = true;
            return LAB_A3_ERR_INVALID;
        }
        if (!state->leaf || !state->root || !state->broker_ca ||
            !state->broker || !state->topics) {
            return LAB_A3_ERR_ORDER;
        }
        state->committed = true;
        event->type = LAB_A3_EVENT_COMMIT;
        event->value = digest;
        event->value_len = digest_length;
        return LAB_A3_OK;
    }

    state->failed = true;
    return result;
}

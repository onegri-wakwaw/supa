/*
 * Pure, bounded state machine for the A3 live certificate session.
 *
 * This module deliberately has no ESP-IDF or mbedTLS dependency so the exact
 * frame ordering, duplicate, and size rules can be compiled and exercised by a
 * host test. Certificate decoding, chain validation, key matching, and MQTT
 * remain in app_main_lab_safe.c and only run after this state machine accepts
 * the corresponding public frame.
 */
#ifndef LAB_A3_PROTOCOL_H
#define LAB_A3_PROTOCOL_H

#include <stdbool.h>
#include <stddef.h>

#define LAB_A3_MAX_CERTIFICATE_B64 1536U
#define LAB_A3_MAX_CHAIN_CERTIFICATES 2U
#define LAB_A3_MAX_HOST 63U
#define LAB_A3_MAX_SERVER_NAME 63U
#define LAB_A3_MAX_TOPIC_IDENTITY 36U

enum lab_a3_event_type {
    LAB_A3_EVENT_NONE = 0,
    LAB_A3_EVENT_CERT_LEAF,
    LAB_A3_EVENT_CERT_CHAIN,
    LAB_A3_EVENT_CERT_ROOT,
    LAB_A3_EVENT_CERT_BROKER_CA,
    LAB_A3_EVENT_BROKER,
    LAB_A3_EVENT_TOPICS,
    LAB_A3_EVENT_COMMIT,
    LAB_A3_EVENT_END,
};

enum lab_a3_error {
    LAB_A3_OK = 0,
    LAB_A3_ERR_INVALID = -1,
    LAB_A3_ERR_ORDER = -2,
    LAB_A3_ERR_DUPLICATE = -3,
    LAB_A3_ERR_BOUNDS = -4,
    LAB_A3_ERR_STATE = -5,
};

struct lab_a3_state {
    bool failed;
    bool leaf;
    bool root;
    bool broker_ca;
    bool broker;
    bool topics;
    bool committed;
    unsigned chain_count;
};

struct lab_a3_event {
    enum lab_a3_event_type type;
    const char *value;
    size_t value_len;
    /* BROKER fields. */
    const char *host;
    size_t host_len;
    unsigned port;
    const char *server_name;
    size_t server_name_len;
    /* TOPICS fields. */
    const char *tenant_id;
    const char *peer_device_id;
    const char *other_tenant_id;
};

/* Reset to the post-CSR state. */
void lab_a3_state_init(struct lab_a3_state *state);

/*
 * Consume one decoded SUPA1 frame body (without the SUPA1| wrapper or CRC).
 * Returns LAB_A3_OK and populates event on success, or a negative lab_a3_error.
 * Once a call fails the state is failed and all later calls return
 * LAB_A3_ERR_STATE.
 */
int lab_a3_accept(struct lab_a3_state *state, const char *body, size_t body_len,
                  struct lab_a3_event *event);

#endif /* LAB_A3_PROTOCOL_H */

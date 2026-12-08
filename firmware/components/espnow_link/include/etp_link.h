#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#define ETP_LINK_VERSION 1
#define ETP_LINK_MAX_PAYLOAD 64
#define ETP_LINK_MAX_PACKET 112
#define ETP_LINK_MAX_PEERS 8
#define ETP_LINK_MAX_RETIRED_BOOTS 4
#define ETP_LINK_MAX_AGE_US 5000000ULL
#define ETP_LINK_CAP_RAW_TOUCH 1U
#define ETP_LINK_CAP_LED_STIMULUS 2U
#define ETP_LINK_CAP_GPIO_PROBE 4U
#define ETP_LINK_CAP_IMU 8U
#define ETP_LINK_CAP_POSE 16U
#define ETP_LINK_CAP_RADIO_QUIET 32U
typedef enum { ETP_MSG_HELLO=1, ETP_MSG_ANNOUNCE=2, ETP_MSG_ACK=3,
               ETP_MSG_OBSERVATION=4, ETP_MSG_STATUS=5 } etp_message_kind_t;
typedef enum { ETP_EVIDENCE_MEASURED=0, ETP_EVIDENCE_DERIVED=1,
               ETP_EVIDENCE_SIMULATED=2, ETP_EVIDENCE_HYPOTHESIS=3 } etp_link_evidence_t;
typedef struct {
    uint8_t kind;
    uint8_t evidence;
    uint64_t sender_id;
    uint64_t boot_id;
    uint32_t seq;
    uint32_t capabilities;
    uint64_t sender_t_us;
    uint16_t payload_len;
    uint8_t payload[ETP_LINK_MAX_PAYLOAD];
} etp_link_message_t;
typedef enum { ETP_LINK_OK=0, ETP_LINK_MALFORMED, ETP_LINK_IDENTITY_MISMATCH,
               ETP_LINK_HELLO_REQUIRED, ETP_LINK_CAPACITY, ETP_LINK_DUPLICATE,
               ETP_LINK_OUT_OF_ORDER, ETP_LINK_CLOCK_REGRESSED, ETP_LINK_RETIRED_BOOT,
               ETP_LINK_BOOT_HISTORY_FULL, ETP_LINK_EVIDENCE_CHANGED,
               ETP_LINK_CAPABILITIES_CHANGED } etp_link_result_t;
/* Allocation-free canonical codec. CRC32 detects corruption, not authenticity. */
etp_link_result_t etp_link_encode(const etp_link_message_t *message,
                                  uint8_t *output, size_t capacity, size_t *length);
etp_link_result_t etp_link_decode(const uint8_t *input, size_t length, etp_link_message_t *message);
bool etp_link_make_hello(etp_link_message_t *message, const char *label, uint8_t role, uint8_t verification);
uint64_t etp_link_mac_id(const uint8_t mac[6]);
typedef struct {
    bool used;
    uint64_t sender_id;
    uint64_t boot_id;
    uint64_t retired_boots[ETP_LINK_MAX_RETIRED_BOOTS];
    uint8_t retired_count;
    uint32_t seq;
    uint32_t capabilities;
    uint64_t sender_t_us;
    uint64_t last_rx_us;
    uint32_t lost;
    uint32_t duplicates;
    uint32_t reordered;
    uint8_t reboots;
    uint8_t evidence;
    int8_t rssi;
    char label[16];
} etp_link_peer_t;
typedef struct {
    etp_link_peer_t peers[ETP_LINK_MAX_PEERS];
    uint64_t now_us;
    uint32_t rejected;
} etp_link_peers_t;
void etp_link_peers_init(etp_link_peers_t *peers);
etp_link_result_t etp_link_receive(etp_link_peers_t *peers, const uint8_t *packet,
                                   size_t length, const uint8_t mac[6], uint64_t now_us,
                                   int8_t rssi, etp_link_message_t *message, uint32_t *loss);
bool etp_link_peer_stale(const etp_link_peer_t *peer, uint64_t now_us);

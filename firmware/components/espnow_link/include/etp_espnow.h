#pragma once
#include "etp_link.h"
#include "esp_err.h"
typedef struct {
    bool operator_acknowledged;
    bool actual_board_verified;
    const char *physical_board_id;
    uint8_t channel;       /* Explicit 1..11, no scanning or channel hopping. */
    uint32_t duration_ms;  /* 1..60000. Operator heartbeat additionally required. */
} etp_espnow_config_t;
typedef struct {
    uint8_t mac[6];
    int8_t rssi;
    uint64_t received_us;
    uint16_t length;
    uint8_t packet[ETP_LINK_MAX_PACKET];
    etp_link_result_t result;
    uint32_t missing_packets;
    etp_link_message_t message;
} etp_espnow_record_t;
typedef struct {
    bool running;
    bool quiet_confirmed;
    bool expired;
    bool tx_pending;
    uint32_t queue_dropped;
    uint32_t malformed_dropped;
    uint32_t tx_success;
    uint32_t tx_failed;
    esp_err_t last_error;
} etp_espnow_stats_t;
/* Single application owner. Linking/default boot never initializes Wi-Fi.
 * Explicit actual-board verification and current owner authorization required. */
esp_err_t etp_espnow_start(const etp_espnow_config_t *config);
esp_err_t etp_espnow_stop(void);
/* Required within each 2-second lease; cannot extend hard run duration. */
esp_err_t etp_espnow_operator_heartbeat(void);
esp_err_t etp_espnow_set_quiet(bool quiet);
/* One in-flight send; <=20/sec; explicit destination, no auto fan-out/retry/probe. */
esp_err_t etp_espnow_send(const uint8_t destination[6], const etp_link_message_t *message);
bool etp_espnow_poll(etp_espnow_record_t *record);
void etp_espnow_stats(etp_espnow_stats_t *stats);

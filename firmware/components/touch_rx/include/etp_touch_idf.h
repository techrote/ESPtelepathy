#pragma once
#include "etp_experiment.h"
#include "etp_touch.h"
#include "driver/touch_sens.h"
#include "freertos/FreeRTOS.h"
#ifdef __cplusplus
extern "C" {
#endif
/* Zero-initialize before open. One controller and <=7 channels are allocated at
 * open, released at close. No scan-loop allocation or continuous scan. */
typedef struct {
    touch_sensor_handle_t controller;
    touch_channel_handle_t channel[ETP_TOUCH_MAX_CHANNELS];
    uint8_t channel_id[ETP_TOUCH_MAX_CHANNELS];
    size_t channel_count;
    etp_touch_config_t config;
    uint32_t scan_index;
    int last_driver_error;
    bool enabled;
    bool opened;
    bool proximity_configured;
    uint16_t proximity_ready_mask;
    uint16_t hardware_timeout_mask;
    portMUX_TYPE proximity_lock;
} etp_touch_idf_t;
etp_hw_status_t etp_touch_idf_open(etp_touch_idf_t *receiver,
                                 const etp_board_profile_t *profile,
                                 const etp_touch_config_t *config,
                                 etp_experiment_guard_t *guard);
etp_hw_status_t etp_touch_idf_scan(etp_touch_idf_t *receiver,
                                 etp_experiment_guard_t *guard,
                                 uint64_t scheduled_us,
                                 etp_touch_sample_t *samples, size_t capacity, size_t *count);
void etp_touch_idf_close(etp_touch_idf_t *receiver);
#ifdef __cplusplus
}
#endif

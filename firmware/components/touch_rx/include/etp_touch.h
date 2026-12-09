#pragma once
#include "etp_board.h"
#ifdef __cplusplus
extern "C" {
#endif
#define ETP_TOUCH_MAX_CHANNELS 7
#define ETP_TOUCH_HW_MEASUREMENT_TIMEOUT_US 20000U
#define ETP_TOUCH_RAW_AVAILABLE 1U
#define ETP_TOUCH_SMOOTH_AVAILABLE 2U
#define ETP_TOUCH_BENCHMARK_AVAILABLE 4U
#define ETP_TOUCH_PROXIMITY_AVAILABLE 8U
typedef struct {
    uint16_t channel_mask;       /* Bits1..7; channel equals GPIO on ESP32-S3. */
    uint16_t proximity_mask;     /* Subset of channel_mask, at most 3 channels. */
    uint32_t sample_period_us;   /* Application period; default1s for bounded NDJSON UART. */
    uint32_t charge_times;       /* IDF v6.1 V2 charge count,32..4096. */
    uint32_t meas_interval_us;   /* Hardware FSM interval; oneshot also has RTOS polling. */
    uint16_t timeout_ms;         /* Whole oneshot timeout,1..100ms; default100ms. */
    uint8_t charge_speed;        /* Explicit IDF speed1..7. */
    uint8_t proximity_scans;     /*1..16 if enabled; zero otherwise. */
    uint8_t warmup_scans;        /* First3..32 scans retained as invalid. */
    bool filter_enabled;
    bool denoise_enabled;
} etp_touch_config_t;
typedef enum {
    ETP_TOUCH_VALID = 0, ETP_TOUCH_WARMUP, ETP_TOUCH_READ_FAILED,
    ETP_TOUCH_SCAN_TIMEOUT, ETP_TOUCH_LATE, ETP_TOUCH_ABORTED,
    ETP_TOUCH_MEASUREMENT_TIMEOUT
} etp_touch_reason_t;
typedef struct {
    uint8_t channel;
    uint8_t gpio;
    uint8_t available;           /* Absent modes must serialize as null. */
    uint32_t raw;
    uint32_t smooth;
    uint32_t benchmark;
    uint32_t proximity;
    bool valid;
    etp_touch_reason_t reason;
    uint32_t scan_index;
    uint64_t scheduled_us;
    uint64_t scan_start_us;
    uint64_t scan_end_us;
    bool denoise_enabled;
    bool filter_enabled;
    uint16_t hardware_timeout_mask; /* Channels timing out in this whole-scan window. */
    int driver_error;
} etp_touch_sample_t;
void etp_touch_default_config(etp_touch_config_t *config);
etp_hw_status_t etp_touch_validate(const etp_board_profile_t *profile,
                                const etp_touch_config_t *config);
size_t etp_touch_channel_count(uint16_t mask);
const char *etp_touch_reason_name(etp_touch_reason_t reason);
void etp_touch_sample_begin(etp_touch_sample_t *sample, uint8_t channel,
                           const etp_touch_config_t *config, uint32_t scan_index,
                           uint64_t scheduled_us, uint64_t scan_start_us);
void etp_touch_sample_finish(etp_touch_sample_t *sample, const etp_touch_config_t *config,
                            uint64_t scan_end_us, etp_hw_status_t scan_status);
#ifdef __cplusplus
}
#endif

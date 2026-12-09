#include "etp_touch.h"
#include <string.h>
size_t etp_touch_channel_count(uint16_t mask)
{
    size_t count = 0;
    while (mask != 0) { count += mask & 1U; mask >>= 1; }
    return count;
}
void etp_touch_default_config(etp_touch_config_t *config)
{
    if (config == NULL) return;
    *config = (etp_touch_config_t){
        .channel_mask = 0xfe, .sample_period_us = 1000000, .charge_times = 128,
        .meas_interval_us = 32, .timeout_ms = 100, .charge_speed = 3, .warmup_scans = 3
    };
}
etp_hw_status_t etp_touch_validate(const etp_board_profile_t *profile,
                                const etp_touch_config_t *config)
{
    if (config == NULL || config->channel_mask == 0 ||
        (config->channel_mask & ~UINT16_C(0xfe)) != 0 ||
        (config->proximity_mask & ~config->channel_mask) != 0 ||
        etp_touch_channel_count(config->proximity_mask) > 3) return ETP_HW_INVALID_ARGUMENT;
    if (config->sample_period_us < 10000 || config->sample_period_us > 1000000 ||
        config->charge_times < 32 || config->charge_times > 4096 ||
        config->meas_interval_us < 32 || config->meas_interval_us > 1000 ||
        config->timeout_ms == 0 || config->timeout_ms > 100 ||
        config->charge_speed < 1 || config->charge_speed > 7 ||
        config->warmup_scans < 3 || config->warmup_scans > 32 ||
        (config->proximity_mask == 0 && config->proximity_scans != 0) ||
        (config->proximity_mask != 0 &&
         (config->proximity_scans == 0 || config->proximity_scans > 16))) return ETP_HW_LIMIT;
    etp_pin_claims_t claims = {.touch_mask = config->channel_mask};
    return etp_board_validate_claims(profile, &claims);
}
void etp_touch_sample_begin(etp_touch_sample_t *sample, uint8_t channel,
                           const etp_touch_config_t *config, uint32_t scan_index,
                           uint64_t scheduled_us, uint64_t scan_start_us)
{
    if (sample == NULL || config == NULL) return;
    memset(sample, 0, sizeof(*sample));
    sample->channel = sample->gpio = channel;
    sample->scan_index = scan_index;
    sample->scheduled_us = scheduled_us;
    sample->scan_start_us = scan_start_us;
    sample->filter_enabled = config->filter_enabled;
    sample->denoise_enabled = config->denoise_enabled;
    sample->reason = ETP_TOUCH_READ_FAILED;
}
void etp_touch_sample_finish(etp_touch_sample_t *sample, const etp_touch_config_t *config,
                            uint64_t scan_end_us, etp_hw_status_t scan_status)
{
    if (sample == NULL || config == NULL) return;
    sample->scan_end_us = scan_end_us;
    sample->valid = false;
    if (sample->hardware_timeout_mask != 0) sample->reason = ETP_TOUCH_MEASUREMENT_TIMEOUT;
    else if (scan_status == ETP_HW_ABORTED || scan_status == ETP_HW_NOT_ARMED)
        sample->reason = ETP_TOUCH_ABORTED;
    else if (scan_status == ETP_HW_TIMEOUT) sample->reason = ETP_TOUCH_SCAN_TIMEOUT;
    else if (scan_status != ETP_HW_OK || sample->driver_error != 0 ||
               (sample->available & ETP_TOUCH_RAW_AVAILABLE) == 0 ||
               scan_end_us < sample->scan_start_us) sample->reason = ETP_TOUCH_READ_FAILED;
    else if (sample->scan_index < config->warmup_scans) sample->reason = ETP_TOUCH_WARMUP;
    else if (sample->scan_start_us < sample->scheduled_us ||
               sample->scan_start_us - sample->scheduled_us >= config->sample_period_us)
        sample->reason = ETP_TOUCH_LATE;
    else { sample->reason = ETP_TOUCH_VALID; sample->valid = true; }
}
const char *etp_touch_reason_name(etp_touch_reason_t reason)
{
    static const char *const names[] = {
        "ok", "warmup", "read_failed", "scan_timeout", "late", "aborted",
        "measurement_timeout"
    };
    return (unsigned)reason < sizeof(names) / sizeof(names[0]) ? names[reason] : "invalid_reason";
}

#include "etp_touch_idf.h"
#include "esp_timer.h"
#include <string.h>
static bool on_measurement_timeout(touch_sensor_handle_t controller,
                                   const touch_timeout_event_data_t *event, void *user)
{
    (void)controller;
    etp_touch_idf_t *receiver = user;
    if (event->chan_id >= 1 && event->chan_id <= ETP_TOUCH_MAX_CHANNELS) {
        portENTER_CRITICAL_ISR(&receiver->proximity_lock);
        receiver->hardware_timeout_mask |= (uint16_t)(1U << event->chan_id);
        portEXIT_CRITICAL_ISR(&receiver->proximity_lock);
    }
    return false;
}
static bool on_proximity_done(touch_sensor_handle_t controller,
                              const touch_prox_done_event_data_t *event, void *user)
{
    (void)controller;
    etp_touch_idf_t *receiver = user;
    if (event->chan_id >= 1 && event->chan_id <= ETP_TOUCH_MAX_CHANNELS) {
        portENTER_CRITICAL_ISR(&receiver->proximity_lock);
        receiver->proximity_ready_mask |= (uint16_t)(1U << event->chan_id);
        portEXIT_CRITICAL_ISR(&receiver->proximity_lock);
    }
    return false;
}
void etp_touch_idf_close(etp_touch_idf_t *receiver)
{
    if (receiver == NULL) return;
    if (receiver->enabled && receiver->controller != NULL)
        (void)touch_sensor_disable(receiver->controller);
    receiver->enabled = false;
    if (receiver->controller != NULL && receiver->proximity_configured)
        (void)touch_sensor_config_proximity_sensing(receiver->controller, NULL);
    receiver->proximity_configured = false;
    for (size_t i = 0; i < ETP_TOUCH_MAX_CHANNELS; ++i) {
        if (receiver->channel[i] != NULL) {
            (void)touch_sensor_del_channel(receiver->channel[i]);
            receiver->channel[i] = NULL;
        }
    }
    if (receiver->controller != NULL) {
        (void)touch_sensor_del_controller(receiver->controller);
        receiver->controller = NULL;
    }
    receiver->channel_count = 0;
    receiver->opened = false;
}
etp_hw_status_t etp_touch_idf_open(etp_touch_idf_t *receiver,
                                 const etp_board_profile_t *profile,
                                 const etp_touch_config_t *config,
                                 etp_experiment_guard_t *guard)
{
    if (receiver == NULL || receiver->controller != NULL) return ETP_HW_INVALID_ARGUMENT;
    etp_hw_status_t status = etp_touch_validate(profile, config);
    if (status != ETP_HW_OK) return status;
    status = etp_experiment_poll(guard, (uint64_t)esp_timer_get_time());
    if (status != ETP_HW_OK) return status;
    if ((config->channel_mask & ~guard->allowed.touch_mask) != 0) return ETP_HW_NOT_ARMED;
    memset(receiver, 0, sizeof(*receiver));
    receiver->proximity_lock = (portMUX_TYPE)portMUX_INITIALIZER_UNLOCKED;
    receiver->config = *config;
    touch_sensor_sample_config_t sample_cfg = TOUCH_SENSOR_V2_DEFAULT_SAMPLE_CONFIG(
        config->charge_times, TOUCH_VOLT_LIM_L_0V5, TOUCH_VOLT_LIM_H_2V2);
    touch_sensor_config_t sensor_cfg = TOUCH_SENSOR_DEFAULT_BASIC_CONFIG(1, &sample_cfg);
    sensor_cfg.meas_interval_us = (float)config->meas_interval_us;
    sensor_cfg.max_meas_time_us = ETP_TOUCH_HW_MEASUREMENT_TIMEOUT_US;
    esp_err_t error = touch_sensor_new_controller(&sensor_cfg, &receiver->controller);
    if (error != ESP_OK) goto fail;
    const touch_channel_config_t channel_cfg = {
        .active_thresh = {1000000},
        .charge_speed = (touch_charge_speed_t)config->charge_speed,
        .init_charge_volt = TOUCH_INIT_CHARGE_VOLT_LOW
    };
    for (unsigned channel = 1; channel <= ETP_TOUCH_MAX_CHANNELS; ++channel) {
        if ((config->channel_mask & (1U << channel)) == 0) continue;
        size_t index = receiver->channel_count;
        error = touch_sensor_new_channel(receiver->controller, (int)channel, &channel_cfg,
                                          &receiver->channel[index]);
        if (error != ESP_OK) goto fail;
        receiver->channel_id[index] = (uint8_t)channel;
        ++receiver->channel_count;
    }
    touch_sensor_filter_config_t filter_cfg = TOUCH_SENSOR_DEFAULT_FILTER_CONFIG();
    error = touch_sensor_config_filter(receiver->controller, config->filter_enabled ? &filter_cfg : NULL);
    if (error != ESP_OK) goto fail;
    if (config->denoise_enabled) {
        const touch_denoise_chan_config_t denoise_cfg = {
            .charge_speed = TOUCH_CHARGE_SPEED_3, .init_charge_volt = TOUCH_INIT_CHARGE_VOLT_LOW,
            .ref_cap = TOUCH_DENOISE_CHAN_CAP_10PF, .resolution = TOUCH_DENOISE_CHAN_RESOLUTION_BIT4
        };
        error = touch_sensor_config_denoise_channel(receiver->controller, &denoise_cfg);
        if (error != ESP_OK) goto fail;
    }
    if (config->proximity_mask != 0) {
        touch_proximity_config_t proximity_cfg = {.scan_times = config->proximity_scans};
        size_t index = 0;
        for (size_t i = 0; i < receiver->channel_count; ++i)
            if ((config->proximity_mask & (1U << receiver->channel_id[i])) != 0)
                proximity_cfg.proximity_chan[index++] = receiver->channel[i];
        error = touch_sensor_config_proximity_sensing(receiver->controller, &proximity_cfg);
        if (error != ESP_OK) goto fail;
        receiver->proximity_configured = true;
    }
    /* IDF v6.1 can return ESP_OK after a per-channel hardware timeout. The
     * timeout callback is required even when proximity sensing is disabled. */
    const touch_event_callbacks_t callbacks = {
        .on_timeout = on_measurement_timeout,
        .on_proximity_meas_done = config->proximity_mask != 0 ? on_proximity_done : NULL
    };
    error = touch_sensor_register_callbacks(receiver->controller, &callbacks, receiver);
    if (error != ESP_OK) goto fail;
    /* Setup must not let a delayed driver call outlive the operator lease. */
    status = etp_experiment_poll(guard, (uint64_t)esp_timer_get_time());
    if (status != ETP_HW_OK) {
        etp_touch_idf_close(receiver);
        return status;
    }
    error = touch_sensor_enable(receiver->controller);
    if (error != ESP_OK) goto fail;
    receiver->enabled = receiver->opened = true;
    status = etp_experiment_poll(guard, (uint64_t)esp_timer_get_time());
    if (status != ETP_HW_OK) {
        etp_touch_idf_close(receiver);
        return status;
    }
    /* Initial scans are returned and flagged warmup, not silently discarded. */
    return ETP_HW_OK;
fail:
    receiver->last_driver_error = error;
    etp_touch_idf_close(receiver);
    etp_experiment_abort(guard);
    return ETP_HW_DRIVER_ERROR;
}
static void read_mode(etp_touch_idf_t *receiver, size_t index, etp_touch_sample_t *sample,
                      touch_chan_data_type_t mode, uint8_t bit, uint32_t *value)
{
    esp_err_t error = touch_channel_read_data(receiver->channel[index], mode, value);
    if (error == ESP_OK) sample->available |= bit;
    else if (sample->driver_error == 0) sample->driver_error = error;
}
etp_hw_status_t etp_touch_idf_scan(etp_touch_idf_t *receiver,
                                 etp_experiment_guard_t *guard,
                                 uint64_t scheduled_us,
                                 etp_touch_sample_t *samples, size_t capacity, size_t *count)
{
    if (count != NULL) *count = 0;
    if (receiver == NULL || !receiver->opened || samples == NULL || count == NULL ||
        capacity < receiver->channel_count) return ETP_HW_INVALID_ARGUMENT;
    uint64_t start_us = (uint64_t)esp_timer_get_time();
    etp_hw_status_t status = etp_experiment_poll(guard, start_us);
    if (status != ETP_HW_OK) { etp_touch_idf_close(receiver); return status; }
    portENTER_CRITICAL(&receiver->proximity_lock);
    receiver->proximity_ready_mask = 0;
    receiver->hardware_timeout_mask = 0;
    portEXIT_CRITICAL(&receiver->proximity_lock);
    esp_err_t error = touch_sensor_trigger_oneshot_scanning(receiver->controller,
                                                            receiver->config.timeout_ms);
    uint64_t end_us = (uint64_t)esp_timer_get_time();
    receiver->last_driver_error = error;
    status = error == ESP_OK ? ETP_HW_OK
             : error == ESP_ERR_TIMEOUT ? ETP_HW_TIMEOUT : ETP_HW_DRIVER_ERROR;
    etp_hw_status_t guard_status = etp_experiment_poll(guard, end_us);
    if (guard_status != ETP_HW_OK) status = guard_status;
    portENTER_CRITICAL(&receiver->proximity_lock);
    uint16_t proximity_ready = receiver->proximity_ready_mask;
    uint16_t hardware_timeout = receiver->hardware_timeout_mask;
    portEXIT_CRITICAL(&receiver->proximity_lock);
    if (hardware_timeout != 0 && status == ETP_HW_OK) status = ETP_HW_TIMEOUT;
    bool read_failed = false;
    for (size_t i = 0; i < receiver->channel_count; ++i) {
        etp_touch_sample_t *sample = &samples[i];
        etp_touch_sample_begin(sample, receiver->channel_id[i], &receiver->config,
                               receiver->scan_index, scheduled_us, start_us);
        sample->driver_error = error;
        sample->hardware_timeout_mask = hardware_timeout;
        if (error == ESP_OK) {
            read_mode(receiver, i, sample, TOUCH_CHAN_DATA_TYPE_RAW,
                      ETP_TOUCH_RAW_AVAILABLE, &sample->raw);
            if (receiver->config.filter_enabled) {
                read_mode(receiver, i, sample, TOUCH_CHAN_DATA_TYPE_SMOOTH,
                          ETP_TOUCH_SMOOTH_AVAILABLE, &sample->smooth);
                /* In V2 proximity mode this register holds accumulation, not a
                 * normal filtering benchmark. Publish only fresh PROXIMITY. */
                if ((receiver->config.proximity_mask & (1U << sample->channel)) == 0)
                    read_mode(receiver, i, sample, TOUCH_CHAN_DATA_TYPE_BENCHMARK,
                              ETP_TOUCH_BENCHMARK_AVAILABLE, &sample->benchmark);
            }
            if ((proximity_ready & (1U << sample->channel)) != 0)
                read_mode(receiver, i, sample, TOUCH_CHAN_DATA_TYPE_PROXIMITY,
                          ETP_TOUCH_PROXIMITY_AVAILABLE, &sample->proximity);
        }
        if (sample->driver_error != 0) {
            read_failed = true;
            receiver->last_driver_error = sample->driver_error;
        }
        etp_touch_sample_finish(sample, &receiver->config, end_us, status);
        ++*count;
    }
    ++receiver->scan_index;
    if (read_failed && status == ETP_HW_OK) status = ETP_HW_DRIVER_ERROR;
    if (status != ETP_HW_OK) {
        etp_touch_idf_close(receiver);
        /* A driver failure cannot silently reopen under the same operator arm.
         * Preserve an already expired guard's original stop reason. */
        if (guard->armed) etp_experiment_abort(guard);
    }
    return status;
}

/* Minimal API seam for deterministic failure tests, not an ESP-IDF substitute. */
#pragma once
#include <stdbool.h>
#include <stdint.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_TIMEOUT 0x107
typedef struct fake_controller *touch_sensor_handle_t;
typedef struct fake_channel *touch_channel_handle_t;
typedef int touch_charge_speed_t;
#define TOUCH_CHARGE_SPEED_3 3
#define TOUCH_INIT_CHARGE_VOLT_LOW 0
#define TOUCH_VOLT_LIM_L_0V5 0
#define TOUCH_VOLT_LIM_H_2V2 11
#define TOUCH_DENOISE_CHAN_CAP_10PF 4
#define TOUCH_DENOISE_CHAN_RESOLUTION_BIT4 3
typedef struct { uint32_t charge_times; int low; int high; } touch_sensor_sample_config_t;
#define TOUCH_SENSOR_V2_DEFAULT_SAMPLE_CONFIG(n,l,h) {.charge_times=(n), .low=(l), .high=(h)}
typedef struct {
    uint32_t power_on_wait_us;
    float meas_interval_us;
    uint32_t max_meas_time_us;
    uint32_t sample_cfg_num;
    touch_sensor_sample_config_t *sample_cfg;
} touch_sensor_config_t;
#define TOUCH_SENSOR_DEFAULT_BASIC_CONFIG(n,p) { .power_on_wait_us=256, .meas_interval_us=32, .sample_cfg_num=(n), .sample_cfg=(p) }
typedef struct { uint32_t active_thresh[1]; touch_charge_speed_t charge_speed; int init_charge_volt; } touch_channel_config_t;
typedef struct { int enabled; } touch_sensor_filter_config_t;
#define TOUCH_SENSOR_DEFAULT_FILTER_CONFIG() { .enabled=1 }
typedef struct { int charge_speed; int init_charge_volt; int ref_cap; int resolution; } touch_denoise_chan_config_t;
typedef struct { touch_channel_handle_t proximity_chan[3]; uint32_t scan_times; } touch_proximity_config_t;
typedef struct { int chan_id; } touch_prox_done_event_data_t;
typedef struct { int chan_id; } touch_timeout_event_data_t;
typedef struct {
    bool (*on_timeout)(touch_sensor_handle_t, const touch_timeout_event_data_t *, void *);
    bool (*on_proximity_meas_done)(touch_sensor_handle_t, const touch_prox_done_event_data_t *, void *);
} touch_event_callbacks_t;
typedef enum {
    TOUCH_CHAN_DATA_TYPE_RAW, TOUCH_CHAN_DATA_TYPE_SMOOTH,
    TOUCH_CHAN_DATA_TYPE_BENCHMARK, TOUCH_CHAN_DATA_TYPE_PROXIMITY
} touch_chan_data_type_t;
esp_err_t touch_sensor_new_controller(const touch_sensor_config_t *, touch_sensor_handle_t *);
esp_err_t touch_sensor_del_controller(touch_sensor_handle_t);
esp_err_t touch_sensor_new_channel(touch_sensor_handle_t, int, const touch_channel_config_t *, touch_channel_handle_t *);
esp_err_t touch_sensor_del_channel(touch_channel_handle_t);
esp_err_t touch_sensor_config_filter(touch_sensor_handle_t, const touch_sensor_filter_config_t *);
esp_err_t touch_sensor_config_denoise_channel(touch_sensor_handle_t, const touch_denoise_chan_config_t *);
esp_err_t touch_sensor_config_proximity_sensing(touch_sensor_handle_t, const touch_proximity_config_t *);
esp_err_t touch_sensor_register_callbacks(touch_sensor_handle_t, const touch_event_callbacks_t *, void *);
esp_err_t touch_sensor_enable(touch_sensor_handle_t);
esp_err_t touch_sensor_disable(touch_sensor_handle_t);
esp_err_t touch_sensor_trigger_oneshot_scanning(touch_sensor_handle_t, int);
esp_err_t touch_channel_read_data(touch_channel_handle_t, touch_chan_data_type_t, uint32_t *);

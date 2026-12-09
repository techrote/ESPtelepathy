/* Simulated driver faults validate cleanup/availability only, never physical coupling. */
#include "etp_touch_idf.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

struct fake_controller { bool allocated, enabled; };
struct fake_channel { bool allocated; int id; };
static struct fake_controller sensor;
static struct fake_channel channels[7];
static touch_event_callbacks_t callbacks;
static void *callback_context;
static uint64_t now_us;
static unsigned calls, fail_at, delay_at, scans, proximity_scans, proximity_mask, read_modes[4];
static unsigned proximity_removals;
static bool scan_timeout, read_fail, hardware_timeout;
static int tick(void) {
    ++calls;
    if (calls == delay_at) now_us += 2000000;
    return calls == fail_at ? ESP_FAIL : ESP_OK;
}
int64_t esp_timer_get_time(void) { return (int64_t)now_us; }
esp_err_t touch_sensor_new_controller(const touch_sensor_config_t *config, touch_sensor_handle_t *out)
{
    if (tick() != ESP_OK) return ESP_FAIL;
    assert(!sensor.allocated && config->sample_cfg_num == 1 && config->sample_cfg->charge_times == 128);
    assert(config->max_meas_time_us == 20000);
    sensor.allocated = true; *out = &sensor; return ESP_OK;
}
esp_err_t touch_sensor_del_controller(touch_sensor_handle_t handle)
{
    assert(handle == &sensor && !sensor.enabled);
    for (unsigned i=0;i<7;++i) assert(!channels[i].allocated);
    sensor.allocated = false; return ESP_OK;
}
esp_err_t touch_sensor_new_channel(touch_sensor_handle_t handle, int id, const touch_channel_config_t *config, touch_channel_handle_t *out)
{
    if (tick() != ESP_OK) return ESP_FAIL;
    assert(handle == &sensor && id>=1 && id<=7 && config->charge_speed == 3);
    channels[id-1].allocated = true; channels[id-1].id = id; *out = &channels[id-1]; return ESP_OK;
}
esp_err_t touch_sensor_del_channel(touch_channel_handle_t channel)
{
    assert(!sensor.enabled && !(proximity_mask & (1U << channel->id)));
    channel->allocated = false; return ESP_OK;
}
esp_err_t touch_sensor_config_filter(touch_sensor_handle_t handle, const touch_sensor_filter_config_t *config)
{ (void)handle; (void)config; return tick(); }
esp_err_t touch_sensor_config_denoise_channel(touch_sensor_handle_t handle, const touch_denoise_chan_config_t *config)
{ (void)handle; assert(config->resolution == TOUCH_DENOISE_CHAN_RESOLUTION_BIT4); return tick(); }
esp_err_t touch_sensor_config_proximity_sensing(touch_sensor_handle_t handle, const touch_proximity_config_t *config)
{
    (void)handle;
    if (config == NULL) {
        assert(!sensor.enabled);
        proximity_mask=0; proximity_scans=0; ++proximity_removals;
        return ESP_OK;
    }
    if (tick() != ESP_OK) return ESP_FAIL;
    proximity_scans = config->scan_times;
    for (unsigned i=0;i<3;++i) if (config->proximity_chan[i]) proximity_mask |= 1U << config->proximity_chan[i]->id;
    return ESP_OK;
}
esp_err_t touch_sensor_register_callbacks(touch_sensor_handle_t handle, const touch_event_callbacks_t *cbs, void *user)
{
    (void)handle;
    if (tick() != ESP_OK) return ESP_FAIL;
    callbacks = *cbs; callback_context = user; return ESP_OK;
}
esp_err_t touch_sensor_enable(touch_sensor_handle_t handle)
{ if (tick() != ESP_OK) return ESP_FAIL; assert(handle->allocated); handle->enabled = true; return ESP_OK; }
esp_err_t touch_sensor_disable(touch_sensor_handle_t handle)
{ handle->enabled = false; return ESP_OK; }
esp_err_t touch_sensor_trigger_oneshot_scanning(touch_sensor_handle_t handle, int timeout)
{
    assert(handle->enabled && timeout == 100); ++scans; now_us += 50;
    if (scan_timeout) return ESP_ERR_TIMEOUT;
    if (hardware_timeout) {
        assert(callbacks.on_timeout != NULL);
        const touch_timeout_event_data_t event = {.chan_id=3};
        callbacks.on_timeout(handle,&event,callback_context);
        /* This is the SDK behavior under test: API success is not sample validity. */
        return ESP_OK;
    }
    if (callbacks.on_proximity_meas_done && scans % proximity_scans == 0) {
        for (int id=1;id<=7;++id) if (proximity_mask & (1U<<id)) {
            touch_prox_done_event_data_t event = {.chan_id=id};
            callbacks.on_proximity_meas_done(handle,&event,callback_context);
        }
    }
    return ESP_OK;
}
esp_err_t touch_channel_read_data(touch_channel_handle_t channel, touch_chan_data_type_t type, uint32_t *value)
{
    assert(channel->allocated && sensor.enabled && scans>0); ++read_modes[type];
    if (read_fail) return ESP_FAIL;
    *value = (uint32_t)(10000 + channel->id*100 + (int)scans + type); return ESP_OK;
}
static void reset(void)
{
    memset(&sensor,0,sizeof(sensor)); memset(channels,0,sizeof(channels));
    memset(&callbacks,0,sizeof(callbacks)); memset(read_modes,0,sizeof(read_modes));
    callback_context=NULL; calls=fail_at=delay_at=scans=proximity_scans=proximity_mask=0;
    proximity_removals=0;
    now_us=0; scan_timeout=read_fail=hardware_timeout=false;
}
static etp_board_profile_t board_fixture(void)
{
    etp_board_profile_t p; etp_board_reference(&p);
    memcpy(p.physical_board_id,"simulated-test-board",21);
    memcpy(p.hardware_id,"02:00:00:00:00:01",18);
    memset(p.verification_sha256,'a',64); p.verification_sha256[64]='\0';
    p.purchased_unit_verified=true; p.verified_gpio_mask=p.stock_touch_mask;
    return p;
}
static void arm(etp_experiment_guard_t *guard, const etp_board_profile_t *profile)
{
    etp_experiment_init(guard); etp_pin_claims_t claims={.touch_mask=0xfe};
    assert(etp_experiment_arm(guard,profile,&claims,now_us,30000000,2000000,true)==ETP_HW_OK);
}
int main(void)
{
    etp_board_profile_t profile=board_fixture(); etp_touch_config_t config;
    etp_touch_default_config(&config); config.filter_enabled=config.denoise_enabled=true;
    config.proximity_mask=0x0e; config.proximity_scans=2;
    for (unsigned failure=1;failure<=13;++failure) {
        reset(); fail_at=failure;
        etp_touch_idf_t receiver={0}; etp_experiment_guard_t guard; arm(&guard,&profile);
        assert(etp_touch_idf_open(&receiver,&profile,&config,&guard)==ETP_HW_DRIVER_ERROR);
        assert(!sensor.allocated && !sensor.enabled && !receiver.opened);
        assert(!guard.armed);
        for (unsigned i=0;i<7;++i) assert(!channels[i].allocated);
    }
    for (unsigned delay=12;delay<=13;++delay) {
        reset(); delay_at=delay;
        etp_touch_idf_t receiver={0}; etp_experiment_guard_t guard; arm(&guard,&profile);
        assert(etp_touch_idf_open(&receiver,&profile,&config,&guard)==ETP_HW_TIMEOUT);
        assert(calls==delay && !guard.armed && !sensor.allocated && !sensor.enabled);
        assert(!receiver.opened);
        for (unsigned i=0;i<7;++i) assert(!channels[i].allocated);
    }
    reset();
    etp_touch_idf_t receiver={0}; etp_experiment_guard_t guard; arm(&guard,&profile);
    etp_board_profile_t unverified; etp_board_reference(&unverified);
    assert(etp_touch_idf_open(&receiver,&unverified,&config,&guard)==ETP_HW_UNVERIFIED_BOARD);
    assert(calls==0);
    assert(etp_touch_idf_open(&receiver,&profile,&config,&guard)==ETP_HW_OK);
    etp_touch_sample_t sample[7]; size_t count;
    for (unsigned scan=0;scan<5;++scan) {
        assert(etp_experiment_heartbeat(&guard,now_us)==ETP_HW_OK);
        uint64_t scheduled=now_us;
        assert(etp_touch_idf_scan(&receiver,&guard,scheduled,sample,7,&count)==ETP_HW_OK);
        assert(count==7);
        for (unsigned i=0;i<7;++i) {
            assert(sample[i].raw==10000+(i+1)*100+scans);
            assert(sample[i].scan_start_us==scheduled && sample[i].scan_end_us==scheduled+50);
            assert(sample[i].valid==(scan>=3));
            bool fresh=(scans%2==0 && i<3);
            assert(((sample[i].available & ETP_TOUCH_PROXIMITY_AVAILABLE)!=0)==fresh);
            assert(((sample[i].available & ETP_TOUCH_BENCHMARK_AVAILABLE)!=0)==(i>=3));
        }
        now_us=scheduled+1000000;
    }
    assert(read_modes[TOUCH_CHAN_DATA_TYPE_RAW]==35);
    assert(read_modes[TOUCH_CHAN_DATA_TYPE_PROXIMITY]==6);
    assert(read_modes[TOUCH_CHAN_DATA_TYPE_BENCHMARK]==20);
    assert(etp_experiment_heartbeat(&guard,now_us)==ETP_HW_OK);
    scan_timeout=true;
    assert(etp_touch_idf_scan(&receiver,&guard,now_us,sample,7,&count)==ETP_HW_TIMEOUT);
    assert(count==7 && !receiver.opened && !sensor.allocated);
    assert(proximity_removals==1);
    assert(!guard.armed);
    for (unsigned i=0;i<7;++i) assert(!sample[i].valid && sample[i].available==0);
    reset(); memset(&receiver,0,sizeof(receiver)); arm(&guard,&profile);
    assert(etp_touch_idf_open(&receiver,&profile,&config,&guard)==ETP_HW_OK);
    read_fail=true;
    assert(etp_touch_idf_scan(&receiver,&guard,now_us,sample,7,&count)==ETP_HW_DRIVER_ERROR);
    assert(!sensor.allocated && count==7);
    assert(!guard.armed);
    reset(); memset(&receiver,0,sizeof(receiver)); arm(&guard,&profile);
    etp_touch_default_config(&config); /* No proximity: timeout callback still required. */
    assert(etp_touch_idf_open(&receiver,&profile,&config,&guard)==ETP_HW_OK);
    hardware_timeout=true;
    assert(etp_touch_idf_scan(&receiver,&guard,now_us,sample,7,&count)==ETP_HW_TIMEOUT);
    assert(count==7 && !receiver.opened && !sensor.allocated && !guard.armed);
    for (unsigned i=0;i<7;++i) {
        assert(!sample[i].valid && sample[i].hardware_timeout_mask==(1U<<3));
        assert(sample[i].reason==ETP_TOUCH_MEASUREMENT_TIMEOUT);
        assert(sample[i].driver_error==ESP_OK && (sample[i].available & ETP_TOUCH_RAW_AVAILABLE));
    }
    reset(); memset(&receiver,0,sizeof(receiver)); arm(&guard,&profile);
    assert(etp_touch_idf_open(&receiver,&profile,&config,&guard)==ETP_HW_OK);
    etp_experiment_abort(&guard);
    assert(etp_touch_idf_scan(&receiver,&guard,now_us,sample,7,&count)==ETP_HW_ABORTED);
    assert(count==0 && scans==0 && !sensor.allocated);
    puts("{\"result\":\"PASS\",\"evidence\":\"simulated\",\"open_failure_positions\":13}");
    return 0;
}

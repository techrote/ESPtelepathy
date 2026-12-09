#include "etp_capture_runtime.h"
#include "sdkconfig.h"
#include <stdio.h>

#if CONFIG_ETP_PASSIVE_CAPTURE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "esp_app_desc.h"
#include "esp_mac.h"
#include "esp_timer.h"
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#endif
#include "etp_board.h"
#include "etp_reference_profile.h"
#include "etp_experiment.h"
#include "etp_telemetry.h"
#include "etp_touch_idf.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "project_identity.h"

#if __has_include("operator_profile.h")
#include "operator_profile.h"
#endif
#ifndef ETP_OPERATOR_PROFILE_PRESENT
#define ETP_OPERATOR_PROFILE_PRESENT 0
#endif
#if ETP_OPERATOR_PROFILE_PRESENT && defined(ETP_OPERATOR_BOARD_ID) && defined(ETP_OPERATOR_PROFILE_REFERENCE_SHA256)
#define ETP_OPERATOR_CONTRACT_PRESENT 1
#else
#define ETP_OPERATOR_CONTRACT_PRESENT 0
#endif
#ifndef ETP_OPERATOR_BOARD_ID
#define ETP_OPERATOR_BOARD_ID ""
#endif
#ifndef ETP_OPERATOR_PROFILE_REFERENCE_SHA256
#define ETP_OPERATOR_PROFILE_REFERENCE_SHA256 ""
#endif

#define CAPTURE_CONFIG_ID "stock-passive-1hz-v1"
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
#define CAPTURE_CONSOLE "usb-serial-jtag"
#define CAPTURE_USB_RX_BUFFER_BYTES 256U
#define CAPTURE_USB_TX_BUFFER_BYTES 256U
#else
#define CAPTURE_CONSOLE "other-console"
#endif
#define TX_DEPTH 8
typedef struct { size_t length; char text[ETP_TELEMETRY_LINE_CAPACITY]; } tx_message_t;
static StaticQueue_t tx_queue_control;
static uint8_t tx_queue_storage[TX_DEPTH * sizeof(tx_message_t)];
static QueueHandle_t tx_queue;
static etp_board_profile_t profile;
static etp_experiment_guard_t guard;
static etp_touch_config_t touch_config;
static etp_touch_idf_t receiver;
static etp_telemetry_t telemetry;
static bool active;
static uint64_t next_scan_us;
static uint8_t actual_mac[6];

static uint64_t now_us(void) { return (uint64_t)esp_timer_get_time(); }

static void release_console_driver(void)
{
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
    /* Only called after this runtime installed the driver successfully. Return
     * VFS to its basic implementation before releasing the driver's buffers. */
    usb_serial_jtag_vfs_use_nonblocking();
    (void)usb_serial_jtag_driver_uninstall();
#endif
}

static bool enqueue(const char *line, size_t length, void *argument)
{
    (void)argument;
    static tx_message_t message; /* Only the capture task calls this writer. */
    if (length >= sizeof message.text || tx_queue == NULL) return false;
    memcpy(message.text, line, length);
    message.text[length] = 0;
    message.length = length;
    return xQueueSend(tx_queue, &message, 0) == pdTRUE;
}

static void transmit_task(void *argument)
{
    (void)argument;
    tx_message_t message;
    for (;;) {
        if (xQueueReceive(tx_queue, &message, portMAX_DELAY) == pdTRUE) {
            /* Console stalls cannot hold the sensing task or its abort lease. */
            /* IDF's VFS character writer can drop bytes on a full transport
             * while reporting success. Queue acceptance is not delivery proof;
             * the host must retain and reject framing/loss failures. */
            (void)fwrite(message.text, 1, message.length, stdout);
            (void)fflush(stdout);
        }
    }
}

static void status(const char *message)
{
    char line[200];
    const int n = snprintf(line, sizeof line, "ESPTELEPATHY_STATUS %s\n", message);
    if (n > 0 && (size_t)n < sizeof line) (void)enqueue(line, (size_t)n, NULL);
}


static bool profile_ready(void)
{
    return ETP_OPERATOR_CONTRACT_PRESENT
        && !strcmp(ETP_OPERATOR_PROFILE_REFERENCE_SHA256, ETP_REFERENCE_SOURCE_SHA256)
        && etp_board_matches_mac(&profile, actual_mac)
        && etp_board_validate_profile(&profile) == ETP_HW_OK;
}

static void capabilities(void)
{
    static char buffer[1024], line[1100];
    char mac[18];
    etp_json_t value;
    (void)snprintf(mac, sizeof mac, "%02x:%02x:%02x:%02x:%02x:%02x",
        actual_mac[0],actual_mac[1],actual_mac[2],actual_mac[3],actual_mac[4],actual_mac[5]);
    etp_json_begin(&value, buffer, sizeof buffer);
    (void)etp_json_u64(&value, "schema_version", 1);
    (void)etp_json_string(&value, "console_transport", CAPTURE_CONSOLE);
    (void)etp_json_bool(&value, "passive_capture_compiled", true);
    (void)etp_json_bool(&value, "operator_profile", profile_ready());
    (void)etp_json_string(&value, "board_id", ETP_OPERATOR_BOARD_ID);
    (void)etp_json_string(&value, "hardware_id", mac);
    (void)etp_json_string(&value, "physical_board_id", profile.physical_board_id);
    (void)etp_json_string(&value, "profile_id", profile.profile_id);
    (void)etp_json_string(&value, "profile_sha256", ETP_REFERENCE_SOURCE_SHA256);
    (void)etp_json_string(&value, "verification_sha256", profile.verification_sha256);
    (void)etp_json_u64(&value, "touch_gpio_mask", 254);
    (void)etp_json_bool(&value, "default_drivers_active", false);
    (void)etp_json_bool(&value, "post_frame_probe", false);
    if (!etp_json_end(&value)) { status("REFUSED capability_encoding"); return; }
    const int n=snprintf(line,sizeof line,"ESPTELEPATHY_CAPABILITIES %s\n",buffer);
    if(n>0 && (size_t)n<sizeof line) (void)enqueue(line,(size_t)n,NULL);
}

static const char *guard_reason(etp_hw_status_t result)
{
    if(result==ETP_HW_TIMEOUT && now_us()>=guard.deadline_us) return "duration_complete";
    return etp_hw_status_name(result);
}

static void stop_capture(const char *reason)
{
    etp_touch_idf_close(&receiver);
    etp_experiment_abort(&guard);
    if (active) (void)etp_telemetry_event(&telemetry, now_us(), "capture_end", reason, 0);
    active = false;
}

static bool emit_session(void)
{
    static char session_buffer[2400], firmware_buffer[384], clock_buffer[96];
    static char capabilities_buffer[256], config_buffer[1024], configurations_buffer[1200];
    etp_json_t session, firmware, clock, capabilities, config, configurations;
    const esp_app_desc_t *app = esp_app_get_description();
    char elf_hash[65];
    static const char hex[] = "0123456789abcdef";
    for (size_t i=0; i<32; ++i) {
        elf_hash[2*i]=hex[app->app_elf_sha256[i]>>4];
        elf_hash[2*i+1]=hex[app->app_elf_sha256[i]&15];
    }
    elf_hash[64]=0;
    etp_json_begin(&firmware, firmware_buffer, sizeof firmware_buffer);
    (void)etp_json_string(&firmware, "git_sha", ESPTELEPATHY_GIT_SHA);
    (void)etp_json_string(&firmware, "build_config", ESPTELEPATHY_BUILD_CONFIG_ID);
    (void)etp_json_string(&firmware, "idf_version", app->idf_ver);
    (void)etp_json_string(&firmware, "elf_sha256", elf_hash);
    (void)etp_json_end(&firmware);
    etp_json_begin(&clock, clock_buffer, sizeof clock_buffer);
    (void)etp_json_string(&clock, "unit", "us");
    (void)etp_json_u64(&clock, "bits", 64);
    (void)etp_json_string(&clock, "scope", "local");
    (void)etp_json_end(&clock);
    etp_json_begin(&capabilities, capabilities_buffer, sizeof capabilities_buffer);
    (void)etp_json_u64(&capabilities, "touch_gpio_mask", touch_config.channel_mask);
    (void)etp_json_bool(&capabilities, "four_edge_sensing_verified", false);
    (void)etp_json_bool(&capabilities, "post_frame_probe", false);
    (void)etp_json_string(&capabilities, "led_state", "not_initialized");
    (void)etp_json_string(&capabilities, "radio_state", "not_started");
    (void)etp_json_string(&capabilities, "console_transport", CAPTURE_CONSOLE);
    (void)etp_json_end(&capabilities);
    etp_json_begin(&config, config_buffer, sizeof config_buffer);
    (void)etp_json_string(&config, "preset", "idf61-s3-v2-measure-v1");
    (void)etp_json_u64(&config, "channel_mask", touch_config.channel_mask);
    (void)etp_json_u64(&config, "proximity_mask", touch_config.proximity_mask);
    (void)etp_json_u64(&config, "sample_period_us", touch_config.sample_period_us);
    (void)etp_json_u64(&config, "charge_times", touch_config.charge_times);
    (void)etp_json_u64(&config, "charge_speed", touch_config.charge_speed);
    (void)etp_json_u64(&config, "meas_interval_us", touch_config.meas_interval_us);
    (void)etp_json_u64(&config, "timeout_ms", touch_config.timeout_ms);
    (void)etp_json_u64(&config, "whole_scan_timeout_ms", touch_config.timeout_ms);
    (void)etp_json_u64(&config, "channel_hardware_timeout_us", ETP_TOUCH_HW_MEASUREMENT_TIMEOUT_US);
    (void)etp_json_u64(&config, "rtos_tick_period_us", (uint64_t)portTICK_PERIOD_MS*1000);
    (void)etp_json_u64(&config, "proximity_scans", touch_config.proximity_scans);
    (void)etp_json_u64(&config, "warmup_scans", touch_config.warmup_scans);
    (void)etp_json_bool(&config, "filter_enabled", touch_config.filter_enabled);
    (void)etp_json_bool(&config, "denoise_enabled", touch_config.denoise_enabled);
    (void)etp_json_string(&config, "fixed_electrical_settings", "upper2.2V-lower0.5V-initLOW-idleGND-selfBias-powerWait256us");
    (void)etp_json_string(&config, "filter_preset", "IDF61-default-IIR4-jitter4-denoise1-smoothIIR2-hysteresis2-debounce2");
    (void)etp_json_string(&config, "denoise_preset", "speed3-reference10.6pF-resolution4bit");
    (void)etp_json_end(&config);
    etp_json_begin(&configurations, configurations_buffer, sizeof configurations_buffer);
    (void)etp_json_object(&configurations, CAPTURE_CONFIG_ID, &config);
    (void)etp_json_end(&configurations);
    etp_json_begin(&session, session_buffer, sizeof session_buffer);
    (void)etp_json_string(&session, "physical_board_id", profile.physical_board_id);
    (void)etp_json_string(&session, "hardware_id", profile.hardware_id);
    (void)etp_json_string(&session, "board_profile", profile.profile_id);
    (void)etp_json_string(&session, "profile_sha256", ETP_REFERENCE_SOURCE_SHA256);
    (void)etp_json_string(&session, "board_verification", "verified");
    (void)etp_json_string(&session, "verification_sha256", profile.verification_sha256);
    (void)etp_json_string(&session, "role", "receiver");
    (void)etp_json_object(&session, "firmware", &firmware);
    (void)etp_json_object(&session, "clock", &clock);
    (void)etp_json_object(&session, "capabilities", &capabilities);
    (void)etp_json_object(&session, "configurations", &configurations);
    return etp_json_end(&session) && etp_telemetry_emit(&telemetry, "session", now_us(), NULL, &session);
}

static void arm_capture(const char *run_id, const char *session_id, unsigned duration_ms)
{
    if (active) { status("REFUSED already_active"); return; }
    if (!profile_ready()) {
        status("REFUSED actual_board_attestation_or_MAC"); return;
    }
    if (duration_ms < 1000 || duration_ms > 30000) { status("REFUSED duration_1000_to_30000_ms"); return; }
    if (!etp_telemetry_init(&telemetry, enqueue, NULL, run_id, session_id,
                            ETP_OPERATOR_BOARD_ID, "measured")) {
        status("REFUSED invalid_run_or_session_UUID"); return;
    }
    etp_touch_default_config(&touch_config);
    touch_config.sample_period_us = 1000000; /* Initial 1 Hz; actual USB throughput is unqualified. */
    const etp_pin_claims_t claims = {.touch_mask=touch_config.channel_mask};
    etp_hw_status_t result = etp_experiment_arm(&guard, &profile, &claims, now_us(),
                            (uint64_t)duration_ms*1000, 2000000, true);
    if (result != ETP_HW_OK) { status("REFUSED guard_or_pin_claim"); return; }
    active = true;
    if (!emit_session()) { stop_capture("session_transport_or_encoding_failure"); return; }
    result = etp_touch_idf_open(&receiver, &profile, &touch_config, &guard);
    if (result != ETP_HW_OK) { stop_capture(guard_reason(result)); return; }
    next_scan_us = now_us() + 20000;
    status("ARMED passive_touch_only heartbeat_required");
}

static void command(const char *line)
{
    if (!strcmp(line, "INFO")) { capabilities(); return; }
    if (!strcmp(line, "ABORT")) { stop_capture("operator_abort"); status("ABORTED"); return; }
    if (!strcmp(line, "HEARTBEAT")) {
        if (active && etp_experiment_heartbeat(&guard, now_us()) != ETP_HW_OK)
            stop_capture("heartbeat_lease_expired");
        return;
    }
    char run[37], session[37], duration_text[16], ack[16], extra;
    if (!strncmp(line, "ARM ", 4)
        && sscanf(line, "ARM %36s %36s %15s %15s %c", run, session, duration_text, ack, &extra) == 4
        && !strcmp(ack, "PRESENT")) {
        /* Never scan an untrusted decimal directly into an unsigned integer:
         * libc conversions can wrap a huge token into an apparently safe run. */
        const size_t length = strlen(duration_text);
        if (length < 4 || length > 5 || duration_text[0] == '0') {
            status("REFUSED malformed_duration_decimal"); return;
        }
        unsigned duration_ms = 0;
        for (size_t i=0; i<length; ++i) {
            if (duration_text[i] < '0' || duration_text[i] > '9') {
                status("REFUSED malformed_duration_decimal"); return;
            }
            duration_ms = duration_ms*10U + (unsigned)(duration_text[i]-'0');
        }
        arm_capture(run, session, duration_ms);
    } else status("REFUSED command_requires_ARM_UUID_UUID_duration_ms_PRESENT");
}

static void scan_if_due(void)
{
    if (!active) return;
    etp_hw_status_t result = etp_experiment_poll(&guard, now_us());
    if (result != ETP_HW_OK) { stop_capture(guard_reason(result)); return; }
    if (now_us() < next_scan_us) return;
    etp_touch_sample_t samples[ETP_TOUCH_MAX_CHANNELS];
    size_t count=0;
    result = etp_touch_idf_scan(&receiver, &guard, next_scan_us, samples, ETP_TOUCH_MAX_CHANNELS, &count);
    for (size_t i=0; i<count; ++i) {
        const etp_touch_sample_t *s = &samples[i];
        const etp_telemetry_touch_t value = {.channel=s->channel, .available=s->available,
            .raw=s->raw, .smooth=s->smooth, .benchmark=s->benchmark, .proximity=s->proximity,
            .valid=s->valid, .reason=etp_touch_reason_name(s->reason), .config_id=CAPTURE_CONFIG_ID,
            .led_state="not_initialized", .radio_state="not_started", .denoise=s->denoise_enabled,
            .filter_enabled=s->filter_enabled, .scheduled_us=s->scheduled_us,
            .scan_start_us=s->scan_start_us, .scan_end_us=s->scan_end_us, .driver_error=s->driver_error,
            .hardware_timeout_mask=s->hardware_timeout_mask};
        if (!etp_telemetry_touch(&telemetry, &value, NULL)) { stop_capture("transport_overflow"); return; }
    }
    if (result != ETP_HW_OK) { stop_capture(guard_reason(result)); return; }
    next_scan_us += touch_config.sample_period_us;
    const uint64_t now = now_us();
    if (now >= next_scan_us) {
        const uint64_t missed = (now-next_scan_us)/touch_config.sample_period_us + 1;
        next_scan_us += missed*touch_config.sample_period_us;
        if (!etp_telemetry_event(&telemetry, now, "missed_scan_slots", "No fabricated replacement samples",
                                 missed*etp_touch_channel_count(touch_config.channel_mask)))
            stop_capture("transport_overflow");
    }
}

void etp_capture_runtime(void)
{
    etp_board_reference(&profile);
#if ETP_OPERATOR_PROFILE_PRESENT
    etp_load_operator_profile(&profile);
#endif
    if (esp_efuse_mac_get_default(actual_mac) != ESP_OK) {
        puts("ESPTELEPATHY_STATUS REFUSED hardware_MAC_unavailable"); return;
    }
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
    /* IDF v6.1's USB VFS O_NONBLOCK read sizes input through the installed
     * driver's RX ring. With only the basic FIFO implementation it can report
     * no input indefinitely. Allocate once, before fcntl and before any arm. */
    usb_serial_jtag_driver_config_t console_config = {
        .rx_buffer_size = CAPTURE_USB_RX_BUFFER_BYTES,
        .tx_buffer_size = CAPTURE_USB_TX_BUFFER_BYTES
    };
    if (usb_serial_jtag_driver_install(&console_config) != ESP_OK) {
        puts("ESPTELEPATHY_STATUS REFUSED usb_console_driver_initialization"); return;
    }
    usb_serial_jtag_vfs_use_driver();
#endif
    if (fcntl(STDIN_FILENO, F_SETFL, O_NONBLOCK) < 0) {
        release_console_driver();
        puts("ESPTELEPATHY_STATUS REFUSED nonblocking_console_required"); return;
    }
    tx_queue = xQueueCreateStatic(TX_DEPTH, sizeof(tx_message_t), tx_queue_storage, &tx_queue_control);
    if (tx_queue == NULL || xTaskCreate(transmit_task, "etp_tx", 6144, NULL, 4, NULL) != pdPASS) {
        release_console_driver();
        puts("ESPTELEPATHY_STATUS REFUSED bounded_transport_unavailable"); return;
    }
    capabilities();
    char line[160]; size_t used=0; bool overflow=false;
    for (;;) {
        for (unsigned i=0; i<160; ++i) {
            char c;
            const ssize_t received = read(STDIN_FILENO, &c, 1);
            if (received <= 0) break;
            if (c == '\r') continue;
            if (c == '\n') {
                if (!overflow && used) { line[used]=0; command(line); }
                used=0;overflow=false;
            } else if (used+1 < sizeof line && c>=32 && c<127) line[used++]=c;
            else { overflow=true; stop_capture("malformed_operator_command"); }
        }
        scan_if_due();
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}
#else
void etp_capture_runtime(void)
{
    puts("ESPTELEPATHY_CAPABILITIES {\"passive_capture_compiled\":false,"
         "\"operator_profile\":false,\"default_drivers_active\":false,\"post_frame_probe\":false}");
    puts("ESPTELEPATHY_STATUS DISARMED diagnostic_image_no_physical_drivers");
}
#endif

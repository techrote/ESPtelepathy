#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#define ETP_TELEMETRY_LINE_CAPACITY 4096
typedef struct {
    char *buffer;
    size_t capacity, length;
    bool failed, first, complete;
} etp_json_t;
void etp_json_begin(etp_json_t *, char *, size_t);
bool etp_json_string(etp_json_t *, const char *, const char *);
bool etp_json_u64(etp_json_t *, const char *, uint64_t);
bool etp_json_i64(etp_json_t *, const char *, int64_t);
bool etp_json_bool(etp_json_t *, const char *, bool);
bool etp_json_null(etp_json_t *, const char *);
bool etp_json_object(etp_json_t *, const char *, const etp_json_t *);
bool etp_json_end(etp_json_t *);
/* Writer accepts a complete line atomically or fails. Task context only. */
typedef bool (*etp_telemetry_writer_t)(const char *, size_t, void *);
typedef struct {
    etp_telemetry_writer_t writer;
    void *argument;
    char run_id[37], session_id[37], board_id[65], evidence[12];
    uint32_t sequence;
    uint64_t last_us, transport_drops;
    bool has_time, has_session;
    char line[ETP_TELEMETRY_LINE_CAPACITY];
} etp_telemetry_t;
bool etp_telemetry_init(etp_telemetry_t *, etp_telemetry_writer_t, void *,
                        const char *, const char *, const char *, const char *);
bool etp_telemetry_emit(etp_telemetry_t *, const char *, uint64_t,
                        const char *, const etp_json_t *);
bool etp_telemetry_event(etp_telemetry_t *, uint64_t, const char *, const char *, uint64_t);
typedef struct {
    uint8_t channel, available; /* bit0 RAW, bit1 SMOOTH, bit2 BENCHMARK, bit3 PROXIMITY */
    uint32_t raw, smooth, benchmark, proximity;
    bool valid, denoise, filter_enabled;
    const char *reason, *config_id, *led_state, *radio_state;
    uint64_t scheduled_us, scan_start_us, scan_end_us;
    int driver_error;
    uint16_t hardware_timeout_mask;
} etp_telemetry_touch_t;
bool etp_telemetry_touch(etp_telemetry_t *, const etp_telemetry_touch_t *, const char *);

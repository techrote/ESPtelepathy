#pragma once
#include "etp_board.h"
#include "etp_reference_profile.h"
#ifdef __cplusplus
extern "C" {
#endif
#define ETP_LED_BYTES 192
typedef struct { uint8_t r, g, b; } etp_rgb_t;
typedef struct { etp_rgb_t pixel[64]; } etp_led_frame_t;
typedef enum {
    ETP_LED_OFF, ETP_LED_UNIFORM, ETP_LED_CHECKER, ETP_LED_ROW, ETP_LED_COLUMN,
    ETP_LED_QUADRANT, ETP_LED_SPARSE, ETP_LED_RANDOM_HALF, ETP_LED_DIAGONAL
} etp_led_pattern_t;
typedef struct {
    etp_led_pattern_t pattern;
    etp_rgb_t rgb;
    uint32_t seed;
    uint32_t phase;
} etp_led_stimulus_t;
typedef struct {
    uint16_t total_rgb;
    uint16_t rgb_totals[3];
    uint16_t row_totals[8];
    uint16_t column_totals[8];
    uint16_t quadrant_totals[4];
    uint8_t active_pixels;
    uint16_t logical_grb_bit_transitions;
    bool previous_available;
    uint8_t changed_pixels;
    uint16_t delta_rgb;
} etp_led_load_t;
etp_hw_status_t etp_led_generate(const etp_led_stimulus_t *stimulus, etp_led_frame_t *frame);
etp_hw_status_t etp_led_validate(const etp_led_frame_t *frame, uint8_t max_component,
                                uint16_t max_total_rgb);
etp_hw_status_t etp_led_load(const etp_led_frame_t *frame, const etp_led_frame_t *previous,
                            etp_led_load_t *load);
etp_hw_status_t etp_led_pack_grb(const etp_led_frame_t *frame, const uint8_t mapping[64],
                                uint8_t output[ETP_LED_BYTES]);
#ifdef __cplusplus
}
#endif

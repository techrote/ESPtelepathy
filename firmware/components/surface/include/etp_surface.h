#pragma once
#include <stdbool.h>
#include <stdint.h>
#define ETP_SURFACE_PIXELS 64
#define ETP_SURFACE_MAX_BRIGHTNESS 16
typedef enum { ETP_EFFECT_WAVES = 0, ETP_EFFECT_PARTICLES = 1, ETP_EFFECT_WEAVE = 2 } etp_effect_t;
typedef struct { int32_t dx_q8; int32_t dy_q8; uint8_t quarter_turns; } etp_surface_frame_t;
/* Pure framebuffer; no GPIO and no physical-pose claim. NULL frame is local fallback. */
bool etp_surface_render(const etp_surface_frame_t *frame, uint32_t tick,
                        etp_effect_t effect, uint8_t brightness, uint8_t rgb[64][3]);
bool etp_surface_pixel(int32_t x_q8, int32_t y_q8, uint32_t tick,
                      etp_effect_t effect, uint8_t brightness, uint8_t rgb[3]);

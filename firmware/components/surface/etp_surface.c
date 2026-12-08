#include "etp_surface.h"
#include <stddef.h>
static int32_t mod(int32_t v, int32_t m) { int32_t r = v % m; return r < 0 ? r + m : r; }
static int32_t div_floor(int32_t v, int32_t d) { return v / d - ((v % d) < 0 ? 1 : 0); }
static int32_t tri(int32_t p) { p = mod(p, 256); return p < 128 ? p * 2 : 510 - p * 2; }
static int32_t mag(int32_t v) { return v < 0 ? -v : v; }
bool etp_surface_pixel(int32_t x, int32_t y, uint32_t tick,
                      etp_effect_t effect, uint8_t brightness, uint8_t rgb[3])
{
    if (!rgb || x < -1000000 || x > 1000000 || y < -1000000 || y > 1000000 ||
        effect < ETP_EFFECT_WAVES || effect > ETP_EFFECT_WEAVE || brightness > 16) return false;
    int32_t phase = mod(x * 5 + y * 3 + (int32_t)(tick & 255U) * 768, 65536) / 256;
    int32_t c[3];
    if (effect == ETP_EFFECT_WAVES) {
        c[0] = tri(phase + 171); c[1] = tri(phase + 85); c[2] = tri(phase);
    } else if (effect == ETP_EFFECT_WEAVE) {
        int32_t crossing = mod(div_floor(x, 1024) + div_floor(y, 1024), 2), pulse = tri(phase);
        c[0] = crossing ? pulse / 3 : 160 + pulse / 3;
        c[1] = crossing ? 180 + pulse / 4 : pulse / 2;
        c[2] = crossing ? 130 + pulse / 3 : 200 - pulse / 4;
    } else {
        int32_t dx = mag(mod(x - (int32_t)(tick & 127U) * 64, 4096) - 2048);
        int32_t dy = mag(mod(y - (int32_t)(tick & 127U) * 32, 4096) - 2048);
        int32_t glow = 255 - (dx + dy) / 4;
        if (glow < 0) glow = 0;
        c[0] = glow; c[1] = glow * 3 / 4 + tri(phase) / 12; c[2] = glow + 12;
    }
    for (unsigned i = 0; i < 3; ++i) {
        if (c[i] > 255) c[i] = 255;
        rgb[i] = (uint8_t)(c[i] * brightness / 255);
    }
    return true;
}
bool etp_surface_render(const etp_surface_frame_t *frame, uint32_t tick,
                        etp_effect_t effect, uint8_t brightness, uint8_t rgb[64][3])
{
    etp_surface_frame_t local = {0, 0, 0};
    if (!frame) frame = &local;
    if (!rgb || frame->quarter_turns > 3 || frame->dx_q8 < -983616 || frame->dx_q8 > 983616 ||
        frame->dy_q8 < -983616 || frame->dy_q8 > 983616 || brightness > 16 ||
        effect < ETP_EFFECT_WAVES || effect > ETP_EFFECT_WEAVE) return false;
    for (unsigned y = 0; y < 8; ++y) for (unsigned x = 0; x < 8; ++x) {
        int32_t lx = (int32_t)x * 256 - 896, ly = (int32_t)y * 256 - 896, gx, gy;
        switch (frame->quarter_turns) {
            case 0: gx = lx; gy = ly; break;
            case 1: gx = -ly; gy = lx; break;
            case 2: gx = -lx; gy = -ly; break;
            default: gx = ly; gy = -lx; break;
        }
        if (!etp_surface_pixel(gx + frame->dx_q8 + 896, gy + frame->dy_q8 + 896,
                               tick, effect, brightness, rgb[y * 8 + x])) return false;
    }
    return true;
}

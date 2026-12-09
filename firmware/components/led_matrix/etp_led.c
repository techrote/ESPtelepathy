#include "etp_led.h"
#include <string.h>
static uint32_t next_random(uint32_t *state)
{
    *state ^= *state << 13; *state ^= *state >> 17; *state ^= *state << 5;
    return *state;
}
etp_hw_status_t etp_led_validate(const etp_led_frame_t *frame, uint8_t maximum,
                                uint16_t total_maximum)
{
    if (frame == NULL || maximum > ETP_LED_MAX_COMPONENT || total_maximum > ETP_LED_MAX_TOTAL_RGB)
        return ETP_HW_INVALID_ARGUMENT;
    unsigned total = 0;
    for (size_t i = 0; i < 64; ++i) {
        etp_rgb_t p = frame->pixel[i];
        if (p.r > maximum || p.g > maximum || p.b > maximum) return ETP_HW_LIMIT;
        total += (unsigned)p.r + p.g + p.b;
    }
    return total <= total_maximum ? ETP_HW_OK : ETP_HW_LIMIT;
}
etp_hw_status_t etp_led_generate(const etp_led_stimulus_t *s, etp_led_frame_t *frame)
{
    if (s == NULL || frame == NULL || s->pattern < ETP_LED_OFF || s->pattern > ETP_LED_DIAGONAL)
        return ETP_HW_INVALID_ARGUMENT;
    memset(frame, 0, sizeof(*frame));
    if (s->rgb.r > ETP_LED_MAX_COMPONENT || s->rgb.g > ETP_LED_MAX_COMPONENT ||
        s->rgb.b > ETP_LED_MAX_COMPONENT) return ETP_HW_LIMIT;
    bool selected[64] = {0};
    for (unsigned y = 0; y < 8; ++y) for (unsigned x = 0; x < 8; ++x) {
        unsigned i = y * 8 + x;
        selected[i] = s->pattern == ETP_LED_UNIFORM ||
            (s->pattern == ETP_LED_CHECKER && ((x+y+(s->phase%2))%2) == 0) ||
            (s->pattern == ETP_LED_ROW && y == s->phase%8) ||
            (s->pattern == ETP_LED_COLUMN && x == s->phase%8) ||
            (s->pattern == ETP_LED_QUADRANT && (y/4)*2+x/4 == s->phase%4) ||
            (s->pattern == ETP_LED_SPARSE && i == s->phase%64) ||
            (s->pattern == ETP_LED_DIAGONAL && (x+y+(s->phase%8))%8 == 0);
    }
    if (s->pattern == ETP_LED_RANDOM_HALF) {
        uint8_t permutation[64];
        for (unsigned i = 0; i < 64; ++i) permutation[i] = (uint8_t)i;
        uint32_t state = s->seed != 0 ? s->seed : UINT32_C(0x6d2b79f5);
        for (unsigned i = 63; i > 0; --i) {
            unsigned j = next_random(&state) % (i+1);
            uint8_t temp = permutation[i]; permutation[i] = permutation[j]; permutation[j] = temp;
        }
        for (unsigned i = 0; i < 32; ++i) selected[permutation[i]] = true;
    }
    for (unsigned i = 0; i < 64; ++i) if (selected[i]) frame->pixel[i] = s->rgb;
    etp_hw_status_t status = etp_led_validate(frame, ETP_LED_MAX_COMPONENT, ETP_LED_MAX_TOTAL_RGB);
    if (status != ETP_HW_OK) memset(frame, 0, sizeof(*frame));
    return status;
}
etp_hw_status_t etp_led_pack_grb(const etp_led_frame_t *frame, const uint8_t mapping[64],
                                uint8_t output[ETP_LED_BYTES])
{
    if (mapping == NULL || output == NULL) return ETP_HW_INVALID_ARGUMENT;
    etp_hw_status_t status = etp_led_validate(frame, ETP_LED_MAX_COMPONENT, ETP_LED_MAX_TOTAL_RGB);
    if (status != ETP_HW_OK) return status;
    uint64_t seen = 0;
    for (unsigned i = 0; i < 64; ++i) {
        unsigned index = mapping[i];
        if (index >= 64 || (seen & ETP_GPIO_BIT(index))) return ETP_HW_INVALID_ARGUMENT;
        seen |= ETP_GPIO_BIT(index);
    }
    for (unsigned i = 0; i < 64; ++i) {
        unsigned index = mapping[i] * 3;
        output[index] = frame->pixel[i].g;
        output[index+1] = frame->pixel[i].r;
        output[index+2] = frame->pixel[i].b;
    }
    return ETP_HW_OK;
}
static unsigned difference(unsigned a, unsigned b) { return a > b ? a-b : b-a; }
etp_hw_status_t etp_led_load(const etp_led_frame_t *frame, const etp_led_frame_t *previous,
                            etp_led_load_t *load)
{
    if (load == NULL) return ETP_HW_INVALID_ARGUMENT;
    etp_hw_status_t status = etp_led_validate(frame, ETP_LED_MAX_COMPONENT, ETP_LED_MAX_TOTAL_RGB);
    if (status != ETP_HW_OK) return status;
    if (previous != NULL && etp_led_validate(previous, ETP_LED_MAX_COMPONENT, ETP_LED_MAX_TOTAL_RGB) != ETP_HW_OK)
        return ETP_HW_INVALID_ARGUMENT;
    memset(load, 0, sizeof(*load));
    unsigned last_bit = 0;
    load->previous_available = previous != NULL;
    for (unsigned i = 0; i < 64; ++i) {
        etp_rgb_t p = frame->pixel[i];
        unsigned value = (unsigned)p.r + p.g + p.b, x = i%8, y = i/8;
        load->total_rgb += (uint16_t)value;
        load->rgb_totals[0] += p.r; load->rgb_totals[1] += p.g; load->rgb_totals[2] += p.b;
        load->row_totals[y] += (uint16_t)value; load->column_totals[x] += (uint16_t)value;
        load->quadrant_totals[(y/4)*2+x/4] += (uint16_t)value;
        load->active_pixels += value > 0;
        const uint8_t bytes[] = {p.g,p.r,p.b};
        for (unsigned k = 0; k < 3; ++k) for (int bit = 7; bit >= 0; --bit) {
            unsigned current = (bytes[k] >> bit) & 1U;
            load->logical_grb_bit_transitions += current != last_bit;
            last_bit = current;
        }
        if (previous != NULL) {
            etp_rgb_t q = previous->pixel[i];
            unsigned delta = difference(p.r,q.r)+difference(p.g,q.g)+difference(p.b,q.b);
            load->delta_rgb += (uint16_t)delta;
            load->changed_pixels += delta > 0;
        }
    }
    load->logical_grb_bit_transitions += last_bit != 0;
    return ETP_HW_OK;
}

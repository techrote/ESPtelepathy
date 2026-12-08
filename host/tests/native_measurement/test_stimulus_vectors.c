/* Cross-language vectors; all frames/codes are simulated software values. */
#include "etp_led.h"
#include "etp_probe.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void)
{
    etp_led_frame_t frame, off = {0};
    etp_led_stimulus_t stimulus = {.rgb = {1,2,1}, .seed = 123, .phase = 3};
    for (int pattern = ETP_LED_OFF; pattern <= ETP_LED_DIAGONAL; ++pattern) {
        stimulus.pattern = (etp_led_pattern_t)pattern;
        assert(etp_led_generate(&stimulus, &frame) == ETP_HW_OK);
        etp_led_load_t load;
        assert(etp_led_load(&frame, &off, &load) == ETP_HW_OK);
        printf("{\"kind\":\"frame\",\"pattern\":%d,\"rgb_hex\":\"", pattern);
        for (unsigned i = 0; i < 64; ++i)
            printf("%02x%02x%02x", frame.pixel[i].r, frame.pixel[i].g, frame.pixel[i].b);
        printf("\",\"total_rgb\":%u,\"active_pixels\":%u,\"transitions\":%u,\"delta\":%u}\n",
               load.total_rgb, load.active_pixels, load.logical_grb_bit_transitions, load.delta_rgb);
    }
    uint8_t mapping[64], bytes[ETP_LED_BYTES];
    for (unsigned i = 0; i < 64; ++i) mapping[i] = (uint8_t)(63-i);
    assert(etp_led_pack_grb(&frame, mapping, bytes) == ETP_HW_OK);
    assert(bytes[0] == frame.pixel[63].g && bytes[1] == frame.pixel[63].r);
    mapping[1] = mapping[0];
    assert(etp_led_pack_grb(&frame, mapping, bytes) == ETP_HW_INVALID_ARGUMENT);
    stimulus.pattern = ETP_LED_UNIFORM; stimulus.rgb = (etp_rgb_t){8,8,8};
    assert(etp_led_generate(&stimulus, &frame) == ETP_HW_LIMIT);
    for (unsigned i = 0; i < 64; ++i)
        assert(frame.pixel[i].r == 0 && frame.pixel[i].g == 0 && frame.pixel[i].b == 0);
    frame.pixel[0].r = 9;
    assert(etp_led_validate(&frame, ETP_LED_MAX_COMPONENT, ETP_LED_MAX_TOTAL_RGB) == ETP_HW_LIMIT);
    uint8_t code[ETP_CODE_MAX_SYMBOLS]; size_t count;
    for (int family = ETP_CODE_LOW; family <= ETP_CODE_BALANCED128; ++family) {
        assert(etp_probe_code((etp_code_family_t)family, 123, 3, code, &count) == ETP_HW_OK);
        printf("{\"kind\":\"code\",\"family\":%d,\"bits\":\"", family);
        for (size_t i = 0; i < count; ++i) printf("%u", code[i]);
        printf("\"}\n");
    }
    assert(etp_probe_code(ETP_CODE_PRBS7, 0, 1, code, &count) == ETP_HW_INVALID_ARGUMENT);
    assert(etp_probe_code(ETP_CODE_HADAMARD32, 1, 0, code, &count) == ETP_HW_INVALID_ARGUMENT);
    assert(etp_probe_code((etp_code_family_t)99, 1, 1, code, &count) == ETP_HW_UNSUPPORTED_MODE);
    assert(etp_probe_code(ETP_CODE_PRBS7, 1, 1, code, &count) == ETP_HW_OK);
    unsigned ones = 0;
    for (size_t i = 0; i < count; ++i) ones += code[i];
    assert(count == 127 && ones == 64);
    uint8_t rows[31][ETP_CODE_MAX_SYMBOLS];
    for (unsigned row = 1; row < 32; ++row)
        assert(etp_probe_code(ETP_CODE_HADAMARD32, 1, row, rows[row-1], &count) == ETP_HW_OK);
    for (unsigned a = 0; a < 31; ++a) for (unsigned b = a+1; b < 31; ++b) {
        int dot = 0;
        for (unsigned i = 0; i < 32; ++i) dot += (2*rows[a][i]-1)*(2*rows[b][i]-1);
        assert(dot == 0);
    }
    return 0;
}

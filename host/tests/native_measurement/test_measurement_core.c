/* All board identity values are simulated gate fixtures, never physical evidence. */
#include "etp_board.h"
#include "etp_experiment.h"
#include "etp_touch.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static etp_board_profile_t fixture(void)
{
    etp_board_profile_t p;
    etp_board_reference(&p);
    const char id[] = "simulated-gate-fixture";
    memcpy(p.physical_board_id, id, sizeof(id));
    memcpy(p.hardware_id, "02:00:00:00:00:01", 18);
    memset(p.verification_sha256, 'a', 64);
    p.verification_sha256[64] = '\0';
    p.purchased_unit_verified = true;
    p.verified_gpio_mask = p.stock_touch_mask | p.stock_probe_mask |
        ETP_GPIO_BIT(10) | ETP_GPIO_BIT(11) | ETP_GPIO_BIT(12) | ETP_GPIO_BIT(13) | ETP_GPIO_BIT(14);
    return p;
}
static void profiles(void)
{
    etp_board_profile_t p;
    etp_board_reference(&p);
    assert(etp_board_validate_profile(&p) == ETP_HW_OK);
    etp_pin_claims_t none = {0}, touch = {.touch_mask = 0xfe};
    assert(etp_board_validate_claims(&p, &none) == ETP_HW_OK);
    assert(etp_board_validate_claims(&p, &touch) == ETP_HW_UNVERIFIED_BOARD);
    p = fixture();
    assert(etp_board_validate_claims(&p, &touch) == ETP_HW_OK);
    uint8_t mac[6] = {2,0,0,0,0,1};
    assert(etp_board_matches_mac(&p, mac));
    mac[5] = 2;
    assert(!etp_board_matches_mac(&p, mac));
    touch.touch_mask |= ETP_GPIO_BIT(14);
    assert(etp_board_validate_claims(&p, &touch) == ETP_HW_PIN_CONFLICT);
    touch.touch_mask = ETP_GPIO_BIT(33);
    assert(etp_board_validate_claims(&p, &touch) == ETP_HW_PIN_CONFLICT);
    touch.touch_mask = ETP_GPIO_BIT(1);
    p.verified_gpio_mask &= ~ETP_GPIO_BIT(1);
    assert(etp_board_validate_claims(&p, &touch) == ETP_HW_UNVERIFIED_PIN);
    etp_pin_claims_t probe = {.probe_mask = ETP_GPIO_BIT(33)};
    assert(etp_board_validate_claims(&p, &probe) == ETP_HW_UNVERIFIED_PIN);
    p.output_loads_checked = true;
    assert(etp_board_validate_claims(&p, &probe) == ETP_HW_UNVERIFIED_PIN);
    p.memory_package_checked = true;
    assert(etp_board_validate_claims(&p, &probe) == ETP_HW_OK);
    probe.post_frame_probe = true;
    assert(etp_board_validate_claims(&p, &probe) == ETP_HW_UNSUPPORTED_MODE);
    p.led_mapping_verified = true;
    p.logical_to_physical[63] = 62;
    assert(etp_board_validate_profile(&p) == ETP_HW_INVALID_ARGUMENT);
    p.logical_to_physical[63] = 255;
    assert(etp_board_validate_profile(&p) == ETP_HW_INVALID_ARGUMENT);
    p = fixture(); p.led_din_gpio = 50;
    assert(etp_board_validate_profile(&p) == ETP_HW_UNSUPPORTED_MODE);
    p = fixture(); p.hardware_id[2] = '-';
    assert(etp_board_validate_profile(&p) == ETP_HW_UNVERIFIED_BOARD);
    p = fixture(); p.physical_board_id[1] = '"';
    assert(etp_board_validate_profile(&p) == ETP_HW_UNVERIFIED_BOARD);
    p = fixture(); p.profile_id[0] = 'x';
    assert(etp_board_validate_profile(&p) == ETP_HW_UNSUPPORTED_MODE);
}
static void guards(void)
{
    etp_board_profile_t p = fixture();
    etp_pin_claims_t touch = {.touch_mask = 0xfe};
    etp_experiment_guard_t g;
    etp_experiment_init(&g);
    assert(etp_experiment_poll(&g, 0) == ETP_HW_NOT_ARMED);
    assert(etp_experiment_arm(&g,&p,&touch,0,30000000,2000000,false) == ETP_HW_NOT_ARMED);
    assert(etp_experiment_arm(&g,&p,&touch,0,30000001,2000000,true) == ETP_HW_LIMIT);
    assert(etp_experiment_arm(&g,&p,&touch,UINT64_MAX-5,10,2,true) == ETP_HW_LIMIT);
    assert(etp_experiment_arm(&g,&p,&touch,0,30000000,2000000,true) == ETP_HW_OK);
    assert(etp_experiment_poll(&g,1999999) == ETP_HW_OK);
    assert(etp_experiment_heartbeat(&g,1999999) == ETP_HW_OK);
    assert(etp_experiment_poll(&g,3999999) == ETP_HW_TIMEOUT);
    assert(!g.armed);
    assert(etp_experiment_heartbeat(&g,4000000) == ETP_HW_TIMEOUT);
    assert(etp_experiment_arm(&g,&p,&touch,5000000,10000,2000000,true) == ETP_HW_OK);
    assert(etp_experiment_poll(&g,4999999) == ETP_HW_CLOCK_ERROR);
    assert(etp_experiment_arm(&g,&p,&touch,5000000,10000,2000000,true) == ETP_HW_OK);
    etp_experiment_abort(&g);
    assert(etp_experiment_poll(&g,5000001) == ETP_HW_ABORTED);
    assert(etp_experiment_arm(&g,&p,&touch,5000000,10000,2000000,true) == ETP_HW_OK);
    assert(etp_experiment_poll(&g,5010000) == ETP_HW_TIMEOUT);
    p.output_loads_checked = p.memory_package_checked = true;
    etp_pin_claims_t probe = {.probe_mask = ETP_GPIO_BIT(33)};
    assert(etp_experiment_arm(&g,&p,&probe,0,5000001,2000000,true) == ETP_HW_LIMIT);
    assert(etp_experiment_arm(&g,&p,&probe,0,5000000,2000000,true) == ETP_HW_OK);
    assert(g.allowed.touch_mask == 0);
    assert(g.allowed.probe_mask == ETP_GPIO_BIT(33));
    assert(etp_experiment_arm(&g,&p,&probe,1,5000000,2000000,true) != ETP_HW_OK);
}
static void samples(void)
{
    etp_touch_config_t c;
    etp_touch_default_config(&c);
    assert(c.sample_period_us == 1000000);
    assert(c.timeout_ms == 100 && ETP_TOUCH_HW_MEASUREMENT_TIMEOUT_US == 20000);
    etp_board_profile_t p;
    etp_board_reference(&p);
    assert(etp_touch_validate(&p,&c) == ETP_HW_UNVERIFIED_BOARD);
    p = fixture();
    assert(etp_touch_validate(&p,&c) == ETP_HW_OK);
    c.channel_mask |= 1U<<8;
    assert(etp_touch_validate(&p,&c) == ETP_HW_INVALID_ARGUMENT);
    c.channel_mask = 0xfe; c.proximity_mask = 0x1e; c.proximity_scans = 4;
    assert(etp_touch_validate(&p,&c) == ETP_HW_INVALID_ARGUMENT);
    c.proximity_mask = 0x0e;
    assert(etp_touch_validate(&p,&c) == ETP_HW_OK);
    c.charge_speed = 0;
    assert(etp_touch_validate(&p,&c) == ETP_HW_LIMIT);
    etp_touch_default_config(&c);
    etp_touch_sample_t s;
    etp_touch_sample_begin(&s,1,&c,0,1000,1000);
    s.available = ETP_TOUCH_RAW_AVAILABLE; s.raw = 23000;
    etp_touch_sample_finish(&s,&c,1050,ETP_HW_OK);
    assert(!s.valid && s.reason == ETP_TOUCH_WARMUP && s.raw == 23000);
    s.scan_index = 3;
    etp_touch_sample_finish(&s,&c,1050,ETP_HW_OK);
    assert(s.valid && s.available == ETP_TOUCH_RAW_AVAILABLE);
    s.available = 0;
    etp_touch_sample_finish(&s,&c,1050,ETP_HW_OK);
    assert(!s.valid && s.reason == ETP_TOUCH_READ_FAILED);
    s.available = ETP_TOUCH_RAW_AVAILABLE; s.driver_error = 9;
    etp_touch_sample_finish(&s,&c,1050,ETP_HW_OK);
    assert(!s.valid);
    s.driver_error = 0; s.scheduled_us = 0; s.scan_start_us = c.sample_period_us;
    etp_touch_sample_finish(&s,&c,c.sample_period_us+1,ETP_HW_OK);
    assert(!s.valid && s.reason == ETP_TOUCH_LATE);
    etp_touch_sample_finish(&s,&c,c.sample_period_us+1,ETP_HW_TIMEOUT);
    assert(!s.valid && s.reason == ETP_TOUCH_SCAN_TIMEOUT);
    assert(etp_touch_channel_count(0xfe) == 7);
}
int main(void)
{
    profiles(); guards(); samples();
    printf("{\"result\":\"PASS\",\"evidence\":\"simulated\",\"profile_bytes\":%zu,\"sample_bytes\":%zu}\n",
        sizeof(etp_board_profile_t), sizeof(etp_touch_sample_t));
    return 0;
}

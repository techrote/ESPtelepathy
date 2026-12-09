#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#define ETP_BOARD_ID_CAPACITY 49
#define ETP_BOARD_HASH_CAPACITY 65
#define ETP_BOARD_MAC_CAPACITY 18
#define ETP_BOARD_PIXELS 64
#define ETP_GPIO_BIT(pin) (UINT64_C(1) << (pin))
typedef enum {
    ETP_HW_OK = 0, ETP_HW_INVALID_ARGUMENT, ETP_HW_UNVERIFIED_BOARD,
    ETP_HW_UNVERIFIED_PIN, ETP_HW_PIN_CONFLICT, ETP_HW_UNSUPPORTED_MODE,
    ETP_HW_LIMIT, ETP_HW_ABORTED, ETP_HW_TIMEOUT, ETP_HW_DRIVER_ERROR,
    ETP_HW_NOT_ARMED, ETP_HW_CLOCK_ERROR
} etp_hw_status_t;
/* Reference is not actual-unit attestation. Runtime must match hardware_id to
 * measured efuse base MAC before using a profile to arm a physical run. */
typedef struct {
    char profile_id[ETP_BOARD_ID_CAPACITY];
    char physical_board_id[ETP_BOARD_ID_CAPACITY];
    char hardware_id[ETP_BOARD_MAC_CAPACITY];
    char verification_sha256[ETP_BOARD_HASH_CAPACITY];
    bool purchased_unit_verified;
    uint64_t verified_gpio_mask;
    uint64_t stock_touch_mask;
    uint64_t stock_probe_mask;
    uint8_t led_din_gpio;
    uint8_t imu_sda_gpio;
    uint8_t imu_scl_gpio;
    uint8_t imu_int1_gpio;
    uint8_t imu_int2_gpio;
    bool led_mapping_verified;
    bool led_polarity_verified;
    bool led_invert_output;
    uint8_t logical_to_physical[ETP_BOARD_PIXELS];
    bool output_loads_checked;
    bool memory_package_checked;
    uint8_t led_max_component;
    uint16_t led_max_total_rgb;
} etp_board_profile_t;
typedef struct {
    uint64_t touch_mask;
    uint64_t probe_mask;
    bool led;
    bool imu;
    bool post_frame_probe;
} etp_pin_claims_t;
void etp_board_reference(etp_board_profile_t *profile);
etp_hw_status_t etp_board_validate_profile(const etp_board_profile_t *profile);
etp_hw_status_t etp_board_validate_claims(const etp_board_profile_t *profile,
                                        const etp_pin_claims_t *claims);
bool etp_board_matches_mac(const etp_board_profile_t *profile, const uint8_t actual_mac[6]);
const char *etp_hw_status_name(etp_hw_status_t status);
#ifdef __cplusplus
}
#endif

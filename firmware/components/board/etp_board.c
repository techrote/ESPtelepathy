#include "etp_board.h"
#include "etp_reference_profile.h"
#include <string.h>
static bool bounded_text(const char *text, size_t capacity)
{
    size_t n = 0;
    while (n < capacity && text[n] != '\0') {
        unsigned char ch = (unsigned char)text[n];
        const bool allowed = (ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') ||
                             (ch >= '0' && ch <= '9') || ch == '_' || ch == '.' ||
                             ch == ':' || ch == '-';
        if (!allowed) return false;
        ++n;
    }
    return n > 0 && n < capacity;
}
static int hex_value(char ch)
{
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    return -1;
}
static bool hash_valid(const char *hash)
{
    for (size_t i = 0; i < 64; ++i) if (hex_value(hash[i]) < 0) return false;
    return hash[64] == '\0';
}
static bool mac_valid(const char *mac)
{
    for (size_t i = 0; i < 17; ++i) {
        if (i % 3 == 2 ? mac[i] != ':' : hex_value(mac[i]) < 0) return false;
    }
    return mac[17] == '\0';
}
bool etp_board_matches_mac(const etp_board_profile_t *profile, const uint8_t actual_mac[6])
{
    if (profile == NULL || actual_mac == NULL || !mac_valid(profile->hardware_id)) return false;
    for (size_t i = 0; i < 6; ++i) {
        unsigned octet = (unsigned)(hex_value(profile->hardware_id[i * 3]) * 16 +
                                    hex_value(profile->hardware_id[i * 3 + 1]));
        if (octet != actual_mac[i]) return false;
    }
    return true;
}
void etp_board_reference(etp_board_profile_t *profile)
{
    if (profile == NULL) return;
    memset(profile, 0, sizeof(*profile));
    memcpy(profile->profile_id, ETP_REFERENCE_PROFILE_ID, sizeof(ETP_REFERENCE_PROFILE_ID));
    profile->stock_touch_mask = ETP_REFERENCE_TOUCH_MASK;
    profile->stock_probe_mask = ETP_REFERENCE_PROBE_MASK;
    profile->led_din_gpio = ETP_REFERENCE_LED_PIN;
    profile->imu_sda_gpio = ETP_REFERENCE_IMU_SDA;
    profile->imu_scl_gpio = ETP_REFERENCE_IMU_SCL;
    profile->imu_int1_gpio = ETP_REFERENCE_IMU_INT1;
    profile->imu_int2_gpio = ETP_REFERENCE_IMU_INT2;
    profile->led_max_component = ETP_LED_MAX_COMPONENT;
    profile->led_max_total_rgb = ETP_LED_MAX_TOTAL_RGB;
    /* Logical default only; never usable for physical output until verified. */
    for (size_t i = 0; i < ETP_BOARD_PIXELS; ++i) profile->logical_to_physical[i] = (uint8_t)i;
}
etp_hw_status_t etp_board_validate_profile(const etp_board_profile_t *profile)
{
    if (profile == NULL || !bounded_text(profile->profile_id, sizeof(profile->profile_id)))
        return ETP_HW_INVALID_ARGUMENT;
    if (strcmp(profile->profile_id, ETP_REFERENCE_PROFILE_ID) != 0)
        return ETP_HW_UNSUPPORTED_MODE;
    if (profile->stock_touch_mask != ETP_REFERENCE_TOUCH_MASK ||
        profile->stock_probe_mask != ETP_REFERENCE_PROBE_MASK ||
        profile->led_din_gpio != ETP_REFERENCE_LED_PIN ||
        profile->imu_sda_gpio != ETP_REFERENCE_IMU_SDA ||
        profile->imu_scl_gpio != ETP_REFERENCE_IMU_SCL ||
        profile->imu_int1_gpio != ETP_REFERENCE_IMU_INT1 ||
        profile->imu_int2_gpio != ETP_REFERENCE_IMU_INT2) return ETP_HW_UNSUPPORTED_MODE;
    if (profile->led_max_component > ETP_LED_MAX_COMPONENT ||
        profile->led_max_total_rgb > ETP_LED_MAX_TOTAL_RGB) return ETP_HW_LIMIT;
    if (profile->purchased_unit_verified &&
        (!bounded_text(profile->physical_board_id, sizeof(profile->physical_board_id)) ||
         !hash_valid(profile->verification_sha256) || !mac_valid(profile->hardware_id)))
        return ETP_HW_UNVERIFIED_BOARD;
    if (profile->led_mapping_verified) {
        uint64_t seen = 0;
        for (size_t i = 0; i < ETP_BOARD_PIXELS; ++i) {
            unsigned index = profile->logical_to_physical[i];
            if (index >= ETP_BOARD_PIXELS || (seen & ETP_GPIO_BIT(index)) != 0)
                return ETP_HW_INVALID_ARGUMENT;
            seen |= ETP_GPIO_BIT(index);
        }
    }
    return ETP_HW_OK;
}
etp_hw_status_t etp_board_validate_claims(const etp_board_profile_t *profile,
                                        const etp_pin_claims_t *claims)
{
    etp_hw_status_t status = etp_board_validate_profile(profile);
    if (status != ETP_HW_OK || claims == NULL)
        return status == ETP_HW_OK ? ETP_HW_INVALID_ARGUMENT : status;
    if (claims->post_frame_probe) return ETP_HW_UNSUPPORTED_MODE; /* H4 unproven. */
    if ((claims->touch_mask & ~profile->stock_touch_mask) != 0 ||
        (claims->probe_mask & ~profile->stock_probe_mask) != 0 ||
        (claims->touch_mask & claims->probe_mask) != 0) return ETP_HW_PIN_CONFLICT;
    uint64_t used = claims->touch_mask | claims->probe_mask;
    if (claims->led) used |= ETP_GPIO_BIT(profile->led_din_gpio);
    if (claims->imu) used |= ETP_GPIO_BIT(profile->imu_sda_gpio) | ETP_GPIO_BIT(profile->imu_scl_gpio) |
                             ETP_GPIO_BIT(profile->imu_int1_gpio) | ETP_GPIO_BIT(profile->imu_int2_gpio);
    if (used == 0) return ETP_HW_OK;
    if (!profile->purchased_unit_verified) return ETP_HW_UNVERIFIED_BOARD;
    if ((used & ~profile->verified_gpio_mask) != 0) return ETP_HW_UNVERIFIED_PIN;
    if ((claims->probe_mask != 0 || claims->led) && !profile->output_loads_checked)
        return ETP_HW_UNVERIFIED_PIN;
    if (claims->probe_mask != 0 && !profile->memory_package_checked)
        return ETP_HW_UNVERIFIED_PIN;
    if (claims->led && (!profile->led_mapping_verified || !profile->led_polarity_verified))
        return ETP_HW_UNVERIFIED_PIN;
    return ETP_HW_OK;
}
const char *etp_hw_status_name(etp_hw_status_t status)
{
    static const char *const names[] = {
        "ok", "invalid_argument", "unverified_board", "unverified_pin", "pin_conflict",
        "unsupported_mode", "limit", "aborted", "timeout", "driver_error", "not_armed", "clock_error"
    };
    return (unsigned)status < sizeof(names) / sizeof(names[0]) ? names[status] : "invalid_status";
}

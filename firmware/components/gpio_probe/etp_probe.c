#include "etp_probe.h"
#include "etp_experiment.h"
#include <string.h>
static uint32_t next_random(uint32_t *state)
{
    *state ^= *state << 13; *state ^= *state >> 17; *state ^= *state << 5;
    return *state;
}
etp_hw_status_t etp_probe_code(etp_code_family_t family, uint32_t seed, unsigned index,
                              uint8_t output[ETP_CODE_MAX_SYMBOLS], size_t *count)
{
    if (output == NULL || count == NULL) return ETP_HW_INVALID_ARGUMENT;
    *count = 0;
    memset(output, 0, ETP_CODE_MAX_SYMBOLS);
    if (family == ETP_CODE_LOW || family == ETP_CODE_HIGH) {
        output[0] = family == ETP_CODE_HIGH; *count = 1;
    } else if (family == ETP_CODE_HADAMARD32) {
        if (index == 0 || index >= 32) return ETP_HW_INVALID_ARGUMENT;
        for (unsigned i = 0; i < 32; ++i) {
            unsigned x = index & i, parity = 0;
            while (x != 0) { parity ^= x & 1U; x >>= 1; }
            output[i] = (uint8_t)(1-parity);
        }
        *count = 32;
    } else if (family == ETP_CODE_PRBS7) {
        if (seed == 0 || seed > 127) return ETP_HW_INVALID_ARGUMENT;
        unsigned state = seed;
        for (unsigned i = 0; i < 127; ++i) {
            output[i] = (uint8_t)(state & 1U);
            unsigned feedback = ((state >> 6) ^ (state >> 5)) & 1U;
            state = ((state << 1) | feedback) & 127U;
        }
        *count = 127;
    } else if (family == ETP_CODE_BALANCED128) {
        uint8_t permutation[128];
        for (unsigned i = 0; i < 128; ++i) permutation[i] = (uint8_t)i;
        uint32_t state = seed != 0 ? seed : UINT32_C(0x6d2b79f5);
        for (unsigned i = 127; i > 0; --i) {
            unsigned j = next_random(&state) % (i+1);
            uint8_t temp = permutation[i]; permutation[i] = permutation[j]; permutation[j] = temp;
        }
        for (unsigned i = 0; i < 64; ++i) output[permutation[i]] = 1;
        *count = 128;
    } else return ETP_HW_UNSUPPORTED_MODE;
    return ETP_HW_OK;
}
etp_hw_status_t etp_probe_validate(const etp_board_profile_t *profile,
                                  const etp_probe_config_t *config)
{
    if (config == NULL || config->pin_mask == 0) return ETP_HW_INVALID_ARGUMENT;
    if (config->symbol_us < 1000 || config->symbol_us > 1000000 || config->symbols == 0 ||
        config->symbols > 4096 ||
        (uint64_t)config->symbol_us * config->symbols > ETP_EXPERIMENT_ACTIVE_MAX_US)
        return ETP_HW_LIMIT;
    uint8_t code[ETP_CODE_MAX_SYMBOLS]; size_t count;
    etp_hw_status_t status = etp_probe_code(config->family, config->seed, config->code_index, code, &count);
    if (status != ETP_HW_OK) return status;
    etp_pin_claims_t claims = {.probe_mask = config->pin_mask};
    return etp_board_validate_claims(profile, &claims);
}

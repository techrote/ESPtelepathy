#pragma once
#include "etp_board.h"
#ifdef __cplusplus
extern "C" {
#endif
#define ETP_CODE_MAX_SYMBOLS 128
typedef enum {
    ETP_CODE_LOW, ETP_CODE_HIGH, ETP_CODE_PRBS7, ETP_CODE_HADAMARD32, ETP_CODE_BALANCED128
} etp_code_family_t;
typedef struct {
    uint64_t pin_mask;
    etp_code_family_t family;
    uint32_t seed;
    uint8_t code_index;
    uint32_t symbol_us;
    uint32_t symbols;
} etp_probe_config_t;
/* Pure code generation. Never configures GPIO or proves recoverable coupling. */
etp_hw_status_t etp_probe_code(etp_code_family_t family, uint32_t seed, unsigned index,
                              uint8_t output[ETP_CODE_MAX_SYMBOLS], size_t *count);
etp_hw_status_t etp_probe_validate(const etp_board_profile_t *profile,
                                  const etp_probe_config_t *config);
#ifdef __cplusplus
}
#endif

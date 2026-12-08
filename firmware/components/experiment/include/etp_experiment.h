#pragma once
#include "etp_board.h"
#ifdef __cplusplus
extern "C" {
#endif
#define ETP_EXPERIMENT_MAX_DURATION_US UINT64_C(30000000)
#define ETP_EXPERIMENT_ACTIVE_MAX_US UINT64_C(5000000)
#define ETP_EXPERIMENT_MAX_LEASE_US UINT64_C(2000000)
typedef struct {
    bool armed;
    uint64_t start_us;
    uint64_t deadline_us;
    uint64_t last_seen_us;
    uint64_t lease_deadline_us;
    uint64_t lease_us;
    etp_pin_claims_t allowed;
    etp_hw_status_t stop_reason;
} etp_experiment_guard_t;
/* Initialize once. Poll before every scan/frame/symbol and after blocking work.
 * Every non-OK result requires the caller to stop its hardware drivers. */
void etp_experiment_init(etp_experiment_guard_t *guard);
etp_hw_status_t etp_experiment_arm(etp_experiment_guard_t *guard,
                                 const etp_board_profile_t *profile,
                                 const etp_pin_claims_t *claims,
                                 uint64_t now_us, uint64_t duration_us,
                                 uint64_t heartbeat_lease_us, bool operator_ack);
etp_hw_status_t etp_experiment_poll(etp_experiment_guard_t *guard, uint64_t now_us);
etp_hw_status_t etp_experiment_heartbeat(etp_experiment_guard_t *guard, uint64_t now_us);
void etp_experiment_abort(etp_experiment_guard_t *guard);
#ifdef __cplusplus
}
#endif

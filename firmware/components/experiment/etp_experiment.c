#include "etp_experiment.h"
#include <string.h>
void etp_experiment_init(etp_experiment_guard_t *guard)
{
    if (guard != NULL) {
        memset(guard, 0, sizeof(*guard));
        guard->stop_reason = ETP_HW_NOT_ARMED;
    }
}
etp_hw_status_t etp_experiment_arm(etp_experiment_guard_t *guard,
                                 const etp_board_profile_t *profile,
                                 const etp_pin_claims_t *claims,
                                 uint64_t now_us, uint64_t duration_us,
                                 uint64_t heartbeat_lease_us, bool operator_ack)
{
    if (guard == NULL || claims == NULL) return ETP_HW_INVALID_ARGUMENT;
    if (guard->armed) return ETP_HW_NOT_ARMED; /* Never extend a running experiment. */
    etp_experiment_init(guard);
    if (!operator_ack) return ETP_HW_NOT_ARMED;
    etp_hw_status_t status = etp_board_validate_claims(profile, claims);
    if (status != ETP_HW_OK) return status;
    uint64_t maximum = claims->led || claims->probe_mask != 0
                           ? ETP_EXPERIMENT_ACTIVE_MAX_US : ETP_EXPERIMENT_MAX_DURATION_US;
    if (duration_us == 0 || duration_us > maximum || heartbeat_lease_us == 0 ||
        heartbeat_lease_us > ETP_EXPERIMENT_MAX_LEASE_US ||
        now_us > UINT64_MAX - duration_us || now_us > UINT64_MAX - heartbeat_lease_us)
        return ETP_HW_LIMIT;
    guard->armed = true;
    guard->start_us = guard->last_seen_us = now_us;
    guard->deadline_us = now_us + duration_us;
    guard->lease_us = heartbeat_lease_us;
    guard->lease_deadline_us = now_us + heartbeat_lease_us;
    guard->allowed = *claims;
    guard->stop_reason = ETP_HW_OK;
    return ETP_HW_OK;
}
etp_hw_status_t etp_experiment_poll(etp_experiment_guard_t *guard, uint64_t now_us)
{
    if (guard == NULL) return ETP_HW_INVALID_ARGUMENT;
    if (!guard->armed)
        return guard->stop_reason == ETP_HW_OK ? ETP_HW_NOT_ARMED : guard->stop_reason;
    if (now_us < guard->last_seen_us) guard->stop_reason = ETP_HW_CLOCK_ERROR;
    else if (now_us >= guard->deadline_us || now_us >= guard->lease_deadline_us)
        guard->stop_reason = ETP_HW_TIMEOUT;
    guard->last_seen_us = now_us;
    if (guard->stop_reason != ETP_HW_OK) guard->armed = false;
    return guard->stop_reason;
}
etp_hw_status_t etp_experiment_heartbeat(etp_experiment_guard_t *guard, uint64_t now_us)
{
    etp_hw_status_t status = etp_experiment_poll(guard, now_us);
    if (status != ETP_HW_OK) return status;
    guard->lease_deadline_us = now_us > UINT64_MAX - guard->lease_us
                                  ? UINT64_MAX : now_us + guard->lease_us;
    return ETP_HW_OK;
}
void etp_experiment_abort(etp_experiment_guard_t *guard)
{
    if (guard != NULL) {
        guard->armed = false;
        guard->stop_reason = ETP_HW_ABORTED;
    }
}

#include "etp_scheduler.h"
#include <stddef.h>
#include <stdint.h>
#include <string.h>
static uint64_t stride(const etp_slot_plan_t *p) { return (uint64_t)p->duration_us + 2ULL * p->guard_us; }
static uint16_t count(const etp_slot_plan_t *p) { return (uint16_t)p->peer_count * p->repeats; }
bool etp_slot_plan_valid(const etp_slot_plan_t *p)
{
    if (!p || !p->experiment_id || !p->peer_count || p->peer_count > 8 || !p->repeats || p->repeats > 64 ||
        !p->duration_us || p->duration_us > 2000000 || !p->guard_us || p->guard_us > 1000000 ||
        p->uncertainty_us > p->guard_us || p->epoch_us < p->guard_us || !p->epoch_us) return false;
    for (unsigned i = 0; i < p->peer_count; ++i)
        if (!p->peers[i] || p->peers[i] > 0xffffffffffffULL || (i && p->peers[i] <= p->peers[i - 1])) return false;
    uint64_t total = stride(p) * count(p);
    return total <= ETP_SCHEDULER_MAX_US && p->epoch_us <= UINT64_MAX - total;
}
bool etp_scheduler_init(etp_scheduler_t *s, const etp_slot_plan_t *p)
{
    if (!s || !etp_slot_plan_valid(p)) return false;
    memset(s, 0, sizeof(*s)); s->plan = *p; return true;
}
bool etp_scheduler_ack(etp_scheduler_t *s, uint64_t peer, uint32_t experiment_id, uint64_t now_us)
{
    if (!s || s->armed || s->aborted || experiment_id != s->plan.experiment_id ||
        now_us >= s->plan.epoch_us - s->plan.guard_us) return false;
    for (unsigned i = 0; i < s->plan.peer_count; ++i)
        if (s->plan.peers[i] == peer) { s->acknowledged |= (uint8_t)(1U << i); return true; }
    return false;
}
bool etp_scheduler_arm(etp_scheduler_t *s, uint64_t now_us)
{
    if (!s || s->aborted || s->armed || s->acknowledged != (uint8_t)((1U << s->plan.peer_count) - 1U) ||
        now_us >= s->plan.epoch_us - s->plan.guard_us) return false;
    s->armed = true; s->last_now_us = now_us; return true;
}
void etp_scheduler_abort(etp_scheduler_t *s) { if (s) { s->aborted = true; s->armed = false; } }
static bool accounted(const etp_scheduler_t *s, uint16_t i) { return (s->accounted[i / 8] & (1U << (i % 8))) != 0; }
static void account(etp_scheduler_t *s, uint16_t i) { s->accounted[i / 8] |= (uint8_t)(1U << (i % 8)); }
bool etp_scheduler_state(etp_scheduler_t *s, uint64_t now_us, bool radio_off_confirmed, etp_slot_state_t *state)
{
    if (!s || !state || now_us < s->last_now_us) return false;
    s->last_now_us = now_us;
    memset(state, 0, sizeof(*state)); state->tx_allowed = true; state->slot = UINT16_MAX;
    if (s->aborted) { state->phase = ETP_SLOT_ABORTED; state->tx_allowed = false; return true; }
    if (!s->armed) { state->phase = ETP_SLOT_UNARMED; return true; }
    const etp_slot_plan_t *p = &s->plan;
    if (now_us < p->epoch_us - p->guard_us) { state->phase = ETP_SLOT_WAITING; return true; }
    uint16_t total_slots = count(p);
    while (s->next_expiry < total_slots) {
        uint64_t end = p->epoch_us + s->next_expiry * stride(p) + p->duration_us;
        if (now_us < end) break;
        if (!accounted(s, s->next_expiry)) { state->missed_slots++; account(s, s->next_expiry); }
        s->next_expiry++;
    }
    uint64_t index = (now_us - (p->epoch_us - p->guard_us)) / stride(p);
    if (index >= total_slots) { state->phase = ETP_SLOT_FINISHED; return true; }
    state->slot = (uint16_t)index;
    state->scheduled_us = p->epoch_us + index * stride(p);
    state->peer = p->peers[index % p->peer_count];
    state->lateness_us = now_us >= state->scheduled_us ? (int64_t)(now_us - state->scheduled_us) :
                         -(int64_t)(state->scheduled_us - now_us);
    state->tx_allowed = !p->radio_quiet;
    state->radio_quiet_confirmed = p->radio_quiet && radio_off_confirmed;
    if (now_us < state->scheduled_us) { state->phase = ETP_SLOT_GUARD_BEFORE; return true; }
    if (now_us - state->scheduled_us >= p->duration_us) { state->phase = ETP_SLOT_GUARD_AFTER; return true; }
    state->phase = ETP_SLOT_CAPTURE;
    state->sample_valid = !p->radio_quiet || radio_off_confirmed;
    if (!accounted(s, (uint16_t)index)) {
        account(s, (uint16_t)index);
        state->probe_allowed = now_us - state->scheduled_us <= p->uncertainty_us && state->sample_valid;
        if (!state->probe_allowed) state->missed_slots++;
    }
    return true;
}
bool etp_clock_map_epoch(uint64_t remote_epoch, int64_t offset_us, uint32_t uncertainty_us,
                         uint64_t valid_until_us, uint64_t now_us, uint32_t guard_us, uint64_t *local_epoch)
{
    if (!local_epoch || uncertainty_us > 1000000 || uncertainty_us > guard_us || now_us >= valid_until_us) return false;
    uint64_t local;
    if (offset_us >= 0) {
        if (remote_epoch > UINT64_MAX - (uint64_t)offset_us) return false;
        local = remote_epoch + (uint64_t)offset_us;
    } else {
        uint64_t negative = (uint64_t)(-(offset_us + 1)) + 1U;
        if (remote_epoch < negative) return false;
        local = remote_epoch - negative;
    }
    if (local <= guard_us || local - guard_us <= now_us || local >= valid_until_us) return false;
    *local_epoch = local; return true;
}

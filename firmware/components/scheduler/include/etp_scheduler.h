#pragma once
#include <stdbool.h>
#include <stdint.h>
#define ETP_SCHEDULER_PEERS 8
#define ETP_SCHEDULER_SLOTS 512
#define ETP_SCHEDULER_MAX_US 60000000ULL
typedef struct {
    uint32_t experiment_id;
    uint64_t epoch_us;
    uint32_t duration_us;
    uint32_t guard_us;
    uint32_t uncertainty_us;
    uint64_t peers[ETP_SCHEDULER_PEERS];
    uint8_t peer_count;
    uint8_t repeats;
    bool radio_quiet;
} etp_slot_plan_t;
typedef enum { ETP_SLOT_UNARMED, ETP_SLOT_WAITING, ETP_SLOT_GUARD_BEFORE,
               ETP_SLOT_CAPTURE, ETP_SLOT_GUARD_AFTER, ETP_SLOT_FINISHED, ETP_SLOT_ABORTED } etp_slot_phase_t;
typedef struct {
    etp_slot_plan_t plan;
    uint8_t acknowledged;
    bool armed;
    bool aborted;
    uint64_t last_now_us;
    uint16_t next_expiry;
    uint8_t accounted[ETP_SCHEDULER_SLOTS / 8];
} etp_scheduler_t;
typedef struct {
    etp_slot_phase_t phase;
    uint16_t slot;
    uint16_t missed_slots;
    uint64_t scheduled_us;
    uint64_t peer;
    int64_t lateness_us;
    bool tx_allowed;
    bool probe_allowed;
    bool sample_valid;
    bool radio_quiet_confirmed;
} etp_slot_state_t;
bool etp_slot_plan_valid(const etp_slot_plan_t *plan);
bool etp_scheduler_init(etp_scheduler_t *scheduler, const etp_slot_plan_t *plan);
bool etp_scheduler_ack(etp_scheduler_t *scheduler, uint64_t peer, uint32_t experiment_id, uint64_t now_us);
bool etp_scheduler_arm(etp_scheduler_t *scheduler, uint64_t now_us);
void etp_scheduler_abort(etp_scheduler_t *scheduler);
/* Local timer polling; missed probes are reported, never replayed. */
bool etp_scheduler_state(etp_scheduler_t *scheduler, uint64_t now_us,
                          bool radio_off_confirmed, etp_slot_state_t *state);
bool etp_clock_map_epoch(uint64_t remote_epoch, int64_t offset_us, uint32_t uncertainty_us,
                         uint64_t valid_until_us, uint64_t now_us, uint32_t guard_us, uint64_t *local_epoch);

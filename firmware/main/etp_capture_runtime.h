#pragma once
/* Default build only reports refusal. Opt-in build still requires actual-unit
 * attestation, matching MAC, explicit ARM and a live operator heartbeat. */
void etp_capture_runtime(void);

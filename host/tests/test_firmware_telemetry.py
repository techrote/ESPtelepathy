"""C serializer golden vector, allocation bounds, loss and 32/64-bit time checks."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from host.esptelepathy_host.telemetry import CaptureState, validate_record

ROOT = Path(__file__).resolve().parents[2]
HARNESS = r'''
#include "etp_telemetry.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static int fail_next;
static bool writer(const char *data,size_t size,void *argument) {
    (void)argument;
    if(fail_next){fail_next=0;return false;}
    return fwrite(data,1,size,stdout)==size;
}
int main(void) {
    static etp_telemetry_t c;
    const char *run="00000000-0000-4000-8000-000000000001";
    const char *session="00000000-0000-4000-8000-000000000002";
    assert(!etp_telemetry_init(&c,writer,NULL,"bad",session,"sim-a","simulated"));
    assert(!etp_telemetry_init(&c,writer,NULL,run,session,"sim-a","invented"));
    assert(etp_telemetry_init(&c,writer,NULL,run,session,"sim-a","simulated"));
    assert(!etp_telemetry_event(&c,0,"event","before identity",0));
    char tiny[4];etp_json_t small;etp_json_begin(&small,tiny,sizeof tiny);
    assert(!etp_json_string(&small,"long","overflow"));
    assert(!etp_json_end(&small));
    char f[256],clock[128],empty[8],configs[128],payload[1600];
    etp_json_t fw,tm,none,cfg,data;
    etp_json_begin(&none,empty,sizeof empty);assert(etp_json_end(&none));
    etp_json_begin(&fw,f,sizeof f);
    assert(etp_json_string(&fw,"git_sha","aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"));
    assert(etp_json_string(&fw,"build_config","synthetic-v1"));
    assert(etp_json_string(&fw,"idf_version","v6.1"));assert(etp_json_end(&fw));
    etp_json_begin(&tm,clock,sizeof clock);
    assert(etp_json_string(&tm,"unit","us"));assert(etp_json_u64(&tm,"bits",64));
    assert(etp_json_string(&tm,"scope","local"));assert(etp_json_end(&tm));
    etp_json_begin(&cfg,configs,sizeof configs);
    assert(etp_json_object(&cfg,"raw-v1",&none));assert(etp_json_end(&cfg));
    etp_json_begin(&data,payload,sizeof payload);
    assert(etp_json_string(&data,"physical_board_id","sim-unit-a"));
    assert(etp_json_string(&data,"hardware_id","sim-mac-a"));
    assert(etp_json_string(&data,"board_profile","synthetic-v1"));
    assert(etp_json_string(&data,"board_verification","simulated"));
    assert(etp_json_string(&data,"role","receiver"));
    assert(etp_json_object(&data,"firmware",&fw));
    assert(etp_json_object(&data,"clock",&tm));
    assert(etp_json_object(&data,"capabilities",&none));
    assert(etp_json_object(&data,"configurations",&cfg));assert(etp_json_end(&data));
    c.sequence=UINT32_MAX-1;
    assert(etp_telemetry_emit(&c,"session",0,NULL,&data));
    assert(!etp_telemetry_emit(&c,"session",0,NULL,&data));
    assert(!etp_telemetry_emit(&c,"unknown",0,NULL,&data));
    etp_telemetry_touch_t s={.channel=1,.available=1,.raw=12345,.valid=true,.reason="ok",
        .config_id="raw-v1",.led_state="off",.radio_state="quiet",
        .scheduled_us=UINT64_C(4294967296),.scan_start_us=UINT64_C(4294967300),
        .scan_end_us=UINT64_C(4294967310)};
    assert(etp_telemetry_touch(&c,&s,"off"));
    s.valid=false;assert(!etp_telemetry_touch(&c,&s,"off"));
    fail_next=1;
    assert(!etp_telemetry_event(&c,UINT64_C(4294967400),"lost","transport rejected",0));
    assert(c.transport_drops==1);
    assert(etp_telemetry_event(&c,UINT64_C(4294967401),"dropped_sample","quote\"slash\\",1));
    assert(!etp_telemetry_event(&c,1,"bad-clock","regression",0));
    assert(etp_telemetry_event(&c,UINT64_MAX,"clock_bound","uint64 exact",0));
    assert(c.sequence==3);
    return 0;
}
'''

@unittest.skipUnless(shutil.which("cc"), "portable C compiler unavailable; required in Linux CI")
class FirmwareTelemetryTests(unittest.TestCase):
    def test_c_vectors_loss_wrap_and_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            harness = root / "telemetry.c"
            harness.write_text(HARNESS, encoding="utf-8")
            binary = root / "telemetry-test"
            subprocess.run(
                ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                 "-fsanitize=undefined", "-fno-sanitize-recover=all",
                 "-I", str(ROOT / "firmware/components/telemetry/include"),
                 str(ROOT / "firmware/components/telemetry/etp_telemetry.c"),
                 str(harness), "-o", str(binary)],
                check=True, capture_output=True, text=True,
            )
            result = subprocess.run([str(binary)], check=True, capture_output=True, text=True)
            records = [validate_record(json.loads(line)) for line in result.stdout.splitlines()]
            self.assertEqual(len(records), 4)
            self.assertEqual([r["seq"] for r in records], [2**32 - 2, 2**32 - 1, 1, 2])
            self.assertEqual(records[1]["t_us"], 4294967310)
            self.assertEqual(records[1]["data"]["raw"], 12345)
            self.assertIsNone(records[1]["data"]["smooth"])
            self.assertEqual(records[2]["data"]["message"], 'quote"slash\\')
            self.assertEqual(records[3]["t_us"], 2**64 - 1)
            state = CaptureState()
            for record in records:
                state.accept(record)
            self.assertEqual(state.gaps, 1)
            self.assertEqual(state.declared_drops, 1)
            self.assertEqual(state.summary()["transport_dropped_records"], 1)

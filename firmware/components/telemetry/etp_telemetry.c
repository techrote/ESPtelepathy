#include "etp_telemetry.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

static bool append(etp_json_t *j, const char *s, size_t n) {
    if (!j || j->failed || j->complete || !s) return false;
    if (n >= j->capacity || j->length >= j->capacity - n) { j->failed=true; return false; }
    memcpy(j->buffer+j->length,s,n); j->length+=n; j->buffer[j->length]=0; return true;
}
static bool literal(etp_json_t *j,const char *s) { return append(j,s,strlen(s)); }
static bool quoted(etp_json_t *j,const char *s) {
    static const char hex[]="0123456789abcdef";
    if (!s) { if (j) j->failed=true; return false; }
    if (!literal(j,"\"")) return false;
    for (size_t i=0;s[i];i++) {
        const unsigned char c=(unsigned char)s[i];
        if (c>=128) { j->failed=true; return false; }
        if (c=='"' || c=='\\') { const char e[2]={'\\',(char)c}; if(!append(j,e,2))return false; }
        else if(c<32 || c==127) {
            const char e[6]={'\\','u','0','0',hex[c>>4],hex[c&15]};
            if(!append(j,e,6))return false;
        } else if(!append(j,s+i,1))return false;
    }
    return literal(j,"\"");
}
static bool key(etp_json_t *j,const char *s) {
    if (!j || j->failed || j->complete)return false;
    if (!j->first && !literal(j,","))return false;
    j->first=false; return quoted(j,s) && literal(j,":");
}
void etp_json_begin(etp_json_t *j,char *b,size_t n) {
    if(!j)return;
    *j=(etp_json_t){.buffer=b,.capacity=n,.first=true};
    if(!b || n<3) {j->failed=true;return;}
    b[0]=0;(void)literal(j,"{");
}
bool etp_json_string(etp_json_t *j,const char *k,const char *v) {return key(j,k)&&quoted(j,v);}
bool etp_json_u64(etp_json_t *j,const char *k,uint64_t v) {
    char b[24];int n=snprintf(b,sizeof b,"%" PRIu64,v);
    return n>0 && (size_t)n<sizeof b && key(j,k)&&literal(j,b);
}
bool etp_json_i64(etp_json_t *j,const char *k,int64_t v) {
    char b[24];int n=snprintf(b,sizeof b,"%" PRId64,v);
    return n>0 && (size_t)n<sizeof b && key(j,k)&&literal(j,b);
}
bool etp_json_bool(etp_json_t *j,const char *k,bool v) {return key(j,k)&&literal(j,v?"true":"false");}
bool etp_json_null(etp_json_t *j,const char *k) {return key(j,k)&&literal(j,"null");}
bool etp_json_object(etp_json_t *j,const char *k,const etp_json_t *v) {
    if(!j||!v||!v->complete||v->failed||j==v){if(j)j->failed=true;return false;}
    return key(j,k)&&append(j,v->buffer,v->length);
}
bool etp_json_end(etp_json_t *j) {
    if(!literal(j,"}"))return false;
    j->complete=true;return true;
}
static bool identifier(const char *s,size_t capacity) {
    if(!s)return false;
    for(size_t i=0;i<capacity;i++){
        const unsigned char c=(unsigned char)s[i];
        if(!c)return i>0;
        if(c<32||c>=127)return false;
    }return false;
}
static bool canonical_uuid(const char *s) {
    if(!identifier(s,37)||strlen(s)!=36)return false;
    for(size_t i=0;i<36;i++) {
        if(i==8||i==13||i==18||i==23){if(s[i]!='-')return false;}
        else if(!((s[i]>='0'&&s[i]<='9')||(s[i]>='a'&&s[i]<='f')))return false;
    }return true;
}
bool etp_telemetry_init(etp_telemetry_t *c,etp_telemetry_writer_t writer,void *arg,
                        const char *run,const char *session,const char *board,const char *evidence) {
    if(!c||!writer||!canonical_uuid(run)||!canonical_uuid(session)||!identifier(board,65)||!evidence)return false;
    if(strcmp(evidence,"measured")&&strcmp(evidence,"derived")&&strcmp(evidence,"simulated")&&strcmp(evidence,"hypothesis"))return false;
    memset(c,0,sizeof *c);c->writer=writer;c->argument=arg;
    memcpy(c->run_id,run,37);memcpy(c->session_id,session,37);strcpy(c->board_id,board);strcpy(c->evidence,evidence);
    return true;
}
static bool known(const char *family) {
    static const char *const list[]={"session","touch_sample","led_state","led_tx","gpio_probe",
        "espnow_rx","espnow_tx","imu_sample","pose_truth","event"};
    if(!family)return false;
    for(size_t i=0;i<sizeof list/sizeof list[0];i++)if(!strcmp(list[i],family))return true;
    return false;
}
bool etp_telemetry_emit(etp_telemetry_t *c,const char *family,uint64_t now,
                        const char *stimulus,const etp_json_t *data) {
    if(!c||!c->writer||!known(family)||!data||data->failed||!data->complete||
        (c->has_time&&now<c->last_us))return false;
    const bool session=!strcmp(family,"session");
    if((!c->has_session&&!session)||(c->has_session&&session))return false;
    if(stimulus&&!identifier(stimulus,129))return false;
    etp_json_t j;etp_json_begin(&j,c->line,sizeof c->line-1);
    (void)etp_json_string(&j,"schema","esptelepathy.capture");
    (void)etp_json_u64(&j,"schema_version",1);
    (void)etp_json_string(&j,"record",family);
    (void)etp_json_string(&j,"evidence",c->evidence);
    (void)etp_json_string(&j,"run_id",c->run_id);
    (void)etp_json_string(&j,"session_id",c->session_id);
    (void)etp_json_string(&j,"board_id",c->board_id);
    (void)etp_json_u64(&j,"seq",c->sequence++);
    (void)etp_json_u64(&j,"t_us",now);
    (void)etp_json_u64(&j,"transport_drops",c->transport_drops);
    if(stimulus)(void)etp_json_string(&j,"stimulus_id",stimulus);
    else (void)etp_json_null(&j,"stimulus_id");
    (void)etp_json_object(&j,"data",data);
    const bool encoded=etp_json_end(&j);c->last_us=now;c->has_time=true;
    if(!encoded){c->transport_drops++;return false;}
    c->line[j.length++]='\n';c->line[j.length]=0;
    if(!c->writer(c->line,j.length,c->argument)){c->transport_drops++;return false;}
    if(session)c->has_session=true;
    return true;
}
bool etp_telemetry_event(etp_telemetry_t *c,uint64_t now,const char *kind,const char *message,uint64_t drops) {
    char buffer[1400];etp_json_t j;etp_json_begin(&j,buffer,sizeof buffer);
    (void)etp_json_string(&j,"kind",kind);(void)etp_json_string(&j,"message",message);
    (void)etp_json_u64(&j,"dropped_records",drops);
    return etp_json_end(&j)&&etp_telemetry_emit(c,"event",now,NULL,&j);
}
bool etp_telemetry_touch(etp_telemetry_t *c,const etp_telemetry_touch_t *s,const char *stimulus) {
    if(!s||s->channel<1||s->channel>14||!s->reason||s->scan_end_us<s->scan_start_us||(s->available&~15U))return false;
    if(s->valid&&(!(s->available&1U)||strcmp(s->reason,"ok")))return false;
    if(!s->valid&&!strcmp(s->reason,"ok"))return false;
    char buffer[1200];etp_json_t j;etp_json_begin(&j,buffer,sizeof buffer);
    (void)etp_json_u64(&j,"channel",s->channel);(void)etp_json_u64(&j,"gpio",s->channel);
    static const char *const names[4]={"raw","smooth","benchmark","proximity"};
    const uint32_t values[4]={s->raw,s->smooth,s->benchmark,s->proximity};
    for(size_t i=0;i<4;i++) {
        if(s->available&(1U<<i))(void)etp_json_u64(&j,names[i],values[i]);
        else (void)etp_json_null(&j,names[i]);
    }
    (void)etp_json_bool(&j,"valid",s->valid);(void)etp_json_string(&j,"reason",s->reason);
    (void)etp_json_string(&j,"config_id",s->config_id);(void)etp_json_string(&j,"led_state",s->led_state);
    (void)etp_json_string(&j,"radio_state",s->radio_state);(void)etp_json_bool(&j,"denoise",s->denoise);
    (void)etp_json_bool(&j,"filter_enabled",s->filter_enabled);
    (void)etp_json_u64(&j,"scheduled_us",s->scheduled_us);(void)etp_json_u64(&j,"scan_start_us",s->scan_start_us);
    (void)etp_json_u64(&j,"scan_end_us",s->scan_end_us);(void)etp_json_i64(&j,"driver_error",s->driver_error);
    (void)etp_json_u64(&j,"hardware_timeout_mask",s->hardware_timeout_mask);
    return etp_json_end(&j)&&etp_telemetry_emit(c,"touch_sample",s->scan_end_us,stimulus,&j);
}

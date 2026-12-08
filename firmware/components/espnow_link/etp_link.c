#include "etp_link.h"
#include <limits.h>
#include <string.h>
static uint16_t rd16(const uint8_t *p) { return ((uint16_t)p[0] << 8) | p[1]; }
static uint32_t rd32(const uint8_t *p) { return ((uint32_t)rd16(p) << 16) | rd16(p + 2); }
static uint64_t rd64(const uint8_t *p) { return ((uint64_t)rd32(p) << 32) | rd32(p + 4); }
static void wr16(uint8_t *p, uint16_t v) { p[0]=(uint8_t)(v>>8); p[1]=(uint8_t)v; }
static void wr32(uint8_t *p, uint32_t v) { wr16(p,(uint16_t)(v>>16)); wr16(p+2,(uint16_t)v); }
static void wr64(uint8_t *p, uint64_t v) { wr32(p,(uint32_t)(v>>32)); wr32(p+4,(uint32_t)v); }
static bool valid_id(uint64_t value) { return value != 0 && value <= 0xffffffffffffULL; }
static uint32_t sat_add(uint32_t a, uint32_t b) { return UINT32_MAX-a < b ? UINT32_MAX : a+b; }
static uint32_t crc32(const uint8_t *data, size_t length)
{
    uint32_t crc=UINT32_MAX;
    for (size_t i=0; i<length; ++i) {
        crc ^= data[i];
        for (unsigned bit=0; bit<8; ++bit) crc=(crc>>1) ^ (0xedb88320U & (0U-(crc&1U)));
    }
    return crc ^ UINT32_MAX;
}
static bool payload_valid(const etp_link_message_t *m)
{
    const uint8_t *p=m->payload;
    if (m->kind==ETP_MSG_HELLO) {
        if (m->payload_len!=20 || p[0]!=1 || p[1]>3 || p[2]>2 || p[3]) return false;
        bool end=false;
        for (unsigned i=4; i<20; ++i) {
            if (!p[i]) { if (i==4) return false; end=true; }
            else if (end || p[i]<33 || p[i]>126) return false;
        }
        return end;
    }
    if (m->kind==ETP_MSG_ANNOUNCE) {
        if (m->payload_len!=40) return false;
        uint64_t epoch=rd64(p+4);
        uint32_t duration=rd32(p+12), guard=rd32(p+16), uncertainty=rd32(p+20);
        uint8_t slot=p[32], count=p[33], repeats=p[34], probe=p[35];
        if (!rd32(p) || !epoch || !duration || duration>2000000 || !guard || guard>1000000 ||
            uncertainty>guard || !valid_id(rd64(p+24)) || !count || count>8 || slot>=count ||
            !repeats || repeats>64 || probe>2) return false;
        uint64_t total=(uint64_t)(duration+2U*guard)*count*repeats;
        return total<=60000000ULL && epoch<=UINT64_MAX-total;
    }
    if (m->kind==ETP_MSG_ACK) {
        if (m->payload_len!=24 || !rd32(p) || p[8]>1 || p[9] || p[10] || p[11]) return false;
        return !p[8] || (rd64(p+12)!=0 && rd32(p+20)<=1000000);
    }
    if (m->kind==ETP_MSG_OBSERVATION) {
        if (m->payload_len!=56) return false;
        int16_t dx=(int16_t)rd16(p+8), dy=(int16_t)rd16(p+10);
        uint8_t q=p[12], status=p[13];
        uint16_t confidence=rd16(p+14);
        uint32_t ttl=rd32(p+16), uncertainty=rd32(p+52);
        if (!valid_id(rd64(p)) || q>3 || status>3 || confidence>32767 || !ttl || ttl>10000 ||
            dx < -8192 || dx>8192 || dy < -8192 || dy>8192 || uncertainty>ttl*1000U) return false;
        if (status!=1 && (dx || dy || q || confidence)) return false;
        if (status==1) {
            uint8_t any=0;
            for (unsigned i=20; i<52; ++i) any|=p[i];
            if (!any) return false;
        }
        return true;
    }
    return m->kind==ETP_MSG_STATUS && m->payload_len==8;
}
static bool message_valid(const etp_link_message_t *m)
{
    return m && m->evidence<=3 && valid_id(m->sender_id) && m->boot_id!=0 &&
           (m->capabilities & ~63U)==0 && m->payload_len<=ETP_LINK_MAX_PAYLOAD && payload_valid(m);
}
etp_link_result_t etp_link_encode(const etp_link_message_t *m, uint8_t *output, size_t capacity, size_t *length)
{
    if (length) *length=0;
    if (!message_valid(m) || !output || !length || capacity<48U+m->payload_len) return ETP_LINK_MALFORMED;
    memcpy(output,"ETP1",4);
    output[4]=1; output[5]=m->kind; output[6]=m->evidence; output[7]=0;
    wr64(output+8,m->sender_id); wr64(output+16,m->boot_id);
    wr32(output+24,m->seq); wr32(output+28,m->capabilities); wr64(output+32,m->sender_t_us);
    wr16(output+40,m->payload_len); output[42]=0; output[43]=0;
    memcpy(output+44,m->payload,m->payload_len);
    wr32(output+44+m->payload_len,crc32(output,44U+m->payload_len));
    *length=48U+m->payload_len; return ETP_LINK_OK;
}
etp_link_result_t etp_link_decode(const uint8_t *input, size_t length, etp_link_message_t *m)
{
    if (!input || !m || length<48 || length>ETP_LINK_MAX_PACKET || memcmp(input,"ETP1",4) ||
        input[4]!=1 || input[6]>3 || input[7] || input[42] || input[43]) return ETP_LINK_MALFORMED;
    uint16_t n=rd16(input+40);
    if (n>ETP_LINK_MAX_PAYLOAD || length!=48U+n || rd32(input+length-4)!=crc32(input,length-4)) return ETP_LINK_MALFORMED;
    etp_link_message_t parsed={0};
    parsed.kind=input[5]; parsed.evidence=input[6]; parsed.sender_id=rd64(input+8); parsed.boot_id=rd64(input+16);
    parsed.seq=rd32(input+24); parsed.capabilities=rd32(input+28); parsed.sender_t_us=rd64(input+32);
    parsed.payload_len=n; memcpy(parsed.payload,input+44,n);
    if (!message_valid(&parsed)) return ETP_LINK_MALFORMED;
    *m=parsed; return ETP_LINK_OK;
}
bool etp_link_make_hello(etp_link_message_t *m, const char *label, uint8_t role, uint8_t verification)
{
    if (!m || !label || role>3 || verification>2) return false;
    size_t n=0;
    while (n<16 && label[n]) {
        if ((unsigned char)label[n]<33 || (unsigned char)label[n]>126) return false;
        ++n;
    }
    if (!n || n==16) return false;
    m->kind=ETP_MSG_HELLO; m->payload_len=20; memset(m->payload,0,sizeof(m->payload));
    m->payload[0]=1; m->payload[1]=role; m->payload[2]=verification; memcpy(m->payload+4,label,n); return true;
}
uint64_t etp_link_mac_id(const uint8_t mac[6])
{
    if (!mac) return 0;
    uint64_t value=0;
    for (unsigned i=0; i<6; ++i) value=(value<<8)|mac[i];
    return value;
}
void etp_link_peers_init(etp_link_peers_t *peers) { if (peers) memset(peers,0,sizeof(*peers)); }
static etp_link_result_t reject(etp_link_peers_t *peers, etp_link_result_t result)
{
    peers->rejected=sat_add(peers->rejected,1); return result;
}
etp_link_result_t etp_link_receive(etp_link_peers_t *peers, const uint8_t *packet, size_t length,
                                   const uint8_t mac[6], uint64_t now_us, int8_t rssi,
                                   etp_link_message_t *message, uint32_t *loss)
{
    if (loss) *loss=0;
    if (!peers || !message || !loss || !mac) return ETP_LINK_MALFORMED;
    if (now_us<peers->now_us) return reject(peers,ETP_LINK_CLOCK_REGRESSED);
    peers->now_us=now_us;
    etp_link_message_t m;
    if (etp_link_decode(packet,length,&m)!=ETP_LINK_OK) return reject(peers,ETP_LINK_MALFORMED);
    if ((mac[0]&1U) || m.sender_id!=etp_link_mac_id(mac)) return reject(peers,ETP_LINK_IDENTITY_MISMATCH);
    etp_link_peer_t *p=NULL, *empty=NULL;
    for (unsigned i=0; i<ETP_LINK_MAX_PEERS; ++i) {
        if (peers->peers[i].used && peers->peers[i].sender_id==m.sender_id) p=&peers->peers[i];
        if (!peers->peers[i].used && !empty) empty=&peers->peers[i];
    }
    if (!p) {
        if (m.kind!=ETP_MSG_HELLO) return reject(peers,ETP_LINK_HELLO_REQUIRED);
        if (!empty) return reject(peers,ETP_LINK_CAPACITY);
        p=empty; memset(p,0,sizeof(*p)); p->used=true; p->sender_id=m.sender_id; p->boot_id=m.boot_id;
        p->evidence=m.evidence; memcpy(p->label,m.payload+4,16);
    } else {
        if (p->evidence!=m.evidence) return reject(peers,ETP_LINK_EVIDENCE_CHANGED);
        if (p->boot_id==m.boot_id && p->capabilities!=m.capabilities) return reject(peers,ETP_LINK_CAPABILITIES_CHANGED);
        if (p->boot_id!=m.boot_id) {
            for (unsigned i=0; i<p->retired_count; ++i)
                if (p->retired_boots[i]==m.boot_id) return reject(peers,ETP_LINK_RETIRED_BOOT);
            if (m.kind!=ETP_MSG_HELLO) return reject(peers,ETP_LINK_HELLO_REQUIRED);
            if (p->retired_count>=ETP_LINK_MAX_RETIRED_BOOTS) return reject(peers,ETP_LINK_BOOT_HISTORY_FULL);
            p->retired_boots[p->retired_count++]=p->boot_id; p->boot_id=m.boot_id; p->reboots++;
            memcpy(p->label,m.payload+4,16);
        } else {
            uint32_t delta=m.seq-p->seq;
            if (!delta) { p->duplicates=sat_add(p->duplicates,1); return reject(peers,ETP_LINK_DUPLICATE); }
            if (delta>=0x80000000U) { p->reordered=sat_add(p->reordered,1); return reject(peers,ETP_LINK_OUT_OF_ORDER); }
            if (m.sender_t_us<p->sender_t_us) return reject(peers,ETP_LINK_CLOCK_REGRESSED);
            *loss=delta-1; p->lost=sat_add(p->lost,*loss);
        }
    }
    p->seq=m.seq; p->capabilities=m.capabilities; p->sender_t_us=m.sender_t_us; p->last_rx_us=now_us; p->rssi=rssi;
    *message=m; return ETP_LINK_OK;
}
bool etp_link_peer_stale(const etp_link_peer_t *peer, uint64_t now_us)
{
    return !peer || !peer->used || now_us<peer->last_rx_us || now_us-peer->last_rx_us>=ETP_LINK_MAX_AGE_US;
}

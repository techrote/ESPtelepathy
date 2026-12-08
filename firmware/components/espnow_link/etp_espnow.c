#include "etp_espnow.h"
#include "sdkconfig.h"
#include <stddef.h>
#include <string.h>
#if CONFIG_ETP_EXPERIMENTAL_ESPNOW
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_now.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#define RX_QUEUE_SIZE 8
#define TX_MIN_INTERVAL_US 50000ULL
#define OPERATOR_LEASE_US 2000000ULL
static StaticQueue_t queue_storage;
static uint8_t queue_bytes[RX_QUEUE_SIZE * sizeof(etp_espnow_record_t)];
static QueueHandle_t receive_queue;
static StaticSemaphore_t control_storage;
static SemaphoreHandle_t control;
static portMUX_TYPE callback_lock=portMUX_INITIALIZER_UNLOCKED;
static StaticTask_t watchdog_storage;
static StackType_t watchdog_stack[2048];
static bool watchdog_alive, wifi_initialized, now_initialized, session_active, radio_running;
static bool tx_pending, expired, quiet_confirmed, sent_before;
static uint64_t deadline_us, operator_lease_us, last_tx_us;
static uint8_t configured_channel, destinations[ETP_LINK_MAX_PEERS][6];
static unsigned destination_count;
static uint32_t queue_dropped, malformed_dropped, tx_success, tx_failed;
static esp_err_t last_error;
static etp_link_peers_t peers;
static const uint8_t broadcast[6]={255,255,255,255,255,255};
static void increment(uint32_t *p) { if (*p!=UINT32_MAX) ++*p; }
static void on_receive(const esp_now_recv_info_t *info, const uint8_t *data, int length)
{
    if (!info || !info->src_addr || !data || length<48 || length>ETP_LINK_MAX_PACKET) {
        portENTER_CRITICAL(&callback_lock); increment(&malformed_dropped); portEXIT_CRITICAL(&callback_lock);
        return;
    }
    etp_espnow_record_t record={0};
    memcpy(record.mac,info->src_addr,6);
    record.rssi=info->rx_ctrl ? info->rx_ctrl->rssi : -127;
    record.received_us=(uint64_t)esp_timer_get_time(); record.length=(uint16_t)length;
    memcpy(record.packet,data,(size_t)length);
    if (!receive_queue || xQueueSend(receive_queue,&record,0)!=pdPASS) {
        portENTER_CRITICAL(&callback_lock); increment(&queue_dropped); portEXIT_CRITICAL(&callback_lock);
    }
}
static void on_send(const esp_now_send_info_t *info, esp_now_send_status_t status)
{
    (void)info;
    portENTER_CRITICAL(&callback_lock);
    tx_pending=false;
    if (status==ESP_NOW_SEND_SUCCESS) increment(&tx_success); else increment(&tx_failed);
    portEXIT_CRITICAL(&callback_lock);
}
static esp_err_t add_destination(const uint8_t mac[6])
{
    if (esp_now_is_peer_exist(mac)) return ESP_OK;
    esp_now_peer_info_t peer={0};
    memcpy(peer.peer_addr,mac,6); peer.channel=configured_channel; peer.ifidx=WIFI_IF_STA;
    peer.encrypt=false; /* CRC/MAC matching is not authentication. No remote GPIO dispatch. */
    return esp_now_add_peer(&peer);
}
static esp_err_t start_transport(void)
{
    esp_err_t r=esp_wifi_start();
    if (r!=ESP_OK) return r;
    radio_running=true; quiet_confirmed=false;
    r=esp_wifi_set_channel(configured_channel,WIFI_SECOND_CHAN_NONE);
    if (r!=ESP_OK) return r;
    r=esp_now_init();
    if (r!=ESP_OK) return r;
    now_initialized=true;
    r=esp_now_register_recv_cb(on_receive);
    if (r!=ESP_OK) return r;
    r=esp_now_register_send_cb(on_send);
    if (r!=ESP_OK) return r;
    r=add_destination(broadcast);
    if (r!=ESP_OK) return r;
    for (unsigned i=0; i<destination_count; ++i) {
        r=add_destination(destinations[i]);
        if (r!=ESP_OK) return r;
    }
    return ESP_OK;
}
static esp_err_t stop_transport(void)
{
    esp_err_t first=ESP_OK;
    if (now_initialized) {
        esp_now_unregister_recv_cb(); esp_now_unregister_send_cb();
        first=esp_now_deinit(); now_initialized=false;
    }
    esp_err_t stopped=radio_running ? esp_wifi_stop() : ESP_OK;
    if (stopped==ESP_OK) { radio_running=false; quiet_confirmed=true; }
    else quiet_confirmed=false;
    portENTER_CRITICAL(&callback_lock); tx_pending=false; portEXIT_CRITICAL(&callback_lock);
    return first!=ESP_OK ? first : stopped;
}
static bool lease_live(uint64_t now) { return session_active && now<deadline_us && now<operator_lease_us; }
static esp_err_t end_session(void)
{
    session_active=false;
    esp_err_t r=stop_transport();
    if (wifi_initialized && !radio_running) {
        esp_err_t deinit=esp_wifi_deinit();
        if (r==ESP_OK) r=deinit;
        if (deinit==ESP_OK) wifi_initialized=false;
    }
    return r;
}
static void deadline_watchdog(void *unused)
{
    (void)unused;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(20));
        if (xSemaphoreTake(control,pdMS_TO_TICKS(20))!=pdTRUE) continue;
        if (session_active && !lease_live((uint64_t)esp_timer_get_time())) {
            expired=true; last_error=end_session();
        }
        xSemaphoreGive(control);
    }
}
esp_err_t etp_espnow_start(const etp_espnow_config_t *config)
{
    if (!config || !config->operator_acknowledged || !config->actual_board_verified ||
        !config->physical_board_id || !config->physical_board_id[0] || config->channel<1 ||
        config->channel>11 || !config->duration_ms || config->duration_ms>60000) return ESP_ERR_INVALID_ARG;
    size_t identity_length=0;
    while (identity_length<49 && config->physical_board_id[identity_length]) {
        unsigned char c=(unsigned char)config->physical_board_id[identity_length++];
        if (c<33 || c>126) return ESP_ERR_INVALID_ARG;
    }
    if (identity_length>48) return ESP_ERR_INVALID_ARG;
    if (!control) control=xSemaphoreCreateMutexStatic(&control_storage);
    if (!control || xSemaphoreTake(control,pdMS_TO_TICKS(100))!=pdTRUE) return ESP_ERR_TIMEOUT;
    if (session_active || wifi_initialized) { xSemaphoreGive(control); return ESP_ERR_INVALID_STATE; }
    if (!receive_queue) receive_queue=xQueueCreateStatic(RX_QUEUE_SIZE,sizeof(etp_espnow_record_t),queue_bytes,&queue_storage);
    if (!receive_queue) { xSemaphoreGive(control); return ESP_ERR_NO_MEM; }
    xQueueReset(receive_queue); etp_link_peers_init(&peers);
    configured_channel=config->channel; destination_count=0; sent_before=false; expired=false; quiet_confirmed=false;
    portENTER_CRITICAL(&callback_lock);
    queue_dropped=0; malformed_dropped=0; tx_success=0; tx_failed=0; tx_pending=false;
    portEXIT_CRITICAL(&callback_lock);
    esp_err_t r=nvs_flash_init(); /* Never erase NVS to hide an initialization error. */
    if (r==ESP_OK) r=esp_netif_init();
    if (r==ESP_OK) { r=esp_event_loop_create_default(); if (r==ESP_ERR_INVALID_STATE) r=ESP_OK; }
    if (r==ESP_OK) {
        wifi_init_config_t init=WIFI_INIT_CONFIG_DEFAULT();
        r=esp_wifi_init(&init); if (r==ESP_OK) wifi_initialized=true;
    }
    if (r==ESP_OK) r=esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (r==ESP_OK) r=esp_wifi_set_mode(WIFI_MODE_STA);
    if (r==ESP_OK) r=esp_wifi_set_ps(WIFI_PS_NONE);
    if (r==ESP_OK) r=start_transport();
    if (r==ESP_OK) {
        uint64_t now=(uint64_t)esp_timer_get_time();
        deadline_us=now+(uint64_t)config->duration_ms*1000; operator_lease_us=now+OPERATOR_LEASE_US;
        session_active=true;
        if (!watchdog_alive) {
            watchdog_alive=xTaskCreateStatic(deadline_watchdog,"etp-radio-stop",sizeof(watchdog_stack),NULL,
                                              tskIDLE_PRIORITY+1,watchdog_stack,&watchdog_storage)!=NULL;
            if (!watchdog_alive) { session_active=false; r=ESP_ERR_NO_MEM; }
        }
    }
    if (r!=ESP_OK) end_session();
    last_error=r; xSemaphoreGive(control); return r;
}
esp_err_t etp_espnow_stop(void)
{
    if (!control) return ESP_OK;
    if (xSemaphoreTake(control,pdMS_TO_TICKS(100))!=pdTRUE) return ESP_ERR_TIMEOUT;
    esp_err_t r=end_session(); last_error=r; xSemaphoreGive(control); return r;
}
esp_err_t etp_espnow_operator_heartbeat(void)
{
    if (!control || xSemaphoreTake(control,pdMS_TO_TICKS(100))!=pdTRUE) return ESP_ERR_INVALID_STATE;
    uint64_t now=(uint64_t)esp_timer_get_time();
    esp_err_t r=ESP_ERR_INVALID_STATE;
    if (lease_live(now)) { operator_lease_us=now+OPERATOR_LEASE_US; r=ESP_OK; }
    xSemaphoreGive(control); return r;
}
esp_err_t etp_espnow_set_quiet(bool quiet)
{
    if (!control || xSemaphoreTake(control,pdMS_TO_TICKS(100))!=pdTRUE) return ESP_ERR_INVALID_STATE;
    esp_err_t r=ESP_ERR_INVALID_STATE;
    if (lease_live((uint64_t)esp_timer_get_time())) {
        portENTER_CRITICAL(&callback_lock); bool pending=tx_pending; portEXIT_CRITICAL(&callback_lock);
        if (pending) r=ESP_ERR_INVALID_STATE;
        else if (quiet) r=stop_transport();
        else if (!radio_running) { r=start_transport(); if (r!=ESP_OK) stop_transport(); }
        else r=ESP_OK;
    }
    last_error=r; xSemaphoreGive(control); return r;
}
esp_err_t etp_espnow_send(const uint8_t destination[6], const etp_link_message_t *message)
{
    if (!destination || !message || !control) return ESP_ERR_INVALID_ARG;
    uint8_t bytes[ETP_LINK_MAX_PACKET]; size_t length=0;
    if (etp_link_encode(message,bytes,sizeof(bytes),&length)!=ETP_LINK_OK) return ESP_ERR_INVALID_ARG;
    if (xSemaphoreTake(control,pdMS_TO_TICKS(100))!=pdTRUE) return ESP_ERR_TIMEOUT;
    uint64_t now=(uint64_t)esp_timer_get_time();
    portENTER_CRITICAL(&callback_lock); bool pending=tx_pending; portEXIT_CRITICAL(&callback_lock);
    if (!lease_live(now) || !radio_running || quiet_confirmed || pending ||
        (sent_before && now-last_tx_us<TX_MIN_INTERVAL_US)) { xSemaphoreGive(control); return ESP_ERR_INVALID_STATE; }
    uint8_t source_mac[6];
    esp_err_t r=esp_wifi_get_mac(WIFI_IF_STA,source_mac);
    if (r==ESP_OK && message->sender_id!=etp_link_mac_id(source_mac)) r=ESP_ERR_INVALID_ARG;
    bool is_broadcast=memcmp(destination,broadcast,6)==0;
    if (r==ESP_OK && !is_broadcast) {
        if ((destination[0]&1U) || !etp_link_mac_id(destination)) r=ESP_ERR_INVALID_ARG;
        bool known=false;
        for (unsigned i=0; i<destination_count; ++i) known |= memcmp(destination,destinations[i],6)==0;
        if (!known && r==ESP_OK) {
            if (destination_count>=ETP_LINK_MAX_PEERS) r=ESP_ERR_NO_MEM;
            else { r=add_destination(destination); if (r==ESP_OK) memcpy(destinations[destination_count++],destination,6); }
        }
    }
    if (r==ESP_OK) {
        portENTER_CRITICAL(&callback_lock); tx_pending=true; portEXIT_CRITICAL(&callback_lock);
        r=esp_now_send(destination,bytes,length);
        if (r!=ESP_OK) {
            portENTER_CRITICAL(&callback_lock); tx_pending=false; increment(&tx_failed); portEXIT_CRITICAL(&callback_lock);
        }
        last_tx_us=now; sent_before=true;
    }
    last_error=r; xSemaphoreGive(control); return r;
}
bool etp_espnow_poll(etp_espnow_record_t *record)
{
    if (!record || !receive_queue || xQueueReceive(receive_queue,record,0)!=pdPASS) return false;
    record->result=etp_link_receive(&peers,record->packet,record->length,record->mac,record->received_us,
                                    record->rssi,&record->message,&record->missing_packets);
    return true;
}
void etp_espnow_stats(etp_espnow_stats_t *stats)
{
    if (!stats) return;
    memset(stats,0,sizeof(*stats));
    if (!control || xSemaphoreTake(control,pdMS_TO_TICKS(100))!=pdTRUE) { stats->last_error=ESP_ERR_INVALID_STATE; return; }
    stats->running=session_active && radio_running; stats->quiet_confirmed=quiet_confirmed;
    stats->expired=expired; stats->last_error=last_error;
    portENTER_CRITICAL(&callback_lock);
    stats->tx_pending=tx_pending; stats->queue_dropped=queue_dropped; stats->malformed_dropped=malformed_dropped;
    stats->tx_success=tx_success; stats->tx_failed=tx_failed;
    portEXIT_CRITICAL(&callback_lock); xSemaphoreGive(control);
}
#else
esp_err_t etp_espnow_start(const etp_espnow_config_t *config) { (void)config; return ESP_ERR_NOT_SUPPORTED; }
esp_err_t etp_espnow_stop(void) { return ESP_OK; }
esp_err_t etp_espnow_operator_heartbeat(void) { return ESP_ERR_NOT_SUPPORTED; }
esp_err_t etp_espnow_set_quiet(bool quiet) { (void)quiet; return ESP_ERR_NOT_SUPPORTED; }
esp_err_t etp_espnow_send(const uint8_t destination[6], const etp_link_message_t *message)
{ (void)destination; (void)message; return ESP_ERR_NOT_SUPPORTED; }
bool etp_espnow_poll(etp_espnow_record_t *record) { (void)record; return false; }
void etp_espnow_stats(etp_espnow_stats_t *stats)
{ if (stats) { memset(stats,0,sizeof(*stats)); stats->last_error=ESP_ERR_NOT_SUPPORTED; } }
#endif

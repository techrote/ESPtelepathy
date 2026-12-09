/* Actual parent runtime + synthetic SDK/transport. No physical recordings.
 * The telemetry-init seam asserts the runtime's physical evidence request,
 * then gives every generated fixture record simulated evidence before emission.
 * Neither a board, serial port, RTOS task nor peripheral is accessed. */
#include <assert.h>
#include <fcntl.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "esp_app_desc.h"
#include "esp_mac.h"
#include "etp_telemetry.h"
#include "etp_touch_idf.h"
#include "freertos/queue.h"
#include "freertos/task.h"

#define etp_telemetry_init etp_telemetry_real_init
#include "telemetry_under_test.c"
#undef etp_telemetry_init

static unsigned requested_measured;
bool etp_telemetry_init(etp_telemetry_t *context, etp_telemetry_writer_t writer, void *arg,
                        const char *run, const char *session, const char *board,
                        const char *evidence)
{
    assert(strcmp(evidence,"measured")==0);
    ++requested_measured;
    return etp_telemetry_real_init(context,writer,arg,run,session,board,"simulated");
}

static int fake_fcntl(int fd, int operation, ...);
static ssize_t fake_read(int fd, void *buffer, size_t count);
static int fake_puts(const char *line);
#define fcntl fake_fcntl
#define read fake_read
#define puts fake_puts
#include "runtime_under_test.c"
#undef fcntl
#undef read
#undef puts

#define MAX_CAPTURED 128
static char captured[MAX_CAPTURED][ETP_TELEMETRY_LINE_CAPACITY];
static size_t captured_count, maximum_queue_depth, maximum_line_bytes;
static uint64_t fake_clock_us;
static unsigned opens, scans, closes, loops, loop_limit, tasks_created;
static bool wrong_mac, timeout_scan;
static bool usb_install_failure, stdin_failure, queue_init_failure, tx_task_failure;
static bool usb_installed, usb_vfs_driver;
static unsigned usb_installs, usb_uses, usb_releases, usb_uninstalls;
static unsigned stdin_configs, console_reads, startup_step;
static const char *input;
static size_t input_offset;
static jmp_buf loop_exit;
static const char run_id[]="00000000-0000-4000-8000-000000000001";
static const char session_id[]="00000000-0000-4000-8000-000000000002";

static void collect(const char *line, size_t length)
{
    assert(length>0 && length<ETP_TELEMETRY_LINE_CAPACITY);
    assert(captured_count<MAX_CAPTURED);
    assert(line[length-1]=='\n');
    memcpy(captured[captured_count],line,length);
    captured[captured_count][length]='\0';
    if(length>maximum_line_bytes)maximum_line_bytes=length;
    ++captured_count;
}

static int fake_puts(const char *line)
{
    const size_t length=strlen(line);
    char complete[ETP_TELEMETRY_LINE_CAPACITY];
    assert(length+1<sizeof complete);
    memcpy(complete,line,length);complete[length]='\n';
    collect(complete,length+1);
    return 0;
}

esp_err_t usb_serial_jtag_driver_install(usb_serial_jtag_driver_config_t *config)
{
    assert(startup_step==0 && !usb_installed && opens==0);
    assert(config && config->rx_buffer_size==256 && config->tx_buffer_size==256);
    ++usb_installs;startup_step=1;
    if(usb_install_failure)return ESP_FAIL;
    usb_installed=true;
    return ESP_OK;
}
void usb_serial_jtag_vfs_use_driver(void)
{
    assert(startup_step==1 && usb_installed && stdin_configs==0);
    ++usb_uses;usb_vfs_driver=true;startup_step=2;
}
void usb_serial_jtag_vfs_use_nonblocking(void)
{
    assert(usb_installed && usb_vfs_driver);
    ++usb_releases;usb_vfs_driver=false;
}
esp_err_t usb_serial_jtag_driver_uninstall(void)
{
    assert(usb_installed && !usb_vfs_driver);
    ++usb_uninstalls;usb_installed=false;
    return ESP_OK;
}

QueueHandle_t xQueueCreateStatic(UBaseType_t capacity, UBaseType_t item_size,
                                  uint8_t *storage, StaticQueue_t *control)
{
    assert(startup_step==3 && usb_installed && usb_vfs_driver);
    assert(capacity==8 && item_size==sizeof(tx_message_t));
    if(queue_init_failure)return NULL;
    *control=(StaticQueue_t){.storage=storage,.capacity=capacity,.item_size=item_size};
    return control;
}
BaseType_t xQueueSend(QueueHandle_t queue, const void *item, TickType_t timeout)
{
    assert(queue && timeout==0);
    if(queue->count==queue->capacity)return pdFALSE;
    memcpy(queue->storage+queue->tail*queue->item_size,item,queue->item_size);
    queue->tail=(queue->tail+1)%queue->capacity;
    ++queue->count;
    if(queue->count>maximum_queue_depth)maximum_queue_depth=queue->count;
    return pdTRUE;
}
BaseType_t xQueueReceive(QueueHandle_t queue, void *item, TickType_t timeout)
{
    (void)timeout;
    if(!queue || !queue->count)return pdFALSE;
    memcpy(item,queue->storage+queue->head*queue->item_size,queue->item_size);
    queue->head=(queue->head+1)%queue->capacity;
    --queue->count;
    return pdTRUE;
}
BaseType_t xTaskCreate(void (*entry)(void *), const char *name, uint32_t stack,
                         void *arg, UBaseType_t priority, void *handle)
{
    (void)arg;(void)priority;(void)handle;
    assert(startup_step==3 && usb_installed && usb_vfs_driver);
    assert(entry!=NULL && strcmp(name,"etp_tx")==0 && stack>=sizeof(tx_message_t));
    if(tx_task_failure)return pdFALSE;
    ++tasks_created;
    return pdPASS; /* Deliberately do not create a real thread or run the TX loop. */
}
void vTaskDelay(TickType_t ticks)
{
    fake_clock_us+=(uint64_t)ticks*portTICK_PERIOD_MS*1000;
    if(++loops>=loop_limit)longjmp(loop_exit,1);
}
int64_t esp_timer_get_time(void) { return (int64_t)fake_clock_us; }
const esp_app_desc_t *esp_app_get_description(void)
{
    static const esp_app_desc_t descriptor={.version="synthetic-runtime-test",.idf_ver="v6.1"};
    return &descriptor;
}
esp_err_t esp_efuse_mac_get_default(uint8_t *mac)
{
    const uint8_t fixed[6]={2,0,0,0,0,1};
    memcpy(mac,fixed,sizeof fixed);
    if(wrong_mac)mac[5]=2;
    return ESP_OK;
}
static int fake_fcntl(int fd, int operation, ...)
{
    assert(startup_step==2 && usb_installed && usb_vfs_driver);
    ++stdin_configs;startup_step=3;
    assert(fd==STDIN_FILENO && operation==F_SETFL);
    va_list args;va_start(args,operation);
    assert(va_arg(args,int)==O_NONBLOCK);
    va_end(args);
    return stdin_failure ? -1 : 0;
}
static ssize_t fake_read(int fd, void *buffer, size_t count)
{
    assert(startup_step==3 && usb_installed && usb_vfs_driver);
    ++console_reads;
    assert(fd==STDIN_FILENO && count==1);
    if(!input || !input[input_offset])return 0;
    *(char *)buffer=input[input_offset++];
    return 1;
}

etp_hw_status_t etp_touch_idf_open(etp_touch_idf_t *ctx, const etp_board_profile_t *p,
                                   const etp_touch_config_t *config,
                                   etp_experiment_guard_t *lease)
{
    assert(!ctx->opened && etp_touch_validate(p,config)==ETP_HW_OK);
    assert(lease->armed && config->sample_period_us==1000000 && config->timeout_ms==100);
    assert(!config->filter_enabled && !config->denoise_enabled && !config->proximity_mask);
    ctx->config=*config;ctx->scan_index=0;ctx->opened=true;++opens;
    return ETP_HW_OK;
}
void etp_touch_idf_close(etp_touch_idf_t *ctx)
{
    if(ctx->opened)++closes;
    ctx->opened=false;
}
etp_hw_status_t etp_touch_idf_scan(etp_touch_idf_t *ctx, etp_experiment_guard_t *lease,
                                   uint64_t scheduled, etp_touch_sample_t *samples,
                                   size_t capacity, size_t *count)
{
    assert(ctx->opened && lease->armed && capacity>=7);
    const uint64_t start=fake_clock_us;
    fake_clock_us+=70000; /* Synthetic 7x10ms tick-polling model, not a measurement. */
    ++scans;*count=7;
    for(unsigned i=0;i<7;++i){
        etp_touch_sample_begin(&samples[i],(uint8_t)(i+1),&ctx->config,
                               ctx->scan_index,scheduled,start);
        samples[i].raw=10000+i+scans;
        samples[i].available=ETP_TOUCH_RAW_AVAILABLE;
        samples[i].hardware_timeout_mask=timeout_scan ? (1U<<3) : 0;
        etp_touch_sample_finish(&samples[i],&ctx->config,fake_clock_us,
                                timeout_scan ? ETP_HW_TIMEOUT : ETP_HW_OK);
    }
    ++ctx->scan_index;
    return timeout_scan ? ETP_HW_TIMEOUT : ETP_HW_OK;
}

static void drain(void)
{
    tx_message_t message;
    while(xQueueReceive(tx_queue,&message,0)==pdTRUE)collect(message.text,message.length);
}
static void boot(const char *script, unsigned rounds)
{
    input=script;input_offset=loops=0;loop_limit=rounds;
    if(setjmp(loop_exit)==0)etp_capture_runtime();
    if(usb_install_failure || stdin_failure || queue_init_failure || tx_task_failure){
        assert(tasks_created==0 && opens==0 && console_reads==0);
        assert(!usb_installed && !usb_vfs_driver);
    }else assert(tasks_created==1 && usb_installed && usb_vfs_driver);
    drain();
}
static void arm_for(unsigned duration_ms)
{
    char line[160];
    const int n=snprintf(line,sizeof line,"ARM %s %s %u PRESENT",run_id,session_id,duration_ms);
    assert(n>0 && (size_t)n<sizeof line);
    command(line);drain();
}
static void assert_stopped(void)
{
    assert(!active && !receiver.opened && !guard.armed);
    assert(opens==closes);
}
static void print_array(const char *key, const char *prefix, bool quoted)
{
    printf(",\"%s\":[",key);
    bool first=true;
    const size_t length=strlen(prefix);
    for(size_t i=0;i<captured_count;++i){
        if(strncmp(captured[i],prefix,length))continue;
        if(length==0 && captured[i][0]!='{')continue;
        if(!first)putchar(',');
        first=false;
        const char *value=captured[i]+length;
        size_t n=strlen(value);
        if(n && value[n-1]=='\n')--n;
        if(quoted)putchar('"');
        printf("%.*s",(int)n,value);
        if(quoted)putchar('"');
    }
    putchar(']');
}

int main(int argc, char **argv)
{
    assert(argc==2);
    const char *name=argv[1];
    fake_clock_us=1000000;
    if(!strcmp(name,"wrong_mac"))wrong_mac=true;
    usb_install_failure=!strcmp(name,"usb_install_failure");
    stdin_failure=!strcmp(name,"stdin_failure");
    queue_init_failure=!strcmp(name,"queue_init_failure");
    tx_task_failure=!strcmp(name,"tx_task_failure");
    if(usb_install_failure || stdin_failure || queue_init_failure || tx_task_failure){
        boot("",1);assert_stopped();
    }else if(!strcmp(name,"malformed")){
        char script[400];
        int n=snprintf(script,sizeof script,"ARM %s %s 30000 PRESENT\n",run_id,session_id);
        assert(n>0);memset(script+n,'x',200);script[n+200]='\n';script[n+201]='\0';
        boot(script,4);assert(opens==1 && scans==0);assert_stopped();
    }else{
        boot("",1);
        if(!strcmp(name,"info")){
            assert(!active && opens==0);command("INFO");drain();
        }else if(!strcmp(name,"refusal") || !strcmp(name,"wrong_mac")){
            assert(!profile_ready());arm_for(30000);assert(opens==0);assert_stopped();
        }else if(!strcmp(name,"missing_pin")){
            profile.verified_gpio_mask &= ~ETP_GPIO_BIT(7);
            arm_for(30000);assert(opens==0);assert_stopped();
        }else if(!strcmp(name,"bounds")){
            arm_for(999);arm_for(30001);command("ARM invalid invalid 1000 PRESENT");
            command("ARM missing-owner-presence");drain();assert(opens==0);assert_stopped();
        }else if(!strcmp(name,"numeric_bounds")){
            static const char *const malformed[]={
                "4294968296", "+1000", "-1000", "01000", "1000x", "99999"
            };
            for(size_t i=0;i<sizeof malformed/sizeof malformed[0];++i){
                char line[160];
                const int n=snprintf(line,sizeof line,"ARM %s %s %s PRESENT",
                                     run_id,session_id,malformed[i]);
                assert(n>0 && (size_t)n<sizeof line);
                command(line);drain();assert(opens==0);assert_stopped();
            }
        }else if(!strcmp(name,"minimum_duration") || !strcmp(name,"maximum_duration")){
            const unsigned duration=!strcmp(name,"minimum_duration") ? 1000 : 30000;
            arm_for(duration);assert(active && opens==1);
            assert(guard.deadline_us-guard.start_us==(uint64_t)duration*1000);
            command("ABORT");drain();assert_stopped();
        }else{
            arm_for(!strcmp(name,"capture") ? 5000 : 30000);
            assert(active && guard.armed && opens==1 && receiver.opened);
            if(!strcmp(name,"capture")){
                for(unsigned i=0;i<5;++i){
                    fake_clock_us=next_scan_us;command("HEARTBEAT");scan_if_due();drain();
                }
                fake_clock_us=guard.deadline_us;scan_if_due();drain();
                assert(scans==5);assert_stopped();
            }else if(!strcmp(name,"heartbeat")){
                fake_clock_us=guard.lease_deadline_us;scan_if_due();drain();
                command("HEARTBEAT");assert(scans==0);assert_stopped();
            }else if(!strcmp(name,"renew_and_abort")){
                const uint64_t deadline=guard.deadline_us;
                fake_clock_us=guard.start_us+1500000;command("HEARTBEAT");
                assert(guard.lease_deadline_us==fake_clock_us+2000000);
                assert(guard.deadline_us==deadline);
                command("ABORT");drain();assert_stopped();
            }else if(!strcmp(name,"overflow")){
                for(unsigned i=0;i<TX_DEPTH;++i)assert(enqueue("test-fill\n",10,NULL));
                fake_clock_us=next_scan_us;scan_if_due();
                assert(telemetry.transport_drops>=1 && maximum_queue_depth==TX_DEPTH);
                assert_stopped();drain();
            }else if(!strcmp(name,"missed_slots")){
                for(unsigned i=0;i<3;++i){
                    fake_clock_us=next_scan_us;command("HEARTBEAT");scan_if_due();drain();
                }
                fake_clock_us=next_scan_us+500000;command("HEARTBEAT");
                fake_clock_us=next_scan_us+1500000;command("HEARTBEAT");
                scan_if_due();drain();assert(scans==4 && active);
                command("ABORT");drain();assert_stopped();
            }else if(!strcmp(name,"hardware_timeout")){
                timeout_scan=true;fake_clock_us=next_scan_us;scan_if_due();drain();
                assert(scans==1);assert_stopped();
            }else assert(!"unknown scenario");
        }
    }
    assert(maximum_queue_depth<=TX_DEPTH && maximum_line_bytes<ETP_TELEMETRY_LINE_CAPACITY);
    printf("{\"case\":\"%s\",\"evidence\":\"simulated\",\"opens\":%u,\"scans\":%u,"
           "\"closes\":%u,\"requested_measured\":%u,\"maximum_queue_depth\":%zu,"
           "\"maximum_line_bytes\":%zu,\"transport_drops\":%" PRIu64,
           name,opens,scans,closes,requested_measured,maximum_queue_depth,
           maximum_line_bytes,telemetry.transport_drops);
    printf(",\"usb_installs\":%u,\"usb_uses\":%u,\"usb_releases\":%u,"
           "\"usb_uninstalls\":%u,\"stdin_configs\":%u,\"console_reads\":%u,"
           "\"usb_installed\":%s,\"usb_vfs_driver\":%s",
           usb_installs,usb_uses,usb_releases,usb_uninstalls,stdin_configs,console_reads,
           usb_installed?"true":"false",usb_vfs_driver?"true":"false");
    print_array("capabilities","ESPTELEPATHY_CAPABILITIES ",false);
    print_array("statuses","ESPTELEPATHY_STATUS ",true);
    print_array("records","",false);
    puts("}");
    return 0;
}

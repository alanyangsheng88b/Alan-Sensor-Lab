#include "alan_node.h"
#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <sys/time.h>
#include "cJSON.h"
#include "esp_event.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "mqtt_client.h"

static esp_mqtt_client_handle_t client;
static alan_node_config_t config;
static atomic_bool online;
static char device[49], command_topic[160], ack_topic[160];
static char seen[16][33];
static bool outcome[16];
static unsigned cursor;
static int64_t last_heartbeat;

static bool name_ok(const char *s) {
    if (!s || !*s || strlen(s)>48) return false;
    for (;*s;s++) {
        const char c=*s;
        if (!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||c=='_'||c=='-')) return false;
    }
    return true;
}
static bool request_ok(const char *s) {
    if (!s || strlen(s)!=32) return false;
    for (;*s;s++) if (!((*s>='0'&&*s<='9')||(*s>='a'&&*s<='f'))) return false;
    return true;
}
static void ack(const char *id,bool ok) {
    char body[100];
    snprintf(body,sizeof body,"{\"request_id\":\"%s\",\"status\":\"%s\"}",id,ok?"applied":"rejected");
    esp_mqtt_client_publish(client,ack_topic,body,0,1,0);
}
static void receive(esp_mqtt_event_handle_t e) {
    if (e->retain || e->current_data_offset!=0 || e->total_data_len!=e->data_len ||
        e->data_len<=0 || e->data_len>512 || e->topic_len!=(int)strlen(command_topic) ||
        memcmp(e->topic,command_topic,e->topic_len)!=0) return;
    char buf[513];
    memcpy(buf,e->data,e->data_len); buf[e->data_len]=0;
    if (memchr(buf,0,e->data_len)) return;
    cJSON *doc=cJSON_ParseWithLengthOpts(buf,e->data_len+1,NULL,1);
    if (!doc || !cJSON_IsObject(doc)) { cJSON_Delete(doc); return; }
    const cJSON *id=cJSON_GetObjectItemCaseSensitive(doc,"request_id");
    const cJSON *value=cJSON_GetObjectItemCaseSensitive(doc,"value");
    const cJSON *sent=cJSON_GetObjectItemCaseSensitive(doc,"sent_at");
    const cJSON *ttl=cJSON_GetObjectItemCaseSensitive(doc,"ttl_ms");
    if (!cJSON_IsString(id)||!request_ok(id->valuestring)) { cJSON_Delete(doc); return; }
    unsigned mask=0; bool fields_ok=true;
    for (cJSON *x=doc->child;x;x=x->next) {
        unsigned bit=!strcmp(x->string,"request_id")?1:!strcmp(x->string,"value")?2:
            !strcmp(x->string,"sent_at")?4:!strcmp(x->string,"ttl_ms")?8:0;
        if (!bit||(mask&bit)) { fields_ok=false; break; }
        mask|=bit;
    }
    struct timeval now; gettimeofday(&now,NULL);
    double age=cJSON_IsNumber(sent)?(double)now.tv_sec+now.tv_usec/1000000.0-sent->valuedouble:1e20;
    bool valid=fields_ok&&mask==15&&cJSON_IsNumber(value)&&isfinite(value->valuedouble)&&
        value->valuedouble>=0&&value->valuedouble<=1&&cJSON_IsNumber(ttl)&&
        isfinite(ttl->valuedouble)&&ttl->valuedouble>=1&&ttl->valuedouble<=1000&&
        now.tv_sec>=1700000000&&isfinite(age)&&age>=-.2&&age<=ttl->valuedouble/1000.0;
    // Never reapply a QoS 1 duplicate, even when the original acknowledgement was lost.
    for (unsigned k=0;k<16;k++) if (!strcmp(seen[k],id->valuestring)) {
        ack(id->valuestring,outcome[k]); cJSON_Delete(doc); return;
    }
    bool applied=valid&&atomic_load(&online)&&config.apply&&config.apply(value->valuedouble);
    unsigned n=cursor++%16;
    memcpy(seen[n],id->valuestring,33); outcome[n]=applied;
    ack(id->valuestring,applied); cJSON_Delete(doc);
}
static void event(void *arg,esp_event_base_t base,int32_t event_id,void *data) {
    (void)arg;(void)base;
    esp_mqtt_event_handle_t e=data;
    switch (event_id) {
    case MQTT_EVENT_CONNECTED:
        if(config.safe) config.safe();
        if (esp_mqtt_client_subscribe(client,command_topic,1)>=0) atomic_store(&online,true);
        break;
    case MQTT_EVENT_DISCONNECTED:
    case MQTT_EVENT_ERROR:
        atomic_store(&online,false); if(config.safe) config.safe(); break;
    case MQTT_EVENT_DATA: receive(e); break;
    default: break;
    }
}
esp_err_t alan_node_start(const alan_node_config_t *cfg) {
    if (client) return ESP_ERR_INVALID_STATE;
    if (!cfg||!cfg->uri||strncmp(cfg->uri,"mqtts://",8)||strchr(cfg->uri,'@')||
        !cfg->ca_pem||!strstr(cfg->ca_pem,"BEGIN CERTIFICATE")||!cfg->password||!*cfg->password||
        !name_ok(cfg->device_id)||!name_ok(cfg->command)||!strcmp(cfg->device_id,"gateway")||
        !strncmp(cfg->device_id,"rdk-",4)||!strncmp(cfg->device_id,"osc-",4)||time(NULL)<1700000000)
        return ESP_ERR_INVALID_ARG;
    config=*cfg; strcpy(device,cfg->device_id);
    snprintf(command_topic,sizeof command_topic,"alan/v1/device/%s/command/%s",device,cfg->command);
    snprintf(ack_topic,sizeof ack_topic,"alan/v1/device/%s/ack/%s",device,cfg->command);
    if(config.safe) config.safe();
    esp_mqtt_client_config_t c={
        .broker.address.uri=cfg->uri,
        .broker.verification.certificate=cfg->ca_pem,
        .credentials.username=device,
        .credentials.authentication.password=cfg->password,
        .session.keepalive=10,
        .network.timeout_ms=3000,
        .network.reconnect_timeout_ms=3000
    };
    client=esp_mqtt_client_init(&c);
    if (!client) return ESP_ERR_NO_MEM;
    esp_err_t r=esp_mqtt_client_register_event(client,ESP_EVENT_ANY_ID,event,NULL);
    if (r==ESP_OK) r=esp_mqtt_client_start(client);
    if (r!=ESP_OK) {esp_mqtt_client_destroy(client);client=NULL;}
    return r;
}
bool alan_node_publish(const char *signal,double value) {
    if (!client||!atomic_load(&online)||!name_ok(signal)||!isfinite(value)||fabs(value)>1e9) return false;
    char topic[160],body[64];
    snprintf(topic,sizeof topic,"alan/v1/device/%s/telemetry/%s",device,signal);
    snprintf(body,sizeof body,"{\"value\":%.8g}",value);
    return esp_mqtt_client_publish(client,topic,body,0,0,0)>=0;
}
void alan_node_poll(void) {
    int64_t now=esp_timer_get_time();
    if (!atomic_load(&online)||now-last_heartbeat<2000000) return;
    last_heartbeat=now;
    alan_node_publish("heartbeat",1);
    alan_node_publish("uptime_s",now/1000000.0);
    wifi_ap_record_t ap;
    if (esp_wifi_sta_get_ap_info(&ap)==ESP_OK) alan_node_publish("rssi",ap.rssi);
}

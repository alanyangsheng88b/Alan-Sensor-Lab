/* Independent demo firmware. Does not drive GPIO or erase existing NVS on failure. */
#include <string.h>
#include <stdatomic.h>
#include <time.h>
#include "alan_node.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "esp_sntp.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/event_groups.h"
#include "nvs_flash.h"
#include "nvs.h"

static EventGroupHandle_t net;
static char ssid[33],psk[65],uri[256],device[49],password[129],ca[4096];
static atomic_int setpoint_milli;
static bool get(nvs_handle_t h,const char *key,char *dst,size_t n) {
    return nvs_get_str(h,key,dst,&n)==ESP_OK;
}
static void event(void *arg,esp_event_base_t base,int32_t id,void *data) {
    (void)arg;(void)data;
    if(base==WIFI_EVENT&&id==WIFI_EVENT_STA_START) esp_wifi_connect();
    if(base==WIFI_EVENT&&id==WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(net,1); atomic_store(&setpoint_milli,0); esp_wifi_connect();
    }
    if(base==IP_EVENT&&id==IP_EVENT_STA_GOT_IP) xEventGroupSetBits(net,1);
}
static bool apply(double value) { atomic_store(&setpoint_milli,(int)(value*1000+.5)); return true; }
static void safe(void) { atomic_store(&setpoint_milli,0); }
void app_main(void) {
    if (nvs_flash_init()!=ESP_OK) {ESP_LOGE("alan","NVS unavailable; not erased");return;}
    nvs_handle_t h;
    if(nvs_open("alan_gateway",NVS_READONLY,&h)!=ESP_OK) {ESP_LOGW("alan","Provision private NVS locally first");return;}
    bool ok=get(h,"ssid",ssid,sizeof ssid)&&get(h,"wifi_psk",psk,sizeof psk)&&
        get(h,"broker_uri",uri,sizeof uri)&&get(h,"device_id",device,sizeof device)&&
        get(h,"mqtt_password",password,sizeof password)&&get(h,"ca_pem",ca,sizeof ca);
    nvs_close(h);
    if (!ok||!*ssid||!*psk) {ESP_LOGW("alan","Incomplete provisioning");return;}
    net=xEventGroupCreate(); if(!net) return;
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    if(!esp_netif_create_default_wifi_sta()) return;
    wifi_init_config_t init=WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT,ESP_EVENT_ANY_ID,event,NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT,IP_EVENT_STA_GOT_IP,event,NULL));
    wifi_config_t w={0}; memcpy(w.sta.ssid,ssid,strlen(ssid)); memcpy(w.sta.password,psk,strlen(psk));
    w.sta.threshold.authmode=WIFI_AUTH_WPA2_PSK;
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA,&w));
    ESP_ERROR_CHECK(esp_wifi_start());
    xEventGroupWaitBits(net,1,pdFALSE,pdTRUE,portMAX_DELAY);
    esp_sntp_setoperatingmode(SNTP_OPMODE_POLL);
    esp_sntp_setservername(0,"pool.ntp.org"); esp_sntp_init();
    // Fail closed until clock is valid for TLS and command expiry.
    while(time(NULL)<1700000000) vTaskDelay(pdMS_TO_TICKS(1000));
    alan_node_config_t c={.uri=uri,.device_id=device,.password=password,.ca_pem=ca,
        .command="setpoint",.apply=apply,.safe=safe};
    if(alan_node_start(&c)!=ESP_OK) {ESP_LOGE("alan","MQTTS start rejected");return;}
    for(;;) {
        alan_node_poll();
        alan_node_publish("setpoint",atomic_load(&setpoint_milli)/1000.0);
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}

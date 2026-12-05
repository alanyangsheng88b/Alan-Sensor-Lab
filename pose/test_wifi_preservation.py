"""Compile current production Wi-Fi scan/save/reconnect functions with explicit mocks.
No device access; dummy credentials only; complements real LVGL keyboard tests.
"""
from pathlib import Path
import hashlib,json,re,subprocess,tempfile,tarfile
root=Path(__file__).resolve().parent.parent;source=(root/'firmware/esp32-receiver/firmware/main/APP/yolo_wireless.c').read_text()
with tarfile.open(root/'.private/pose-backups/20261027-202943/source.tar.gz') as t:stable=t.extractfile('firmware/esp32-receiver/firmware/main/APP/yolo_wireless.c').read().decode()
def function(text,name):
    match=re.search(r'(?:static\s+)?(?:bool|void|lv_obj_t\s*\*)\s*'+re.escape(name)+r'\([^;]*?\)\s*\{',text)
    if not match:raise ValueError(name)
    # Braces in these functions' strings are absent; all prefixes are source audited.
    start=match.start();pos=text.index('{',match.start());depth=1;i=pos+1
    while depth:
        if text[i]=='{':depth+=1
        elif text[i]=='}':depth-=1
        i+=1
    return text[start:i]
identical=['event_cb','save_profiles','load_profiles','connect_profile','scan_clicked','show_keyboard','password_event','keyboard_event','selected','refresh_list','save_clicked','forget_clicked','close_clicked','refresh_network_metadata','yw_show_settings','publish_scan','yw_init']
report={}
for name in identical:
    a=function(source,name);b=function(stable,name);assert a==b,name;report[name]=hashlib.sha256(a.encode()).hexdigest()
prefix=lambda s:s[s.index('void yw_poll(void){'):s.index(' if(sock<0||!connected)return;')]
assert prefix(source)==prefix(stable),'Wi-Fi poll/reconnect prefix changed'
assert 'nvs_flash_erase' not in source
out=root/'validation/2026-10-27-pose-v3';(out/'wifi-preservation.json').write_text(json.dumps({'identical_functions':report,'poll_reconnect_prefix_identical':True,'nvs_erase_present':False},indent=2)+'\n')
preamble=r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define MAX_NETWORKS 5
#define SCAN_MAX 16
#define OFFLINE_US 3000000LL
#define ESP_OK 0
#define ESP_FAIL 1
#define NVS_READWRITE 1
#define NVS_READONLY 0
#define WIFI_IF_STA 0
#define IP_EVENT 10
#define WIFI_EVENT 11
#define IP_EVENT_STA_GOT_IP 1
#define WIFI_EVENT_STA_DISCONNECTED 2
#define WIFI_EVENT_SCAN_DONE 3
#define LV_OBJ_FLAG_HIDDEN 1
static struct {uint32_t magic;unsigned count;struct {char ssid[33],password[65];}net[5];}profiles;
typedef int esp_err_t;typedef int nvs_handle_t;typedef int esp_event_base_t;typedef int lv_event_t;typedef int lv_obj_t;
typedef struct {unsigned char ssid[33];}wifi_ap_record_t;
typedef struct {struct {unsigned char ssid[32],password[64];struct {bool capable,required;}pmf_cfg;}sta;}wifi_config_t;
static bool ready=true,connected,scan_done,scan_busy,setup_prompted,ui_online;
static int profile_index=-1,sock=1;
static int64_t last_connect,last_event,disconnected_since,last_metadata,fake_now=10000000;
static char selected_ssid[33],message_text[160],input[65];
static lv_obj_t object,*keyboard=&object,*password=&object,*panel,*net_list,*network_metadata;
static wifi_ap_record_t aps[16];static unsigned ap_count;
static unsigned scans,refreshes,connects,disconnects,config_calls,sets,commits;
static wifi_config_t captured;static int open_result,set_result,commit_result,scan_result;static unsigned char persisted[sizeof profiles];static bool exists;
static int64_t esp_timer_get_time(void){return fake_now;}
static void set_message(const char*s){snprintf(message_text,sizeof message_text,"%s",s);}
static int nvs_open(const char*n,int mode,nvs_handle_t*h){assert(!strcmp(n,"digua_wifi"));*h=1;return open_result?open_result:(!exists&&mode==NVS_READONLY?ESP_FAIL:ESP_OK);}
static int nvs_set_blob(nvs_handle_t h,const char*k,const void*p,size_t n){assert(!strcmp(k,"profiles")&&n==sizeof profiles);sets++;if(!set_result){memcpy(persisted,p,n);exists=true;}return set_result;}
static int nvs_get_blob(nvs_handle_t h,const char*k,void*p,size_t*n){memcpy(p,persisted,sizeof profiles);*n=sizeof profiles;return ESP_OK;}
static int nvs_commit(nvs_handle_t h){commits++;return commit_result;}
static void nvs_close(nvs_handle_t h){}
static int esp_wifi_disconnect(void){disconnects++;return ESP_OK;}
static int esp_wifi_set_config(int mode,wifi_config_t*c){captured=*c;config_calls++;return ESP_OK;}
static int esp_wifi_connect(void){connects++;return ESP_OK;}
static int esp_wifi_scan_start(void*c,bool block){assert(!block);scans++;return scan_result;}
static int esp_wifi_scan_get_ap_records(uint16_t*n,wifi_ap_record_t*p){*n=2;strcpy((char*)p[0].ssid,"test-net-a");strcpy((char*)p[1].ssid,"test-net-b");return ESP_OK;}
static void refresh_list(void){refreshes++;}
static void refresh_network_metadata(void){last_metadata=fake_now;}
static void yw_show_settings(void){setup_prompted=true;}
static void sg_network_status(const char*s,bool b){}
static const char*lv_textarea_get_text(lv_obj_t*p){return input;}
static void lv_obj_add_flag(lv_obj_t*p,int f){}
'''
functions='\n'.join(function(source,n) for n in ['event_cb','save_profiles','load_profiles','connect_profile','scan_clicked','save_clicked','forget_clicked','publish_scan'])
functions+='\n'+prefix(source)+'\n}\n'
main=r'''
int main(void){
 load_profiles();assert(profiles.count==0&&profiles.magic==0x594f4c31);
 scan_clicked(NULL);assert(scans==1&&scan_busy);scan_clicked(NULL);assert(scans==1);event_cb(NULL,WIFI_EVENT,WIFI_EVENT_SCAN_DONE,NULL);assert(scan_done);net_list=&object;publish_scan();assert(ap_count==2&&!scan_busy&&!scan_done&&refreshes==1);
 scan_result=ESP_FAIL;scan_clicked(NULL);assert(!scan_busy);scan_result=0;
 strcpy(selected_ssid,"test-net-a");strcpy(input,"123");save_clicked(NULL);assert(profiles.count==0&&connects==0);
 strcpy(input,"public-dummy");save_clicked(NULL);assert(profiles.count==1&&connects==1&&sets==1&&commits==1);assert(!strcmp((char*)captured.sta.ssid,"test-net-a"));assert(!strcmp((char*)captured.sta.password,"public-dummy"));
 strcpy(input,"new-public-dummy");save_clicked(NULL);assert(profiles.count==1&&connects==2);
 set_result=ESP_FAIL;strcpy(input,"will-not-save");save_clicked(NULL);assert(profiles.count==1&&connects==2&&!strcmp(profiles.net[0].password,"new-public-dummy"));set_result=0;
 memset(&profiles,0,sizeof profiles);load_profiles();assert(profiles.count==1&&!strcmp(profiles.net[0].password,"new-public-dummy"));
 strcpy(selected_ssid,"open-test");input[0]=0;save_clicked(NULL);assert(profiles.count==2&&captured.sta.password[0]==0);
 event_cb(NULL,IP_EVENT,IP_EVENT_STA_GOT_IP,NULL);assert(connected);event_cb(NULL,WIFI_EVENT,WIFI_EVENT_STA_DISCONNECTED,NULL);assert(!connected);
 profile_index=0;last_connect=0;fake_now=20000000;yw_poll();assert(profile_index==1&&last_connect==fake_now);
 profiles.count=5;strcpy(selected_ssid,"sixth-test");strcpy(input,"public-test");unsigned old=connects;save_clicked(NULL);assert(profiles.count==5&&connects==old);
 profiles.count=2;strcpy(selected_ssid,profiles.net[1].ssid);set_result=ESP_FAIL;forget_clicked(NULL);assert(profiles.count==2);set_result=0;forget_clicked(NULL);assert(profiles.count==1);
 puts("PASS actual stable Wi-Fi functions unchanged: scan/nonblocking/results, masked input bridge, valid/open/short password, NVS save/reload/failure rollback, max5, disconnect event,8s retry/rotation, forget failure; no NVS erase");return 0;
}
'''
work=Path(tempfile.mkdtemp(prefix='digua-v3-wifi-'));(work/'test.c').write_text(preamble+functions+main)
r=subprocess.run(['cc','-std=gnu11',str(work/'test.c'),'-o',str(work/'test')],capture_output=True,text=True)
if r.returncode:print(r.stderr);r.check_returncode()
subprocess.run([str(work/'test')],check=True)
print('PASS preservation audit:',len(identical),'functions plus complete Wi-Fi/reconnect poll prefix; host mocks only, not radio/NVS hardware acceptance')

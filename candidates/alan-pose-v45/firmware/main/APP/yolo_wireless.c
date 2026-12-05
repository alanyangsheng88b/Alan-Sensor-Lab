/* All LVGL operations, UDP handling, and persistence run on the UI task.
 * ESP event callbacks only publish flags. No credentials are logged. */
#include "yolo_wireless.h"
#include "space_groove.h"
#include "lvgl.h"
#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "cJSON.h"
#include "mbedtls/md.h"
#include "wireless_secret.h"
#ifdef DIGUA_POSE_CANDIDATE
#include "pose_view.h"
#endif
#include "lwip/sockets.h"
#include <fcntl.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <ctype.h>
#define PORT 37865
#define MAX_NETWORKS 5
#define SCAN_MAX 16
#define OFFLINE_US 3000000LL
static struct {uint32_t magic;unsigned count;struct {char ssid[33],password[65];} net[MAX_NETWORKS];} profiles;
static volatile bool connected,scan_done;
static bool ready,scan_busy,ui_online;
static int sock=-1,profile_index=-1;
static int64_t last_connect,last_event,disconnected_since,last_metadata;
static bool setup_prompted;
static char device_id[18],active_session[65],retired[32][65],selected_ssid[33];
static int64_t retired_until[32];
static uint32_t last_seq;
static struct sockaddr_in owner;
static lv_obj_t *panel,*net_list,*password,*keyboard,*message,*ssid_label,*network_metadata;
static wifi_ap_record_t aps[SCAN_MAX];
static unsigned ap_count;
static void set_message(const char *s){if(message)lv_label_set_text(message,s);}
static void event_cb(void *arg,esp_event_base_t base,int32_t id,void *data){
 (void)arg;(void)data;
 if(base==IP_EVENT&&id==IP_EVENT_STA_GOT_IP)connected=true;
 if(base==WIFI_EVENT&&id==WIFI_EVENT_STA_DISCONNECTED)connected=false;
 if(base==WIFI_EVENT&&id==WIFI_EVENT_SCAN_DONE)scan_done=true;
}
static bool save_profiles(void){
 nvs_handle_t h;esp_err_t e=nvs_open("digua_wifi",NVS_READWRITE,&h);
 if(e!=ESP_OK)return false;
 e=nvs_set_blob(h,"profiles",&profiles,sizeof profiles);if(e==ESP_OK)e=nvs_commit(h);nvs_close(h);return e==ESP_OK;
}
static void load_profiles(void){
 nvs_handle_t h;size_t n=sizeof profiles;memset(&profiles,0,sizeof profiles);
 if(nvs_open("digua_wifi",NVS_READONLY,&h)==ESP_OK){esp_err_t e=nvs_get_blob(h,"profiles",&profiles,&n);nvs_close(h);if(e!=ESP_OK||n!=sizeof profiles)memset(&profiles,0,sizeof profiles);}
 if(profiles.magic!=0x594f4c31||profiles.count>MAX_NETWORKS){memset(&profiles,0,sizeof profiles);profiles.magic=0x594f4c31;}
 for(unsigned i=0;i<profiles.count;i++)if(!memchr(profiles.net[i].ssid,0,33)||!profiles.net[i].ssid[0]||!memchr(profiles.net[i].password,0,65)){profiles.count=0;break;}
}
static bool connect_profile(unsigned i){
 if(!ready||i>=profiles.count)return false;
 wifi_config_t cfg={0};memcpy(cfg.sta.ssid,profiles.net[i].ssid,strlen(profiles.net[i].ssid));memcpy(cfg.sta.password,profiles.net[i].password,strlen(profiles.net[i].password));
 cfg.sta.pmf_cfg.capable=true;cfg.sta.pmf_cfg.required=false;
 esp_wifi_disconnect();connected=false;
 esp_err_t e=esp_wifi_set_config(WIFI_IF_STA,&cfg);if(e==ESP_OK)e=esp_wifi_connect();
 memset(&cfg,0,sizeof cfg);profile_index=i;last_connect=esp_timer_get_time();return e==ESP_OK;
}
static void scan_clicked(lv_event_t *e){
 (void)e;if(!ready||scan_busy)return;
 scan_done=false;esp_err_t r=esp_wifi_scan_start(NULL,false);
 if(r==ESP_OK){scan_busy=true;set_message("Scanning...");}else set_message("Scan busy; retry in a moment");
}
static void show_keyboard(void){
 if(!keyboard||!password)return;
 lv_keyboard_set_textarea(keyboard,password);
 lv_obj_set_pos(keyboard,0,lv_disp_get_ver_res(NULL)>320?300:170);
 lv_obj_clear_flag(keyboard,LV_OBJ_FLAG_HIDDEN);
 lv_obj_move_foreground(keyboard);
}
static void password_event(lv_event_t *e){
 lv_event_code_t code=lv_event_get_code(e);
 if(code==LV_EVENT_FOCUSED||code==LV_EVENT_CLICKED)show_keyboard();
}
static void keyboard_event(lv_event_t *e){
 lv_event_code_t code=lv_event_get_code(e);
 if(code==LV_EVENT_READY||code==LV_EVENT_CANCEL)lv_obj_add_flag(keyboard,LV_OBJ_FLAG_HIDDEN);
}
static void selected(lv_event_t *e){
 const char *ssid=lv_event_get_user_data(e);if(!ssid)return;
 snprintf(selected_ssid,sizeof selected_ssid,"%s",ssid);
 lv_label_set_text(ssid_label,selected_ssid);
 const char *saved="";for(unsigned i=0;i<profiles.count;i++)if(!strcmp(profiles.net[i].ssid,selected_ssid)){saved=profiles.net[i].password;break;}
 lv_textarea_set_text(password,saved);
 lv_obj_clear_flag(password,LV_OBJ_FLAG_HIDDEN);show_keyboard();
 set_message("Enter password; press Save / connect");
}
static void refresh_list(void){
 if(!net_list)return;
 lv_obj_clean(net_list);
 for(unsigned i=0;i<profiles.count;i++){lv_obj_t*b=lv_list_add_btn(net_list,LV_SYMBOL_SAVE,profiles.net[i].ssid);lv_obj_add_event_cb(b,selected,LV_EVENT_CLICKED,profiles.net[i].ssid);}
 for(unsigned i=0;i<ap_count;i++){
  aps[i].ssid[32]=0;if(!aps[i].ssid[0])continue;
  char text[64];snprintf(text,sizeof text,"%s (%d dBm)",(char*)aps[i].ssid,aps[i].rssi);
  lv_obj_t*b=lv_list_add_btn(net_list,LV_SYMBOL_WIFI,text);lv_obj_add_event_cb(b,selected,LV_EVENT_CLICKED,aps[i].ssid);
 }
}
static void save_clicked(lv_event_t *e){
 (void)e;if(!selected_ssid[0]){set_message("Select a Wi-Fi network first");return;}
 const char *pw=lv_textarea_get_text(password);size_t n=strlen(pw);
 if(n&&n<8){set_message("Password requires 8-63 characters");return;}
 unsigned i;for(i=0;i<profiles.count;i++)if(!strcmp(profiles.net[i].ssid,selected_ssid))break;
 if(i==MAX_NETWORKS){set_message("5 profiles full; forget one first");return;}
 /* Restore RAM configuration on save failure; never erase NVS. */
 unsigned old_count=profiles.count;char old_ssid[33],old_password[65];
 memcpy(old_ssid,profiles.net[i].ssid,33);memcpy(old_password,profiles.net[i].password,65);
 snprintf(profiles.net[i].ssid,33,"%s",selected_ssid);snprintf(profiles.net[i].password,65,"%s",pw);if(i==profiles.count)profiles.count++;
 if(!save_profiles()){profiles.count=old_count;memcpy(profiles.net[i].ssid,old_ssid,33);memcpy(profiles.net[i].password,old_password,65);set_message("NVS save failed; nothing erased");}
 else {lv_obj_add_flag(keyboard,LV_OBJ_FLAG_HIDDEN);set_message(connect_profile(i)?"Saved; connecting...":"Saved; connection failed, retrying");}
 memset(old_password,0,sizeof old_password);
}
static void forget_clicked(lv_event_t *e){
 (void)e;if(!selected_ssid[0]){set_message("Select a saved SSID first");return;}
 unsigned i;for(i=0;i<profiles.count;i++)if(!strcmp(profiles.net[i].ssid,selected_ssid))break;
 if(i==profiles.count){set_message("SSID is not saved");return;}
 typeof(profiles) backup=profiles;
 memmove(&profiles.net[i],&profiles.net[i+1],(profiles.count-i-1)*sizeof profiles.net[0]);profiles.count--;memset(&profiles.net[profiles.count],0,sizeof profiles.net[0]);
 if(!save_profiles()){profiles=backup;set_message("NVS save failed; unchanged");}
 else {esp_wifi_disconnect();connected=false;profile_index=-1;last_connect=0;refresh_list();set_message("Forgot profile");}
 memset(&backup,0,sizeof backup);
}
static void close_clicked(lv_event_t *e){(void)e;lv_obj_del(panel);panel=net_list=password=keyboard=message=ssid_label=network_metadata=NULL;selected_ssid[0]=0;}
static lv_obj_t *button(lv_obj_t *parent,const char *text,int x,int y,int w,lv_event_cb_t cb){lv_obj_t*b=lv_btn_create(parent);lv_obj_set_pos(b,x,y);lv_obj_set_size(b,w,36);lv_obj_add_event_cb(b,cb,LV_EVENT_CLICKED,NULL);lv_obj_t*l=lv_label_create(b);lv_label_set_text(l,text);lv_obj_center(l);return b;}
static void refresh_network_metadata(void){
 if(!network_metadata)return;
 char ssid[33]="Disconnected";wifi_ap_record_t ap;
 if(connected&&esp_wifi_sta_get_ap_info(&ap)==ESP_OK){memcpy(ssid,ap.ssid,32);ssid[32]=0;}
 esp_netif_ip_info_t ip={0};esp_netif_t *netif=esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
 if(connected&&netif&&esp_netif_get_ip_info(netif,&ip)==ESP_OK)
  lv_label_set_text_fmt(network_metadata,"SSID: %s\nIP: " IPSTR,ssid,IP2STR(&ip.ip));
 else lv_label_set_text_fmt(network_metadata,"SSID: %s\nIP: --",ssid);
 last_metadata=esp_timer_get_time();
}
void yw_show_settings(void){
 if(!connected)setup_prompted=true;
 if(panel)return;
 panel=lv_obj_create(lv_scr_act());lv_obj_set_size(panel,320,480);lv_obj_center(panel);lv_obj_clear_flag(panel,LV_OBJ_FLAG_SCROLLABLE);lv_obj_set_style_pad_all(panel,8,0);
 button(panel,"Scan",0,0,90,scan_clicked);button(panel,"Close",207,0,90,close_clicked);
 network_metadata=lv_label_create(panel);lv_obj_set_pos(network_metadata,0,38);lv_obj_set_size(network_metadata,298,34);lv_obj_set_style_text_font(network_metadata,&lv_font_montserrat_12,0);refresh_network_metadata();
 net_list=lv_list_create(panel);lv_obj_set_pos(net_list,0,74);lv_obj_set_size(net_list,298,76);
 ssid_label=lv_label_create(panel);lv_obj_set_pos(ssid_label,0,153);lv_obj_set_width(ssid_label,295);lv_label_set_text(ssid_label,"Select SSID");
 password=lv_textarea_create(panel);lv_obj_set_pos(password,0,176);lv_obj_set_size(password,298,38);lv_textarea_set_one_line(password,true);lv_textarea_set_password_mode(password,true);lv_textarea_set_password_show_time(password,0);lv_textarea_set_max_length(password,63);lv_obj_add_event_cb(password,password_event,LV_EVENT_FOCUSED,NULL);lv_obj_add_event_cb(password,password_event,LV_EVENT_CLICKED,NULL);
 button(panel,"Save / connect",0,218,185,save_clicked);button(panel,"Forget",195,218,102,forget_clicked);
 message=lv_label_create(panel);lv_obj_set_pos(message,0,258);lv_obj_set_width(message,298);lv_label_set_text(message,ready?"Up to 5 networks; passwords stay on ESP":"Wi-Fi unavailable; NVS error, no erase");
 keyboard=lv_keyboard_create(panel);lv_obj_set_size(keyboard,300,156);lv_obj_align(keyboard,LV_ALIGN_TOP_LEFT,0,300);lv_keyboard_set_textarea(keyboard,password);lv_obj_add_flag(keyboard,LV_OBJ_FLAG_HIDDEN);lv_obj_add_event_cb(keyboard,keyboard_event,LV_EVENT_READY,NULL);lv_obj_add_event_cb(keyboard,keyboard_event,LV_EVENT_CANCEL,NULL);
 refresh_list();
 yw_relayout();
 scan_clicked(NULL);
}
void yw_relayout(void){
 if(!panel)return;
 int w=lv_disp_get_hor_res(NULL),h=lv_disp_get_ver_res(NULL);bool wide=w>h;
 lv_obj_set_size(panel,w,h);lv_obj_set_pos(panel,0,0);
 /* Keep original Wi-Fi scan/save/NVS/autoreconnect handlers, only place controls. */
 lv_obj_set_pos(lv_obj_get_child(panel,1),w-113,0);
 lv_obj_set_size(network_metadata,wide?215:w-22,34);
 lv_obj_set_size(net_list,wide?215:w-22,76);
 lv_obj_set_pos(ssid_label,wide?225:0,wide?38:153);lv_obj_set_width(ssid_label,wide?225:w-25);
 lv_obj_set_pos(password,wide?225:0,wide?63:176);lv_obj_set_size(password,wide?225:w-22,38);
 lv_obj_set_pos(lv_obj_get_child(panel,6),wide?225:0,wide?106:218);lv_obj_set_width(lv_obj_get_child(panel,6),wide?135:185);
 lv_obj_set_pos(lv_obj_get_child(panel,7),wide?365:195,wide?106:218);lv_obj_set_width(lv_obj_get_child(panel,7),wide?85:102);
 lv_obj_set_pos(message,0,wide?145:258);lv_obj_set_width(message,w-22);
 lv_obj_set_pos(keyboard,0,wide?170:300);lv_obj_set_size(keyboard,w-20,wide?130:156);
}
static void publish_scan(void){
 scan_done=false;scan_busy=false;uint16_t n=SCAN_MAX;
 if(esp_wifi_scan_get_ap_records(&n,aps)!=ESP_OK){set_message("Scan result unavailable");return;}ap_count=n;
 if(!net_list)return;
 refresh_list();
 set_message("Select SSID, enter password, save");
}
static bool integer(cJSON *o,const char *name,uint32_t max,uint32_t *v){
 cJSON*x=cJSON_GetObjectItemCaseSensitive(o,name);if(!cJSON_IsNumber(x)||!isfinite(x->valuedouble)||x->valuedouble<0||x->valuedouble>max||floor(x->valuedouble)!=x->valuedouble)return false;*v=(uint32_t)x->valuedouble;return true;
}
static const char *string(cJSON *o,const char *name){cJSON*x=cJSON_GetObjectItemCaseSensitive(o,name);return cJSON_IsString(x)?x->valuestring:NULL;}
static bool session_valid(const char *s){if(!s)return false;size_t n=strlen(s);if(n<16||n>64)return false;for(size_t i=0;i<n;i++)if(!isxdigit((unsigned char)s[i]))return false;return true;}
static bool hmac_hex(const char *text,char out[65]){
 unsigned char digest[32];const mbedtls_md_info_t *info=mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
 if(!info||mbedtls_md_hmac(info,wireless_key,sizeof wireless_key,(const unsigned char*)text,strlen(text),digest))return false;
 static const char hex[]="0123456789abcdef";for(unsigned i=0;i<32;i++){out[2*i]=hex[digest[i]>>4];out[2*i+1]=hex[digest[i]&15];}out[64]=0;return true;
}
static bool authenticated(cJSON *o,const char*session,uint32_t seq,uint32_t people,uint32_t frames,const char*model){
 const char *auth=string(o,"auth");if(!auth||strlen(auth)!=64)return false;
 char payload[160],expected[65];snprintf(payload,sizeof payload,"%s|%lu|%lu|%lu|%s",session,(unsigned long)seq,(unsigned long)people,(unsigned long)frames,model);
 if(!hmac_hex(payload,expected))return false;
 unsigned diff=0;for(unsigned i=0;i<64;i++)diff|=(unsigned char)auth[i]^(unsigned char)expected[i];return diff==0;
}
static void ack(const char *session,uint32_t seq,struct sockaddr_in *to){
 char payload[100],auth[65],out[280];snprintf(payload,sizeof payload,"ACK|%s|%lu",session,(unsigned long)seq);if(!hmac_hex(payload,auth))return;
 int n=snprintf(out,sizeof out,"{\"type\":\"ack\",\"session\":\"%s\",\"seq\":%lu,\"status\":\"APPLIED\",\"auth\":\"%s\"}",session,(unsigned long)seq,auth);sendto(sock,out,n,0,(struct sockaddr*)to,sizeof *to);
}
static void datagram(cJSON *o,struct sockaddr_in *from){
 const char *type=string(o,"type");if(!type)return;
 if(!strcmp(type,"discover")){
  const char*service=string(o,"service");uint32_t version;
  if(!service||strcmp(service,"digua-yolo")||!integer(o,"version",1,&version)||version!=1)return;
  
#ifdef DIGUA_POSE_CANDIDATE
 char out[160];int n=snprintf(out,sizeof out,"{\"type\":\"esp32\",\"service\":\"digua-yolo\",\"id\":\"%s\",\"port\":37865,\"version\":1,\"pose\":3}",device_id);sendto(sock,out,n,0,(struct sockaddr*)from,sizeof *from);return;
#else
 char out[160];int n=snprintf(out,sizeof out,"{\"type\":\"esp32\",\"service\":\"digua-yolo\",\"id\":\"%s\",\"port\":37865,\"version\":1}",device_id);sendto(sock,out,n,0,(struct sockaddr*)from,sizeof *from);return;
#endif

 }
 if(strcmp(type,"event")||ntohs(from->sin_port)!=37866)return;
 const char*session=string(o,"session"),*model=string(o,"model");uint32_t seq,people,frames;
 if(!session_valid(session)||!model||!model[0]||strlen(model)>24||!integer(o,"seq",UINT32_MAX,&seq)||!integer(o,"people",9999,&people)||!integer(o,"frames",UINT32_MAX,&frames))return;
 for(const char *m=model;*m;m++)if(!((*m>='a'&&*m<='z')||(*m>='0'&&*m<='9')||*m=='-'))return;
 if(!authenticated(o,session,seq,people,frames,model))return;
 int64_t now=esp_timer_get_time();bool same=active_session[0]&&!strcmp(session,active_session);
 if(same){
  if(from->sin_addr.s_addr!=owner.sin_addr.s_addr||from->sin_port!=owner.sin_port)return;
  if(seq==last_seq){ack(session,seq,from);return;}if(seq<last_seq)return;
 }else{
  for(unsigned i=0;i<32;i++)if(retired_until[i]>now&&!strcmp(session,retired[i]))return;
  if(active_session[0]&&now-last_event<=OFFLINE_US)return;
  if(active_session[0]){unsigned i;for(i=0;i<32;i++)if(retired_until[i]<=now)break;if(i==32)return;snprintf(retired[i],65,"%s",active_session);retired_until[i]=now+60000000LL;}
  snprintf(active_session,65,"%s",session);owner=*from;
#ifdef DIGUA_POSE_CANDIDATE
  pv_reset();
#endif
 }
 char activity[90];snprintf(activity,sizeof activity,"SEQ %lu / FRAME %lu",(unsigned long)seq,(unsigned long)frames);
 sg_space_state_t s={people,0,activity,model,false};sg_apply_space(&s);
 last_seq=seq;last_event=now;sg_network_status("YOLO online",true);ui_online=true;ack(session,seq,from);
}
#ifdef DIGUA_POSE_CANDIDATE
#include "pose_control.inc"
#endif
void yw_init(void){
 uint8_t mac[6];esp_read_mac(mac,ESP_MAC_WIFI_STA);snprintf(device_id,sizeof device_id,"%02x:%02x:%02x:%02x:%02x:%02x",mac[0],mac[1],mac[2],mac[3],mac[4],mac[5]);
 /* Preserve existing NVS on every failure. No erase fallback. */
 if(nvs_flash_init()!=ESP_OK){sg_network_status("NVS error; no erase performed",false);return;}load_profiles();
 if(esp_netif_init()!=ESP_OK||esp_event_loop_create_default()!=ESP_OK){sg_network_status("Network init failed",false);return;}
 if(!esp_netif_create_default_wifi_sta()){sg_network_status("Wi-Fi netif failed",false);return;}
 wifi_init_config_t cfg=WIFI_INIT_CONFIG_DEFAULT();
 if(esp_wifi_init(&cfg)!=ESP_OK||esp_wifi_set_storage(WIFI_STORAGE_RAM)!=ESP_OK||esp_event_handler_register(WIFI_EVENT,ESP_EVENT_ANY_ID,event_cb,NULL)!=ESP_OK||esp_event_handler_register(IP_EVENT,IP_EVENT_STA_GOT_IP,event_cb,NULL)!=ESP_OK||esp_wifi_set_mode(WIFI_MODE_STA)!=ESP_OK||esp_wifi_start()!=ESP_OK){sg_network_status("Wi-Fi init failed",false);return;}
 ready=true;esp_wifi_set_ps(WIFI_PS_NONE);
#ifdef DIGUA_POSE_CANDIDATE
 control_init();
#endif
 sock=socket(AF_INET,SOCK_DGRAM,IPPROTO_IP);
 if(sock>=0){struct sockaddr_in a={.sin_family=AF_INET,.sin_port=htons(PORT),.sin_addr.s_addr=htonl(INADDR_ANY)};if(bind(sock,(struct sockaddr*)&a,sizeof a)<0){close(sock);sock=-1;}else fcntl(sock,F_SETFL,O_NONBLOCK);}
 if(sock<0)sg_network_status("UDP bind failed",false);
 if(profiles.count)connect_profile(0);else {sg_network_status("No saved Wi-Fi; open settings",false);yw_show_settings();}
}
#ifdef DIGUA_POSE_CANDIDATE
static void pose_datagram(const uint8_t *p,size_t n,const struct sockaddr_in *from,int64_t now){
 if(n<85||n>1200||!last_event||now-last_event>OFFLINE_US||strlen(active_session)!=32||from->sin_addr.s_addr!=owner.sin_addr.s_addr)return;
 /* V4.6 sidecar uses a distinct authenticated pose source. Legacy discovery,
    counts and ACK continue to belong exclusively to the existing V3 owner. */
 if(!memcmp(p,"DGP4",4)){if(ntohs(from->sin_port)!=37869)return;}
 else if(memcmp(p,"DGP3",4)||from->sin_port!=owner.sin_port)return;
 for(unsigned i=0;i<16;i++){char hex[3]={active_session[2*i],active_session[2*i+1],0};unsigned v;if(sscanf(hex,"%x",&v)!=1||p[24+i]!=v)return;}
 unsigned char digest[32];const mbedtls_md_info_t *info=mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
 if(!info||mbedtls_md_hmac(info,wireless_key,sizeof wireless_key,p,n-32,digest))return;
 unsigned diff=0;for(unsigned i=0;i<32;i++)diff|=digest[i]^p[n-32+i];if(diff)return;
 pv_receive(p,n,lv_tick_get());
}
#endif
void yw_poll(void){
 if(!ready)return;
#ifdef DIGUA_POSE_CANDIDATE
 control_poll();
#endif
 int64_t now=esp_timer_get_time();
 if(connected){disconnected_since=0;setup_prompted=false;}
 else {if(!disconnected_since)disconnected_since=now;if(!setup_prompted&&now-disconnected_since>=25000000LL){setup_prompted=true;yw_show_settings();}}
 if(panel&&now-last_metadata>=1000000LL)refresh_network_metadata();
 if(scan_done)publish_scan();
 if(ready&&!connected&&!scan_busy&&profiles.count&&now-last_connect>8000000){connect_profile((profile_index+1)%profiles.count);}
 if(!connected){if(ui_online||!last_event)sg_network_status(ready?"Wi-Fi offline; settings to connect":"Wi-Fi unavailable",false);ui_online=false;}
 else if(!last_event||now-last_event>OFFLINE_US){sg_network_status(sock>=0?"YOLO offline; waiting for events":"UDP unavailable",false);ui_online=false;}
 if(sock<0||!connected)return;
 for(unsigned i=0;i<4;i++){
  char buf[1201];struct sockaddr_in from;socklen_t l=sizeof from;int n=recvfrom(sock,buf,1200,0,(struct sockaddr*)&from,&l);if(n<0)break;if(!n||n>=1200)continue;buf[n]=0;
#ifdef DIGUA_POSE_CANDIDATE
  if(n>=4&&(!memcmp(buf,"DGP3",4)||!memcmp(buf,"DGP4",4))){pose_datagram((const uint8_t*)buf,n,&from,now);continue;}
#endif
  /* Protocol objects need no nested arrays; cap recursion before unauthenticated parsing. */
  unsigned openings=0;for(int j=0;j<n;j++)if(buf[j]=='{'||buf[j]=='[')openings++;
  if(openings>8||memchr(buf,0,n))continue;
  cJSON *o=cJSON_ParseWithLengthOpts(buf,n+1,NULL,true);if(!o)continue;if(cJSON_IsObject(o))datagram(o,&from);cJSON_Delete(o);
 }
}

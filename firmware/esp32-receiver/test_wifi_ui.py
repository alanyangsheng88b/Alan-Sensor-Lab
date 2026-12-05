#!/usr/bin/env python3
"""Exercise actual selected() and yw_poll() offline-UI prefix with Mac UI/time stubs."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parent
source=(root/'firmware/main/APP/yolo_wireless.c').read_text()
selected=source[source.index('static void selected('):source.index('static void refresh_list(')]
poll=source[source.index('void yw_poll(void){'):source.index(' if(scan_done)publish_scan();')]+ '\n}\n'
harness=r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define LV_OBJ_FLAG_HIDDEN 1
static struct {unsigned count;struct {char ssid[33],password[65];}net[5];}profiles;
static char selected_ssid[33],captured_password[65];
typedef int lv_obj_t;
typedef struct {const char *data;} lv_event_t;
static lv_obj_t object,*ssid_label=&object,*password=&object,*keyboard=&object,*panel;
static bool ready=true,connected,setup_prompted;
static int64_t fake_now,disconnected_since,last_metadata;
static unsigned prompts;
static const char *lv_event_get_user_data(lv_event_t*e){return e->data;}
static void lv_label_set_text(lv_obj_t*o,const char*s){}
static void lv_textarea_set_text(lv_obj_t*o,const char*s){snprintf(captured_password,65,"%s",s);}
static void lv_obj_clear_flag(lv_obj_t*o,int f){}
static void lv_keyboard_set_textarea(lv_obj_t*a,lv_obj_t*b){}
static void set_message(const char*s){}
static void show_keyboard(void){}
static int64_t esp_timer_get_time(void){return fake_now;}
static void yw_show_settings(void){prompts++;panel=&object;}
static void refresh_network_metadata(void){last_metadata=fake_now;}
'''
main=r'''
int main(void){
 profiles.count=1;snprintf(profiles.net[0].ssid,33,"saved-test");snprintf(profiles.net[0].password,65,"dummy-test-only");
 lv_event_t e={profiles.net[0].ssid};selected(&e);assert(!strcmp(captured_password,"dummy-test-only"));
 char scan_ssid[]="saved-test";e.data=scan_ssid;selected(&e);assert(!strcmp(captured_password,"dummy-test-only"));
 e.data="new-test";selected(&e);assert(!captured_password[0]);
 fake_now=1000000;yw_poll();fake_now=25000000;yw_poll();assert(prompts==0);
 fake_now=26000000;yw_poll();assert(prompts==1);panel=NULL;
 fake_now=27000000;yw_poll();fake_now=90000000;yw_poll();assert(prompts==1);
 connected=true;fake_now=91000000;yw_poll();assert(!setup_prompted&&disconnected_since==0);
 connected=false;fake_now=92000000;yw_poll();fake_now=117000000;yw_poll();assert(prompts==2);
 puts("PASS actual Wi-Fi UI source: saved/scanned SSID retains masked password value; new SSID starts empty; 25s one-shot offline setup, close suppression, reconnect resets");
}
'''
work=Path(tempfile.mkdtemp(prefix='digua-wifi-ui-'));work.chmod(0o700)
(work/'test.c').write_text(harness+selected+poll+main)
subprocess.run(['cc','-std=c11',str(work/'test.c'),'-o',str(work/'test')],check=True,capture_output=True)
subprocess.run([str(work/'test')],check=True)
print('Software stubs only; physical touch/keyboard/network not verified.')

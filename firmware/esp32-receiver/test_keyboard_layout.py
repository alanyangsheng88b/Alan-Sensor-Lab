#!/usr/bin/env python3
"""Actual LVGL8.4 host: reproduce constructor alignment bug and test production fix/input events."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parent
lv=Path('/private/tmp/ai-hardware-space-groove.IIPVZ3/firmware/managed_components/lvgl__lvgl')
s=(root/'firmware/main/APP/yolo_wireless.c').read_text()
callbacks=s[s.index('static void show_keyboard('):s.index('static void selected(')]
panel=next(x for x in s.splitlines() if 'panel=lv_obj_create(' in x)
password=next(x for x in s.splitlines() if 'password=lv_textarea_create(' in x)
keyboard=next(x for x in s.splitlines() if 'keyboard=lv_keyboard_create(' in x)
code=r'''
#include "lvgl.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static lv_obj_t *panel,*password,*keyboard;
static void flush(lv_disp_drv_t*d,const lv_area_t*a,lv_color_t*c){lv_disp_flush_ready(d);}
'''+callbacks+r'''
int main(void){
 lv_init();static lv_color_t pixels[320*20];static lv_disp_draw_buf_t buf;lv_disp_draw_buf_init(&buf,pixels,NULL,320*20);
 static lv_disp_drv_t driver;lv_disp_drv_init(&driver);driver.hor_res=320;driver.ver_res=480;driver.draw_buf=&buf;driver.flush_cb=flush;lv_disp_drv_register(&driver);
'''+panel+r'''
 lv_obj_t *old=lv_keyboard_create(panel);lv_obj_set_size(old,300,156);lv_obj_set_pos(old,-1,300);lv_obj_update_layout(panel);
 lv_area_t bad;lv_obj_get_coords(old,&bad);assert(bad.y1>480);printf("REPRO old BOTTOM_MID+set_pos keyboard y=%d..%d (off-screen)\n",bad.y1,bad.y2);lv_obj_del(old);
'''+password+'\n'+keyboard+r'''
 show_keyboard();lv_obj_update_layout(panel);lv_area_t a;lv_obj_get_coords(keyboard,&a);assert(a.x1>=0&&a.y1>=0&&a.x2<320&&a.y2<480);printf("PASS production TOP_LEFT keyboard bounds x=%d..%d y=%d..%d\n",a.x1,a.x2,a.y1,a.y2);
 lv_textarea_set_text(password,"");const char **map=lv_btnmatrix_get_map(keyboard);unsigned button=0;bool found=false;
 for(unsigned i=0;map[i][0];i++){if(!strcmp(map[i],"\n"))continue;if(!strcmp(map[i],"a")){found=true;break;}button++;}assert(found);
 lv_btnmatrix_set_selected_btn(keyboard,button);lv_event_send(keyboard,LV_EVENT_VALUE_CHANGED,NULL);assert(!strcmp(lv_textarea_get_text(password),"a"));
 lv_event_send(keyboard,LV_EVENT_READY,NULL);assert(lv_obj_has_flag(keyboard,LV_OBJ_FLAG_HIDDEN));
 lv_event_send(password,LV_EVENT_CLICKED,NULL);assert(!lv_obj_has_flag(keyboard,LV_OBJ_FLAG_HIDDEN));assert(lv_keyboard_get_textarea(keyboard)==password);
 lv_event_send(keyboard,LV_EVENT_CANCEL,NULL);assert(lv_obj_has_flag(keyboard,LV_OBJ_FLAG_HIDDEN));
 lv_event_send(password,LV_EVENT_FOCUSED,NULL);assert(!lv_obj_has_flag(keyboard,LV_OBJ_FLAG_HIDDEN));
 puts("PASS real LVGL key 'a' enters password; READY/CANCEL hide; CLICKED/FOCUSED reopen and reattach");
 return 0;
}
'''
work=Path(tempfile.mkdtemp(prefix='digua-keyboard-layout-'));work.chmod(0o700)
(work/'main.c').write_text(code)
(work/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.16)\nproject(keyboard_layout C)\nadd_compile_definitions(LV_CONF_SKIP LV_MEM_SIZE=131072 LV_FONT_MONTSERRAT_12=1)\nfile(GLOB_RECURSE LV_SRC "'+str(lv)+'/src/*.c")\nadd_executable(layout main.c ${LV_SRC})\ntarget_include_directories(layout PRIVATE "'+str(lv)+'")\ntarget_link_libraries(layout m)\n')
subprocess.run(['cmake','-S',str(work),'-B',str(work/'build'),'-G','Unix Makefiles'],check=True,capture_output=True)
r=subprocess.run(['cmake','--build',str(work/'build'),'-j','8'],capture_output=True,text=True)
if r.returncode: print(r.stdout[-3000:]);print(r.stderr[-3000:]);r.check_returncode()
subprocess.run([str(work/'build/layout')],check=True)
print('Real LVGL host layout/input test only; physical touch/display still needs user verification.')

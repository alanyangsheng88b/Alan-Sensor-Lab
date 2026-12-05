"""Production LVGL8.4/C receiver + bounded paged frames. Synthetic data only."""
from pathlib import Path
import json,subprocess,tempfile,sys
from pose.protocol import encode
from pose.test_pose import person
root=Path(__file__).resolve().parent.parent;out=root/'validation/2026-10-27-pose-v3';app=root/'firmware/esp32-receiver/firmware/main/APP'
lv=Path('/private/tmp/ai-hardware-space-groove.qYrbE5/firmware/managed_components/lvgl__lvgl');assert (lv/'lvgl.h').exists()
work=Path(tempfile.mkdtemp(prefix='digua-pose-v3-host-'));work.chmod(0o700)
fixtures=[]
for n in [0,1,3,11,32,64]:
    records=[]
    for i in range(n):
        native=person(i+1);cols=3 if n<=3 else 8;rows=max(1,(n+cols-1)//cols);scale=min(.42, .8/cols)
        points=[((i%cols+.5)/cols+(x/640-.5)*scale,(i//cols+.1)/rows+y/480*.8/rows,.9,True) for x,y in native['keypoints'][:17]]
        for side,idx in [(0,9),(1,10)]:
            x,y,_,_=points[idx];points.append((x,y-.005,None if side==0 else .8,True))
        records.append({'track_id':i+1,'points':points})
    packets=encode(records,n,'dance_candidate',True,'11'*16,1,1,b'x'*32,96 if n==64 else n)
    fixtures.append((n,packets))
arrays=[];names=[]
for j,(n,packets) in enumerate(fixtures):
    pages=[]
    for k,b in enumerate(packets):
        name=f'p{j}_{k}';arrays.append('static uint8_t '+name+'[]={'+','.join(map(str,b))+'};');pages.append(name)
    arrays.append('static uint8_t*frame'+str(j)+'[]={'+','.join(pages)+'};');arrays.append('static size_t sizes'+str(j)+'[]={'+','.join(str(len(b)) for b in packets)+'};')
    names.append('{frame'+str(j)+',sizes'+str(j)+','+str(len(packets))+','+str(n)+'}')
code=r'''
#include "lvgl.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
static unsigned settings_calls;
void yw_show_settings(void){settings_calls++;}
#include "pose_view.c"
static lv_color_t framebuffer[320*480];
static void flush(lv_disp_drv_t*d,const lv_area_t*a,lv_color_t*c){for(int y=a->y1;y<=a->y2;y++)for(int x=a->x1;x<=a->x2;x++){if(x>=0&&x<320&&y>=0&&y<480)framebuffer[y*320+x]=*c;c++;}lv_disp_flush_ready(d);}
static void seq(uint8_t*p,size_t n,uint32_t s){for(int i=0;i<4;i++)p[8+i]=s>>(8*i);uint32_t c=crc32(p,n-36);for(int i=0;i<4;i++)p[n-36+i]=c>>(8*i);}
static void bounds(lv_obj_t*o){lv_obj_update_layout(o);lv_area_t a;lv_obj_get_coords(o,&a);assert(a.x1>=0&&a.y1>=0&&a.x2<320&&a.y2<480);for(unsigned i=0;i<lv_obj_get_child_cnt(o);i++)bounds(lv_obj_get_child(o,i));}
'''+ '\n'.join(arrays)+r'''
struct frame{uint8_t**p;size_t*n;unsigned pages,count;};
static struct frame frames[]={'''+','.join(names)+r'''};
static void apply(unsigned f,uint32_t s){struct frame*q=&frames[f];for(unsigned i=0;i<q->pages;i++){seq(q->p[i],q->n[i],s);assert(pv_receive(q->p[i],q->n[i],lv_tick_get()));}assert(state.nb==q->count);pv_count(q->count);}
int main(int argc,char**argv){
 lv_init();static lv_color_t px[320*20];static lv_disp_draw_buf_t buf;lv_disp_draw_buf_init(&buf,px,NULL,320*20);static lv_disp_drv_t d;lv_disp_drv_init(&d);d.hor_res=320;d.ver_res=480;d.draw_buf=&buf;d.flush_cb=flush;lv_disp_drv_register(&d);pv_create();pv_network("YOLO online",true);
 lv_event_send(network,LV_EVENT_CLICKED,NULL);assert(settings_calls==1);
 lv_font_glyph_dsc_t glyph;assert(lv_font_get_glyph_dsc(&pose_font_16,&glyph,0x59ff,0));assert(lv_font_get_bitmap_fmt_txt(&pose_font_16,0x59ff)!=NULL);assert(lv_font_get_glyph_dsc(&pose_font_16,&glyph,0x821e,0));
 apply(2,1);assert(state.nb==3&&state.body[0].p[17].flags==1&&state.body[0].p[18].flags==3);
 struct frame*q=&frames[5];for(unsigned i=q->pages;i-->0;){seq(q->p[i],q->n[i],2);assert(pv_receive(q->p[i],q->n[i],lv_tick_get()));if(i)assert(state.nb==3);}assert(state.nb==64);
 assert(!pv_receive(q->p[0],q->n[0],lv_tick_get()));
 seq(q->p[0],q->n[0],3);q->p[0][55]^=1;assert(!pv_receive(q->p[0],q->n[0],lv_tick_get()));q->p[0][55]^=1;seq(q->p[0],q->n[0],3);
 for(size_t n=0;n<q->n[0];n++)assert(!pv_receive(q->p[0],n,lv_tick_get()));
 assert(pv_receive(q->p[0],q->n[0],lv_tick_get()));assert(state.seq==2);lv_tick_inc(300);lv_timer_handler();assert(!pending.active);
 for(unsigned i=1;i<q->pages;i++){seq(q->p[i],q->n[i],3);assert(pv_receive(q->p[i],q->n[i],lv_tick_get()));}assert(state.seq==2);
 apply(5,4);assert(state.dropped==1);lv_tick_inc(51);lv_timer_handler();assert(strstr(lv_label_get_text(footer),"64/96"));
 apply(2,5);lv_tick_inc(51);lv_timer_handler();lv_label_set_text(footer,"模拟测试 · 非实机画面");lv_refr_now(NULL);bounds(lv_scr_act());
 FILE*f=fopen(argv[1],"wb");fprintf(f,"P6\n320 480\n255\n");for(unsigned i=0;i<320*480;i++){lv_color32_t c;c.full=lv_color_to32(framebuffer[i]);uint8_t rgb[3]={c.ch.red,c.ch.green,c.ch.blue};fwrite(rgb,1,3,f);}fclose(f);
 uint32_t serial=6;for(unsigned i=0;i<12;i++){apply(i%6,serial++);lv_tick_inc(100);lv_timer_handler();}apply(0,serial++);lv_tick_inc(100);lv_timer_handler();
 lv_mem_monitor_t before,after;lv_mem_monitor(&before);
 for(unsigned i=0;i<1800;i++){apply(i%6,serial++);lv_tick_inc(100);lv_timer_handler();}
 apply(0,serial++);lv_tick_inc(100);lv_timer_handler();lv_mem_monitor(&after);assert(lv_mem_test()==LV_RES_OK);assert(after.free_size==before.free_size);
 lv_tick_inc(700);lv_timer_handler();assert(strstr(lv_label_get_text(footer),"超时"));
 printf("PASS variable0/1/3/11/32/64; 19 received,17 body+2 palm circles; Chinese glyphs/bounds/Wi-Fi click; atomic reorder/loss/CRC/duplicate/timeout;1800 updates;free %u -> %u;frag %u%%\n",(unsigned)before.free_size,(unsigned)after.free_size,after.frag_pct);return 0;
}
'''
(work/'main.c').write_text(code)
(work/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.16)\nproject(pose_v3_host C)\nadd_compile_definitions(LV_CONF_SKIP LV_COLOR_DEPTH=32 LV_MEM_SIZE=131072 LV_FONT_MONTSERRAT_12=1 LV_FONT_MONTSERRAT_14=1 LV_FONT_MONTSERRAT_16=1 LV_FONT_MONTSERRAT_28=1)\nfile(GLOB_RECURSE LV_SRC "'+str(lv)+'/src/*.c")\nadd_executable(pose_host main.c "'+str(app/'pose_font_16.c')+'" ${LV_SRC})\ntarget_include_directories(pose_host PRIVATE "'+str(lv)+'" "'+str(app)+'")\ntarget_link_libraries(pose_host m)\n')
subprocess.run(['cmake','-S',str(work),'-B',str(work/'build')],check=True,capture_output=True)
r=subprocess.run(['cmake','--build',str(work/'build'),'-j','8'],capture_output=True,text=True)
if r.returncode:print(r.stderr[-6000:]);r.check_returncode()
ppm=out/'ui-simulated.ppm';r=subprocess.run([str(work/'build/pose_host'),str(ppm)],capture_output=True,text=True);print(r.stdout);print(r.stderr);r.check_returncode()
subprocess.run(['sips','-s','format','png',str(ppm),'--out',str(ppm.with_suffix('.png'))],check=True,capture_output=True)
print('SIMULATED INPUTS ONLY:',ppm.with_suffix('.png'))

"""Production LVGL8.4/C receiver + bounded paged frames. Synthetic data only."""
from pathlib import Path
import json,subprocess,tempfile,sys,os,re
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from pose.protocol import encode
from pose.test_pose import person
root=Path(__file__).resolve().parents[2];out=root/'validation/2026-10-30-pose-v46';out.mkdir(parents=True,exist_ok=True);app=root/'candidates/alan-pose-v45/firmware/main/APP'
lv_candidates=[]
if os.environ.get('ALAN_LVGL_PATH'):
    lv_candidates.append(Path(os.environ['ALAN_LVGL_PATH']))
for manifest in [out/'firmware-candidate.json',root/'candidates/alan-pose-v45/firmware/result.json']:
    if manifest.is_file():
        metadata=json.loads(manifest.read_text())
        if metadata.get('build_workspace'):
            lv_candidates.append(Path(metadata['build_workspace'])/'firmware/managed_components/lvgl__lvgl')
lv_candidates += [Path('/private/tmp/ai-hardware-space-groove.39cnFU/firmware/managed_components/lvgl__lvgl'),Path('/private/tmp/ai-hardware-space-groove.qYrbE5/firmware/managed_components/lvgl__lvgl')]
lv=next((path for path in lv_candidates if (path/'lvgl.h').is_file()),None)
assert lv is not None, 'Build candidate first, or set ALAN_LVGL_PATH to an installed LVGL 8.4.0 source tree'
header=(lv/'lvgl.h').read_text()
assert all(re.search(r'#define\s+LVGL_VERSION_'+part+r'\s+'+str(value)+r'\b',header) for part,value in [('MAJOR',8),('MINOR',4),('PATCH',0)]),f'LVGL must be 8.4.0: {lv}'
print('LVGL source:',lv)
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
# Exercise actual candidate Wi-Fi placement/keyboard functions in real LVGL.
import re
wireless=(app/'yolo_wireless.c').read_text()
def cfunction(text,name):
    m=re.search(r'(?:static\s+)?(?:bool|void|lv_obj_t\s*\*|const\s+char\s*\*)\s*'+re.escape(name)+r'\([^;]*?\)\s*\{',text)
    if not m: raise ValueError(name)
    i=text.index('{',m.start())+1;depth=1
    while depth:
        depth += (text[i]=='{')-(text[i]=='}');i+=1
    return text[m.start():i]
wifi_code=r'''
static lv_obj_t *panel,*net_list,*password,*keyboard,*message,*ssid_label,*network_metadata;
static bool ready=true,connected,setup_prompted;
static char selected_ssid[33];
void yw_relayout(void);
static void scan_clicked(lv_event_t*e){(void)e;}
static void save_clicked(lv_event_t*e){(void)e;}
static void forget_clicked(lv_event_t*e){(void)e;}
static void refresh_network_metadata(void){lv_label_set_text(network_metadata,"SSID: dummy-test\nIP: 192.0.2.1");}
static void refresh_list(void){lv_list_add_btn(net_list,LV_SYMBOL_WIFI,"dummy-test");}
'''+'\n'.join(cfunction(wireless,n).replace('button(', 'wifi_button(') for n in ['show_keyboard','password_event','keyboard_event','close_clicked','button','yw_relayout','yw_show_settings'])
wifi_code=wifi_code.replace('void yw_show_settings(void){','void yw_show_settings(void){settings_calls++;')
arrays=[];names=[]
for j,(n,packets) in enumerate(fixtures):
    pages=[]
    for k,b in enumerate(packets):
        name=f'p{j}_{k}';arrays.append('static uint8_t '+name+'[]={'+','.join(map(str,b))+'};');pages.append(name)
    arrays.append('static uint8_t*frame'+str(j)+'[]={'+','.join(pages)+'};');arrays.append('static size_t sizes'+str(j)+'[]={'+','.join(str(len(b)) for b in packets)+'};')
    names.append('{frame'+str(j)+',sizes'+str(j)+','+str(len(packets))+','+str(n)+'}')
# DGP4 fixtures retain all 59 real-shaped synthetic points. CRC is actual; caller's
# HMAC/source verification is independently exercised by transport tests below.
import struct,zlib
for count,kind in [(64,1),(64,2),(3,1),(3,2)]:
    src=next(packets for n,packets in fixtures if n==count)
    records=[]
    for pkt in src:
        for i in range(pkt[48]):
            body=pkt[49+i*118:49+(i+1)*118]
            if kind==1:records.append(body[:106]);continue
            points=[]
            for side,wrist in [(0,9),(1,10)]:
                x,y=struct.unpack_from('<HH',body,4+wrist*6)
                for k in range(21):
                    finger=(k-1)//4 if k else 2;joint=(k-1)%4+1 if k else 0
                    dx=(finger-2)*(900+joint*100) if k else 0;dy=-joint*1200 if k else 0
                    px=max(0,min(65535,x+dx));py=max(0,min(65535,y+dy))
                    flags=1 if side==0 and k==1 else 0 if side==1 and k==10 else 3
                    points.append(struct.pack('<HHBB',px,py,230 if flags==3 else 0,flags))
            records.append(body[:4]+b''.join(points))
    pages=[];size=10 if kind==1 else 4
    for page in range((count+size-1)//size):
        chunk=records[page*size:(page+1)*size];header=bytearray(src[0][:48]);header[:4]=b'DGP4';header[4]=4;header[5]=kind
        payload=bytes([len(chunk)])+b''.join(chunk);struct.pack_into('<H',header,6,len(payload));struct.pack_into('<HHHH',header,40,page,(count+size-1)//size,count,count)
        packet=bytes(header)+payload;packet+=struct.pack('<I',zlib.crc32(packet))+bytes(32)
        name=f'd4_{count}_{kind}_{page}';arrays.append('static uint8_t '+name+'[]={'+','.join(map(str,packet))+'};');pages.append(name)
    j=len(names);arrays.append('static uint8_t*frame'+str(j)+'[]={'+','.join(pages)+'};');arrays.append('static size_t sizes'+str(j)+'[]={'+','.join('sizeof('+name+')' for name in pages)+'};');names.append('{frame'+str(j)+',sizes'+str(j)+','+str(len(pages))+','+str(count)+'}')

code=r'''
#include "lvgl.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
static void pointer_read(lv_indev_drv_t*d,lv_indev_data_t*data){(void)d;data->point.x=10;data->point.y=20;data->state=LV_INDEV_STATE_PR;}
static unsigned settings_calls,control_calls;
static char last_op[48];

bool yw_control(const char*op,const char*name,uint32_t id){(void)name;(void)id;control_calls++;snprintf(last_op,sizeof last_op,"%s",op);return true;}
'''+wifi_code+r'''
#include "pose_resources.h"
#include "pose_ime_index.h"
LV_FONT_DECLARE(pose_font_16);
static pr_index_t*host_idx;static size_t host_n;
static char host_query[48];static unsigned host_page;
void pr_start(void){}
bool pr_ready(void){return true;}
static bool host_glyph(const lv_font_t*f,lv_font_glyph_dsc_t*d,uint32_t cp,uint32_t next){(void)f;(void)next;lv_font_glyph_dsc_t builtin;if(cp<0x3400||cp>0x9fff||lv_font_get_glyph_dsc(&pose_font_16,&builtin,cp,0))return false;*d=(lv_font_glyph_dsc_t){.adv_w=16,.box_w=16,.box_h=16,.ofs_y=-2,.bpp=4};return true;}
static const uint8_t*host_bitmap(const lv_font_t*f,uint32_t cp){(void)f;static uint8_t pixels[128];FILE*fp=fopen("/path/to/hardware-workspace/地瓜Yolo/candidates/alan-pose-v45/sd_resources/alan/v46/font16.bin","rb");assert(fp);fseek(fp,(cp-0x3400)*128,SEEK_SET);assert(fread(pixels,1,128,fp)==128);fclose(fp);return pixels;}
static lv_font_t host_font={.get_glyph_dsc=host_glyph,.get_glyph_bitmap=host_bitmap,.line_height=19,.base_line=3,.fallback=&pose_font_16};
const lv_font_t*pr_font(void){return &host_font;}
unsigned pr_generation(void){return 0;}
void pr_query(const char*q,unsigned page){snprintf(host_query,48,"%s",q);host_page=page;}
bool pr_result(char words[PR_PAGE][64],unsigned*c,unsigned*t,unsigned*used){if(!host_idx){FILE*f=fopen("/path/to/hardware-workspace/地瓜Yolo/candidates/alan-pose-v45/sd_resources/alan/v46/ime.idx","rb");assert(f);fseek(f,0,SEEK_END);size_t n=ftell(f);rewind(f);host_idx=malloc(n);assert(fread(host_idx,1,n,f)==n);fclose(f);host_n=n/56;}char q[48];strcpy(q,host_query);*used=strlen(q);int row=pr_findkey(host_idx,host_n,q);while(row<0&&*used){q[--*used]=0;row=pr_findkey(host_idx,host_n,q);}memset(words,0,PR_PAGE*64);*c=*t=0;if(row>=0){*t=host_idx[row].count;FILE*f=fopen("/path/to/hardware-workspace/地瓜Yolo/candidates/alan-pose-v45/sd_resources/alan/v46/ime.dat","rb");assert(f);for(unsigned i=0;i<PR_PAGE&&host_page*PR_PAGE+i<*t;i++){fseek(f,host_idx[row].offset+(host_page*PR_PAGE+i)*64,SEEK_SET);assert(fread(words[i],1,64,f)==64);(*c)++;}fclose(f);}return true;}
#include "pose_view.c"
static lv_color_t framebuffer[320*480];
static void flush(lv_disp_drv_t*d,const lv_area_t*a,lv_color_t*c){for(int y=a->y1;y<=a->y2;y++)for(int x=a->x1;x<=a->x2;x++){if(x>=0&&x<lv_disp_get_hor_res(NULL)&&y>=0&&y<lv_disp_get_ver_res(NULL))framebuffer[y*lv_disp_get_hor_res(NULL)+x]=*c;c++;}lv_disp_flush_ready(d);}
static void screenshot(const char*path){lv_refr_now(NULL);int w=lv_disp_get_hor_res(NULL),h=lv_disp_get_ver_res(NULL);FILE*f=fopen(path,"wb");fprintf(f,"P6\n%d %d\n255\n",w,h);for(int i=0;i<w*h;i++){lv_color32_t c;c.full=lv_color_to32(framebuffer[i]);uint8_t rgb[3]={c.ch.red,c.ch.green,c.ch.blue};fwrite(rgb,1,3,f);}fclose(f);}
static void seq(uint8_t*p,size_t n,uint32_t s){for(int i=0;i<4;i++)p[8+i]=s>>(8*i);uint32_t c=crc32(p,n-36);for(int i=0;i<4;i++)p[n-36+i]=c>>(8*i);}
static void bounds(lv_obj_t*o){lv_obj_update_layout(o);lv_area_t a;lv_obj_get_coords(o,&a);if(!(a.x1>=0&&a.y1>=0&&a.x2<lv_disp_get_hor_res(NULL)&&a.y2<lv_disp_get_ver_res(NULL))){fprintf(stderr,"bounds %d %d %d %d class=%p\n",a.x1,a.y1,a.x2,a.y2,(void*)lv_obj_get_class(o));abort();}for(unsigned i=0;i<lv_obj_get_child_cnt(o);i++)bounds(lv_obj_get_child(o,i));}
'''+ '\n'.join(arrays)+r'''
struct frame{uint8_t**p;size_t*n;unsigned pages,count;};
static struct frame frames[]={'''+','.join(names)+r'''};
static void apply(unsigned f,uint32_t s){struct frame*q=&frames[f];for(unsigned i=0;i<q->pages;i++){seq(q->p[i],q->n[i],s);assert(pv_receive(q->p[i],q->n[i],lv_tick_get()));}assert(state.nb==q->count);pv_count(q->count);}
int main(int argc,char**argv){
 lv_init();static lv_color_t px[320*20];static lv_disp_draw_buf_t buf;lv_disp_draw_buf_init(&buf,px,NULL,320*20);static lv_disp_drv_t d;lv_disp_drv_init(&d);d.hor_res=320;d.ver_res=480;d.draw_buf=&buf;d.flush_cb=flush;lv_disp_drv_register(&d);static lv_indev_drv_t ptr;lv_indev_drv_init(&ptr);ptr.type=LV_INDEV_TYPE_POINTER;ptr.read_cb=pointer_read;lv_indev_t*pointer=lv_indev_drv_register(&ptr);pv_create();pv_network("YOLO online",true);
 settings(NULL);assert(menu);lv_event_send(lv_obj_get_child(menu,2),LV_EVENT_CLICKED,NULL);assert(settings_calls==1);assert(panel);bounds(panel);show_keyboard();bounds(panel);assert(lv_textarea_get_password_mode(password));assert(!lv_obj_has_flag(keyboard,LV_OBJ_FLAG_HIDDEN));close_clicked(NULL);
 lv_font_glyph_dsc_t glyph;assert(lv_font_get_glyph_dsc(&pose_font_16,&glyph,0x59ff,0));assert(lv_font_get_bitmap_fmt_txt(&pose_font_16,0x59ff)!=NULL);assert(lv_font_get_glyph_dsc(&pose_font_16,&glyph,0x821e,0));
 apply(2,1);assert(state.nb==3&&state.body[0].p[17].flags==1&&state.body[0].p[18].flags==3);
 struct frame*q=&frames[5];for(unsigned i=q->pages;i-->0;){seq(q->p[i],q->n[i],2);assert(pv_receive(q->p[i],q->n[i],lv_tick_get()));if(i)assert(state.nb==3);}assert(state.nb==64);
 assert(!pv_receive(q->p[0],q->n[0],lv_tick_get()));
 seq(q->p[0],q->n[0],3);q->p[0][55]^=1;assert(!pv_receive(q->p[0],q->n[0],lv_tick_get()));q->p[0][55]^=1;seq(q->p[0],q->n[0],3);
 for(size_t n=0;n<q->n[0];n++)assert(!pv_receive(q->p[0],n,lv_tick_get()));
 assert(pv_receive(q->p[0],q->n[0],lv_tick_get()));assert(state.seq==2);lv_tick_inc(300);lv_timer_handler();assert(!pending.active);
 for(unsigned i=1;i<q->pages;i++){seq(q->p[i],q->n[i],3);assert(pv_receive(q->p[i],q->n[i],lv_tick_get()));}assert(state.seq==2);
 apply(5,4);assert(state.dropped==1);lv_tick_inc(51);lv_timer_handler();assert(strstr(lv_label_get_text(footer),"64/96"));
 apply(2,5);pv_name(1,"Alan",0);lv_tick_inc(51);lv_timer_handler();lv_label_set_text(footer,"模拟测试 · 非实机画面");lv_refr_now(NULL);bounds(lv_scr_act());
 unsigned original=state.body[0].p[0].x;lv_area_t ar;lv_obj_get_coords(canvas,&ar);lv_point_t tl=screen((point_t){0,0,0,0},ar),br=screen((point_t){65535,65535,0,0},ar);assert(abs((br.x-tl.x)*3-(br.y-tl.y)*4)<=4);lv_point_t normal=screen(state.body[0].p[0],ar);mirror=true;lv_point_t flipped=screen(state.body[0].p[0],ar);assert(normal.x!=flipped.x);assert(original==state.body[0].p[0].x);assert(control_calls==0);mirror=false;
 head_t testhead={0};body_t copy=state.body[0];assert(head_geometry(&state.body[0],&testhead));assert(!memcmp(&copy,&state.body[0],sizeof copy));body_t absent={0};assert(!head_geometry(&absent,&testhead));
 selected_id=1;open_modal(1);lv_textarea_set_text(entry,"zhangsan");assert(control_calls==0);ime_refresh();assert(candidate>=0);lv_label_set_text(modal_status,"模拟测试 · 非实机画面");screenshot(argv[3]);choose_candidate(NULL);assert(strlen(lv_textarea_get_text(entry))>0);bounds(modal);lv_event_send(lv_obj_get_child(modal,4),LV_EVENT_CLICKED,NULL);assert(!strcmp(last_op,"identity.name"));lv_textarea_set_text(entry,"0");lv_event_send(lv_obj_get_child(modal,4),LV_EVENT_CLICKED,NULL);assert(!strcmp(last_op,"identity.reject"));pv_control_status(false,"请求超时");assert(strstr(lv_label_get_text(modal_status),"未完成"));close_modal(NULL);
 open_modal(1);lv_textarea_set_text(entry,"shi");ime_refresh();assert(ime_total>4);assert(control_calls==2);ime_page=1;pr_query("shi",1);ime_refresh();assert(candidate>=0);lv_textarea_del_char(entry);ime_refresh();assert(!strcmp(lv_textarea_get_text(entry),"sh"));english=true;candidate_changed(NULL);ime_refresh();assert(candidate<0);assert(control_calls==2);close_modal(NULL);english=false;
 open_modal(2);bounds(modal);lv_textarea_set_text(entry,"guzhang");ime_refresh();choose_candidate(NULL);lv_event_send(lv_obj_get_child(modal,4),LV_EVENT_CLICKED,NULL);assert(!strcmp(last_op,"action.start"));lv_event_send(lv_obj_get_child(modal,5),LV_EVENT_CLICKED,NULL);assert(!strcmp(last_op,"action.stop"));lv_event_send(lv_obj_get_child(modal,6),LV_EVENT_CLICKED,NULL);assert(!strcmp(last_op,"action.reject"));close_modal(NULL);
 screenshot(argv[1]);
 pv_rotate();assert(lv_disp_get_hor_res(NULL)==480&&lv_disp_get_ver_res(NULL)==320);lv_tick_inc(51);lv_timer_handler();bounds(lv_scr_act());lv_point_t touch;lv_indev_get_point(pointer,&touch);assert(touch.x==459&&touch.y==10);open_modal(1);bounds(modal);lv_textarea_set_text(entry,"xiaohong");ime_refresh();lv_label_set_text(modal_status,"模拟测试 · 非实机画面");screenshot(argv[4]);close_modal(NULL);open_modal(2);bounds(modal);lv_label_set_text(modal_status,"模拟测试 · 非实机画面");screenshot(argv[5]);close_modal(NULL);yw_show_settings();show_keyboard();bounds(panel);assert(lv_obj_get_width(panel)==480);close_clicked(NULL);lv_label_set_text(footer,"模拟测试 · 非实机画面");lv_refr_now(NULL);
 FILE*land=fopen(argv[2],"wb");fprintf(land,"P6\n480 320\n255\n");for(unsigned i=0;i<320*480;i++){lv_color32_t c;c.full=lv_color_to32(framebuffer[i]);uint8_t rgb[3]={c.ch.red,c.ch.green,c.ch.blue};fwrite(rgb,1,3,land);}fclose(land);pv_rotate();
 /* Distinct body and hand streams, 16 hand pages, out-of-order completion. */
 pv_reset();for(unsigned i=frames[9].pages;i-->0;){seq(frames[9].p[i],frames[9].n[i],1);assert(pv_receive(frames[9].p[i],frames[9].n[i],lv_tick_get()));}assert(hand_state.seen&&hand_state.nb==3&&!state.seen);
 apply(8,1);assert(state.modern&&state.nb==3&&hand_state.seq==state.seq);assert(hand_state.body[0].p[1].flags==1&&hand_state.body[0].p[1].c==0&&hand_state.body[0].p[31].flags==0);assert(hand_good(hand_state.body[0].p[1]));assert(!hand_good(hand_state.body[0].p[31]));lv_tick_inc(51);lv_timer_handler();assert(strstr(lv_label_get_text(footer),"UNKNOWN"));screenshot(argv[1]);
 seq(frames[2].p[0],frames[2].n[0],100);assert(!pv_receive(frames[2].p[0],frames[2].n[0],lv_tick_get()));lv_tick_inc(601);apply(2,100);assert(!state.modern);apply(8,2);assert(state.modern&&state.seq==2);
 for(unsigned i=frames[7].pages;i-->0;){seq(frames[7].p[i],frames[7].n[i],3);assert(pv_receive(frames[7].p[i],frames[7].n[i],lv_tick_get()));if(i)assert(hand_state.nb==3);}assert(hand_state.nb==64&&hand_state.seq==3);apply(6,3);assert(state.modern&&state.nb==64);assert(!pv_receive(frames[7].p[0],frames[7].n[0],lv_tick_get()));
 apply(6,4);assert(state.seq==4&&hand_state.seq==3); /* dropped hands never block body */
 seq(frames[7].p[0],frames[7].n[0],4);assert(pv_receive(frames[7].p[0],frames[7].n[0],lv_tick_get()));lv_tick_inc(251);lv_timer_handler();assert(!hand_pending.active&&state.seq==4);
 pv_reset();
 uint32_t serial=6;for(unsigned i=0;i<12;i++){apply(i%6,serial++);lv_tick_inc(100);lv_timer_handler();}apply(0,serial++);lv_tick_inc(100);lv_timer_handler();
 lv_mem_monitor_t before,after;lv_mem_monitor(&before);
 for(unsigned i=0;i<1800;i++){apply(i%6,serial++);lv_tick_inc(100);lv_timer_handler();}
 apply(0,serial++);lv_tick_inc(100);lv_timer_handler();lv_mem_monitor(&after);assert(lv_mem_test()==LV_RES_OK);assert(after.free_size==before.free_size);
 lv_tick_inc(700);lv_timer_handler();assert(strstr(lv_label_get_text(footer),"超时"));
 printf("PASS variable0/1/3/11/32/64; DGP3 legacy body17; DGP4 body17+hands42/no palm circles; UNKNOWN/missing fidelity; independent seq/16 hand pages/loss/fallback; Chinese glyphs/bounds/Wi-Fi click; atomic reorder/loss/CRC/duplicate/timeout;1800 updates;free %u -> %u;frag %u%%\n",(unsigned)before.free_size,(unsigned)after.free_size,after.frag_pct);return 0;
}
'''
(work/'main.c').write_text(code)
(work/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.16)\nproject(pose_v3_host C)\nadd_compile_definitions(LV_CONF_SKIP LV_COLOR_DEPTH=32 LV_MEM_SIZE=131072 LV_FONT_MONTSERRAT_12=1 LV_FONT_MONTSERRAT_14=1 LV_FONT_MONTSERRAT_16=1 LV_FONT_MONTSERRAT_28=1)\nfile(GLOB_RECURSE LV_SRC "'+str(lv)+'/src/*.c")\nadd_executable(pose_host main.c "'+str(app/'pose_font_16.c')+'" ${LV_SRC})\ntarget_include_directories(pose_host PRIVATE "'+str(lv)+'" "'+str(app)+'")\ntarget_link_libraries(pose_host m)\n')
subprocess.run(['cmake','-S',str(work),'-B',str(work/'build')],check=True,capture_output=True)
r=subprocess.run(['cmake','--build',str(work/'build'),'-j','8'],capture_output=True,text=True)
if r.returncode:print(r.stderr[-6000:]);r.check_returncode()
ppm=out/'ui-portrait-main-simulated.ppm';land=out/'ui-landscape-simulated.ppm';r=subprocess.run([str(work/'build/pose_host'),str(ppm),str(land),str(out/'ui-keyboard-portrait.ppm'),str(out/'ui-keyboard-landscape.ppm'),str(out/'ui-landscape-learning-simulated.ppm')],capture_output=True,text=True);print(r.stdout);print(r.stderr);r.check_returncode()
subprocess.run(['sips','-s','format','png',str(ppm),'--out',str(ppm.with_suffix('.png'))],check=True,capture_output=True)
subprocess.run(['sips','-s','format','png',str(land),'--out',str(land.with_suffix('.png'))],check=True,capture_output=True)
for extra in ['ui-keyboard-portrait','ui-keyboard-landscape','ui-landscape-learning-simulated']:
    subprocess.run(['sips','-s','format','png',str(out/(extra+'.ppm')),'--out',str(out/(extra+'.png'))],check=True,capture_output=True)
print('SIMULATED INPUTS ONLY:',ppm.with_suffix('.png'),land.with_suffix('.png'))
# Run actual unchanged save/scan/NVS/reconnect bodies using the existing explicit mock suite.
wifi_test=(root/'pose/test_wifi_preservation.py').read_text()
wifi_test=wifi_test.replace("source=(root/'firmware/esp32-receiver/firmware/main/APP/yolo_wireless.c').read_text()","source=(root/'candidates/alan-pose-v45/firmware/main/APP/yolo_wireless.c').read_text()")
wifi_test=wifi_test.replace("'show_keyboard',",'').replace("'yw_show_settings',",'').replace(",'yw_init'",'')
wifi_test=wifi_test.replace("assert prefix(source)==prefix(stable)","assert prefix(source).replace('#ifdef DIGUA_POSE_CANDIDATE\\n control_poll();\\n#endif\\n','')==prefix(stable)")
wifi_test=wifi_test.replace("out=root/'validation/2026-10-27-pose-v3'","out=root/'validation/2026-10-28-pose-v45'").replace("'wifi-preservation.json'","'ui-wifi-preservation.json'")
exec(compile(wifi_test,str(root/'pose/test_wifi_preservation.py'),'exec'),{'__file__':str(root/'pose/test_wifi_preservation.py'),'__name__':'__main__'})

# Actual ESP transport body on localhost, real SHA-256 HMAC (CommonCrypto),
# actual IDF cJSON; only clock/random/platform/UI boundaries are substituted.
control_app=r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <CommonCrypto/CommonHMAC.h>
#include "cJSON.h"
typedef int nvs_handle_t;
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_ERR_NVS_NOT_FOUND 1
#define NVS_READWRITE 1
#define NVS_READONLY 0
static unsigned nvs_writes;
static uint8_t nvs_blob[1024];static size_t nvs_size;
static int nvs_open(const char*n,int mode,nvs_handle_t*h){*h=1;return ESP_OK;}
static int nvs_set_blob(nvs_handle_t h,const char*k,const void*p,size_t n){assert(n<=sizeof nvs_blob);memcpy(nvs_blob,p,n);nvs_size=n;nvs_writes++;return 0;}
static int nvs_get_blob(nvs_handle_t h,const char*k,void*p,size_t*n){if(!nvs_size)return 1;if(*n<nvs_size)return 1;memcpy(p,nvs_blob,nvs_size);*n=nvs_size;return 0;}
static int nvs_erase_key(nvs_handle_t h,const char*k){nvs_size=0;nvs_writes++;return 0;}
static int nvs_commit(nvs_handle_t h){return 0;}
static void nvs_close(nvs_handle_t h){}
#define OFFLINE_US 3000000LL
#define MBEDTLS_MD_SHA256 1
typedef int mbedtls_md_info_t;
static const mbedtls_md_info_t*mbedtls_md_info_from_type(int t){static int v=1;return &v;}
static int mbedtls_md_hmac(const mbedtls_md_info_t*i,const uint8_t*k,size_t kn,const uint8_t*p,size_t n,uint8_t*out){CCHmac(kCCHmacAlgSHA256,k,kn,p,n,out);return 0;}
static bool connected=true;
static int64_t fake_now=10000000,last_event=10000000;
static const uint8_t wireless_key[32]={1,2,3}; /* public test key, unrelated to device */
static char active_session[65]="11111111111111111111111111111111";
static struct sockaddr_in owner;
static int64_t esp_timer_get_time(void){return fake_now;}
static void esp_fill_random(void*p,size_t n){static unsigned v=0;uint8_t*q=p;for(size_t i=0;i<n;i++)q[i]=++v;}
static unsigned updates,names,actions;static bool completed,learning_active;
static char ui_status[160],name_text[65];
static void pv_control_status(bool ok,const char*s){updates++;completed=ok;snprintf(ui_status,sizeof ui_status,"%s",s);}
static void pv_name(uint32_t id,const char*s,uint32_t p){assert(id==1&&p==42);names++;snprintf(name_text,sizeof name_text,"%s",s);}
static void pv_action(const char*l,const char*s){actions++;}
static void pv_learning(bool active){learning_active=active;}
'''+cfunction(wireless,'integer')+'\n'+cfunction(wireless,'string')+'\n'+(app/'pose_control.inc').read_text().replace('#include "esp_random.h"','')+r'''
static int server;
static uint8_t packet[1201];static int packet_n;
static void receive_request(void){struct sockaddr_in from;socklen_t len=sizeof from;packet_n=recvfrom(server,packet,1200,0,(struct sockaddr*)&from,&len);assert(packet_n>=72);assert(!memcmp(packet,"DGC4",4)&&packet[5]==1);uint8_t mac[32];assert(control_hmac(packet,packet_n-32,mac));assert(!memcmp(mac,packet+packet_n-32,32));}
static void response(const char*payload,bool corrupt){uint8_t p[1201];size_t n=strlen(payload);memcpy(p,packet,40);p[5]=2;p[6]=n;p[7]=n>>8;memcpy(p+40,payload,n);assert(control_hmac(p,n+40,p+n+40));if(corrupt)p[n+40]^=1;struct sockaddr_in to={.sin_family=AF_INET,.sin_port=htons(37867),.sin_addr.s_addr=htonl(INADDR_LOOPBACK)};assert(sendto(server,p,n+72,0,(struct sockaddr*)&to,sizeof to)==n+72);usleep(10000);control_poll();}
int main(void){
 owner.sin_family=AF_INET;owner.sin_addr.s_addr=htonl(INADDR_LOOPBACK);owner.sin_port=htons(37866);
 server=socket(AF_INET,SOCK_DGRAM,IPPROTO_IP);assert(server>=0);struct sockaddr_in a={.sin_family=AF_INET,.sin_port=htons(37868),.sin_addr.s_addr=htonl(INADDR_LOOPBACK)};assert(bind(server,(struct sockaddr*)&a,sizeof a)==0);struct timeval timeout={.tv_sec=2};setsockopt(server,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof timeout);control_init();assert(control_sock>=0);control_query=fake_now;
 control_cache_target(1,"0123456789abcdef");assert(yw_control("identity.name","Alan",1));receive_request();assert(!yw_control("action.start","wave",0));assert(ctl.pending);
 response("{\"ok\":true,\"status\":\"enrolled\",\"result\":{}}",true);assert(ctl.pending&&updates==0);
 packet[24]^=1;response("{\"ok\":true,\"status\":\"enrolled\",\"result\":{}}",false);assert(ctl.pending&&updates==0);packet[24]^=1;
 packet[8]^=1;response("{\"ok\":true,\"status\":\"enrolled\",\"result\":{}}",false);assert(ctl.pending&&updates==0);packet[8]^=1;
 int pinned=server;server=socket(AF_INET,SOCK_DGRAM,IPPROTO_IP);response("{\"ok\":true,\"status\":\"enrolled\",\"result\":{}}",false);assert(ctl.pending&&updates==0);close(server);server=pinned;
 response("{\"ok\":true,\"status\":\"enrolled\",\"result\":{}}",false);assert(!ctl.pending&&completed&&strstr(ui_status,"已保存"));
 assert(yw_control("state.get",NULL,0));receive_request();assert(!ctl.user);assert(yw_control("action.start","wave",0));receive_request();
 response("{\"ok\":true,\"status\":\"recording\",\"result\":{\"people\":[{\"track_id\":1,\"profile_id\":42,\"name\":\"Alan\"}],\"action\":{\"label\":\"wave\",\"status\":\"ready\"},\"learning\":{\"active\":true},\"next_offset\":8}}",false);assert(completed&&learning_active&&names==1&&actions==1&&control_offset==8&&!strcmp(name_text,"Alan"));
 assert(yw_control("action.stop",NULL,0));receive_request();response("{\"ok\":true,\"status\":\"needs_more_samples\",\"result\":{}}",false);assert(completed&&strstr(ui_status,"已保存"));
 assert(yw_control("action.reject",NULL,0));receive_request();response("{\"ok\":true,\"status\":\"rejected\",\"result\":{}}",false);assert(completed&&strstr(ui_status,"纠错"));
 assert(yw_control("identity.rename","Alan",42));receive_request();uint8_t same[768];int same_n=packet_n;memcpy(same,packet,packet_n);for(unsigned i=0;i<3;i++){fake_now+=700000;last_event=fake_now;control_query=fake_now;control_poll();receive_request();assert(packet_n==same_n&&!memcmp(packet,same,packet_n));}
 /* No worker for >2.8s: keep the same user operation, never report final timeout. */
 fake_now+=2000000;last_event=fake_now;control_query=fake_now;control_poll();receive_request();assert(ctl.pending&&nvs_size>0);
 response("{\"ok\":true,\"status\":\"accepted\",\"final\":false,\"result\":{}}",false);assert(ctl.pending&&ctl.accepted&&!completed&&strstr(ui_status,"处理中"));
 fake_now+=700000;last_event=fake_now;control_query=fake_now;control_poll();receive_request();assert(strstr((char*)packet+40,"request.get"));
 response("{\"ok\":true,\"status\":\"collecting_features\",\"final\":false,\"result\":{}}",false);assert(ctl.pending&&!completed&&strstr(ui_status,"采集中"));
 /* ESP reset restores pending ID; new lease is signed in place, not a new job. */
 uint8_t rid[16];memcpy(rid,ctl.packet+24,16);close(control_sock);memset(&ctl,0,sizeof ctl);control_init();assert(ctl.pending&&ctl.accepted&&!memcmp(rid,ctl.packet+24,16));
 connected=false;control_poll();assert(ctl.pending);connected=true;active_session[0]='2';fake_now+=700000;last_event=fake_now;control_query=fake_now;control_poll();receive_request();assert(packet[8]==0x21&&!memcmp(packet+24,rid,16));
 response("{\"ok\":true,\"status\":\"renamed\",\"final\":true,\"result\":{}}",false);assert(!ctl.pending&&completed&&nvs_size==0);
 /* Rejection is a failure with its real reason, never 'correction saved'. */
 assert(yw_control("identity.name","Alan",1));receive_request();response("{\"ok\":false,\"status\":\"rejected\",\"final\":true,\"result\":{\"reason\":\"name already enrolled; confirm identity\"}}",false);assert(!completed&&strstr(ui_status,"姓名已存在"));
 /* Ordinary state polling never writes Flash/NVS. */
 unsigned writes=nvs_writes;assert(yw_control("state.get",NULL,0));receive_request();response("{\"ok\":true,\"status\":\"state\",\"final\":true,\"result\":{}}",false);assert(nvs_writes==writes);

 close(control_sock);close(server);puts("PASS actual DGC4 ESP C transport + real HMAC/UDP: bad MAC/wrong request/session/source, ACK correlation, state pagination, user priority, enrolled/rejected/needs_more states, byte-identical 3 retries, durable request query/restart, lease/session recovery, NVS no-write state polling; dummy key only");
}
'''
control_work=Path(tempfile.mkdtemp(prefix='alan-v45-control-host-'))
(control_work/'test.c').write_text(control_app)
cjson=Path('/path/to/toolchains/esp-idf-v5.4.1/components/json/cJSON')
r=subprocess.run(['cc','-std=gnu11','-Wno-deprecated-declarations','-I',str(cjson),str(control_work/'test.c'),str(cjson/'cJSON.c'),'-o',str(control_work/'test')],capture_output=True,text=True)
if r.returncode:print(r.stderr);r.check_returncode()
subprocess.run([str(control_work/'test')],check=True)

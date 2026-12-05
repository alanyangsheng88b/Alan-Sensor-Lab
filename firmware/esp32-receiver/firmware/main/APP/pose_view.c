#include "pose_view.h"
#include "yolo_wireless.h"
#include "lvgl.h"
#include <string.h>
#include <stdio.h>
#define BODY_MS 600u
#define ASSEMBLY_MS 250u
#define CAPACITY 64u
#define PAGE_SIZE 8u
#define STRIDE 118u
LV_FONT_DECLARE(pose_font_16);
typedef struct {uint16_t x,y;uint8_t c,flags;} point_t;
typedef struct {uint32_t id;point_t p[19];} body_t;
static struct {body_t body[CAPACITY];unsigned nb,source,total,action;bool valid,seen;uint32_t seq,stamp,applied,dropped;} state;
static struct {body_t body[CAPACITY];uint32_t seq,start;uint16_t pages,count,source,total;uint8_t mask,action,valid;bool active;uint8_t source_stamp[8];} pending;
static lv_obj_t *canvas,*count_label,*action_label,*network,*footer;
static uint32_t read32(const uint8_t*p){return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;}
static uint16_t read16(const uint8_t*p){return p[0]|(uint16_t)p[1]<<8;}
static uint32_t crc32(const uint8_t*p,size_t n){uint32_t c=~0u;while(n--){c^=*p++;for(unsigned i=0;i<8;i++)c=(c>>1)^((0u-(c&1))&0xedb88320u);}return ~c;}
static bool newer(uint32_t a,uint32_t b){return (int32_t)(a-b)>0;}
void pv_reset(void){memset(&state,0,sizeof state);memset(&pending,0,sizeof pending);}
bool pv_receive(const uint8_t*p,size_t n,uint32_t now){
 if(n<85||n>1200||memcmp(p,"DGP3",4)||p[4]!=3||p[5]!=1)return false;
 unsigned part=read16(p+40),parts=read16(p+42),total=read16(p+44),source=read16(p+46),records=p[48];
 if(total>CAPACITY||source<total||parts!=(total?(total+7)/8:1)||part>=parts||p[22]>10||p[23]>1||read16(p+20)>9999)return false;
 unsigned expected=total>part*8?total-part*8:0;if(expected>8)expected=8;
 if(records!=expected||read16(p+6)!=n-84||n!=85+records*STRIDE||crc32(p,n-36)!=read32(p+n-36))return false;
 uint32_t seq=read32(p+8);if(state.seen&&!newer(seq,state.seq))return false;
 if(pending.active&&!newer(seq,pending.seq)&&seq!=pending.seq)return false;
 if(!pending.active||seq!=pending.seq||(uint32_t)(now-pending.start)>ASSEMBLY_MS){
  pending.active=true;pending.seq=seq;pending.start=now;pending.pages=parts;pending.count=total;pending.source=source;pending.total=read16(p+20);pending.action=p[22];pending.valid=p[23];pending.mask=0;memcpy(pending.source_stamp,p+12,8);
 }
 if(pending.pages!=parts||pending.count!=total||pending.source!=source||pending.total!=read16(p+20)||pending.action!=p[22]||pending.valid!=p[23]||memcmp(pending.source_stamp,p+12,8)||(pending.mask&(1u<<part)))return false;
 /* Validate entire fragment before mutating cached points. */
 for(unsigned i=0;i<records;i++){
  const uint8_t*r=p+49+i*STRIDE;
  for(unsigned j=0;j<19;j++){const uint8_t*q=r+4+j*6;if(q[5]>3||(!(q[5]&2)&&q[4]))return false;}
  for(unsigned j=0;j<i;j++)if(read32(r)==read32(p+49+j*STRIDE))return false;
 }
 for(unsigned i=0;i<records;i++){
  const uint8_t*r=p+49+i*STRIDE;body_t*b=&pending.body[part*8+i];b->id=read32(r);r+=4;
  for(unsigned j=0;j<19;j++,r+=6)b->p[j]=(point_t){read16(r),read16(r+2),r[4],r[5]};
 }
 pending.mask|=1u<<part;
 if(pending.mask==((1u<<parts)-1)){
  for(unsigned i=0;i<total;i++)for(unsigned j=0;j<i;j++)if(pending.body[i].id==pending.body[j].id){pending.active=false;return false;}
  if(state.seen)state.dropped+=seq-state.seq-1;
  memcpy(state.body,pending.body,total*sizeof(body_t));state.nb=total;state.source=source;state.total=pending.total;state.action=pending.action;state.valid=pending.valid;state.seq=seq;state.stamp=now;state.seen=true;state.applied++;pending.active=false;
 }
 return true;
}
static const uint8_t edges[][2]={{0,1},{0,2},{1,3},{2,4},{5,6},{5,7},{7,9},{6,8},{8,10},{5,11},{6,12},{11,12},{11,13},{13,15},{12,14},{14,16}};
static bool body_good(point_t p){return (p.flags&3)==3&&p.c>=90;}
static lv_point_t screen(point_t p,lv_area_t a){return (lv_point_t){a.x1+8+(uint32_t)p.x*303/65535,a.y1+46+(uint32_t)p.y*227/65535};}
static void draw(lv_event_t*e){
 if(!state.seen||(uint32_t)(lv_tick_get()-state.stamp)>BODY_MS)return;
 lv_draw_ctx_t*ctx=lv_event_get_draw_ctx(e);lv_area_t a;lv_obj_get_coords(canvas,&a);
 lv_draw_line_dsc_t line;lv_draw_line_dsc_init(&line);line.color=lv_color_hex(0x91d4e6);line.width=2;line.round_start=1;line.round_end=1;
 for(unsigned i=0;i<state.nb;i++){
  body_t*b=&state.body[i];
  for(unsigned k=0;k<sizeof edges/sizeof edges[0];k++){unsigned x=edges[k][0],y=edges[k][1];if(!body_good(b->p[x])||!body_good(b->p[y]))continue;lv_point_t p=screen(b->p[x],a),q=screen(b->p[y],a);lv_draw_line(ctx,&line,&p,&q);}
  if(state.nb<=3){lv_draw_rect_dsc_t dot;lv_draw_rect_dsc_init(&dot);dot.bg_color=line.color;dot.radius=LV_RADIUS_CIRCLE;
   for(unsigned k=0;k<17;k++)if(body_good(b->p[k])){lv_point_t p=screen(b->p[k],a);lv_area_t r={p.x-2,p.y-2,p.x+2,p.y+2};lv_draw_rect(ctx,&dot,&r);}}
  /* Only two palm circles. No finger data or finger drawing exists in ESP. */
  for(unsigned k=17;k<19;k++){
   point_t p=b->p[k];if(!(p.flags&1)||((p.flags&2)&&p.c<90))continue;
   lv_point_t q=screen(p,a);lv_area_t r={q.x-4,q.y-4,q.x+4,q.y+4};lv_draw_rect_dsc_t circle;lv_draw_rect_dsc_init(&circle);circle.bg_opa=LV_OPA_TRANSP;circle.radius=LV_RADIUS_CIRCLE;circle.border_width=2;circle.border_color=lv_color_hex((p.flags&2)?0xffd58a:0x8393a5);lv_draw_rect(ctx,&circle,&r);
  }
  if(body_good(b->p[0])){char text[16];snprintf(text,sizeof text,"#%lu",(unsigned long)b->id);lv_point_t p=screen(b->p[0],a);lv_area_t r={p.x,p.y-15,a.x2-2,p.y};lv_draw_label_dsc_t d;lv_draw_label_dsc_init(&d);d.font=&lv_font_montserrat_12;d.color=line.color;lv_draw_label(ctx,&d,&r,text,NULL);}
 }
}
static lv_obj_t*label(const char*s,int x,int y,int w,int h,const lv_font_t*f){lv_obj_t*l=lv_label_create(lv_scr_act());lv_label_set_text(l,s);lv_obj_set_pos(l,x,y);lv_obj_set_size(l,w,h);lv_label_set_long_mode(l,LV_LABEL_LONG_CLIP);lv_obj_set_style_text_font(l,f,0);lv_obj_set_style_text_color(l,lv_color_hex(0xe5edf5),0);return l;}
static void tick(lv_timer_t*t){(void)t;bool fresh=state.seen&&(uint32_t)(lv_tick_get()-state.stamp)<=BODY_MS;
 static const char*names[]={"识别中","举手","双手举高","挥手","站立","下蹲","行走","静止","跳跃","疑似跳舞","集体静止"};
 lv_label_set_text(action_label,fresh&&state.valid?names[state.action]:"识别中");
 if(!fresh)lv_label_set_text(footer,"数据超时 · 等待连接");
 else if(state.source>state.nb)lv_label_set_text_fmt(footer,"显示%u/%u · 容量保护",state.nb,state.source);
 else{bool unknown=false;for(unsigned i=0;i<state.nb;i++)for(unsigned k=17;k<19;k++)if((state.body[i].p[k].flags&3)==1)unknown=true;lv_label_set_text(footer,unknown?"实时同步 · 掌心质量未知":"骨骼实时同步");}
 if(pending.active&&(uint32_t)(lv_tick_get()-pending.start)>ASSEMBLY_MS)pending.active=false;
 lv_obj_invalidate(canvas);
}
static void settings(lv_event_t*e){(void)e;yw_show_settings();}
static void card(int x){lv_obj_t*c=lv_obj_create(lv_scr_act());lv_obj_set_pos(c,x,56);lv_obj_set_size(c,148,70);lv_obj_set_style_bg_color(c,lv_color_hex(0x1c2a3b),0);lv_obj_set_style_border_width(c,0,0);lv_obj_clear_flag(c,LV_OBJ_FLAG_SCROLLABLE);}
void pv_create(void){
 pv_reset();lv_obj_t*r=lv_scr_act();lv_obj_set_style_bg_color(r,lv_color_hex(0x0e1723),0);lv_obj_clear_flag(r,LV_OBJ_FLAG_SCROLLABLE);
 label("Alan姿态",12,16,180,26,&pose_font_16);network=label("Wi-Fi 等待",210,18,104,24,&pose_font_16);lv_obj_add_flag(network,LV_OBJ_FLAG_CLICKABLE);lv_obj_add_event_cb(network,settings,LV_EVENT_CLICKED,NULL);
 card(8);card(164);label("当前人数",20,61,122,22,&pose_font_16);label("主要行为",176,61,128,22,&pose_font_16);
 count_label=label("--",20,85,122,36,&lv_font_montserrat_28);action_label=label("识别中",176,91,128,25,&pose_font_16);
 canvas=lv_obj_create(r);lv_obj_set_pos(canvas,0,126);lv_obj_set_size(canvas,320,322);lv_obj_set_style_pad_all(canvas,0,0);lv_obj_set_style_border_width(canvas,0,0);lv_obj_set_style_bg_opa(canvas,LV_OPA_TRANSP,0);lv_obj_clear_flag(canvas,LV_OBJ_FLAG_SCROLLABLE);lv_obj_add_event_cb(canvas,draw,LV_EVENT_DRAW_MAIN,NULL);
 footer=label("等待连接",12,455,296,24,&pose_font_16);lv_timer_create(tick,50,NULL);
}
void pv_count(unsigned n){if(count_label)lv_label_set_text_fmt(count_label,"%u",n);}
void pv_network(const char*text,bool online){bool linked=online||strstr(text,"YOLO offline")||strstr(text,"UDP unavailable");if(network)lv_label_set_text(network,linked?"Wi-Fi 在线":"Wi-Fi 离线");}

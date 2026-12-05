#include "pose_view.h"
#include "yolo_wireless.h"
#include "lvgl.h"
#include "pose_resources.h"
#include <math.h>
#include <stdlib.h>
#ifdef ESP_PLATFORM
#include "esp_heap_caps.h"
#endif
#include <string.h>
#include <stdio.h>
#define BODY_MS 600u
#define ASSEMBLY_MS 250u
#define CAPACITY 64u
#define PAGE_SIZE 8u
#define STRIDE 118u
#define HAND_STRIDE 256u
LV_FONT_DECLARE(pose_font_16);
typedef struct {uint16_t x,y;uint8_t c,flags;} point_t;
typedef struct {uint32_t id;point_t p[19];} body_t;
static struct {body_t body[CAPACITY];unsigned nb,source,total,action;bool valid,seen,modern;uint32_t seq,stamp,applied,dropped;} state;
static struct {body_t body[CAPACITY];uint32_t seq,start;uint16_t pages,count,source,total;uint16_t mask;uint8_t action,valid;bool active,modern;uint8_t source_stamp[8];} pending;
typedef struct {uint32_t id;point_t p[42];} hands_t;
static struct {hands_t *body;unsigned nb,source;uint32_t seq,stamp;bool seen;} hand_state;
static struct {hands_t *body;uint32_t seq,start;uint16_t pages,count,source,total,mask;uint8_t action,valid;bool active;uint8_t source_stamp[8];} hand_pending;
static uint32_t v4_stamp;static bool v4_seen;
static lv_obj_t *canvas,*count_label,*action_label,*network,*footer,*root,*menu,*modal,*entry,*ime,*modal_status;
static bool mirror,landscape,learning,network_linked,counted;
static unsigned displayed_count;
static uint32_t selected_id;
static unsigned modal_mode;
static bool zero_submitted;
static char learned_action[97],learned_status[64];
static uint32_t learned_stamp;
static struct {uint32_t id,profile_id,stamp;char name[65];} identities[64];
static unsigned nidentities;
static lv_area_t hits[64];
static unsigned nhits;
static void layout(void);
static void head_reset(void);
static const char*identity(uint32_t id){for(unsigned i=0;i<nidentities;i++)if(identities[i].id==id&&(uint32_t)(lv_tick_get()-identities[i].stamp)<18000)return identities[i].name;return NULL;}
void pv_names_clear(void){nidentities=0;}
void pv_name(uint32_t id,const char*name,uint32_t profile_id){if(strlen(name)>64)return;unsigned i;for(i=0;i<nidentities;i++)if(identities[i].id==id)break;if(i==64){unsigned oldest=0;for(unsigned j=1;j<64;j++)if((uint32_t)(lv_tick_get()-identities[j].stamp)>(uint32_t)(lv_tick_get()-identities[oldest].stamp))oldest=j;i=oldest;}if(i==nidentities)nidentities++;identities[i].id=id;identities[i].profile_id=profile_id;identities[i].stamp=lv_tick_get();snprintf(identities[i].name,65,"%s",name);}
static uint32_t identity_profile(uint32_t id){for(unsigned i=0;i<nidentities;i++)if(identities[i].id==id&&identity(id))return identities[i].profile_id;return 0;}
void pv_action(const char*label,const char*status){snprintf(learned_action,sizeof learned_action,"%s",label);snprintf(learned_status,sizeof learned_status,"%s",status);learned_stamp=lv_tick_get();}
void pv_learning(bool active){learning=active;}
void pv_control_status(bool ok,const char*status){if(modal_status){if(strstr(status,"处理中")||strstr(status,"采集")||strstr(status,"等待恢复"))lv_label_set_text(modal_status,status);else lv_label_set_text_fmt(modal_status,"%s · %s",ok?"已确认":"未完成",status);}}

static uint32_t read32(const uint8_t*p){return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;}
static uint16_t read16(const uint8_t*p){return p[0]|(uint16_t)p[1]<<8;}
static uint32_t crc32(const uint8_t*p,size_t n){uint32_t c=~0u;while(n--){c^=*p++;for(unsigned i=0;i<8;i++)c=(c>>1)^((0u-(c&1))&0xedb88320u);}return ~c;}
static bool newer(uint32_t a,uint32_t b){return (int32_t)(a-b)>0;}
void pv_reset(void){head_reset();memset(&state,0,sizeof state);memset(&pending,0,sizeof pending);hands_t*hs=hand_state.body,*hp=hand_pending.body;memset(&hand_pending,0,sizeof hand_pending);memset(&hand_state,0,sizeof hand_state);hand_state.body=hs;hand_pending.body=hp;v4_seen=false;nidentities=0;learned_action[0]=0;learning=false;}
static bool receive_body(const uint8_t*p,size_t n,uint32_t now,bool modern){
 unsigned page_size=modern?10:8,stride=modern?106:118,points=modern?17:19;
 if(n<85||n>1200||memcmp(p,modern?"DGP4":"DGP3",4)||p[4]!=(modern?4:3)||p[5]!=1)return false;
 unsigned part=read16(p+40),parts=read16(p+42),total=read16(p+44),source=read16(p+46),records=p[48];
 if(total>CAPACITY||source<total||parts!=(total?(total+page_size-1)/page_size:1)||part>=parts||p[22]>10||p[23]>1||read16(p+20)>9999)return false;
 unsigned expected=total>part*page_size?total-part*page_size:0;if(expected>page_size)expected=page_size;
 if(records!=expected||read16(p+6)!=n-84||n!=85+records*stride||crc32(p,n-36)!=read32(p+n-36))return false;
 uint32_t seq=read32(p+8);if(state.seen&&state.modern==modern&&!newer(seq,state.seq))return false;
 if(pending.active&&pending.modern==modern&&!newer(seq,pending.seq)&&seq!=pending.seq)return false;
 if(!pending.active||pending.modern!=modern||seq!=pending.seq||(uint32_t)(now-pending.start)>ASSEMBLY_MS){
  pending.active=true;pending.modern=modern;pending.seq=seq;pending.start=now;pending.pages=parts;pending.count=total;pending.source=source;pending.total=read16(p+20);pending.action=p[22];pending.valid=p[23];pending.mask=0;memcpy(pending.source_stamp,p+12,8);
 }
 if(pending.pages!=parts||pending.count!=total||pending.source!=source||pending.total!=read16(p+20)||pending.action!=p[22]||pending.valid!=p[23]||memcmp(pending.source_stamp,p+12,8)||(pending.mask&(1u<<part)))return false;
 /* Validate entire fragment before mutating cached points. */
 for(unsigned i=0;i<records;i++){
  const uint8_t*r=p+49+i*stride;
  for(unsigned j=0;j<points;j++){const uint8_t*q=r+4+j*6;if(q[5]>3||(!(q[5]&2)&&q[4]))return false;}
  for(unsigned j=0;j<i;j++)if(read32(r)==read32(p+49+j*stride))return false;
 }
 for(unsigned i=0;i<records;i++){
  const uint8_t*r=p+49+i*stride;body_t*b=&pending.body[part*page_size+i];memset(b,0,sizeof *b);b->id=read32(r);r+=4;
  for(unsigned j=0;j<points;j++,r+=6)b->p[j]=(point_t){read16(r),read16(r+2),r[4],r[5]};
 }
 pending.mask|=1u<<part;
 if(pending.mask==((1u<<parts)-1)){
  for(unsigned i=0;i<total;i++)for(unsigned j=0;j<i;j++)if(pending.body[i].id==pending.body[j].id){pending.active=false;return false;}
  if(state.seen&&state.modern==modern)state.dropped+=seq-state.seq-1;
  memcpy(state.body,pending.body,total*sizeof(body_t));state.nb=total;state.source=source;state.total=pending.total;state.action=pending.action;state.valid=pending.valid;state.seq=seq;state.stamp=now;state.seen=true;state.modern=modern;state.applied++;pending.active=false;
 }
 return true;
}
static bool receive_hands(const uint8_t*p,size_t n,uint32_t now){
 if(!hand_state.body||!hand_pending.body||n<85||n>1200||memcmp(p,"DGP4",4)||p[4]!=4||p[5]!=2)return false;
 unsigned part=read16(p+40),parts=read16(p+42),total=read16(p+44),source=read16(p+46),records=p[48];
 if(total>CAPACITY||source<total||parts!=(total?(total+3)/4:1)||part>=parts||p[22]>10||p[23]>1||read16(p+20)>9999)return false;
 unsigned expected=total>part*4?total-part*4:0;if(expected>4)expected=4;
 if(records!=expected||read16(p+6)!=n-84||n!=85+records*HAND_STRIDE||crc32(p,n-36)!=read32(p+n-36))return false;
 uint32_t seq=read32(p+8);if(hand_state.seen&&!newer(seq,hand_state.seq))return false;if(state.seen&&state.modern&&newer(state.seq,seq))return false;
 if(hand_pending.active&&!newer(seq,hand_pending.seq)&&seq!=hand_pending.seq)return false;
 if(!hand_pending.active||seq!=hand_pending.seq||(uint32_t)(now-hand_pending.start)>ASSEMBLY_MS){hand_pending.active=true;hand_pending.seq=seq;hand_pending.start=now;hand_pending.pages=parts;hand_pending.count=total;hand_pending.source=source;hand_pending.total=read16(p+20);hand_pending.action=p[22];hand_pending.valid=p[23];hand_pending.mask=0;memcpy(hand_pending.source_stamp,p+12,8);}
 if(hand_pending.pages!=parts||hand_pending.count!=total||hand_pending.source!=source||hand_pending.total!=read16(p+20)||hand_pending.action!=p[22]||hand_pending.valid!=p[23]||memcmp(hand_pending.source_stamp,p+12,8)||(hand_pending.mask&(1u<<part)))return false;
 for(unsigned i=0;i<records;i++){const uint8_t*r=p+49+i*HAND_STRIDE;for(unsigned j=0;j<42;j++){const uint8_t*q=r+4+j*6;if(q[5]>3||(!(q[5]&2)&&q[4]))return false;}for(unsigned j=0;j<i;j++)if(read32(r)==read32(p+49+j*HAND_STRIDE))return false;}
 for(unsigned i=0;i<records;i++){const uint8_t*r=p+49+i*HAND_STRIDE;hands_t*b=&hand_pending.body[part*4+i];b->id=read32(r);r+=4;for(unsigned j=0;j<42;j++,r+=6)b->p[j]=(point_t){read16(r),read16(r+2),r[4],r[5]};}
 hand_pending.mask|=1u<<part;
 if(hand_pending.mask==((1u<<parts)-1)){for(unsigned i=0;i<total;i++)for(unsigned j=0;j<i;j++)if(hand_pending.body[i].id==hand_pending.body[j].id){hand_pending.active=false;return false;}memcpy(hand_state.body,hand_pending.body,total*sizeof(hands_t));hand_state.nb=total;hand_state.source=source;hand_state.seq=seq;hand_state.stamp=now;hand_state.seen=true;hand_pending.active=false;}
 return true;
}
bool pv_receive(const uint8_t*p,size_t n,uint32_t now){if(n<6)return false;if(!memcmp(p,"DGP4",4)&&p[4]==4){bool accepted=p[5]==1?receive_body(p,n,now,true):p[5]==2?receive_hands(p,n,now):false;if(accepted&&p[5]==1&&state.modern&&state.seq==read32(p+8)){v4_seen=true;v4_stamp=now;}return accepted;}if(v4_seen&&(uint32_t)(now-v4_stamp)<BODY_MS)return false;return receive_body(p,n,now,false);}
static const uint8_t hand_edges[][2]={{0,1},{1,2},{2,3},{3,4},{0,5},{5,6},{6,7},{7,8},{0,9},{9,10},{10,11},{11,12},{0,13},{13,14},{14,15},{15,16},{0,17},{17,18},{18,19},{19,20}};
static bool hand_good(point_t p){return (p.flags&1)&&(!(p.flags&2)||p.c>=90);}
static const uint8_t edges[][2]={{0,1},{0,2},{1,3},{2,4},{5,6},{5,7},{7,9},{6,8},{8,10},{5,11},{6,12},{11,12},{11,13},{13,15},{12,14},{14,16}};
static bool body_good(point_t p){return (p.flags&3)==3&&p.c>=90;}
static lv_point_t screen(point_t p,lv_area_t a){
 unsigned x=mirror?65535-p.x:p.x;int w=a.x2-a.x1-24,h=a.y2-a.y1-40;
 /* Source is the existing 640x480 camera. Contain preserves physical proportions. */
 int dw=w,dh=w*3/4;if(dh>h){dh=h;dw=h*4/3;}
 int ox=a.x1+(a.x2-a.x1-dw)/2,oy=a.y1+(a.y2-a.y1-dh)/2;
 return (lv_point_t){ox+(uint32_t)x*dw/65535,oy+(uint32_t)p.y*dh/65535};
}
/* Derived display geometry only; input keypoints are never rewritten. */
typedef struct {uint32_t id,seq,stamp;float x,y,r;bool valid;} head_t;
static head_t heads[CAPACITY];
static void head_reset(void){memset(heads,0,sizeof heads);}
static bool head_geometry(body_t*b,head_t*h){float x=0,y=0;unsigned n=0;for(unsigned k=0;k<5;k++)if(body_good(b->p[k])){x+=b->p[k].x;y+=b->p[k].y;n++;}
 if(n<3&&!(body_good(b->p[3])&&body_good(b->p[4]))){h->valid=false;return false;}x/=n;y/=n;float radius=0;for(unsigned k=0;k<5;k++)if(body_good(b->p[k])){float dx=b->p[k].x-x,dy=(b->p[k].y-y)*.75f;float d=sqrtf(dx*dx+dy*dy);if(d>radius)radius=d;}radius*=1.25f;if(radius<160||radius>18000){h->valid=false;return false;}
 if(h->id!=b->id||!h->valid||(uint32_t)(lv_tick_get()-h->stamp)>BODY_MS){h->x=x;h->y=y;h->r=radius;}else if(h->seq!=state.seq){h->x=.65f*h->x+.35f*x;h->y=.65f*h->y+.35f*y;h->r=.65f*h->r+.35f*radius;}h->seq=state.seq;h->stamp=lv_tick_get();h->id=b->id;h->valid=true;return true;}
static void draw(lv_event_t*e){
 nhits=0;if(!state.seen||(uint32_t)(lv_tick_get()-state.stamp)>BODY_MS)return;
 lv_draw_ctx_t*ctx=lv_event_get_draw_ctx(e);lv_area_t a;lv_obj_get_coords(canvas,&a);
 lv_draw_line_dsc_t line;lv_draw_line_dsc_init(&line);line.color=lv_color_hex(0x91d4e6);line.width=2;line.round_start=1;line.round_end=1;
 for(unsigned i=0;i<state.nb;i++){
  body_t*b=&state.body[i];
  for(unsigned k=0;k<sizeof edges/sizeof edges[0];k++){unsigned x=edges[k][0],y=edges[k][1];if(!body_good(b->p[x])||!body_good(b->p[y]))continue;lv_point_t p=screen(b->p[x],a),q=screen(b->p[y],a);lv_draw_line(ctx,&line,&p,&q);}
  if(state.nb<=3){lv_draw_rect_dsc_t dot;lv_draw_rect_dsc_init(&dot);dot.bg_color=line.color;dot.radius=LV_RADIUS_CIRCLE;
   for(unsigned k=0;k<17;k++)if(body_good(b->p[k])){lv_point_t p=screen(b->p[k],a);lv_area_t r={p.x-2,p.y-2,p.x+2,p.y+2};lv_draw_rect(ctx,&dot,&r);}}
  head_t*head=&heads[i];if(head_geometry(b,head)){point_t hp={(uint16_t)head->x,(uint16_t)head->y,255,3};lv_point_t center=screen(hp,a),left=screen((point_t){0,0,255,3},a),right=screen((point_t){65535,0,255,3},a);int radius=(int)(head->r*abs(right.x-left.x)/65535.f);if(radius<2)radius=2;
   lv_draw_rect_dsc_t circle;lv_draw_rect_dsc_init(&circle);circle.bg_opa=LV_OPA_TRANSP;circle.radius=LV_RADIUS_CIRCLE;circle.border_width=2;circle.border_color=lv_color_hex(0xff5353);lv_area_t bounds={center.x-radius,center.y-radius,center.x+radius,center.y+radius};lv_draw_rect(ctx,&circle,&bounds);
   if(body_good(b->p[5])&&body_good(b->p[6])){lv_point_t l=screen(b->p[5],a),r=screen(b->p[6],a),neck={(l.x+r.x)/2,(l.y+r.y)/2},base={center.x,center.y+radius};lv_draw_line(ctx,&line,&base,&neck);lv_draw_line(ctx,&line,&neck,&l);lv_draw_line(ctx,&line,&neck,&r);}}
  /* 42 raw hand points: separate atomic stream. No palm circles or invented fingers. */
  if(state.modern&&hand_state.seen&&hand_state.seq==state.seq&&(uint32_t)(lv_tick_get()-hand_state.stamp)<=BODY_MS){for(unsigned hi=0;hi<hand_state.nb;hi++)if(hand_state.body[hi].id==b->id){hands_t*hands=&hand_state.body[hi];for(unsigned side=0;side<2;side++){point_t*points=hands->p+side*21;lv_draw_line_dsc_t finger=line;finger.color=lv_color_hex(0xffd23f);finger.width=1;
   for(unsigned k=0;k<20;k++){point_t p=points[hand_edges[k][0]],q=points[hand_edges[k][1]];if(!hand_good(p)||!hand_good(q))continue;finger.opa=((p.flags&2)&&(q.flags&2))?LV_OPA_COVER:LV_OPA_60;lv_point_t x=screen(p,a),y=screen(q,a);lv_draw_line(ctx,&finger,&x,&y);}
   for(unsigned k=0;k<21;k++)if(hand_good(points[k])){lv_point_t x=screen(points[k],a);lv_draw_rect_dsc_t dot;lv_draw_rect_dsc_init(&dot);dot.radius=LV_RADIUS_CIRCLE;dot.bg_color=lv_color_hex(0xffd23f);dot.bg_opa=(points[k].flags&2)?LV_OPA_COVER:LV_OPA_60;lv_area_t r={x.x-1,x.y-1,x.x+1,x.y+1};lv_draw_rect(ctx,&dot,&r);}
   unsigned wrist=side?10:9;if(hand_good(points[0])&&body_good(b->p[wrist])){lv_point_t x=screen(points[0],a),y=screen(b->p[wrist],a);finger.opa=(points[0].flags&2)?LV_OPA_COVER:LV_OPA_60;lv_draw_line(ctx,&finger,&x,&y);}}
   break;}}
  if(body_good(b->p[0])){char text[80];const char*name=identity(b->id);if(name)snprintf(text,sizeof text,"%s",name);else snprintf(text,sizeof text,"#%lu",(unsigned long)b->id);lv_point_t p=screen(b->p[0],a);lv_point_t textsize;lv_txt_get_size(&textsize,text,pr_font(),0,0,LV_COORD_MAX,LV_TEXT_FLAG_NONE);int tw=textsize.x+14;if(tw>a.x2-a.x1-8)tw=a.x2-a.x1-8;int x=p.x-tw/2;if(x<a.x1)x=a.x1;if(x+tw>a.x2)x=a.x2-tw;lv_area_t r={x,p.y-22,x+tw,p.y};lv_draw_label_dsc_t d;lv_draw_label_dsc_init(&d);d.font=pr_font();d.color=line.color;lv_draw_label(ctx,&d,&r,text,NULL);hits[nhits++]=r;}
  else hits[nhits++]=(lv_area_t){0,0,-1,-1};
 }
}

static lv_obj_t*label_on(lv_obj_t*parent,const char*s,int x,int y,int w,int h){lv_obj_t*l=lv_label_create(parent);lv_label_set_text(l,s);lv_obj_set_pos(l,x,y);lv_obj_set_size(l,w,h);lv_label_set_long_mode(l,LV_LABEL_LONG_CLIP);lv_obj_set_style_text_font(l,pr_font(),0);lv_obj_set_style_text_color(l,lv_color_hex(0xe5edf5),0);return l;}
static lv_obj_t*button(lv_obj_t*p,const char*s,int x,int y,int w,int h,lv_event_cb_t cb,void*data){lv_obj_t*b=lv_btn_create(p);lv_obj_set_pos(b,x,y);lv_obj_set_size(b,w,h);lv_obj_set_style_bg_color(b,lv_color_hex(0x243f55),0);lv_obj_add_event_cb(b,cb,LV_EVENT_CLICKED,data);lv_obj_t*l=lv_label_create(b);lv_label_set_text(l,s);lv_obj_set_style_text_font(l,pr_font(),0);lv_obj_center(l);return b;}
static void close_modal(lv_event_t*e){(void)e;if(modal)lv_obj_del(modal);modal=entry=ime=modal_status=NULL;}
/* Composition stays local. Only explicit save/start/correction calls yw_control. */
static int candidate=-1;
static bool english;
static unsigned ime_page,ime_total,ime_consumed;
static char ime_words[PR_PAGE][64],composition[48];
static lv_obj_t *candidate_buttons[PR_PAGE],*page_label;
static size_t composition_start(void){const char*s=lv_textarea_get_text(entry);size_t n=strlen(s);while(n&&((s[n-1]>='a'&&s[n-1]<='z')||s[n-1]=='\''))n--;return n;}
static void candidate_changed(lv_event_t*e){(void)e;candidate=-1;ime_page=0;const char*s=lv_textarea_get_text(entry);size_t start=composition_start();size_t j=0;for(size_t i=start;s[i]&&j<47;i++)if(s[i]!='\'')composition[j++]=s[i];composition[j]=0;pr_query(english?"":composition,0);}
static void choose_candidate(lv_event_t*e){unsigned choice=e?(uintptr_t)lv_event_get_user_data(e):0;if(choice>=PR_PAGE||!ime_words[choice][0]||english)return;const char*s=lv_textarea_get_text(entry);size_t start=composition_start();char out[160];snprintf(out,sizeof out,"%.*s%s%s",(int)start,s,ime_words[choice],composition+ime_consumed);lv_textarea_set_text(entry,out);lv_textarea_set_cursor_pos(entry,LV_TEXTAREA_CURSOR_LAST);}
static void ime_page_click(lv_event_t*e){int direction=(intptr_t)lv_event_get_user_data(e);if(direction<0&&ime_page)ime_page--;if(direction>0&&(ime_page+1)*PR_PAGE<ime_total)ime_page++;pr_query(english?"":composition,ime_page);}
static void language_click(lv_event_t*e){english=!english;lv_label_set_text(lv_obj_get_child(lv_event_get_target(e),0),english?"EN":"中文");candidate_changed(NULL);}
static void ime_refresh(void){if(!entry||!ime)return;unsigned count,total,used;char words[PR_PAGE][64];if(!pr_result(words,&count,&total,&used))return;memcpy(ime_words,words,sizeof words);ime_total=total;ime_consumed=used;candidate=count?0:-1;for(unsigned i=0;i<PR_PAGE;i++)lv_label_set_text(lv_obj_get_child(candidate_buttons[i],0),i<count?words[i]:"");lv_label_set_text_fmt(page_label,"%u/%u",total?ime_page+1:0,(total+PR_PAGE-1)/PR_PAGE);}
static void send_command(lv_event_t*e){const char*op=lv_event_get_user_data(e);const char*text=lv_textarea_get_text(entry);const char*name=NULL;
 if(!strcmp(text,"0")&&zero_submitted&&(!strcmp(op,"identity.name")||!strcmp(op,"action.start")))return;
 if(!strcmp(op,"identity.name")){if(!strcmp(text,"0"))op="identity.reject";else name=text;}
 if(!strcmp(op,"action.start")){if(!strcmp(text,"0"))op="action.reject";else name=text;}
 if((!strcmp(op,"identity.name")||!strcmp(op,"action.start"))&&(!name||!name[0])){lv_label_set_text(modal_status,"请输入名称");return;}
 uint32_t target=selected_id;if(!strcmp(op,"identity.delete")){target=identity_profile(selected_id);if(!target){lv_label_set_text(modal_status,"未匹配人物档案");return;}}
 if(!strcmp(op,"identity.name")&&identity_profile(selected_id)){op="identity.rename";target=identity_profile(selected_id);}
 lv_label_set_text(modal_status,yw_control(op,name,target)?"等待 RDK 确认":"未发送 · 离线或请求忙");
}
static void open_modal(unsigned mode){if(modal)return;modal_mode=mode;zero_submitted=false;candidate=-1;english=false;ime_page=0;memset(ime_words,0,sizeof ime_words);composition[0]=0;pr_query("",0);int w=lv_disp_get_hor_res(NULL),h=lv_disp_get_ver_res(NULL);bool wide=w>h;
 modal=lv_obj_create(lv_scr_act());lv_obj_set_pos(modal,0,0);lv_obj_set_size(modal,w,h);lv_obj_set_style_pad_all(modal,8,0);lv_obj_set_style_bg_color(modal,lv_color_hex(0x142436),0);lv_obj_set_style_text_font(modal,pr_font(),0);lv_obj_clear_flag(modal,LV_OBJ_FLAG_SCROLLABLE);
 char title[96];if(mode==1)snprintf(title,sizeof title,"人物 #%lu · 姓名 / 0 纠错",(unsigned long)selected_id);else snprintf(title,sizeof title,"场景教学 · 全部人物");
 label_on(modal,title,0,0,w-75,24);button(modal,"关闭",w-80,0,60,28,close_modal,NULL);
 entry=lv_textarea_create(modal);lv_obj_set_pos(entry,0,32);lv_obj_set_size(entry,w-20,38);lv_textarea_set_one_line(entry,true);lv_textarea_set_max_length(entry,32);lv_obj_set_style_text_font(entry,pr_font(),0);lv_obj_add_event_cb(entry,candidate_changed,LV_EVENT_VALUE_CHANGED,NULL);
 ime=lv_obj_create(modal);lv_obj_set_pos(ime,0,76);lv_obj_set_size(ime,w-20,64);lv_obj_set_style_pad_all(ime,0,0);lv_obj_clear_flag(ime,LV_OBJ_FLAG_SCROLLABLE);
 for(unsigned i=0;i<PR_PAGE;i++)candidate_buttons[i]=button(ime,"",i*(w-26)/PR_PAGE,0,(w-26)/PR_PAGE-2,29,choose_candidate,(void*)(uintptr_t)i);
 button(ime,"<",0,31,32,27,ime_page_click,(void*)(intptr_t)-1);page_label=label_on(ime,"0/0",38,33,62,24);button(ime,">",102,31,32,27,ime_page_click,(void*)(intptr_t)1);button(ime,"中文",w-92,31,65,27,language_click,NULL);

 int by=146;button(modal,mode==1?"保存姓名":"开始学习",0,by,120,34,send_command,mode==1?"identity.name":"action.start");
 if(mode==2)button(modal,"结束学习",130,by,120,34,send_command,"action.stop");
 else {button(modal,"身份纠错",130,by,120,34,send_command,"identity.reject");button(modal,"删除档案",wide?260:0,wide?by:by+40,110,34,send_command,"identity.delete");}
 if(mode==2)button(modal,"0 纠错",260< w-75?260:0,wide?by:by+40,wide?90:120,34,send_command,"action.reject");
 modal_status=label_on(modal,mode==1?(pr_ready()?"本地拼音 · 选择候选再保存":"SD未就绪 · 英文输入可用"):"开始记录场景 · 不保存原视频",0,wide?186:226,w-20,24);
 lv_obj_t*kb=lv_keyboard_create(modal);lv_obj_set_style_text_font(kb,&lv_font_montserrat_14,0);lv_obj_align(kb,LV_ALIGN_TOP_LEFT,0,wide?216:256);lv_obj_set_size(kb,w-20,wide?h-236:h-276);lv_keyboard_set_textarea(kb,entry);
}
static void canvas_click(lv_event_t*e){(void)e;lv_indev_t*in=lv_indev_get_act();if(!in)return;lv_point_t p;lv_indev_get_point(in,&p);for(unsigned i=0;i<nhits;i++)if(p.x>=hits[i].x1&&p.x<=hits[i].x2&&p.y>=hits[i].y1&&p.y<=hits[i].y2){selected_id=state.body[i].id;open_modal(1);return;}}
static void action_click(lv_event_t*e){(void)e;open_modal(2);}
void pv_rotate(void){if(modal)close_modal(NULL);if(menu){lv_obj_del(menu);menu=NULL;}landscape=!landscape;lv_disp_set_rotation(NULL,landscape?LV_DISP_ROT_90:LV_DISP_ROT_NONE);layout();yw_relayout();}
static void menu_click(lv_event_t*e){unsigned choice=(uintptr_t)lv_event_get_user_data(e);if(menu){lv_obj_del(menu);menu=NULL;}if(choice==1)pv_rotate();if(choice==2){mirror=!mirror;lv_obj_invalidate(canvas);}if(choice==3)yw_show_settings();}
static void settings(lv_event_t*e){(void)e;if(menu){lv_obj_del(menu);menu=NULL;return;}int w=lv_disp_get_hor_res(NULL);menu=lv_obj_create(lv_scr_act());lv_obj_set_pos(menu,w-180,45);lv_obj_set_size(menu,174,145);lv_obj_set_style_pad_all(menu,4,0);lv_obj_clear_flag(menu,LV_OBJ_FLAG_SCROLLABLE);button(menu,landscape?"切换竖屏":"切换横屏",0,0,160,38,menu_click,(void*)1);button(menu,mirror?"关闭镜像":"左右镜像",0,44,160,38,menu_click,(void*)2);button(menu,"Wi-Fi Setting",0,88,160,38,menu_click,(void*)3);}
static void layout(void){if(root)lv_obj_del(root);int w=lv_disp_get_hor_res(NULL),h=lv_disp_get_ver_res(NULL);root=lv_obj_create(lv_scr_act());lv_obj_set_pos(root,0,0);lv_obj_set_size(root,w,h);lv_obj_set_style_bg_color(root,lv_color_hex(0x0e1723),0);lv_obj_set_style_border_width(root,0,0);lv_obj_set_style_pad_all(root,0,0);lv_obj_clear_flag(root,LV_OBJ_FLAG_SCROLLABLE);
 label_on(root,"Alan姿态",12,12,140,28);network=label_on(root,network_linked?"Wi-Fi 在线":"Wi-Fi 等待",w-156,15,112,24);lv_obj_t*gear=button(root,LV_SYMBOL_SETTINGS,w-38,8,30,30,settings,NULL);lv_obj_set_style_text_font(lv_obj_get_child(gear,0),&lv_font_montserrat_14,0);
 label_on(root,"当前人数",12,48,80,24);count_label=label_on(root,"--",92,48,45,24);if(counted)lv_label_set_text_fmt(count_label,"%u",displayed_count);label_on(root,"主要行为",w/2,48,80,24);action_label=label_on(root,"识别中",w/2+82,48,w/2-90,24);lv_obj_add_flag(action_label,LV_OBJ_FLAG_CLICKABLE);lv_obj_add_event_cb(action_label,action_click,LV_EVENT_CLICKED,NULL);
 canvas=lv_obj_create(root);lv_obj_set_pos(canvas,6,78);lv_obj_set_size(canvas,w-12,h-112);lv_obj_set_style_radius(canvas,14,0);lv_obj_set_style_pad_all(canvas,0,0);lv_obj_set_style_border_width(canvas,1,0);lv_obj_set_style_border_color(canvas,lv_color_hex(0x243f55),0);lv_obj_set_style_bg_color(canvas,lv_color_hex(0x132335),0);lv_obj_clear_flag(canvas,LV_OBJ_FLAG_SCROLLABLE);lv_obj_add_event_cb(canvas,draw,LV_EVENT_DRAW_MAIN,NULL);lv_obj_add_event_cb(canvas,canvas_click,LV_EVENT_CLICKED,NULL);footer=label_on(root,"等待连接",12,h-28,w-24,24);
}
static void tick(lv_timer_t*t){(void)t;ime_refresh();static unsigned resource_generation;unsigned g=pr_generation();if(g!=resource_generation){resource_generation=g;lv_obj_set_style_text_font(lv_scr_act(),pr_font(),0);lv_obj_invalidate(lv_scr_act());}bool fresh=state.seen&&(uint32_t)(lv_tick_get()-state.stamp)<=BODY_MS;
 static const char*names[]={"识别中","举手","双手举高","挥手","站立","下蹲","行走","静止","跳跃","疑似跳舞","集体静止"};
 const char*action=fresh&&state.valid?names[state.action]:"识别中";if(fresh&&learned_action[0]&&(uint32_t)(lv_tick_get()-learned_stamp)<3500)action=learned_action;
 lv_label_set_text(action_label,action);if(!fresh)lv_label_set_text(footer,"数据超时 · 等待连接");else if(learning&&!state.modern)lv_label_set_text(footer,"学习中 · 记录整个场景");else if(state.source>state.nb&&!state.modern)lv_label_set_text_fmt(footer,"显示%u/%u · 容量保护",state.nb,state.source);else if(state.modern){unsigned hn=0,source=0;bool unknown=false,hf=hand_state.seen&&hand_state.seq==state.seq&&(uint32_t)(lv_tick_get()-hand_state.stamp)<=BODY_MS;char handtext[48];if(hf){hn=hand_state.nb;source=hand_state.source;for(unsigned i=0;i<hn;i++)for(unsigned j=0;j<42;j++)if((hand_state.body[i].p[j].flags&3)==1)unknown=true;snprintf(handtext,sizeof handtext,"手%u/%u%s",hn,source,unknown?" UNKNOWN":"");}else snprintf(handtext,sizeof handtext,"%s",hand_state.body&&hand_pending.body?"手等待":"手内存不足");lv_label_set_text_fmt(footer,"身%u/%u %s%s%s",state.nb,state.source,handtext,learning?" 学习":"",mirror?" 镜像":"");}else lv_label_set_text(footer,mirror?"本地镜像 · 点击人物命名":"点击人物命名 · 点击行为教学");
 if(pending.active&&(uint32_t)(lv_tick_get()-pending.start)>ASSEMBLY_MS)pending.active=false;
 if(hand_pending.active&&(uint32_t)(lv_tick_get()-hand_pending.start)>ASSEMBLY_MS)hand_pending.active=false;
 lv_obj_invalidate(canvas);
}
void pv_create(void){
#ifdef ESP_PLATFORM
 hand_state.body=heap_caps_calloc(CAPACITY,sizeof(hands_t),MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);hand_pending.body=heap_caps_calloc(CAPACITY,sizeof(hands_t),MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
#else
 hand_state.body=calloc(CAPACITY,sizeof(hands_t));hand_pending.body=calloc(CAPACITY,sizeof(hands_t));
#endif
 pv_reset();lv_obj_set_style_bg_color(lv_scr_act(),lv_color_hex(0x0e1723),0);lv_obj_clear_flag(lv_scr_act(),LV_OBJ_FLAG_SCROLLABLE);layout();lv_timer_create(tick,50,NULL);}
void pv_count(unsigned n){counted=true;displayed_count=n;if(count_label)lv_label_set_text_fmt(count_label,"%u",n);}
void pv_network(const char*text,bool online){bool linked=online||strstr(text,"YOLO offline")||strstr(text,"UDP unavailable");network_linked=linked;if(network)lv_label_set_text(network,linked?"Wi-Fi 在线":"Wi-Fi 离线");}

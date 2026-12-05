#ifdef DIGUA_POSE_CANDIDATE
#include "space_groove.h"
#include "pose_view.h"
void sg_create(void){pv_create();}
void sg_apply_space(const sg_space_state_t*s){pv_count(s->people);}
void sg_network_status(const char*s,bool online){pv_network(s,online);}
static sg_music_state_t unused;
const sg_music_state_t*sg_music_state(void){return &unused;}
void sg_on_music_change(const sg_music_state_t*s){(void)s;}
#else
#include "space_groove.h"
#include "yolo_wireless.h"
#include "lvgl.h"
#include <stdio.h>
#include <string.h>
static lv_obj_t *count_label,*detail_label,*status_label;
static sg_music_state_t unused;
static void wifi_clicked(lv_event_t *e){(void)e;yw_show_settings();}
static lv_obj_t *label(const char *text,int y,const lv_font_t *font){
 lv_obj_t *o=lv_label_create(lv_scr_act());lv_label_set_text(o,text);lv_obj_set_style_text_font(o,font,0);lv_obj_set_style_text_color(o,lv_color_hex(0xe5f1ff),0);lv_obj_set_width(o,300);lv_obj_set_style_text_align(o,LV_TEXT_ALIGN_CENTER,0);lv_obj_align(o,LV_ALIGN_TOP_MID,0,y);return o;
}
void sg_create(void){
 lv_obj_t *r=lv_scr_act();lv_obj_set_style_bg_color(r,lv_color_hex(0x0d1327),0);lv_obj_clear_flag(r,LV_OBJ_FLAG_SCROLLABLE);
 label("DIGUA YOLO",25,&lv_font_montserrat_16);
 status_label=label("Wi-Fi starting",75,&lv_font_montserrat_14);
 count_label=label("--",135,&lv_font_montserrat_28);
 label("PEOPLE",205,&lv_font_montserrat_16);
 detail_label=label("Waiting for wireless events",255,&lv_font_montserrat_14);
 lv_obj_t *b=lv_btn_create(r);lv_obj_set_size(b,260,55);lv_obj_align(b,LV_ALIGN_BOTTOM_MID,0,-25);lv_obj_add_event_cb(b,wifi_clicked,LV_EVENT_CLICKED,NULL);lv_obj_t *l=lv_label_create(b);lv_label_set_text(l,"Wi-Fi settings");lv_obj_center(l);
}
void sg_apply_space(const sg_space_state_t *s){
 lv_label_set_text_fmt(count_label,"%u",s->people);
 lv_label_set_text_fmt(detail_label,"%s\n%s",s->activity,s->atmosphere);
}
void sg_network_status(const char *text,bool online){
 if(!strcmp(lv_label_get_text(status_label),text))return;
 lv_label_set_text(status_label,text);lv_obj_set_style_text_color(status_label,lv_color_hex(online?0xa8f0cb:0xffbe7a),0);
}
const sg_music_state_t *sg_music_state(void){return &unused;}
void sg_on_music_change(const sg_music_state_t*s){(void)s;}

#endif

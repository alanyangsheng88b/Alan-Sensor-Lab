/* DGC4 reliable V4.6: all operations run on the LVGL task. Pose never waits. */
#include "esp_random.h"
static int control_sock=-1;
static struct {uint32_t magic;uint8_t packet[768];size_t n;unsigned sends;int64_t sent;bool pending,user,accepted;} ctl;
static int64_t control_query,control_notice;
static unsigned control_offset;
static struct {uint32_t id;char token[17];} control_targets[64];
static unsigned control_target_next;
static bool control_lease(void){return connected&&last_event&&esp_timer_get_time()-last_event<=OFFLINE_US&&strlen(active_session)==32;}
static bool control_session(uint8_t*out){if(!control_lease())return false;for(unsigned i=0;i<16;i++){char h[3]={active_session[2*i],active_session[2*i+1],0};unsigned v;if(sscanf(h,"%x",&v)!=1)return false;out[i]=v;}return true;}
static bool control_hmac(const uint8_t*p,size_t n,uint8_t*out){const mbedtls_md_info_t*i=mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);return i&&!mbedtls_md_hmac(i,wireless_key,sizeof wireless_key,p,n,out);}
static bool control_persist(void){
 nvs_handle_t h;if(nvs_open("pose_control",NVS_READWRITE,&h)!=ESP_OK)return false;
 esp_err_t e;
 if(ctl.pending&&ctl.user){ctl.magic=0x43543601;e=nvs_set_blob(h,"pending",&ctl,sizeof ctl);}else {e=nvs_erase_key(h,"pending");if(e==ESP_ERR_NVS_NOT_FOUND)e=ESP_OK;}
 if(e==ESP_OK){e=nvs_commit(h);}
 nvs_close(h);return e==ESP_OK;
}
static void control_done(void){bool user=ctl.user;ctl.pending=false;if(user)control_persist();}
static bool control_body(cJSON*o){
 char*j=cJSON_PrintUnformatted(o);if(!j)return false;size_t n=strlen(j);
 if(n>sizeof ctl.packet-72){cJSON_free(j);return false;}
 ctl.packet[6]=n;ctl.packet[7]=n>>8;memcpy(ctl.packet+40,j,n);ctl.n=n+72;cJSON_free(j);return true;
}
static void control_send(void){
 if(!control_session(ctl.packet+8)||!control_hmac(ctl.packet,ctl.n-32,ctl.packet+ctl.n-32))return;
 struct sockaddr_in to=owner;to.sin_port=htons(37868);
 sendto(control_sock,ctl.packet,ctl.n,0,(struct sockaddr*)&to,sizeof to);ctl.sent=esp_timer_get_time();ctl.sends++;
}
static const char*control_target(uint32_t id){for(unsigned i=0;i<64;i++)if(control_targets[i].token[0]&&control_targets[i].id==id)return control_targets[i].token;return NULL;}
static void control_cache_target(uint32_t id,const char*token){
 if(!token||strlen(token)!=16)return;
 unsigned slot=64;for(unsigned i=0;i<64;i++)if(control_targets[i].token[0]&&control_targets[i].id==id){slot=i;break;}
 if(slot==64)slot=control_target_next++%64;
 control_targets[slot].id=id;snprintf(control_targets[slot].token,sizeof control_targets[slot].token,"%s",token);
}
bool yw_control(const char*op,const char*name,uint32_t id){
 if(ctl.pending){if(ctl.user)return false;ctl.pending=false;}
 if(control_sock<0||!control_lease())return false;
 cJSON*o=cJSON_CreateObject(),*a=cJSON_CreateObject();if(!o||!a){cJSON_Delete(o);cJSON_Delete(a);return false;}
 cJSON_AddItemToObject(o,"args",a);cJSON_AddStringToObject(o,"op",op);
 if(!strncmp(op,"identity.",9)){
  if(!strcmp(op,"identity.rename")||!strcmp(op,"identity.delete"))cJSON_AddNumberToObject(a,"profile_id",id);
  else {const char*t=control_target(id);if(!t){cJSON_Delete(o);return false;}cJSON_AddNumberToObject(a,"track_id",id);cJSON_AddStringToObject(a,"target",t);}
 }
 if(!strcmp(op,"action.rollback"))cJSON_AddNumberToObject(a,"version",id);
 if(!strcmp(op,"state.get"))cJSON_AddNumberToObject(a,"offset",control_offset);
 if(name&&*name)cJSON_AddStringToObject(a,!strcmp(op,"action.start")?"label":"name",name);
 memset(&ctl,0,sizeof ctl);memcpy(ctl.packet,"DGC4",4);ctl.packet[4]=4;ctl.packet[5]=1;
 esp_fill_random(ctl.packet+24,16);
 bool built=control_body(o);cJSON_Delete(o);if(!built)return false;
 ctl.pending=true;ctl.user=strcmp(op,"state.get")!=0;ctl.sent=0;
 if(ctl.user&&!control_persist()){ctl.pending=false;return false;}
 control_send();return true;
}
static bool control_status_query(void){
 char rid[33];for(unsigned i=0;i<16;i++)snprintf(rid+2*i,3,"%02x",ctl.packet[24+i]);
 cJSON*o=cJSON_CreateObject(),*a=cJSON_CreateObject();if(!o||!a){cJSON_Delete(o);cJSON_Delete(a);return false;}
 cJSON_AddStringToObject(o,"op","request.get");cJSON_AddItemToObject(o,"args",a);cJSON_AddStringToObject(a,"request_id",rid);
 bool built=control_body(o);cJSON_Delete(o);if(built){ctl.accepted=true;ctl.sends=0;control_persist();}return built;
}
static void control_init(void){
 control_sock=socket(AF_INET,SOCK_DGRAM,IPPROTO_IP);if(control_sock<0)return;
 struct sockaddr_in a={.sin_family=AF_INET,.sin_port=htons(37867),.sin_addr.s_addr=htonl(INADDR_ANY)};
 if(bind(control_sock,(struct sockaddr*)&a,sizeof a)<0){close(control_sock);control_sock=-1;return;}fcntl(control_sock,F_SETFL,O_NONBLOCK);
 nvs_handle_t h;size_t n=sizeof ctl;if(nvs_open("pose_control",NVS_READONLY,&h)==ESP_OK){
  if(nvs_get_blob(h,"pending",&ctl,&n)!=ESP_OK||n!=sizeof ctl||ctl.magic!=0x43543601||!ctl.pending||!ctl.user||ctl.n<72||ctl.n>sizeof ctl.packet||memcmp(ctl.packet,"DGC4",4)||ctl.packet[4]!=4||ctl.packet[5]!=1||((size_t)ctl.packet[6]+((size_t)ctl.packet[7]<<8))!=ctl.n-72)memset(&ctl,0,sizeof ctl);
  nvs_close(h);ctl.sends=0;ctl.sent=0;
 }
}
static const char*control_failure(const char*reason,const char*status){
 if(reason){
  if(strstr(reason,"target_changed")||strstr(reason,"no longer visible"))return "人物已变化 · 请重新选择";
  if(strstr(reason,"name already enrolled"))return "姓名已存在 · 请检查原档案";
  if(strstr(reason,"already enrolled")||strstr(reason,"ambiguous"))return "外观重复或不确定 · 未建档";
  if(strstr(reason,"quality")||strstr(reason,"appearance_collection"))return "特征不足 · 请改善画面后重试";
  if(strstr(reason,"invalid_text"))return "输入无效 · 请检查文字长度";
 }
 if(status&&!strcmp(status,"interrupted"))return "服务已重启 · 请检查后重试";
 if(status&&!strcmp(status,"not_found"))return "请求记录不存在 · 请核对后重试";
 if(status&&!strcmp(status,"storage_unavailable"))return "存储失败 · 未确认保存";
 if(status&&!strcmp(status,"request_id_conflict"))return "请求编号冲突 · 未执行";
 return reason&&*reason?reason:"处理失败 · 请重试";
}
static void control_poll(void){
 if(control_sock<0)return;
 int64_t now=esp_timer_get_time();
 /* User requests survive lease/session changes and reboot. Never invent success. */
 if(ctl.pending&&!control_lease()){
  if(!ctl.user)ctl.pending=false;
  else if(now-control_notice>5000000){pv_control_status(false,"连接中断 · 等待恢复");control_notice=now;}
 }
 if(ctl.pending&&control_lease()&&now-ctl.sent>=(ctl.sends<4?700000:2000000)){
  if(!ctl.user&&ctl.sends>=4)ctl.pending=false;
  else {control_send();if(ctl.user&&ctl.sends==4)pv_control_status(false,"处理中 · 正在核对保存结果");}
 }
 for(unsigned k=0;k<4;k++){
  uint8_t p[1201],session[16],mac[32];struct sockaddr_in from;socklen_t l=sizeof from;
  int n=recvfrom(control_sock,p,sizeof p-1,0,(struct sockaddr*)&from,&l);if(n<0)break;
  if(!ctl.pending||n<72||!control_session(session)||from.sin_addr.s_addr!=owner.sin_addr.s_addr||ntohs(from.sin_port)!=37868||memcmp(p,"DGC4",4)||p[4]!=4||p[5]!=2||memcmp(p+8,session,16)||memcmp(p+24,ctl.packet+24,16)||((unsigned)p[6]+((unsigned)p[7]<<8))!=(unsigned)n-72||!control_hmac(p,n-32,mac))continue;
  unsigned diff=0;for(unsigned j=0;j<32;j++)diff|=mac[j]^p[n-32+j];if(diff)continue;
  p[n-32]=0;cJSON*o=cJSON_ParseWithLength((char*)p+40,n-71);if(!o)continue;
  bool ok=cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(o,"ok"));const char*status=string(o,"status");
  cJSON*r=cJSON_GetObjectItemCaseSensitive(o,"result");
  if(ctl.user){
   cJSON*final=cJSON_GetObjectItemCaseSensitive(o,"final");
   bool pending=cJSON_IsFalse(final);
   if(ok&&pending){
    pv_control_status(false,status&&!strcmp(status,"collecting_features")?"特征采集中":"处理中");
    if(!ctl.accepted)control_status_query();
    ctl.sent=now;ctl.sends=0;cJSON_Delete(o);continue;
   }
   const char*message=status?status:"请求失败";bool completed=ok;
   if(!ok){message=control_failure(string(r,"reason"),status);}
   else if(status){
    if(!strcmp(status,"enrolled"))message="身份档案已保存";
    else if(!strcmp(status,"renamed"))message="已重命名";
    else if(!strcmp(status,"deleted"))message="档案已删除";
    else if(!strcmp(status,"rejected"))message="纠错已保存";
    else if(!strcmp(status,"recording"))message="场景学习中";
    else if(!strcmp(status,"ready"))message="样本已保存 · 待识别";
    else if(!strcmp(status,"rolled_back"))message="已回滚版本";
    else if(!strcmp(status,"needs_more_samples")){message="样本已保存 · 请再次示教";}
    else if(!strcmp(status,"rejected_quality")||!strcmp(status,"rejected_resource_limit")){message="样本质量或资源不足 · 未保存";completed=false;}
    else if(!strcmp(status,"rejected_overlap")){message="示教时间重叠 · 未保存";completed=false;}
    else if(!strcmp(status,"insufficient_recent_scene")){message="近期场景不足 · 未保存";completed=false;}
    else if(!strcmp(status,"no_current_action")){message="当前没有可纠错行为";completed=false;}
   }
   pv_control_status(completed,message);
  }
  if(ok&&cJSON_IsObject(r)){
   cJSON*people=cJSON_GetObjectItemCaseSensitive(r,"people");if(cJSON_IsArray(people)){cJSON*x;unsigned count=0;cJSON_ArrayForEach(x,people){if(count++>=64)break;uint32_t id,profile=0;const char*name=string(x,"name");integer(x,"profile_id",UINT32_MAX,&profile);if(name&&integer(x,"track_id",UINT32_MAX,&id)){pv_name(id,name,profile);control_cache_target(id,string(x,"target"));}}}
   uint32_t next=0;integer(r,"next_offset",60,&next);control_offset=next;
   cJSON*a=cJSON_GetObjectItemCaseSensitive(r,"action");const char*label=string(a,"label");const char*as=string(a,"status");if(label)pv_action(label,as?as:"");
   cJSON*learn=cJSON_GetObjectItemCaseSensitive(r,"learning");if(cJSON_IsObject(learn))pv_learning(cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(learn,"active")));
  }
  control_done();cJSON_Delete(o);
 }
 if(!ctl.pending&&control_lease()&&now-control_query>=750000){control_query=now;yw_control("state.get",NULL,0);}
}

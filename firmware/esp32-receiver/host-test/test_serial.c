#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include "space_groove.h"
#include "sg_serial.h"
static const char *input=""; static int applied; static int64_t now; static char ack[100], activity[64];
int uart_driver_install(int a,int b,int c,int d,void*e,int f){return 0;}
int uart_read_bytes(int p,void *buf,unsigned len,int ticks){unsigned n=strlen(input);if(n>len)n=len;memcpy(buf,input,n);input+=n;return n;}
int uart_write_bytes(int p,const void *buf,size_t n){assert(n<sizeof ack);memcpy(ack,buf,n);ack[n]=0;return n;}
int64_t esp_timer_get_time(void){return now;}
void sg_apply_space(const sg_space_state_t*s){applied++;snprintf(activity,sizeof activity,"%s",s->activity);assert(s->people==2);}
static void feed(const char*s){input=s;do{sg_serial_poll();}while(*input);}
int main(void){
 sg_serial_init();
 feed("boot log\nSG1 123 2 ");assert(applied==0);feed("0 1 42\n");assert(applied==1);assert(!strcmp(ack,"\nSGACK1 123 APPLIED\n"));assert(!strcmp(activity,"SEQ 123 / FRAMES 42"));
 const char *bad[]={"SG1 -1 2 0 1 42\n","SG1 4294967296 2 0 1 42\n","SG1 1 -2 0 1 42\n","SG1 1 2 0 2 42\n","SG1 1 2 0 1 42 extra\n","SG1 1 2 0 1\n","SG1 +1 2 0 1 42\n"};
 for(unsigned i=0;i<sizeof bad/sizeof bad[0];i++)feed(bad[i]);assert(applied==1);
 char huge[260];memset(huge,'A',sizeof huge);huge[258]='\n';huge[259]=0;feed(huge);assert(applied==1);
 feed("SG1 124 2");now=1000001;feed(" 0 1 42\n");assert(applied==1);
 feed("SG1 125 2 0 1 43\r\n");assert(applied==2);
 puts("PASS actual firmware sg_serial.c: split frames, ACK after apply, seq label, malformed/negative/overflow/oversize/timeout rejected, resync");
}

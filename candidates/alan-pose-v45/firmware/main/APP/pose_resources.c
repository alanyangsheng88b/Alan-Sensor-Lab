/* All SD operations belong to the low priority worker. LVGL callbacks never read SD. */
#include "pose_resources.h"
#include "pose_ime_index.h"
#include "esp_vfs_fat.h"
#include "driver/spi_master.h"
#include "driver/sdspi_host.h"
#include "sdmmc_cmd.h"
#include "xl9555.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
LV_FONT_DECLARE(pose_font_16);
#define RESOURCE "/sdcard/alan/v46/"
#define CACHE 64
static portMUX_TYPE guard=portMUX_INITIALIZER_UNLOCKED;
static volatile bool ready;
static unsigned generation;
static struct {uint32_t cp;uint8_t pixels[128];} *glyphs;
static uint32_t wanted[32];static unsigned head,tail,nextslot;
static pr_index_t *index_rows;
static size_t nrows;
static struct {char query[48];unsigned page,serial;} request;
static unsigned completed;
static struct {char words[PR_PAGE][64];unsigned count,total,consumed;} result;
static bool glyph_dsc(const lv_font_t*f,lv_font_glyph_dsc_t*d,uint32_t cp,uint32_t next){(void)f;(void)next;lv_font_glyph_dsc_t builtin;if(!ready||cp<0x3400||cp>0x9fff||lv_font_get_glyph_dsc(&pose_font_16,&builtin,cp,0))return false;*d=(lv_font_glyph_dsc_t){.adv_w=16,.box_w=16,.box_h=16,.ofs_x=0,.ofs_y=-2,.bpp=4};return true;}
static const uint8_t *glyph_bitmap(const lv_font_t*f,uint32_t cp){(void)f;static const uint8_t blank[128]={0};static uint8_t output[128];const uint8_t*p=blank;portENTER_CRITICAL(&guard);for(unsigned i=0;i<CACHE;i++)if(glyphs[i].cp==cp){p=glyphs[i].pixels;goto done;}
 for(unsigned i=tail;i!=head;i=(i+1)%32)if(wanted[i]==cp)goto done;
 if((head+1)%32!=tail){wanted[head]=cp;head=(head+1)%32;}
 done:memcpy(output,p,128);portEXIT_CRITICAL(&guard);return output;}
static lv_font_t font={.get_glyph_dsc=glyph_dsc,.get_glyph_bitmap=glyph_bitmap,.line_height=19,.base_line=3,.fallback=&pose_font_16};
const lv_font_t *pr_font(void){return &font;}
bool pr_ready(void){return ready;}
unsigned pr_generation(void){portENTER_CRITICAL(&guard);unsigned value=generation;portEXIT_CRITICAL(&guard);return value;}
void pr_query(const char*q,unsigned page){portENTER_CRITICAL(&guard);snprintf(request.query,sizeof request.query,"%s",q);request.page=page;request.serial++;portEXIT_CRITICAL(&guard);}
bool pr_result(char words[PR_PAGE][64],unsigned*c,unsigned*t,unsigned*consumed){bool ok;portENTER_CRITICAL(&guard);ok=completed==request.serial;if(ok){memcpy(words,result.words,sizeof result.words);*c=result.count;*t=result.total;*consumed=result.consumed;}portEXIT_CRITICAL(&guard);return ok;}
static void worker(void*arg){(void)arg;sdmmc_card_t*card=NULL;bool bus_started=false;
 spi_bus_config_t bus={.mosi_io_num=21,.miso_io_num=48,.sclk_io_num=47,.quadwp_io_num=-1,.quadhd_io_num=-1,.max_transfer_sz=4096};
 esp_err_t err=spi_bus_initialize(SPI2_HOST,&bus,SPI_DMA_CH_AUTO);if(err!=ESP_OK)goto failed;bus_started=true;
 sdmmc_host_t host=SDSPI_HOST_DEFAULT();host.slot=SPI2_HOST;host.max_freq_khz=4000;
 sdspi_device_config_t slot=SDSPI_DEVICE_CONFIG_DEFAULT();slot.host_id=SPI2_HOST;slot.gpio_cs=GPIO_NUM_NC;
 /* Dedicated SPI2 only. Vendor board CS is XL9555 P02, not a GPIO. Hold selected
    for every mount/read transaction; never share this bus with another peripheral. */
 xl9555_pin_write(SD_CS_IO,0);
 esp_vfs_fat_sdmmc_mount_config_t cfg={.format_if_mount_failed=false,.max_files=4,.allocation_unit_size=4096};
 err=esp_vfs_fat_sdspi_mount("/sdcard",&host,&slot,&cfg,&card);if(err!=ESP_OK)goto failed;
 FILE*idx=fopen(RESOURCE "ime.idx","rb"),*data=fopen(RESOURCE "ime.dat","rb"),*bitmap=fopen(RESOURCE "font16.bin","rb");
 if(!idx||!data||!bitmap){if(idx)fclose(idx);if(data)fclose(data);if(bitmap)fclose(bitmap);goto failed;}
 fseek(data,0,SEEK_END);long data_len=ftell(data);rewind(data);fseek(bitmap,0,SEEK_END);long font_len=ftell(bitmap);rewind(bitmap);
 fseek(idx,0,SEEK_END);long len=ftell(idx);rewind(idx);
 if(len<=0||len%56||len>6000000||data_len<=0||data_len%64||font_len!=(0xa000-0x3400)*128){fclose(idx);fclose(data);fclose(bitmap);goto failed;}
 glyphs=heap_caps_calloc(CACHE,sizeof(*glyphs),MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
 index_rows=heap_caps_malloc(len,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
 if(!glyphs||!index_rows||fread(index_rows,1,len,idx)!=(size_t)len){fclose(idx);fclose(data);fclose(bitmap);goto failed;}fclose(idx);nrows=len/56;
 for(size_t i=0;i<nrows;i++)if((uint64_t)index_rows[i].offset+(uint64_t)index_rows[i].count*64>(uint64_t)data_len||index_rows[i].offset%64||!memchr(index_rows[i].key,0,48)||(i&&strcmp(index_rows[i-1].key,index_rows[i].key)>=0)){fclose(data);fclose(bitmap);goto failed;}
 ready=true;generation++;ESP_LOGI("POSE_SD","ready SPI2, %u keys; font cache %u bytes",(unsigned)nrows,(unsigned)(CACHE*sizeof(*glyphs)));
 for(;;){char q[48];unsigned serial,page;portENTER_CRITICAL(&guard);memcpy(q,request.query,48);serial=request.serial;page=request.page;portEXIT_CRITICAL(&guard);
  if(serial!=completed){char words[PR_PAGE][64]={{0}};unsigned count=0,total=0,used=strlen(q);int row=pr_findkey(index_rows,nrows,q);
   /* Unknown phrase: consume longest existing syllable, allowing arbitrary names to
      be assembled from single-character candidates without cloud inference. */
   while(row<0&&used>0){q[--used]=0;row=pr_findkey(index_rows,nrows,q);}
   if(row>=0){total=index_rows[row].count;for(unsigned i=0;i<PR_PAGE&&page*PR_PAGE+i<total;i++){if(fseek(data,index_rows[row].offset+(page*PR_PAGE+i)*64,SEEK_SET)||fread(words[i],1,64,data)!=64)break;words[i][63]=0;count++;}}
   portENTER_CRITICAL(&guard);if(serial==request.serial){memcpy(result.words,words,sizeof words);result.count=count;result.total=total;result.consumed=used;completed=serial;generation++;}portEXIT_CRITICAL(&guard);
  }
  uint32_t cp=0;portENTER_CRITICAL(&guard);if(head!=tail){cp=wanted[tail];tail=(tail+1)%32;}portEXIT_CRITICAL(&guard);
  if(cp){uint8_t pixels[128];bool ok=!fseek(bitmap,(cp-0x3400)*128,SEEK_SET)&&fread(pixels,1,128,bitmap)==128;
   if(ok){portENTER_CRITICAL(&guard);unsigned slot=nextslot++%CACHE;glyphs[slot].cp=cp;memcpy(glyphs[slot].pixels,pixels,128);generation++;portEXIT_CRITICAL(&guard);}}
  vTaskDelay(pdMS_TO_TICKS(cp?1:10));
 }
 failed:ready=false;if(glyphs){free(glyphs);glyphs=NULL;}if(index_rows){free(index_rows);index_rows=NULL;}if(card)esp_vfs_fat_sdcard_unmount("/sdcard",card);if(bus_started)spi_bus_free(SPI2_HOST);xl9555_pin_write(SD_CS_IO,1);ESP_LOGW("POSE_SD","SD/resources unavailable; ASCII + built-in UI remain usable; no format");vTaskDelete(NULL);
}
void pr_start(void){if(xTaskCreate(worker,"pose-sd",6144,NULL,1,NULL)!=pdPASS)ESP_LOGW("POSE_SD","worker unavailable; using built-in UI and ASCII");}

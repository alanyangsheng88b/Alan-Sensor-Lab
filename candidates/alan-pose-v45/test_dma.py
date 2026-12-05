from pathlib import Path
import subprocess,tempfile,resource
root=Path(__file__).resolve().parents[2]
s=(root/'candidates/alan-pose-v45/firmware/main/APP/lvgl_demo.c').read_text();a=s.index('    /* Keep DMA buffers internal.');b=s.index('    /* 在LVGL中注册显示设备 */',a);code=s[a:b]
preamble='''#include <assert.h>\n#include <stddef.h>\n#include <stdint.h>\n#include <stdio.h>\n#define MALLOC_CAP_DMA 1\n#define MALLOC_CAP_INTERNAL 2\n#define ESP_LOGI(...) ((void)0)\ntypedef uint16_t lv_color_t; typedef struct {size_t count;} lv_disp_draw_buf_t;\nstatic struct {size_t width,height;} lcd_dev={320,480};\nstatic void *buf1,*buf2;static size_t remaining=60000,used;static unsigned char pool[60000];\nstatic size_t heap_caps_get_free_size(int caps){return remaining;}\nstatic size_t heap_caps_get_largest_free_block(int caps){return remaining;}\nstatic void *heap_caps_malloc(size_t n,int caps){if(n>remaining)return NULL;void*p=pool+used;remaining-=n;used+=n;return p;}\nstatic void lv_disp_draw_buf_init(lv_disp_draw_buf_t*d,void*a,void*b,size_t n){d->count=n;assert(n==6400);}\nint main(void){\n'''
work=Path(tempfile.mkdtemp(prefix='pose-v45-dma-'));(work/'test.c').write_text(preamble+code+'assert(buf1!=buf2);assert(used==25600);puts("PASS actual V4 DMA allocation: 25600 bytes within 60000-byte internal budget, 6400 LVGL pixels per buffer");return 0;}\n')
subprocess.run(['cc','-DDIGUA_POSE_CANDIDATE=1',str(work/'test.c'),'-o',str(work/'new')],check=True)
r=subprocess.run([str(work/'new')],capture_output=True,text=True);r.check_returncode();lines=[r.stdout]
subprocess.run(['cc',str(work/'test.c'),'-o',str(work/'old')],check=True)
def no_core():resource.setrlimit(resource.RLIMIT_CORE,(0,0))
r=subprocess.run([str(work/'old')],capture_output=True,text=True,preexec_fn=no_core);assert r.returncode!=0 and 'buf1 && buf2' in r.stderr
lines.append('PASS regression reproduces original 60-row allocation assertion under the same budget; host allocator model only, not physical acceptance\n')
(root/'validation/2026-10-29-pose-v45-hardware/dma-regression.log').write_text(''.join(lines));print(''.join(lines))

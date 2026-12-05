"""Generate only UI glyphs from OFL Noto Sans SC; requires local source font."""
from pathlib import Path
import hashlib,json,re,subprocess
root=Path(__file__).resolve().parent.parent
app=root/'firmware/esp32-receiver/firmware/main/APP'
font=root/'.private/pose-v3-font/NotoSansSC-Regular.otf'
text=(app/'pose_view.c').read_text();symbols=''.join(sorted(set(c for c in text+'模拟测试非实机画面' if ord(c)>126)))
subprocess.run(['npx','--yes','--package','lv_font_conv@1.5.3','lv_font_conv','--size','16','--bpp','4','--format','lvgl','--no-compress','--font',str(font),'-r','0x20-0x7E','--symbols',symbols,'--lv-font-name','pose_font_16','--lv-include','lvgl.h','-o',str(app/'pose_font_16.c')],check=True)
(app/'pose_font_OFL.txt').write_text((root/'.private/pose-v3-font/OFL.txt').read_text())
(root/'validation/2026-10-27-pose-v3/font.json').write_text(json.dumps({'font_source':'https://github.com/notofonts/noto-cjk/blob/main/Sans/SubsetOTF/SC/NotoSansSC-Regular.otf','font_sha256':hashlib.sha256(font.read_bytes()).hexdigest(),'converter':'lv_font_conv@1.5.3','symbols':symbols,'size':16,'bpp':4,'license':'SIL Open Font License 1.1'},ensure_ascii=False,indent=2)+'\n')

"""Rebuild the built-in UI glyph subset; full dynamic Chinese font is on SD; no network fonts."""
from pathlib import Path
import hashlib,json,subprocess
root=Path(__file__).resolve().parents[4]
app=Path(__file__).resolve().parents[1]/'main/APP'
font=Path(__file__).resolve().parents[2]/'sd_resources/sources/NotoSansSC-Regular.otf'
assert font.is_file(), 'Local licensed Noto source is required; no automatic download'
text=(app/'pose_view.c').read_text()+(app/'pose_control.inc').read_text()+'模拟测试非实机画面'
symbols=''.join(sorted({c for c in text if ord(c)>126}))
subprocess.run(['npx','--yes','--package','lv_font_conv@1.5.3','lv_font_conv','--size','16','--bpp','4','--format','lvgl','--no-compress','--font',str(font),'-r','0x20-0x7E','--symbols',symbols,'--lv-font-name','pose_font_16','--lv-include','lvgl.h','-o',str(app/'pose_font_16.c')],check=True)
(root/'validation/2026-10-30-pose-v46/ui-font.json').write_text(json.dumps({'font_sha256':hashlib.sha256(font.read_bytes()).hexdigest(),'symbols':symbols,'converter':'lv_font_conv@1.5.3','license':'OFL','limited_ime':False},ensure_ascii=False,indent=2)+'\n')

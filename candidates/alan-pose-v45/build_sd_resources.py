"""Build reproducible, offline, fixed-record IME + 16px/4bpp font SD resources."""
from pathlib import Path
import hashlib,json,struct,shutil
from collections import defaultdict
from PIL import Image,ImageDraw,ImageFont
from fontTools.ttLib import TTFont
BASE=Path(__file__).resolve().parent
root=BASE.parents[1]
src=BASE/'sd_resources/sources';out=BASE/'sd_resources/alan/v46';out.mkdir(parents=True,exist_ok=True)
font=src/'NotoSansSC-Regular.otf'
assert font.is_file()
rows=defaultdict(dict)
for line in (src/'pinyin_simp.dict.yaml').read_text().splitlines():
    p=line.split('\t')
    if len(p)<2:continue
    text,key=p[:2];key=key.replace(' ','').replace('ü','v')
    if not key.isascii() or not key.isalpha() or len(key)>47 or len(text.encode())>63:continue
    try:weight=float(p[2].rstrip('%')) if len(p)>2 else 0
    except ValueError:weight=0
    rows[key][text]=max(weight,rows[key].get(text,0))
# Each key has all source candidates; pagination never truncates to first N.
with (out/'ime.idx').open('wb') as ix,(out/'ime.dat').open('wb') as data:
    for key,words in sorted(rows.items()):
        ordered=sorted(words,key=lambda s:(-words[s],s))
        ix.write(struct.pack('<48sII',key.encode(),data.tell(),len(ordered)))
        for word in ordered:data.write(word.encode().ljust(64,b'\0'))
ft=TTFont(font);cmap=ft.getBestCmap();f=ImageFont.truetype(str(font),16)
with (out/'font16.bin').open('wb') as stream:
    for cp in range(0x3400,0xa000):
        im=Image.new('L',(16,16));draw=ImageDraw.Draw(im)
        if cp in cmap:draw.text((0,-4),chr(cp),font=f,fill=255)
        px=list(im.getdata());stream.write(bytes((px[i]>>4)<<4|(px[i+1]>>4) for i in range(0,256,2)))
shutil.copy(src/'RIME-LICENSE',out/'RIME-LICENSE');shutil.copy(src/'FONT-OFL.txt',out/'FONT-OFL.txt')
manifest={'format':1,'dictionary_source':'https://github.com/rime/rime-pinyin-simp/blob/master/pinyin_simp.dict.yaml','dictionary_license':'Apache-2.0','dictionary_source_sha256':hashlib.sha256((src/'pinyin_simp.dict.yaml').read_bytes()).hexdigest(),'font_source':'https://github.com/notofonts/noto-cjk/tree/main/Sans/OTF/SimplifiedChinese','font_license':'OFL-1.1','font_source_sha256':hashlib.sha256(font.read_bytes()).hexdigest(),'keys':len(rows),'candidates':sum(map(len,rows.values())),'font_range':[0x3400,0x9fff],'font_size':16,'font_bpp':4,'files':{p.name:{'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in out.iterdir() if p.name!='manifest.json'}}
(out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:manifest[k] for k in ['keys','candidates','font_range']}))

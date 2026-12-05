"""Real generated dictionary/font integrity and production C index lookup. No radio/hardware claims."""
from pathlib import Path
import hashlib,json,struct,subprocess,tempfile
base=Path(__file__).resolve().parent;data=base/'sd_resources/alan/v46';manifest=json.loads((data/'manifest.json').read_text())
for name,meta in manifest['files'].items():
    content=(data/name).read_bytes();assert len(content)==meta['bytes'];assert hashlib.sha256(content).hexdigest()==meta['sha256']
raw=(data/'ime.idx').read_bytes();words=(data/'ime.dat').read_bytes();idx={}
for pos in range(0,len(raw),56):
    key,offset,count=struct.unpack_from('<48sII',raw,pos);key=key.rstrip(b'\0').decode();assert offset%64==0 and offset+count*64<=len(words)
    idx[key]=[words[i:i+64].rstrip(b'\0').decode() for i in range(offset,offset+count*64,64)]
assert len(idx)==38999 and sum(map(len,idx.values()))==65125
for key,target in [('ni','你'),('hao','好'),('zhang','张'),('li','李'),('wang','王'),('guzhang','鼓掌'),('xuexi','学习'),('zhongguo','中国')]:assert target in idx[key],(key,target)
assert len(idx['shi'])>4 and len(idx['shi'][4:8])==4
assert len((data/'font16.bin').read_bytes())==(0xa000-0x3400)*128
for ch in '张李王学鼓掌龚鑫':
    pos=(ord(ch)-0x3400)*128;assert any((data/'font16.bin').read_bytes()[pos:pos+128]),ch
work=Path(tempfile.mkdtemp(prefix='alan-ime-'))
code='''#include "pose_ime_index.h"
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
int main(int argc,char**argv){FILE*f=fopen(argv[1],"rb");assert(f);fseek(f,0,SEEK_END);size_t bytes=ftell(f);rewind(f);pr_index_t*rows=malloc(bytes);assert(sizeof(pr_index_t)==56);assert(fread(rows,1,bytes,f)==bytes);size_t n=bytes/56;for(size_t i=0;i<n;i++)assert(pr_findkey(rows,n,rows[i].key)==i);assert(pr_findkey(rows,n,"notpinyin")<0);assert(pr_findkey(rows,n,"")<0);free(rows);puts("PASS actual C binary index: all 38999 keys + missing keys");}'''
(work/'test.c').write_text(code);subprocess.run(['cc','-I',str(base/'firmware/main/APP'),str(work/'test.c'),'-o',str(work/'test')],check=True);subprocess.run([str(work/'test'),str(data/'ime.idx')],check=True)
print('PASS 65125 candidates, single-character name composition, phrase lookup, pagination and real raster glyph bytes; SD mount/hardware latency NOT TESTED')

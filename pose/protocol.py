"""DGP3: complete atomic frames in bounded authenticated pages, body17 + palms2."""
import hashlib,hmac,math,struct,zlib
HEADER=struct.Struct('<4sBBHIQHBB16sHHHH')
POINT=struct.Struct('<HHBB')  # flags bit0=coordinate valid, bit1=confidence known
RECORD_SIZE=118
PAGE_SIZE=8
CAPACITY=64  # ESP memory/transport safety capacity, not a detection business limit
MAX_PACKET=1200
ACTIONS=['unknown','raise','both_raised','wave','stand','squat','walk','still','jump','dance_candidate','group_still']

def point(q):
    x,y,c,valid=q
    if not all(math.isfinite(v) and 0<=v<=1 for v in (x,y)):raise ValueError('invalid coordinate')
    known=c is not None
    if known and (not math.isfinite(c) or not 0<=c<=1):raise ValueError('invalid confidence')
    return POINT.pack(round(x*65535),round(y*65535),round(c*255) if known else 0,int(bool(valid))|2*known)

def encode(people,total,action,valid,session,seq,timestamp_ms,key,source_count=None):
    if len(key)!=32 or len(bytes.fromhex(session))!=16:raise ValueError('key/session')
    source_count=len(people) if source_count is None else source_count
    if len(people)>CAPACITY or source_count<len(people) or source_count>65535:raise ValueError('capacity')
    if not 0<=total<=9999:raise ValueError('total')
    records=[];ids=set()
    for p in people:
        if p['track_id'] in ids or len(p['points'])!=19:raise ValueError('record')
        ids.add(p['track_id']);records.append(struct.pack('<I',p['track_id'])+b''.join(point(q) for q in p['points']))
    pages=max(1,(len(records)+PAGE_SIZE-1)//PAGE_SIZE);out=[]
    for page in range(pages):
        chunk=records[page*PAGE_SIZE:(page+1)*PAGE_SIZE];payload=bytes([len(chunk)])+b''.join(chunk)
        b=HEADER.pack(b'DGP3',3,1,len(payload),seq,timestamp_ms,total,ACTIONS.index(action),bool(valid),bytes.fromhex(session),page,pages,len(records),source_count)+payload
        b+=struct.pack('<I',zlib.crc32(b));b+=hmac.new(key,b,hashlib.sha256).digest()
        if len(b)>MAX_PACKET:raise ValueError('datagram capacity')
        out.append(b)
    return out

def decode(b,session,key):
    if not 85<=len(b)<=MAX_PACKET:raise ValueError('length')
    if not hmac.compare_digest(hmac.new(key,b[:-32],hashlib.sha256).digest(),b[-32:]):raise ValueError('auth')
    if zlib.crc32(b[:-36])!=struct.unpack('<I',b[-36:-32])[0]:raise ValueError('CRC')
    magic,v,kind,size,seq,stamp,total,action,valid,sid,page,pages,n,source=HEADER.unpack_from(b)
    expected_pages=max(1,(n+PAGE_SIZE-1)//PAGE_SIZE)
    if magic!=b'DGP3' or v!=3 or kind!=1 or size!=len(b)-84 or action>=len(ACTIONS) or valid>1 or total>9999 or sid!=bytes.fromhex(session) or n>CAPACITY or source<n or pages!=expected_pages or page>=pages:raise ValueError('header')
    count=b[48];expected=min(PAGE_SIZE,max(0,n-page*PAGE_SIZE))
    if count!=expected or len(b)!=85+count*RECORD_SIZE:raise ValueError('records')
    records=[];ids=set()
    for i in range(count):
        off=49+i*RECORD_SIZE;tid=struct.unpack_from('<I',b,off)[0]
        if tid in ids:raise ValueError('duplicate ID')
        ids.add(tid);pts=[POINT.unpack_from(b,off+4+j*6) for j in range(19)]
        if any(q[3]>3 or not q[3]&2 and q[2]!=0 for q in pts):raise ValueError('flags')
        records.append({'track_id':tid,'points':pts})
    return dict(seq=seq,timestamp_ms=stamp,total=total,action=action,valid=valid,page=page,pages=pages,count=n,source=source,records=records)

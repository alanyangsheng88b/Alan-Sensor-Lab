"""Parse typed TROS ROIs; associate hand tracks spatially, never by equal ID alone."""
import math
import cv2
# First 17 points follow COCO; installed points 17/18 are extra hand-region landmarks.
# Official TROS index diagram: body output uses COCO17, fine hands use separate 21-point results.
BODY_EDGES=[(0,1),(0,2),(1,3),(2,4),(5,6),(5,7),(7,9),(6,8),(8,10),(5,11),(6,12),(11,12),(11,13),(13,15),(12,14),(14,16)]
HAND_EDGES=[(0,1),(1,2),(2,3),(3,4),(0,5),(5,6),(6,7),(7,8),(0,9),(9,10),(10,11),(11,12),(0,13),(13,14),(14,15),(15,16),(0,17),(17,18),(18,19),(19,20)]

def unpack_targets(targets):
    out=[]
    for t in targets:
        rois=[];points=[]
        for roi in t.rois:
            r=roi.rect
            rois.append({'type':roi.type,'bbox':[r.x_offset,r.y_offset,r.x_offset+r.width,r.y_offset+r.height],'score':float(roi.confidence)})
        for pts in t.points:
            points.append({'type':pts.type,'xy':[[float(p.x),float(p.y)] for p in pts.point],'confidence':list(pts.confidence)})
        out.append({'type':t.type,'track_id':int(t.track_id),'rois':rois,'points':points,'attributes':[{'type':a.type,'value':float(a.value),'confidence':float(a.confidence)} for a in t.attributes]})
    return out

def filter_people(people):
    """Reject weak pose hallucinations and duplicate boxes sharing one head.

    ROI confidence is missing in this TROS build. Use available joint confidence,
    not fabricated detector scores; overlapping distinct heads remain separate.
    """
    qualified=[]
    for p in people:
        scores=p.get('keypoint_confidence',[])[:17]
        if scores:
            if sum(c>=.35 for c in scores)<5 or sum(c>=.35 for c in scores[5:13])<2:continue
            p['pose_quality']=sum(scores)/len(scores)
        else:p['pose_quality']=None
        qualified.append(p)
    kept=[]
    def area(b):return max(0,b[2]-b[0])*max(0,b[3]-b[1])
    def head(p):
        xy=p['keypoints'];conf=p.get('keypoint_confidence',[])
        points=[xy[i] for i in range(min(5,len(xy))) if i<len(conf) and conf[i]>=.5]
        return [sum(v[k] for v in points)/len(points) for k in [0,1]] if len(points)>=2 else None
    for p in sorted(qualified,key=lambda p:p['pose_quality'] or 0,reverse=True):
        duplicate=False
        for other in kept:
            a,b=p['bbox'],other['bbox'];intersection=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]));iou=intersection/max(1,area(a)+area(b)-intersection)
            h1,h2=head(p),head(other)
            same_head=h1 is not None and h2 is not None and math.dist(h1,h2)<.15*min(a[2]-a[0],b[2]-b[0])
            if p['track_id']==other['track_id'] or iou>.8 or iou>.35 and same_head:duplicate=True;break
        if not duplicate:kept.append(p)
    return kept

def extract(targets):
    people=[];hands=[]
    for t in targets:
        for roi in t['rois']:
            if roi['type']=='body':
                pts=next((p for p in t['points'] if p['type']=='body_kps'),{'xy':[],'confidence':[]})
                people.append({'track_id':t['track_id'],'bbox':roi['bbox'],'score':roi['score'],'keypoints':pts['xy'],'keypoint_confidence':pts['confidence']})
            elif roi['type']=='hand':
                pts=next((p for p in t['points'] if p['type']=='hand_kps'),{'xy':[],'confidence':[]})
                a=next((a for a in t['attributes'] if a['type']=='gesture'),None)
                hands.append({'hand_id':t['track_id'],'bbox':roi['bbox'],'keypoints':pts['xy'],'keypoint_confidence':pts['confidence'],'native_value':int(a['value']) if a else None,'ros_confidence':a['confidence'] if a else None,'person_id':None})
    people=filter_people(people)
    for hand in hands:
        x1,y1,x2,y2=hand['bbox'];area=max(1,(x2-x1)*(y2-y1));center=((x1+x2)/2,(y1+y2)/2);best=None
        for person in people:
            a,b,c,d=person['bbox'];overlap=max(0,min(c,x2)-max(a,x1))*max(0,min(d,y2)-max(b,y1))/area
            pts=person['keypoints'];conf=person['keypoint_confidence'];wrists=[pts[i] for i in [9,10] if len(pts)>i and (len(conf)<=i or conf[i]>=.35)]
            diag=max(1,math.hypot(c-a,d-b));dist=min([math.hypot(center[0]-p[0],center[1]-p[1])/diag for p in wrists],default=1.)
            if overlap<.35 and dist>.18:continue
            score=overlap-.4*dist
            if best is None or score>best[0]:best=(score,person['track_id'])
        if best:hand['person_id']=best[1]
    return people,hands

def draw_skeleton(image,points,confidence,edges,color,threshold=.35):
    h,w=image.shape[:2]
    def good(i):
        return i<len(points) and len(points[i])>=2 and all(math.isfinite(v) for v in points[i][:2]) and 0<=points[i][0]<w and 0<=points[i][1]<h and (i>=len(confidence) or confidence[i]>=threshold)
    for a,b in edges:
        if good(a) and good(b):cv2.line(image,tuple(map(int,points[a])),tuple(map(int,points[b])),color,2,cv2.LINE_AA)
    for i,p in enumerate(points):
        if good(i):cv2.circle(image,tuple(map(int,p)),3,(0,230,255),-1,cv2.LINE_AA)

def render(image,targets,people,hands):
    out=image.copy()
    for person in people:
        x1,y1,x2,y2=map(int,person['bbox']);cv2.rectangle(out,(x1,y1),(x2,y2),(80,210,80),2)
        cv2.putText(out,f"Person ID:{person['track_id']}",(x1,max(45,y1-8)),0,.6,(80,240,80),2)
        draw_skeleton(out,person['keypoints'],person['keypoint_confidence'],BODY_EDGES,(255,190,60))
    for hand in hands:
        x1,y1,x2,y2=map(int,hand['bbox']);cv2.rectangle(out,(x1,y1),(x2,y2),(100,200,255),1)
        draw_skeleton(out,hand['keypoints'],hand['keypoint_confidence'],HAND_EDGES,(100,200,255))
        label=hand.get('label','Unknown');confidence=hand.get('confidence');score=f' {confidence:.2f}' if confidence is not None and label not in ['Unknown','Background'] else ''
        cv2.putText(out,f"H{hand['hand_id']} {label}{score}",(x1,max(35,y1-5)),0,.5,(100,220,255),1)
    return out

def restore_coordinates(targets,transform):
    sx,sy,ox,oy=[transform[k] for k in ['sx','sy','ox','oy']]
    w,h=transform['width'],transform['height']
    for t in targets:
        for roi in t['rois']:
            x1,y1,x2,y2=roi['bbox']
            roi['bbox']=[max(0,min(w-1,(x1-ox)/sx)),max(0,min(h-1,(y1-oy)/sy)),max(0,min(w-1,(x2-ox)/sx)),max(0,min(h-1,(y2-oy)/sy))]
        for pts in t['points']:
            pts['xy']=[[(x-ox)/sx,(y-oy)/sy] for x,y in pts['xy']]
    return targets

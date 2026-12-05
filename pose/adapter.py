"""Native hand21 association and 59 -> 19 transport adaptation.
No raw model output is altered. Missing confidences remain None.
"""
import math
PALM_INDICES=(0,5,9,13,17)  # wrist + four MCP bases, not wrist alone

def associate(bodies,hands,width,height,confidence=.35,radius=.08,margin=.025):
    slots={}
    for index,h in enumerate(hands):
        xy=h.get('keypoints',[]);scores=h.get('keypoint_confidence',[])
        if len(xy)!=21 or any(len(q)<2 or not all(math.isfinite(v) for v in q[:2]) for q in xy):continue
        points=[]
        for i,q in enumerate(xy):
            score=scores[i] if len(scores)==21 and math.isfinite(scores[i]) and 0<=scores[i]<=1 else None
            valid=0<=q[0]<width and 0<=q[1]<height and (score is None or score>=confidence)
            points.append((q[0]/width,q[1]/height,score,valid))
        if not points[0][3] or not all(points[i][3] for i in PALM_INDICES):continue
        matches=[]
        for b in bodies:
            for side,w in [(0,9),(1,10)]:
                q=b['points'][w]
                if q[2]<confidence:continue
                distance=math.dist(q[:2],points[0][:2])
                if distance<radius:matches.append((distance,b['track_id'],side))
        matches.sort()
        if not matches or len(matches)>1 and matches[1][0]-matches[0][0]<margin:continue
        distance,tid,side=matches[0]
        candidate={'track_id':tid,'side':side,'points':points,'distance':distance,
                   'hand_id':h.get('hand_id'),'confidence_known':all(q[2] is not None for q in points),'quality':'model_confidence' if all(q[2] is not None for q in points) else 'geometry_only_confidence_unknown'}
        slots.setdefault((tid,side),[]).append(candidate)
    assigned=[]
    for candidates in slots.values():
        candidates.sort(key=lambda h:h['distance'])
        if len(candidates)>1 and candidates[1]['distance']-candidates[0]['distance']<margin:continue
        assigned.append(candidates[0])
    return assigned

def palm(hand):
    if hand is None:return (0.,0.,None,False)
    pts=hand['points']
    if not all(pts[i][3] for i in PALM_INDICES):return (0.,0.,None,False)
    x=sum(pts[i][0] for i in PALM_INDICES)/5;y=sum(pts[i][1] for i in PALM_INDICES)/5
    scores=[pts[i][2] for i in PALM_INDICES]
    score=min(scores) if all(s is not None for s in scores) else None
    return (x,y,score,True)

def transport_people(state):
    slots={(h['track_id'],h['side']):h for h in state['hands']}
    result=[]
    for b in state['people']:
        points=[(x,y,c,c>0) for x,y,c in b['points']]
        points.extend(palm(slots.get((b['track_id'],side))) for side in (0,1))
        result.append({'track_id':b['track_id'],'points':points,'quality':b['quality']})
    return result

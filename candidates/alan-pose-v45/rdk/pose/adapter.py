"""Native hand21 association and 59 -> 19 transport adaptation.
No raw model output is altered. Missing confidences remain None.
"""
import math
PALM_INDICES=(0,5,9,13,17)  # wrist + four MCP bases, not wrist alone

def associate(bodies,hands,width,height,confidence=.35,radius=.08,margin=.025,diagnostics=None):
    """Unique nearest anatomical wrist, with original confidence/validity retained.

    A missing finger/MCP does not invalidate a visible wrist or the other fingers.
    The legacy palm adapter separately requires all PALM_INDICES.
    """
    slots={}
    def note(index,h,reason,**details):
        row={'index':index,'hand_id':h.get('hand_id'),'reason':reason,**details}
        if diagnostics is not None:diagnostics.append(row)
        return row
    for index,h in enumerate(hands):
        xy=h.get('keypoints',[]);scores=h.get('keypoint_confidence',[])
        if len(xy)!=21:
            note(index,h,'keypoint_count',count=len(xy));continue
        if any(not isinstance(q,(list,tuple)) or len(q)<2 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in q[:2]) for q in xy):
            note(index,h,'nonfinite_coordinates');continue
        points=[]
        for i,q in enumerate(xy):
            raw=scores[i] if len(scores)==21 else None
            score=raw if isinstance(raw,(int,float)) and math.isfinite(raw) and 0<=raw<=1 else None
            valid=0<=q[0]<width and 0<=q[1]<height and (score is None or score>=confidence)
            points.append((q[0]/width,q[1]/height,score,valid))
        if not points[0][3]:
            note(index,h,'invalid_hand_wrist');continue
        matches=[];distances=[];usable=0
        for b in bodies:
            for side,w in [(0,9),(1,10)]:
                q=b['points'][w]
                if q[2]<confidence:continue
                usable+=1;distance=math.dist(q[:2],points[0][:2]);distances.append(distance)
                if distance<radius:matches.append((distance,b['track_id'],side))
        matches.sort()
        if not matches:
            note(index,h,'no_valid_body_wrist' if not usable else 'outside_wrist_radius',nearest_distance=min(distances) if distances else None,radius=radius);continue
        if len(matches)>1 and matches[1][0]-matches[0][0]<margin:
            note(index,h,'ambiguous_wrist',nearest_distance=matches[0][0],runner_up_distance=matches[1][0]);continue
        distance,tid,side=matches[0]
        row=note(index,h,'slot_candidate',track_id=tid,side=side,distance=distance)
        candidate={'track_id':tid,'side':side,'points':points,'distance':distance,
                   'hand_id':h.get('hand_id'),'confidence_known':all(q[2] is not None for q in points),'quality':'model_confidence' if all(q[2] is not None for q in points) else 'geometry_only_confidence_unknown'}
        slots.setdefault((tid,side),[]).append((candidate,row))
    assigned=[]
    for candidates in slots.values():
        candidates.sort(key=lambda item:item[0]['distance'])
        ambiguous=len(candidates)>1 and candidates[1][0]['distance']-candidates[0][0]['distance']<margin
        for i,(candidate,row) in enumerate(candidates):
            row['reason']='ambiguous_slot' if ambiguous else ('associated' if i==0 else 'duplicate_slot')
        if not ambiguous:assigned.append(candidates[0][0])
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

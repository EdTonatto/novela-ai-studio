"""Deterministic shot and performance planning; no paid or external services."""
from __future__ import annotations
import math
import unicodedata
from .timeline import timed_tokens

EXPRESSIONS=("auto","neutral","happy","sad","worried","surprised","determined","angry","tender")
MOTIONS=("auto","static","push","pull","track","orbit")
STAGE_EXPRESSION={"rule":"surprised","example":"happy","problem":"sad","attempt":"determined","twist":"surprised","ending":"happy"}
EMOTIONS={"joy":"happy","excited":"happy","relieved":"happy","curious":"surprised","surprise":"surprised","fear":"worried","desperate":"worried","hopeful":"determined","sadness":"sad","anger":"angry","humor":"happy","triste":"sad","feliz":"happy","medo":"worried","surpreso":"surprised","esperanca":"determined"}
def clean(s):
    return "".join(c for c in unicodedata.normalize("NFKD",s.casefold()) if not unicodedata.combining(c))
def expression(value,default):
    v=clean(value)
    if v in EXPRESSIONS and v not in ("auto","neutral"):return v
    return EMOTIONS.get(v,default)

def frame(ms,fps):
    return round(ms*fps/1000)+1

def shots(scene,fps,protagonist):
    """Contiguous inclusive frame ranges; dialogue and story beats drive framing."""
    d=scene["direction"];cast=d["cast"];a,b=scene["frame_start"],scene["frame_end"];stage=scene["stage"]
    focus=protagonist if protagonist in cast else (cast[0] if cast else None)
    directed=(d.get("cinematic") or {}).get("shots",[])
    if directed:
        if len(directed)>b-a+1:raise ValueError("More shots than video frames")
        total=sum(q["weight"] for q in directed);pos=a;weight=0;out=[]
        for i,q in enumerate(directed):
            weight+=q["weight"]
            stop=min(b+1-(len(directed)-i-1),max(pos+1,a+round((b-a+1)*weight/total)))
            mode=q["camera"]
            if mode=="detail" and not (d["props"] or d.get("custom_props")):mode="close"
            out.append({**q,"start_frame":pos,"end_frame":stop-1,"mode":mode,"focus":q["focus"] or focus,
                        "angle":q["angle"]/45,"final_light":stage=="ending" and i==len(directed)-1 and d.get("end_face_light",True)})
            pos=stop
        return out
    if d.get("focus") in cast:focus=d["focus"]
    # A manual camera remains selected; automatic cuts honor a selectable maximum duration.
    max_frames=max(1,round(d.get("shot_seconds",4.5)*fps));minimum=max(1,round(.9*fps))
    breaks={a,b+1}
    if d["camera"]=="auto" and stage!="rule":
        for line in scene["lines"]:
            if line["kind"]=="dialogue" and line["character_id"] in cast:
                f=frame(line["start_ms"],fps)
                if a+minimum<=f<=b-minimum+1:breaks.add(f)
        if stage=="ending" and b-a+1>=fps*2:breaks.add(max(a+minimum,b-round(fps*2.8)+1))
    ordered=sorted(breaks)
    clean_breaks=[a]
    for f in ordered[1:-1]:
        if f-clean_breaks[-1]>=minimum and b+1-f>=minimum:clean_breaks.append(f)
    clean_breaks.append(b+1)
    starts=[]
    for x,y in zip(clean_breaks,clean_breaks[1:]):
        n=max(1,math.ceil((y-x)/max_frames)) if (d["camera"]=="auto" or stage=="ending") else 1
        starts.extend(x+round((y-x)*i/n) for i in range(n))
    starts=sorted(set(starts));out=[]
    for i,(x,y) in enumerate(zip(starts,starts[1:]+[b+1])):
        active=next((l for l in scene["lines"] if l["kind"]=="dialogue" and l["character_id"] in cast and frame(l["start_ms"],fps)<y and frame(l["end_ms"],fps)>x),None)
        who=active["character_id"] if active and not d.get("focus") else focus
        mode=d["camera"]
        if mode=="auto":
            seq={"rule":["close"],"example":["medium","detail","wide"],"problem":["close","medium"],"attempt":["wide","medium","close"],"twist":["close","detail","medium"],"ending":["medium","wide","close"]}[stage]
            mode=seq[i%len(seq)]
            if mode=="detail" and not (d["props"] or d.get("custom_props")):mode="close"
            if active:mode="close"
        if stage=="ending" and i==len(starts)-1 and d.get("end_face_light",True):
            mode="close";who=focus
        if mode=="detail" and not (d["props"] or d.get("custom_props")):mode="close"
        if mode=="medium" and len(cast)>2:mode="wide"
        movement=d.get("motion","auto")
        if movement=="auto":movement={"rule":"push","example":"track","problem":"push","attempt":"track","twist":"push","ending":"push"}[stage]
        out.append({"start_frame":x,"end_frame":y-1,"mode":mode,"focus":who,"motion":movement,"angle":(-1 if i%2 else 1),"final_light":stage=="ending" and i==len(starts)-1 and d.get("end_face_light",True)})
    return out

def shape(letter):
    c=clean(letter)
    if c in "bmp":return "closed"
    if c in "fv":return "bite"
    if c in "ou":return "round"
    if c in "ei":return "wide"
    if c in "a":return "open"
    if c.isalpha():return "small"
    return "rest"

def visemes(line,clip,fps,a,b):
    if line["kind"]!="dialogue":return []
    start=line["start_ms"];duration=line["duration_ms"];text=line["text"]
    chars=clip.get("character_times",[]) if clip else []
    ranges=[]
    if chars and "".join(c["text"] for c in chars)==text and all(len(c["text"])==1 for c in chars):
        ranges=[(c["text"],round(c["start"]*1000),round(c["end"]*1000)) for c in chars]
        if not all(0<=x<y<=duration for _,x,y in ranges):ranges=[]
    if not ranges:
        words,_=timed_tokens(text,duration,clip.get("word_times",[]) if clip else [],chars)
        for word,(x,y) in words:
            letters=list(word)
            for i,c in enumerate(letters):
                ranges.append((c,x+round((y-x)*i/len(letters)),x+round((y-x)*(i+1)/len(letters))))
    keys={}
    for c,x,y in ranges:
        f=max(a,min(b,frame(start+x,fps)));end=max(f,min(b,frame(start+y,fps)-1))
        keys[f]=shape(c)
        if end>f:keys[end]=shape(c)
        if end+1<=b:keys[end+1]="rest"
    keys[max(a,min(b,frame(line["end_ms"],fps)))]="rest"
    return [{"frame":x,"shape":v} for x,v in sorted(keys.items())]

def performance(scene,clips,fps,attempt):
    d=scene["direction"];a,b=scene["frame_start"],scene["frame_end"];stage=scene["stage"]
    result={}
    for cid in d["cast"]:
        fallback=d.get("expression","auto")
        if fallback=="auto":fallback=STAGE_EXPRESSION[stage]
        emotions={a:fallback};mouth={}
        for l in scene["lines"]:
            if l["character_id"]!=cid:continue
            if d.get("expression","auto")=="auto":
                f=max(a,min(b,frame(l["start_ms"],fps)));emotions[f]=expression(l["emotion"],fallback)
            if d.get("lip_sync",True):
                for key in visemes(l,clips.get(l["key"]),fps,a,b):mouth[key["frame"]]=key["shape"]
        result[cid]={"expressions":[{"frame":f,"emotion":e} for f,e in sorted(emotions.items())],"visemes":[{"frame":f,"shape":e} for f,e in sorted(mouth.items())],"energy":min(1.5, .8+attempt*.2) if stage=="attempt" else (1.15 if stage in ("example","ending") else .75 if stage=="problem" else 1.0)}
    return result

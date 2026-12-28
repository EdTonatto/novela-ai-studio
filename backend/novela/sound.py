"""Global, user-supplied audio library and deterministic emotional direction."""
from __future__ import annotations

import asyncio
import json
import shutil
import unicodedata
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .voice import fingerprint, utc

MOODS=("curiosity","comedy","sadness","hope","tension","triumph","happy","neutral")
EFFECTS=("hook","failure","suspense","reveal","victory","steps","door","rain","neutral")
AMBIENCE=("street","park","school","hospital","home","room","rain","neutral")
CATEGORIES={"music":MOODS,"effect":EFFECTS,"ambience":AMBIENCE}
Kind=Literal["music","effect","ambience"]
EMOTIONS={"curious":"curiosity","surprised":"curiosity","humor":"comedy","sad":"sadness","sadness":"sadness","worried":"tension","fear":"tension","desperate":"tension","hopeful":"hope","tender":"hope","determined":"triumph","happy":"happy","joy":"happy","excited":"happy","relieved":"happy","angry":"tension"}

class Metadata(BaseModel):
    model_config=ConfigDict(extra="forbid")
    name:str=Field(min_length=1,max_length=150)
    kind:Kind
    category:str=Field(min_length=1,max_length=32)
    origin:str=Field(default="",max_length=300)
    active:bool=True

class Cue(BaseModel):
    model_config=ConfigDict(extra="forbid")
    kind:Kind
    category:str=Field(max_length=32)
    label:str=Field(max_length=120)
    asset_id:uuid.UUID|None=None
    start_ms:int=Field(ge=0,le=180000)
    end_ms:int=Field(gt=0,le=180000)
    gain:float=Field(ge=0,le=1)
    fade_ms:int=Field(default=650,ge=0,le=2000)
    loop:bool=True

class SoundUpdate(BaseModel):
    model_config=ConfigDict(extra="forbid")
    timeline_id:str=Field(pattern=r"^[0-9a-f]{64}$")
    version:int=Field(ge=0)
    cues:list[Cue]=Field(max_length=60)

def plain(s):
    return "".join(c for c in unicodedata.normalize("NFKD",s.casefold()) if not unicodedata.combining(c))

def location_category(loc):
    for cat,terms in {"street":("rua","street","cidade"),"park":("parque","park","jardim"),"school":("escola","school"),"hospital":("hospital","clinic"),"home":("casa","home","quarto"),"rain":("chuva","rain"),"room":("interior","sala","room","mansao")}.items():
        if any(t in plain(loc) for t in terms):return cat
    return None

def pick(assets,kind,category,seed,fallback=True):
    available=[a for a in assets if a["kind"]==kind and a["category"]==category and a["active"]]
    if not available and fallback and kind=="music":
        available=[a for a in assets if a["kind"]==kind and a["category"]=="neutral" and a["active"]]
    if not available:return None
    return min(available,key=lambda a:fingerprint([seed,a["id"]]))["id"]

def scene_mood(scene,lines,attempt):
    stage=scene["stage"]
    mood={"rule":"curiosity","example":"comedy","problem":"sadness","attempt":("hope","triumph","tension")[min(2,max(0,attempt-1))],"twist":"curiosity","ending":"happy"}.get(stage,"neutral")
    # Explicit acting direction can refine intermediate scenes; preserve hook/final arc.
    emotional=[EMOTIONS[l["emotion"].lower()] for l in lines if l["emotion"].lower() in EMOTIONS]
    if emotional and stage in ("problem","attempt","example"):
        mood=max(dict.fromkeys(emotional),key=emotional.count)
    return mood

def propose(plan,assets):
    cues=[];attempt=0;groups=[];amb=[]
    lines=plan["lines"];seed=plan["project_id"]
    def append_group(groups,category,scene):
        if groups and groups[-1]["category"]==category and groups[-1]["end_ms"]==scene["start_ms"]:
            groups[-1]["end_ms"]=scene["end_ms"]
        else:groups.append({"category":category,"start_ms":scene["start_ms"],"end_ms":scene["end_ms"],"label":scene["stage"]})
    for scene in plan["scenes"]:
        if scene["end_ms"]<=scene["start_ms"]:continue
        if scene["stage"]=="attempt":attempt+=1
        mood=scene_mood(scene,[l for l in lines if l["scene_id"]==scene["id"]],attempt)
        append_group(groups,mood,scene)
        cat=location_category(scene["location"])
        if cat:append_group(amb,cat,scene)
    # Keep a coherent arc; merging identical moods also avoids restarting a track.
    for g in groups:
        cues.append(Cue(kind="music",category=g["category"],label=g["label"],asset_id=pick(assets,"music",g["category"],[seed,g["category"]]),start_ms=g["start_ms"],end_ms=g["end_ms"],gain=.12,fade_ms=650,loop=True))
    for g in amb:
        aid=pick(assets,"ambience",g["category"],[seed,g["category"]],False)
        cues.append(Cue(kind="ambience",category=g["category"],label=g["label"],asset_id=aid,start_ms=g["start_ms"],end_ms=g["end_ms"],gain=.08,fade_ms=650,loop=True))
    for scene in plan["scenes"]:
        stage=scene["stage"];category={"rule":"hook","attempt":"failure","twist":"reveal","ending":"victory"}.get(stage)
        if not category:continue
        start=scene["start_ms"] if stage in ("rule","twist","ending") else max(scene["start_ms"],scene["end_ms"]-800)
        aid=pick(assets,"effect",category,[seed,scene["id"]],False)
        end=min(scene["end_ms"],start+1800)
        if end>start:cues.append(Cue(kind="effect",category=category,label=stage,asset_id=aid,start_ms=start,end_ms=end,gain=.35,fade_ms=60,loop=False))
    for i,scene in enumerate(plan["scenes"]):
        if scene["stage"]=="twist" and i:
            previous=plan["scenes"][i-1]
            start=max(previous["start_ms"],scene["start_ms"]-2200);end=scene["start_ms"]-800
            if end>start:
                cues.append(Cue(kind="effect",category="suspense",label="Antes do twist",asset_id=pick(assets,"effect","suspense",[seed,scene["id"]],False),start_ms=start,end_ms=end,gain=.25,fade_ms=100,loop=False))
    return sorted(cues,key=lambda c:(c.kind,c.start_ms))[:60]

def region_windows(cues):
    """Crossfade adjacent beds around the cut; never extend outside their lane bounds."""
    rows=[]
    for lane in ("music","ambience"):
        items=sorted([c for c in cues if c.kind==lane and c.asset_id],key=lambda c:c.start_ms)
        merged=[]
        for c in items:
            if merged and merged[-1].end_ms==c.start_ms and merged[-1].asset_id==c.asset_id and merged[-1].gain==c.gain and merged[-1].loop==c.loop:
                merged[-1]=merged[-1].model_copy(update={"end_ms":c.end_ms})
            else:merged.append(c)
        windows=[]
        for c in merged:
            half=(c.end_ms-c.start_ms)//2
            windows.append([c,c.start_ms,c.end_ms,min(c.fade_ms,half),min(c.fade_ms,half)])
        for left,right in zip(windows,windows[1:]):
            a,b=left[0],right[0]
            if a.end_ms!=b.start_ms:continue
            overlap=min(a.fade_ms,b.fade_ms,(a.end_ms-a.start_ms)//2,(b.end_ms-b.start_ms)//2)
            left[2]+=overlap-overlap//2;right[1]-=overlap//2
            left[4]=right[3]=overlap
        rows.extend(windows)
    for c in cues:
        if c.kind=="effect" and c.asset_id:
            rows.append([c,c.start_ms,c.end_ms,min(c.fade_ms,(c.end_ms-c.start_ms)//2),min(c.fade_ms,(c.end_ms-c.start_ms)//2)])
    return rows

class SoundService:
    def __init__(self,assembly):
        self.assembly=assembly;self.timeline=assembly.timeline;self.store=assembly.store
        self.root=assembly.root/"sound-library";self.root.mkdir(exist_ok=True)
        with self.store.connect() as db:
            db.executescript("""CREATE TABLE IF NOT EXISTS sound_assets(id TEXT PRIMARY KEY,name TEXT NOT NULL,kind TEXT NOT NULL,category TEXT NOT NULL,origin TEXT NOT NULL,active INTEGER NOT NULL,duration REAL NOT NULL,created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sound_plans(project_id TEXT PRIMARY KEY,timeline_id TEXT NOT NULL,version INTEGER NOT NULL,cues TEXT NOT NULL);""")
    def path(self,aid):return self.root/(str(uuid.UUID(aid))+".wav")
    def library(self):
        with self.store.connect() as db:rows=[dict(r) for r in db.execute("SELECT * FROM sound_assets ORDER BY kind,category,name,id")]
        for r in rows:r["active"]=bool(r["active"]) and self.path(r["id"]).is_file()
        return rows
    def asset(self,aid,active=False):
        with self.store.connect() as db:r=db.execute("SELECT * FROM sound_assets WHERE id=?",(aid,)).fetchone()
        if not r or not self.path(aid).is_file() or (active and not r["active"]):raise HTTPException(404,"Áudio não disponível na biblioteca.")
        r=dict(r);r["active"]=bool(r["active"]);return r
    def validate_meta(self,m):
        if m.category not in CATEGORIES[m.kind]:raise HTTPException(400,"Categoria incompatível com o tipo de áudio.")
    async def upload(self,request,filename,meta):
        from .assembly import FORMATS,MAX_UPLOAD
        self.validate_meta(meta)
        suffix=Path(filename.replace("\\","/")).suffix.lower()
        if suffix not in FORMATS:raise HTTPException(400,"Use WAV, MP3, M4A, AAC, OGG ou FLAC.")
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):raise HTTPException(503,"Instale FFmpeg e FFprobe.")
        aid=str(uuid.uuid4());temp=self.root/(aid+suffix+".upload");dest=self.path(aid)
        try:
            n=0
            with temp.open("wb") as f:
                async for chunk in request.stream():
                    n+=len(chunk)
                    if n>MAX_UPLOAD:raise HTTPException(413,"Limite de 40 MB por arquivo.")
                    f.write(chunk)
            if not n:raise HTTPException(400,"Arquivo vazio.")
            duration=await asyncio.to_thread(self.assembly.convert_asset,temp,dest,suffix)
            with self.store.connect() as db:db.execute("INSERT INTO sound_assets VALUES(?,?,?,?,?,?,?,?)",(aid,meta.name,meta.kind,meta.category,meta.origin,int(meta.active),duration,utc()))
            return self.asset(aid)
        except HTTPException:
            dest.unlink(missing_ok=True);raise
        except Exception:
            dest.unlink(missing_ok=True);raise HTTPException(400,"Áudio inválido ou maior que 10 minutos.")
        finally:temp.unlink(missing_ok=True)
    def update_asset(self,aid,m):
        self.validate_meta(m);self.asset(aid)
        with self.store.connect() as db:db.execute("UPDATE sound_assets SET name=?,kind=?,category=?,origin=?,active=? WHERE id=?",(m.name,m.kind,m.category,m.origin,int(m.active),aid))
        return self.asset(aid)
    def validate_cues(self,plan,cues):
        if len(cues)>60:raise HTTPException(400,"Até 60 eventos sonoros.")
        for c in cues:
            if c.category not in CATEGORIES[c.kind] or c.end_ms<=c.start_ms or c.end_ms>plan["duration_ms"]:raise HTTPException(400,"Categoria ou intervalo fora da timeline.")
            if c.asset_id:
                a=self.asset(str(c.asset_id),active=True)
                if a["kind"]!=c.kind:raise HTTPException(400,"Áudio incompatível com a camada.")
            if c.kind=="effect" and c.loop:raise HTTPException(400,"Efeitos não podem repetir.")
        for lane in ("music","ambience"):
            ordered=sorted([c for c in cues if c.kind==lane],key=lambda c:c.start_ms)
            if any(a.end_ms>b.start_ms for a,b in zip(ordered,ordered[1:])):raise HTTPException(400,"Trechos da mesma camada não podem se sobrepor.")
    def state(self,id,regenerate=False):
        plan=self.timeline.plan(id)
        if plan["duration_ms"]>180000:raise HTTPException(400,"Direção sonora limitada a 3 minutos.")
        with self.store.connect() as db:r=db.execute("SELECT * FROM sound_plans WHERE project_id=?",(id,)).fetchone()
        version=r["version"] if r else 0
        approved=False;warnings=[]
        if r and r["timeline_id"]==plan["plan_id"] and not regenerate:
            cues=[Cue.model_validate(c) for c in json.loads(r["cues"])]
            try:self.validate_cues(plan,cues);approved=True
            except HTTPException:warnings.append("Um áudio do plano salvo foi arquivado ou alterado. Revise antes de montar.")
        else:
            cues=propose(plan,self.library())
            if r and r["timeline_id"]!=plan["plan_id"]:warnings.append("A timeline mudou; aprove a nova direção sonora.")
        data=[c.model_dump(mode="json") for c in cues]
        if any(c.kind=="music" and not c.asset_id for c in cues):warnings.append("Sem trilha para algumas emoções; os trechos ficarão silenciosos.")
        if any(c.kind=="effect" and not c.asset_id for c in cues):warnings.append("Alguns efeitos sugeridos não têm áudio associado.")
        return {"timeline_id":plan["plan_id"],"duration_ms":plan["duration_ms"],"version":version,"approved":approved,"cues":data,"warnings":warnings,"sound_plan_id":fingerprint([plan["plan_id"],data])}
    def save(self,id,body):
        plan=self.timeline.checked(id,body.timeline_id)
        if plan["duration_ms"]>180000:raise HTTPException(400,"Direção sonora limitada a 3 minutos.")
        self.validate_cues(plan,body.cues)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            r=db.execute("SELECT version FROM sound_plans WHERE project_id=?",(id,)).fetchone()
            if (r["version"] if r else 0)!=body.version:raise HTTPException(409,"Direção sonora alterada; recarregue.")
            payload=json.dumps([c.model_dump(mode="json") for c in body.cues])
            db.execute("INSERT INTO sound_plans VALUES(?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET timeline_id=excluded.timeline_id,version=excluded.version,cues=excluded.cues",(id,body.timeline_id,body.version+1,payload))
        return self.state(id)
    def approved(self,id,timeline_id,plan_id):
        state=self.state(id)
        if not state["approved"] or state["timeline_id"]!=timeline_id or state["sound_plan_id"]!=plan_id:raise HTTPException(409,"Aprove a direção sonora da timeline atual na aba Som.")
        return state

def sound_router(service):
    r=APIRouter(prefix="/api")
    @r.get("/sound/library")
    def library():return {"assets":service.library(),"categories":CATEGORIES}
    @r.post("/sound/library",status_code=201)
    async def upload(request:Request,filename:str=Query(min_length=1,max_length=150),name:str=Query(min_length=1,max_length=150),kind:Kind="music",category:str="neutral",origin:str=Query("",max_length=300)):
        return await service.upload(request,filename,Metadata(name=name,kind=kind,category=category,origin=origin))
    @r.put("/sound/library/{asset_id}")
    def update(asset_id:uuid.UUID,body:Metadata):return service.update_asset(str(asset_id),body)
    @r.get("/sound/library/{asset_id}/audio")
    def audio(asset_id:uuid.UUID):
        service.asset(str(asset_id));return FileResponse(service.path(str(asset_id)),media_type="audio/wav")
    @r.get("/projects/{id}/sound")
    def plan(id:str,regenerate:bool=False):return service.state(id,regenerate)
    @r.put("/projects/{id}/sound")
    def save(id:str,body:SoundUpdate):return service.save(id,body)
    return r

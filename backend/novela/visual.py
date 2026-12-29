"""Local, versioned scene direction and isolated Blender render jobs."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import unicodedata
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .voice import fingerprint, utc
from .cinema import shots, performance
from .direction import CinematicDirection
from . import hybrid, web_render
from .visual_library import VisualLibrary

Location = Literal["street","park","school","hospital","home","mansion","room","bedroom","kitchen","shop","playground","beach","forest","plaza","bus_stop"]
Action = Literal["idle","talk","wave","walk","sad","celebrate","hug","run","cry","play","give","pick_up","react"]
Camera = Literal["auto","wide","medium","close","detail"]
Mood = Literal["day","cool","warm","dramatic"]
Prop = Literal["coin","gift","teddy","lemonade","dog","books","phone","backpack","umbrella","ball","flower","clock","key","heart"]
COLOR_RE = r"^#[0-9A-Fa-f]{6}$"
VERSION = "visual-4.1"
UUID_RE=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

def blender_failure(log_path,code):
    """Return a concise error from Blender's own log, avoiding giant progress lines."""
    try:
        with log_path.open("rb") as f:
            f.seek(max(0,log_path.stat().st_size-16384))
            lines=f.read().decode("utf-8",errors="replace").splitlines()
        for line in reversed(lines):
            if re.match(r"^(?:[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception):|Error:|Fatal Python error:)",line.strip()):
                return f"Blender (saída {code}): {line.strip()[:230]}"
    except OSError:pass
    return f"Blender terminou com erro (saída {code}); consulte o log."

class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: Literal["child","adult"] = "child"
    skin: str = Field(default="#CC9675",pattern=COLOR_RE)
    hair: str = Field(default="#51352B",pattern=COLOR_RE)
    shirt: str = Field(default="#3578B7",pattern=COLOR_RE)
    pants: str = Field(default="#34415B",pattern=COLOR_RE)
    hairstyle: Literal["short","long","curly","bald","bun","spiky"] = "short"
    style: Literal["blocky","stylized","fruit","imported"] = "blocky"
    fruit: Literal["apple","strawberry","banana","orange","pear"] = "apple"
    clothing: Literal["sweater","tshirt","hoodie","dress","jacket","uniform"] = "sweater"
    accessory: Literal["none","glasses","hat","bow","backpack","necklace"] = "none"
    model_id: str|None = Field(default=None,pattern=UUID_RE)
    model_scale: float = Field(default=1,ge=.5,le=2)
    model_yaw: float = Field(default=0,ge=-180,le=180)
    @model_validator(mode="after")
    def imported_id(self):
        if self.style=="imported" and not self.model_id:raise ValueError("Selecione um modelo de personagem.")
        return self

class Placement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_id:str=Field(pattern=UUID_RE)
    x:float=Field(default=1.5,ge=-10,le=10)
    y:float=Field(default=.2,ge=-8,le=12)
    z:float=Field(default=0,ge=0,le=6)
    scale:float=Field(default=1,ge=.1,le=5)
    yaw:float=Field(default=0,ge=-180,le=180)

class Direction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    location: Location = "street"
    action: Action = "idle"
    camera: Camera = "auto"
    mood: Mood = "day"
    expression: Literal["auto","neutral","happy","sad","worried","surprised","determined","angry","tender"] = "auto"
    motion: Literal["auto","static","push","pull","track","orbit"] = "auto"
    shot_seconds: float = Field(default=4.5,ge=1.5,le=10)
    focus: str | None = Field(default=None,max_length=64)
    lip_sync: bool = True
    end_face_light: bool = True
    rule_effect: Literal["auto","none","coins","clock","glow","barrier"] = "auto"
    cast: list[str] = Field(default_factory=list,max_length=4)
    props: list[Prop] = Field(default_factory=list,max_length=4)
    environment_model_id: str|None = Field(default=None,pattern=UUID_RE)
    environment_scale: float = Field(default=1,ge=.25,le=4)
    environment_yaw: float = Field(default=0,ge=-180,le=180)
    environment_x: float = Field(default=0,ge=-10,le=10)
    environment_y: float = Field(default=2,ge=-10,le=15)
    environment_z: float = Field(default=0,ge=-3,le=3)
    custom_props: list[Placement] = Field(default_factory=list,max_length=4)
    cinematic: CinematicDirection|None = None
    @model_validator(mode="after")
    def prop_limit(self):
        if self.cinematic:self.cinematic.validate_cast(self.cast)
        if len(self.props)+len(self.custom_props)>4:raise ValueError("Até quatro objetos por cena, incluindo importados.")
        return self

class VisualSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    characters: dict[str,Profile] = Field(default_factory=dict,max_length=80)
    scenes: dict[str,Direction] = Field(default_factory=dict,max_length=200)

class Update(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    version: int = Field(ge=0)
    settings: VisualSettings

class RenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    kind: Literal["preview","blend","scene","movie"] = "preview"
    scene_id: str | None = Field(default=None,max_length=64)
    quality: Literal["draft","standard","full"] = "draft"
    render_mode: Literal["economy","cinematic","hybrid","web"] = "economy"
    confirm_ai: bool = False
    max_ai_shots: int = Field(default=0,ge=0,le=8)

COLORS={"azul":"#3578B7","verde":"#40976A","vermelh":"#D85252","amarel":"#E4B84A","rosa":"#DB83A3","roxa":"#8E72B8","preta":"#34313C","branca":"#E7E3DC","laranja":"#DF9250"}
def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKD",s.casefold()) if not unicodedata.combining(c))
def includes(text,*words):return any(w in text for w in words)
def auto_profile(c,story_style="blocky-original-3d"):
    seed=int(fingerprint(c["id"])[:8],16)
    v=norm(c["visual"]);role=norm(c["role"]+" "+c["name"])
    adult=includes(role,"mae","pai","mother","father","professor","teacher","adult","avo","grand")
    if includes(v,"crianca","child","menino","menina"):adult=False
    shirt=list(COLORS.values())[seed%len(COLORS)]
    for key,color in COLORS.items():
        if key in v:shirt=color;break
    style="fruit" if includes(norm(story_style),"fruit","fruta") or includes(v,"fruta humanoide","anthropomorphic fruit") else "stylized" if includes(norm(story_style),"stylized","estiliz") else "blocky"
    fruit=next((k for k,words in [("strawberry",("morango","strawberry")),("banana",("banana",)),("orange",("laranja","orange")),("pear",("pera","pear")),("apple",("maca","apple"))] if includes(v+" "+norm(c["name"]),*words)),"apple")
    clothing=next((k for k,words in [("dress",("vestido","dress")),("hoodie",("moletom","hoodie")),("uniform",("uniforme","uniform")),("jacket",("jaqueta","jacket")),("tshirt",("camiseta","t-shirt"))] if includes(v,*words)),"sweater")
    return Profile(style=style,fruit=fruit,clothing=clothing,body="adult" if adult else "child",shirt=shirt,skin=["#D7A17D","#B87953","#8D583E","#F1C4A1"][seed%4],hair="#51352B" if "castanh" in v else "#302923",
                   hairstyle="long" if includes(v,"longo","long","vestido") else "curly" if includes(v,"cachead","curly") else "short")

def auto_direction(s,lines,characters):
    loc=norm(s["location"]);text=norm(" ".join(l["text"] for l in lines)+" "+s["visual_direction"])
    location="room"
    for k,words in [("bedroom",("quarto","bedroom")),("kitchen",("cozinha","kitchen")),("shop",("loja","shop","mercado")),("playground",("playground","parquinho")),("beach",("praia","beach")),("forest",("floresta","forest")),("plaza",("praca","plaza")),("bus_stop",("ponto de onibus","bus stop")),("hospital",("hospital","clinica")),("school",("escola","school","aula")),("park",("parque","park","jardim")),("mansion",("mansao","mansion")),("home",("casa","home","quarto")),("street",("rua","street","cidade","town"))]:
        if includes(loc,*words):location=k;break
    ids=[c["id"] for c in characters];cast=[]
    for l in lines:
        if l["character_id"] in ids and l["character_id"] not in cast:cast.append(l["character_id"])
    for c in characters:
        if c["id"] not in cast and (norm(c["name"]) in text or (len(norm(c["role"]))>=3 and norm(c["role"]) in text)):
            cast.append(c["id"])
    if not cast and ids:cast=[ids[0]]
    stage=s["stage"];action={"rule":"talk","example":"wave","problem":"sad","attempt":"walk","twist":"talk","ending":"celebrate"}[stage]
    if includes(text,"abrac","hug") and len(cast)>1:action="hug"
    elif includes(text,"acen","wave"):action="wave"
    elif includes(text,"correndo","correu","correr","running","run "):action="run"
    elif includes(text,"chor","cry","tears"):action="cry"
    elif includes(text,"brinc","play"):action="play"
    elif includes(text,"entreg","deu ","give","hand over"):action="give"
    elif includes(text,"pegou","pegar","pick up","recolh"):action="pick_up"
    elif stage=="twist":action="react"
    props=[]
    for p,words in [("coin",("moeda","coin")),("teddy",("ursinho","teddy")),("lemonade",("limonada","lemonade")),("dog",("cachorro","dog")),("books",("livro","book")),("gift",("presente","gift")),("phone",("celular","phone")),("backpack",("mochila","backpack")),("umbrella",("guarda-chuva","umbrella")),("ball",("bola","ball")),("flower",("flor","flower")),("clock",("relogio","clock")),("key",("chave","key")),("heart",("coracao","heart"))]:
        if includes(text,*words):props.append(p)
    mood={"problem":"cool","twist":"dramatic","ending":"warm"}.get(stage,"day")
    return Direction(location=location,action=action,mood=mood,camera="auto",cast=cast[:4],props=props[:4])

class VisualService:
    def __init__(self,timeline):
        self.timeline=timeline;self.store=timeline.store;self.library=VisualLibrary(self.store)
        self.root=self.store.path.parent/"visual";self.root.mkdir(parents=True,exist_ok=True)
        self.lock=threading.Lock();self.active=None;self.proc=None;self.cancel=False;self.worker=None
        with self.store.connect() as db:
            db.executescript("""CREATE TABLE IF NOT EXISTS visual_settings(project_id TEXT PRIMARY KEY,version INTEGER NOT NULL,settings TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS visual_jobs(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,plan_id TEXT NOT NULL,kind TEXT NOT NULL,scene_id TEXT,quality TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,error TEXT);
            UPDATE visual_jobs SET status='interrupted',error='Backend reiniciado; inicie um novo render.' WHERE status IN ('queued','running');""")
    def settings(self,id):
        with self.store.connect() as db:r=db.execute("SELECT * FROM visual_settings WHERE project_id=?",(id,)).fetchone()
        return (r["version"],VisualSettings.model_validate_json(r["settings"])) if r else (0,VisualSettings())
    def plan(self,id):
        t=self.timeline.plan(id);version,settings=self.settings(id)
        chars=[];creative=t.get("creative") or {}
        for c in t["characters"]:
            supplied=creative.get("characters",{}).get(c["id"])
            base=Profile.model_validate({k:v for k,v in supplied.items() if k in Profile.model_fields}) if supplied else auto_profile(c,t["style"])
            chars.append({**c,"profile":settings.characters.get(c["id"],base).model_dump()})
        ids={c["id"] for c in chars}
        scenes=[];attempt=0
        voice_state=self.timeline.voice.state(id)
        if voice_state["revision"]!=t["revision"]:raise HTTPException(409,"Roteiro alterado durante a direção cinematográfica.")
        clip_ids={l["key"]:l["clip_id"] for l in t["lines"]}
        clips={l["key"]:l["clip"] for l in voice_state["lines"] if l.get("clip") and l["clip"]["id"]==clip_ids.get(l["key"])}
        protagonist=next((c["id"] for c in chars if includes(norm(c["role"]),"protagon","narrador","narrator")),chars[0]["id"] if chars else None)
        for s in t["scenes"]:
            lines=[l for l in t["lines"] if l["scene_id"]==s["id"]]
            supplied=creative.get("scenes",{}).get(s["id"])
            base=Direction.model_validate({k:v for k,v in supplied.items() if k in Direction.model_fields}) if supplied else auto_direction(s,lines,chars)
            d=settings.scenes.get(s["id"],base)
            d=d.model_copy(update={"cast":[c for c in d.cast if c in ids]})
            if d.focus not in d.cast:d=d.model_copy(update={"focus":None})
            if s["stage"]=="attempt":attempt+=1
            scene={**s,"direction":d.model_dump(),"lines":lines}
            fx=d.rule_effect
            if fx=="auto":
                rule=norm(t["rule"]+" "+s["visual_direction"])
                fx="none"
                if s["stage"] in ("rule","example","twist"):
                    if includes(rule,"moeda","coin","dinheiro","money"):fx="coins"
                    elif includes(rule,"relogio","clock","tempo","time"):fx="clock"
                    elif includes(rule,"luz","light","brilh","glow"):fx="glow"
                    elif includes(rule,"barreira","barrier","invisivel","invisible"):fx="barrier"
            scene["rule_effect"]=fx
            scene["shots"]=shots(scene,t["fps"],protagonist)
            scene["performance"]=performance(scene,clips,t["fps"],attempt)
            scenes.append(scene)
        result={"engine_version":VERSION,"timeline_id":t["plan_id"],"revision":t["revision"],"version":version,"project_id":id,"title":t["title"],"rule":t["rule"],"new_rule":t["new_rule"],"style":t["style"],"fps":t["fps"],"width":1080,"height":1920,"frame_end":t["frame_end"],"duration_ms":t["duration_ms"],"audio_complete":t["audio_complete"],"characters":chars,"scenes":scenes,"warnings":t["warnings"]+t["blockers"]}
        refs=self.library.references([Profile.model_validate(c["profile"]) for c in chars],[Direction.model_validate(s["direction"]) for s in scenes])
        result["models"]=refs
        if any(not a["available"] for a in refs.values()):result["warnings"].append("Modelo 3D ausente ou incompatível. Corrija no storyboard antes de renderizar.")
        if any(c["profile"]["style"]=="imported" for c in chars):result["warnings"].append("Modelos importados são estáticos: recebem movimento global, sem articulação facial ou lip-sync automático.")
        if "realist" in norm(t["style"]):result["warnings"].append("O estilo humano realista requer um modelo 3D próprio importado; não há geração procedural realista.")
        result["plan_id"]=fingerprint(result);return result
    def update(self,id,body):
        p=self.plan(id)
        if body.revision!=p["revision"] or body.version!=p["version"]:raise HTTPException(409,"Projeto ou direção alterado. Recarregue.")
        chars={c["id"] for c in p["characters"]};scenes={s["id"] for s in p["scenes"]}
        if not set(body.settings.characters)<=chars or not set(body.settings.scenes)<=scenes:raise HTTPException(400,"ID de personagem ou cena inválido.")
        if any(not set(d.cast)<=chars or (d.focus is not None and d.focus not in d.cast) or len(d.cast)!=len(set(d.cast)) for d in body.settings.scenes.values()):raise HTTPException(400,"Elenco inválido.")
        self.library.references(body.settings.characters.values(),body.settings.scenes.values(),strict=True)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            r=db.execute("SELECT version FROM visual_settings WHERE project_id=?",(id,)).fetchone()
            if (r["version"] if r else 0)!=body.version:raise HTTPException(409,"Direção alterada.")
            db.execute("INSERT INTO visual_settings VALUES(?,?,?) ON CONFLICT(project_id) DO UPDATE SET version=excluded.version,settings=excluded.settings",(id,body.version+1,body.settings.model_dump_json()))
        return self.plan(id)
    def jobdir(self,jid):return self.root/str(uuid.UUID(jid))
    def get(self,id,jid):
        with self.store.connect() as db:r=db.execute("SELECT * FROM visual_jobs WHERE project_id=? AND id=?",(id,jid)).fetchone()
        if not r:raise HTTPException(404,"Render não encontrado.")
        return self.job_view(dict(r))
    def job_view(self,r):
        r["progress"]=100 if r["status"]=="ready" else None
        r["progress_detail"]="Render concluído" if r["status"]=="ready" else "Preparando cenas no Blender"
        r["frames_done"]=None;r["frames_total"]=None
        r["render_mode"]="economy"
        try:
            meta=json.loads((self.jobdir(r["id"])/"plan.json").read_text(encoding="utf8"))
            r["render_mode"]=meta.get("render_mode","economy")
            if r["render_mode"]=="web" and r["status"]!="ready":r["progress_detail"]="Preparando motor Web"
            status=self.jobdir(r["id"])/"hybrid_progress.json"
            if status.exists() and r["status"]=="running":
                stats=json.loads(status.read_text());r.update(progress=99,progress_detail=f"IA: {stats['done']}/{stats['total']} planos")
                return r
        except (ValueError,OSError,KeyError):pass
        if r["kind"] in ("scene","movie"):
            root=self.jobdir(r["id"]);log=root/"render.log"
            try:
                plan=json.loads((root/"plan.json").read_text(encoding="utf8"))
                selected=next((s for s in plan["scenes"] if s["id"]==r["scene_id"]),None) if r["kind"]=="scene" else None
                a,b=(selected["frame_start"],selected["frame_end"]) if selected else (1,plan["frame_end"])
                total=max(1,b-a+1);r["frames_total"]=total
                if r["status"]=="ready":r["frames_done"]=total
                elif r["kind"]=="movie" and (root/"concat.txt").is_file():
                    r.update(progress=99,frames_done=total,progress_detail="Juntando cenas com FFmpeg")
                elif log.is_file():
                    with log.open("rb") as f:
                        f.seek(max(0,log.stat().st_size-131072));tail=f.read().decode(errors="replace")
                    frames=re.findall(r"(?:Append frame |NOVELA_FRAME_RENDERED )(\d+)",tail)
                    if frames:
                        last=max(a-1,min(b,max(map(int,frames))));done=last-a+1
                        r.update(progress=min(99,round(done*100/total)),frames_done=done,progress_detail="Renderizando frames Web" if r["render_mode"]=="web" else "Renderizando frames no Blender")
                        if r["kind"]=="movie":
                            scenes=plan.get("scenes",[])
                            active=next((i for i,s in enumerate(scenes,1) if s["frame_start"]<=last<=s["frame_end"]),None)
                            if active:r["progress_detail"]=f"Renderizando cena {active}/{len(scenes)}"
                    else:r["frames_done"]=0
            except (OSError,ValueError,KeyError,TypeError):pass
        return r
    def list(self,id):
        self.timeline.voice.project(id)
        with self.store.connect() as db:return [self.job_view(dict(r)) for r in db.execute("SELECT * FROM visual_jobs WHERE project_id=? ORDER BY created_at DESC LIMIT 50",(id,))]
    def set_status(self,jid,status,error=None):
        with self.store.connect() as db:db.execute("UPDATE visual_jobs SET status=?,updated_at=?,error=? WHERE id=?",(status,utc(),error,jid))
    def start(self,id,body):
        p=self.plan(id)
        if p["plan_id"]!=body.plan_id:raise HTTPException(409,"Direção ou timeline mudou.")
        if not p["scenes"]:raise HTTPException(400,"Adicione cenas.")
        if any(not a["available"] for a in p["models"].values()):raise HTTPException(409,"Corrija os modelos ausentes antes de renderizar.")
        if body.kind in ("movie","blend") and len(p["scenes"])>40:raise HTTPException(400,"Até 40 cenas por projeto visual nesta versão.")
        if body.kind in ("preview","scene") and body.scene_id not in {s["id"] for s in p["scenes"]}:raise HTTPException(400,"Selecione uma cena válida.")
        if body.kind=="movie" and p["duration_ms"]>180000:raise HTTPException(400,"Render de filme limitado a três minutos; revise a timeline.")
        if body.render_mode=="hybrid" and body.kind in ("scene","movie"):
            try:hybrid.check(p,body.max_ai_shots,body.confirm_ai,body.scene_id if body.kind=="scene" else None)
            except ValueError as e:raise HTTPException(400,str(e))
            if not shutil.which("ffmpeg"):raise HTTPException(503,"FFmpeg necessário para modo híbrido.")
        if body.render_mode=="web":
            try:web_render.check_plan(p,body.kind)
            except ValueError as e:raise HTTPException(400,str(e))
        elif not shutil.which("blender"):raise HTTPException(503,"Blender não encontrado no PATH.")
        if body.kind=="movie" and not shutil.which("ffmpeg"):raise HTTPException(503,"FFmpeg necessário para juntar cenas.")
        with self.lock:
            if self.active:raise HTTPException(409,"Já existe um render local em execução.")
            jid=str(uuid.uuid4());root=self.jobdir(jid);root.mkdir()
            try:
                refs=p["models"]
                if len(refs)>24 or sum(self.library.path(aid).stat().st_size for aid in refs)>512*1024*1024:raise HTTPException(413,"Até 24 modelos e 512 MiB por render.")
                self.library.snapshot(refs,root)
                (root/"plan.json").write_text(json.dumps({**p,"render_mode":body.render_mode},ensure_ascii=False),encoding="utf8")
            except Exception:
                shutil.rmtree(root,ignore_errors=True);raise
            with self.store.connect() as db:db.execute("INSERT INTO visual_jobs VALUES(?,?,?,?,?,?,?,?,?,NULL)",(jid,id,p["plan_id"],body.kind,body.scene_id,body.quality,"queued",utc(),utc()))
            self.active=jid;self.cancel=False
            self.worker=threading.Thread(target=self.run,args=(jid,body),daemon=True);self.worker.start()
        return self.get(id,jid)
    def run(self,jid,body):
        root=self.jobdir(jid);self.set_status(jid,"running")
        try:
            if body.render_mode=="web":
                p=json.loads((root/"plan.json").read_text(encoding="utf8"))
                def start_proc(cmd,**kwargs):
                    with self.lock:
                        if self.cancel:raise RuntimeError("cancelled")
                        self.proc=subprocess.Popen(cmd,cwd=root,**kwargs);return self.proc
                with (root/"render.log").open("wb") as log:
                    web_render.render(p,root,body,start_proc,lambda:self.cancel,log)
                name={"preview":"preview.png","scene":"scene.mp4","movie":"movie.mp4"}[body.kind]
                if not (root/name).is_file() or not (root/name).stat().st_size:raise RuntimeError("Motor Web não produziu saída.")
                self.set_status(jid,"cancelled" if self.cancel else "ready")
                return
            cmd=[shutil.which("blender"),"-b","--factory-startup","--disable-autoexec","-t",str(max(1,min(4,os.cpu_count() or 2))),"--python-exit-code","1","--python",str(Path(__file__).with_name("visual_blender.py")),"--",str(root/"plan.json"),str(root),body.kind,body.scene_id or "-",body.quality]
            with (root/"render.log").open("wb") as log:
                with self.lock:
                    if self.cancel:raise RuntimeError("cancelled")
                    self.proc=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,cwd=root)
                code=self.proc.wait()
                if self.cancel:raise RuntimeError("cancelled")
                if code:raise RuntimeError(blender_failure(root/"render.log",code))
                if body.kind=="movie":
                    concat=root/"concat.txt"
                    if not concat.exists():raise RuntimeError("Blender não produziu a lista de cenas.")
                    with self.lock:
                        if self.cancel:raise RuntimeError("cancelled")
                        self.proc=subprocess.Popen([shutil.which("ffmpeg"),"-v","error","-nostdin","-y","-f","concat","-safe","1","-i","concat.txt","-c","copy","-movflags","+faststart","movie.mp4"],cwd=root,stdout=log,stderr=subprocess.STDOUT)
                    if self.proc.wait():raise RuntimeError("Falha na concatenação FFmpeg.")
            if body.render_mode=="hybrid" and body.kind in ("movie","scene"):
                p=json.loads((root/"plan.json").read_text(encoding="utf8"))
                name="movie.mp4" if body.kind=="movie" else "scene.mp4"
                source=root/"local_visual.mp4";(root/name).rename(source)
                def ff(args):
                    with (root/"render.log").open("ab") as log:
                        with self.lock:
                            if self.cancel:raise RuntimeError("cancelled")
                            self.proc=subprocess.Popen([shutil.which("ffmpeg"),"-v","error","-nostdin","-y",*args],cwd=root,stdout=log,stderr=subprocess.STDOUT)
                        if self.proc.wait():raise RuntimeError("Falha ao normalizar planos híbridos.")
                def report(done,total):
                    (root/"hybrid_progress.json").write_text(json.dumps({"done":done,"total":total}))
                cache=self.root/"ai_cache"/p["plan_id"]/body.quality
                hybrid.replace_shots(p,root,source,root/name,cache,body.quality,body.scene_id if body.kind=="scene" else None,ff,lambda:self.cancel,report)
            expected={"preview":"preview.png","blend":"visual.blend","scene":"scene.mp4","movie":"movie.mp4"}[body.kind]
            if not (root/expected).is_file() or not (root/expected).stat().st_size:raise RuntimeError("Arquivo de saída não encontrado.")
            self.set_status(jid,"cancelled" if self.cancel else "ready")
        except Exception as e:
            self.set_status(jid,"cancelled" if self.cancel else "failed",None if self.cancel else str(e)[:300])
        finally:
            with self.lock:self.active=None;self.proc=None;self.cancel=False
    def stop(self,id,jid):
        r=self.get(id,jid)
        with self.lock:
            if self.active==jid:
                self.cancel=True
                if self.proc and self.proc.poll() is None:
                    process=self.proc;process.terminate()
                    def wait_kill():
                        try:process.wait(timeout=5)
                        except subprocess.TimeoutExpired:process.kill()
                    threading.Thread(target=wait_kill,daemon=True).start()
            elif r["status"] not in ("queued","running"):return r
        return self.get(id,jid)
    def shutdown(self):
        with self.lock:
            worker=self.worker
            if self.active:
                self.cancel=True
                if self.proc and self.proc.poll() is None:self.proc.terminate()
        if worker and worker.is_alive():worker.join(timeout=5)
        with self.lock:
            if self.proc and self.proc.poll() is None:self.proc.kill()
        if worker and worker.is_alive():worker.join(timeout=5)
    def artifact(self,id,jid,kind):
        r=self.get(id,jid)
        file={"preview":"preview.png","blend":"visual.blend","scene":"scene.mp4","movie":"movie.mp4","log":"render.log","plan":"plan.json"}[kind]
        if kind not in ("log","plan") and (r["status"]!="ready" or r["kind"]!=kind):raise HTTPException(409,"Arquivo ainda não disponível.")
        p=self.jobdir(jid)/file
        if not p.is_file():raise HTTPException(404,"Arquivo não encontrado.")
        return FileResponse(p,filename="visual.blend" if kind=="blend" else None,media_type={"preview":"image/png","blend":"application/octet-stream","scene":"video/mp4","movie":"video/mp4","log":"text/plain","plan":"application/json"}[kind])

def visual_router(service):
    r=APIRouter(prefix="/api/projects/{id}/visual")
    @r.get("")
    def get(id:str):return service.plan(id)
    @r.put("/settings")
    def update(id:str,body:Update):return service.update(id,body)
    @r.get("/jobs")
    def jobs(id:str):return service.list(id)
    @r.post("/jobs",status_code=202)
    def start(id:str,body:RenderRequest):return service.start(id,body)
    @r.get("/jobs/{job_id}")
    def job(id:str,job_id:uuid.UUID):return service.get(id,str(job_id))
    @r.post("/jobs/{job_id}/cancel")
    def cancel(id:str,job_id:uuid.UUID):return service.stop(id,str(job_id))
    @r.get("/jobs/{job_id}/artifact/{kind}")
    def artifact(id:str,job_id:uuid.UUID,kind:Literal["preview","blend","scene","movie","log","plan"]):return service.artifact(id,str(job_id),kind)
    return r


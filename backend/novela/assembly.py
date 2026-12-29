"""Phase 5: version-locked, local audiovisual assembly with FFmpeg.

Audio assets are explicitly supplied by the user; no external media is fetched.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .timeline import assemble_master, subtitle_text
from .voice import fingerprint, utc
from .sound import Cue, SoundService, region_windows

MAX_UPLOAD=40*1024*1024
MAX_SECONDS=600
FORMATS={".wav":"wav",".mp3":"mp3",".m4a":"mov",".aac":"aac",".ogg":"ogg",".flac":"flac"}
VERSION="assembly-1.1"

class Effect(BaseModel):
    model_config=ConfigDict(extra="forbid")
    asset_id: uuid.UUID
    start_ms: int=Field(ge=0,le=180000)
    gain: float=Field(default=.45,ge=0,le=1)

class Mix(BaseModel):
    model_config=ConfigDict(extra="forbid")
    sound_mode: Literal["manual","adaptive"]="manual"
    sound_plan_id: str|None=Field(default=None,pattern=r"^[0-9a-f]{64}$")
    voice_gain: float=Field(default=1,ge=0,le=2)
    music_id: uuid.UUID|None=None
    music_gain: float=Field(default=.12,ge=0,le=1)
    music_loop: bool=True
    duck_music: bool=True
    effects: list[Effect]=Field(default_factory=list,max_length=12)
    subtitles: Literal["none","clean","pop","accent"]="pop"
    subtitle_size: int=Field(default=64,ge=36,le=90)
    subtitle_margin: int=Field(default=300,ge=160,le=600)
    accent: str=Field(default="#FFE26B",pattern=r"^#[0-9a-fA-F]{6}$")
    hook: bool=True
    transition: Literal["cut","dip"]="cut"
    crf: int=Field(default=20,ge=16,le=28)

class AssembleRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    plan_id: str=Field(pattern=r"^[0-9a-f]{64}$")
    visual_job_id: uuid.UUID
    mix: Mix=Field(default_factory=Mix)

def ass_clock(ms):
    n=max(0,round(ms/10));h,n=divmod(n,360000);m,n=divmod(n,6000);s,cs=divmod(n,100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

def ass_text(text):
    # Prevent ASS override injection; preserve readable literal punctuation.
    return "".join(c for c in str(text) if c >= " " or c in "\n\t").replace("\\","＼").replace("{","｛").replace("}","｝").replace("\r","").replace("\n",r"\N").replace("\t"," ")

def ass_color(hexcolor):
    return "&H00"+hexcolor[5:7]+hexcolor[3:5]+hexcolor[1:3]+"&"

def make_ass(plan,mix):
    color=ass_color(mix.accent)
    header=f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Arial,{mix.subtitle_size},&H00FFFFFF,&H00FFFFFF,&H00131219,&H85000000,-1,0,0,0,100,100,0,0,1,4,1,2,82,82,{mix.subtitle_margin},1
Style: Hook,Arial,54,{color},&H00FFFFFF,&H00131219,&H85000000,-1,0,0,0,100,100,0,0,1,4,1,8,95,95,170,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    rows=[]
    if mix.subtitles!="none":
        for c in plan["captions"]:
            if ass_clock(c["end_ms"])==ass_clock(c["start_ms"]):continue
            text=ass_text(c["text"])
            if mix.subtitles=="pop":text=r"{\fscx93\fscy93\t(0,120,\fscx100\fscy100)}"+text
            elif mix.subtitles=="accent":
                # Emphasize the first token, not an invented word-level karaoke timing.
                first,sep,rest=text.partition(" ");text=r"{\c"+color+"}"+first+r"{\c&H00FFFFFF&}"+sep+rest
            rows.append(f'Dialogue: 0,{ass_clock(c["start_ms"])},{ass_clock(c["end_ms"])},Caption,,0,0,0,,{text}')
    if mix.hook and plan["rule"].strip():
        end=min(2000,plan["duration_ms"])
        if end>0:rows.append(f'Dialogue: 1,0:00:00.00,{ass_clock(end)},Hook,,0,0,0,,{ass_text(plan["rule"])}')
    return header+"\n".join(rows)+"\n"

def probe(path,count_frames=False,format_hint=None):
    cmd=["ffprobe","-v","error","-protocol_whitelist","file,pipe"]
    if format_hint:cmd+=["-f",format_hint]
    if count_frames:cmd+=["-count_frames"]
    cmd+=["-show_streams","-show_format","-of","json",str(path)]
    r=subprocess.run(cmd,capture_output=True,check=True,timeout=60)
    return json.loads(r.stdout)

def secs(plan):
    return plan["frame_end"]/plan["fps"]

def verify_video(path,plan,final=False):
    info=probe(path)
    video=next((s for s in info["streams"] if s["codec_type"]=="video"),None)
    if not video:raise ValueError("Arquivo não contém vídeo.")
    w,h=int(video["width"]),int(video["height"])
    if (w,h) not in ((360,640),(720,1280),(1080,1920)):raise ValueError("Resolução visual não é um preset 9:16.")
    rate=video.get("avg_frame_rate","0/1").split("/")
    if int(rate[1])==0 or abs(int(rate[0])/int(rate[1])-plan["fps"])>.01:raise ValueError("FPS diferente da timeline.")
    frames=video.get("nb_frames")
    if frames in (None,"N/A"):
        counted=probe(path,count_frames=True)
        frames=next(s for s in counted["streams"] if s["codec_type"]=="video").get("nb_read_frames")
    if int(frames or 0)!=plan["frame_end"]:raise ValueError("Quantidade de frames diferente da timeline. Renderize novamente.")
    vdur=float(video.get("duration",info["format"]["duration"]))
    if not math.isfinite(vdur) or abs(vdur-secs(plan))>1/plan["fps"]+.01:raise ValueError("Duração do vídeo diferente da timeline.")
    if final:
        audio=next((s for s in info["streams"] if s["codec_type"]=="audio"),None)
        if not audio or audio["codec_name"]!="aac" or video["codec_name"]!="h264":raise ValueError("MP4 não possui H.264 e AAC.")
        if abs(float(audio.get("duration",info["format"]["duration"]))-secs(plan))>.1:raise ValueError("Duração de áudio incorreta.")
    return {"width":w,"height":h,"fps":plan["fps"],"frames":int(frames),"duration_seconds":vdur}

def filter_graph(plan,mix,assets,sound_cues=None):
    duration=secs(plan)
    # Keep the exact video frame count. Dips are fades in/out at existing cuts (no overlap).
    vf=[]
    if mix.transition=="dip":
        fade_frames=max(1,round(.10*plan["fps"]))
        for left,right in zip(plan["scenes"],plan["scenes"][1:]):
            cut=right["frame_start"]-1
            if left["frame_end"]-left["frame_start"]+1>=2*fade_frames and right["frame_end"]-right["frame_start"]+1>=2*fade_frames:
                vf.extend([f"fade=t=out:s={cut-fade_frames}:n={fade_frames}:enable='between(n,{cut-fade_frames},{cut-1})'",f"fade=t=in:s={cut}:n={fade_frames}:enable='between(n,{cut},{cut+fade_frames})'"])
    if mix.subtitles!="none" or mix.hook:vf.append("ass=captions.ass")
    graph=["[0:v]"+(",".join(vf) if vf else "null")+"[vout]"]
    voice=f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={mix.voice_gain},apad,atrim=duration={duration}"
    inputs=[];labels=[];index=2
    if mix.sound_mode=="adaptive":
        windows=region_windows(sound_cues or [])
        music=[w for w in windows if w[0].kind=="music"]
        graph.append(voice+(",asplit=2[voice][side]" if music and mix.duck_music else "[voice]"))
        bed_labels=[]
        for n,(cue,a,b,fadein,fadeout) in enumerate(windows):
            span=(b-a)/1000
            inputs.append((assets[str(cue.asset_id)],cue.loop))
            g=f"[{index}:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=duration={span},asetpts=PTS-STARTPTS,volume={cue.gain}"
            if fadein:g+=f",afade=t=in:st=0:d={fadein/1000}"
            if fadeout:g+=f",afade=t=out:st={(b-a-fadeout)/1000}:d={fadeout/1000}"
            label=f"[bed{n}]"
            graph.append(g+f",adelay={a}:all=1,apad,atrim=duration={duration}"+label)
            if cue.kind=="music":bed_labels.append(label)
            else:labels.append(label)
            index+=1
        if bed_labels:
            graph.append("".join(bed_labels)+f"amix=inputs={len(bed_labels)}:duration=longest:normalize=0[musicraw]")
            if mix.duck_music:
                graph.append("[musicraw][side]sidechaincompress=threshold=0.035:ratio=5:attack=18:release=250[music]")
                labels.append("[music]")
            else:labels.append("[musicraw]")
    elif mix.music_id:
        graph.append(voice+(",asplit=2[voice][side]" if mix.duck_music else "[voice]"))
        aid=str(mix.music_id);inputs.append((assets[aid],mix.music_loop))
        m=f"[{index}:a]aresample=48000,aformat=channel_layouts=stereo,volume={mix.music_gain},apad,atrim=duration={duration}"
        fade=min(.35,duration/3)
        m+=f",afade=t=in:st=0:d={fade},afade=t=out:st={max(0,duration-fade)}:d={fade}"
        if mix.duck_music:
            graph.append(m+"[musicraw]");graph.append("[musicraw][side]sidechaincompress=threshold=0.035:ratio=5:attack=18:release=250[music]")
        else:graph.append(m+"[music]")
        labels.append("[music]");index+=1
    else:graph.append(voice+"[voice]")
    for i,e in enumerate(mix.effects):
        inputs.append((assets[str(e.asset_id)],False))
        graph.append(f"[{index}:a]aresample=48000,aformat=channel_layouts=stereo,volume={e.gain},adelay={e.start_ms}:all=1,apad,atrim=duration={duration}[fx{i}]")
        labels.append(f"[fx{i}]");index+=1
    total=1+len(labels)
    graph.append("[voice]"+"".join(labels)+f"amix=inputs={total}:duration=first:normalize=0,alimiter=limit=0.95:level=0:latency=1,apad,atrim=duration={duration}[aout]")
    return ";".join(graph),inputs

class AssemblyService:
    def __init__(self,timeline,visual):
        self.timeline=timeline;self.visual=visual;self.store=timeline.store
        self.root=(self.store.path.parent/"assembly").resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.assets=self.root/"assets";self.assets.mkdir(exist_ok=True)
        self.lock=threading.Lock();self.active=None;self.proc=None;self.worker=None;self.cancelled=False
        with self.store.connect() as db:
            db.executescript("""CREATE TABLE IF NOT EXISTS assembly_assets(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,name TEXT NOT NULL,duration REAL NOT NULL,created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS assembly_jobs(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,plan_id TEXT NOT NULL,visual_job_id TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,error TEXT);
            UPDATE assembly_jobs SET status='interrupted',error='Backend reiniciado; inicie nova montagem.' WHERE status IN ('queued','running');""")
        self.sound=SoundService(self)
    def asset_path(self,aid):return self.assets/(str(uuid.UUID(aid))+".wav")
    def jobdir(self,jid):return self.root/str(uuid.UUID(jid))
    def list_assets(self,id):
        self.timeline.voice.project(id)
        with self.store.connect() as db:return [dict(r) for r in db.execute("SELECT * FROM assembly_assets WHERE project_id=? ORDER BY created_at DESC",(id,))]
    def asset(self,id,aid):
        with self.store.connect() as db:r=db.execute("SELECT * FROM assembly_assets WHERE project_id=? AND id=?",(id,aid)).fetchone()
        if not r or not self.asset_path(aid).is_file():raise HTTPException(404,"Áudio não encontrado neste projeto.")
        return dict(r)
    async def upload(self,id,request,name):
        self.timeline.voice.project(id)
        safe=Path(name.replace("\\","/")).name[:150];suffix=Path(safe).suffix.lower()
        if suffix not in FORMATS:raise HTTPException(400,"Use WAV, MP3, M4A, AAC, OGG ou FLAC.")
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):raise HTTPException(503,"Instale FFmpeg e FFprobe.")
        aid=str(uuid.uuid4());temp=self.assets/(aid+suffix+".upload");dest=self.asset_path(aid)
        try:
            n=0
            with temp.open("wb") as out:
                async for chunk in request.stream():
                    n+=len(chunk)
                    if n>MAX_UPLOAD:raise HTTPException(413,"Limite de 40 MB por áudio.")
                    out.write(chunk)
            if not n:raise HTTPException(400,"Arquivo vazio.")
            # Offload the blocking subprocess work from the async upload route.
            import asyncio
            duration=await asyncio.to_thread(self.convert_asset,temp,dest,suffix)
            with self.store.connect() as db:db.execute("INSERT INTO assembly_assets VALUES(?,?,?,?,?)",(aid,id,safe,duration,utc()))
            return self.asset(id,aid)
        except HTTPException:
            dest.unlink(missing_ok=True);raise
        except Exception:
            dest.unlink(missing_ok=True);raise HTTPException(400,"Áudio inválido ou maior que 10 minutos.")
        finally:temp.unlink(missing_ok=True)
    @staticmethod
    def convert_asset(temp,dest,suffix):
        info=probe(temp,format_hint=FORMATS[suffix])
        duration=float(info["format"]["duration"])
        if not math.isfinite(duration) or not 0<duration<=MAX_SECONDS or not any(s["codec_type"]=="audio" for s in info["streams"]):raise ValueError()
        subprocess.run(["ffmpeg","-v","error","-nostdin","-protocol_whitelist","file,pipe","-f",FORMATS[suffix],"-i",str(temp),"-map","0:a:0","-vn","-sn","-dn","-t",str(MAX_SECONDS),"-ac","2","-ar","48000","-c:a","pcm_s16le","-y",str(dest)],capture_output=True,check=True,timeout=120)
        # Canonical WAV duration is checked after decoding.
        import wave
        with wave.open(str(dest),"rb") as f:duration=f.getnframes()/f.getframerate()
        if not 0<duration<=MAX_SECONDS:raise ValueError()
        return duration
    def state(self,id):
        plan=self.timeline.plan(id);visual=self.visual.plan(id)
        jobs=[j for j in self.visual.list(id) if j["kind"]=="movie" and j["status"]=="ready" and j["plan_id"]==visual["plan_id"] and (self.visual.jobdir(j["id"])/"movie.mp4").is_file()]
        return {"plan_id":plan["plan_id"],"visual_plan_id":visual["plan_id"],"audio_complete":plan["audio_complete"],"duration_ms":plan["duration_ms"],"estimated_caption_lines":plan["estimated_caption_lines"],"warnings":plan["warnings"],"blockers":plan["blockers"],"sources":jobs,"assets":self.list_assets(id),"ffmpeg":bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))}
    def get(self,id,jid):
        with self.store.connect() as db:r=db.execute("SELECT * FROM assembly_jobs WHERE project_id=? AND id=?",(id,jid)).fetchone()
        if not r:raise HTTPException(404,"Montagem não encontrada.")
        return self.job_view(dict(r))
    def job_view(self,r):
        r["progress"]=100 if r["status"]=="ready" else None
        r["progress_detail"]="Vídeo final verificado" if r["status"]=="ready" else "Preparando áudio e legendas"
        r["seconds_done"]=None;r["seconds_total"]=None
        root=self.jobdir(r["id"])
        try:
            manifest=json.loads((root/"manifest.json").read_text(encoding="utf8"))
            duration=secs(manifest["timeline"])
            if duration>0:
                r["seconds_total"]=round(duration,1)
                if r["status"]=="ready":r["seconds_done"]=r["seconds_total"]
                elif (root/"assembly.log").is_file():
                    log=root/"assembly.log"
                    with log.open("rb") as f:f.seek(max(0,log.stat().st_size-65536));tail=f.read().decode(errors="replace")
                    values=re.findall(r"out_time_us=(\d+)",tail)
                    if values:
                        encoded=min(duration,max(map(int,values))/1_000_000)
                        r.update(progress=min(99,round(encoded/duration*100)),seconds_done=round(encoded,1),progress_detail="Verificando MP4 final" if "progress=end" in tail else "Mixando som, legendas e codificando vídeo")
                    else:r["progress_detail"]="Iniciando FFmpeg"
        except (OSError,ValueError,KeyError,TypeError):pass
        return r
    def list(self,id):
        self.timeline.voice.project(id)
        with self.store.connect() as db:return [self.job_view(dict(r)) for r in db.execute("SELECT * FROM assembly_jobs WHERE project_id=? ORDER BY created_at DESC LIMIT 50",(id,))]
    def status(self,jid,status,error=None):
        with self.store.connect() as db:db.execute("UPDATE assembly_jobs SET status=?,updated_at=?,error=? WHERE id=?",(status,utc(),error,jid))
    def start(self,id,body):
        plan=self.timeline.checked(id,body.plan_id);visual=self.visual.plan(id)
        if visual["timeline_id"]!=plan["plan_id"]:raise HTTPException(409,"Timeline alterada durante a preparação.")
        if not plan["audio_complete"]:raise HTTPException(400,"Gere todas as vozes atuais antes da montagem.")
        if not 0<plan["duration_ms"]<=180000:raise HTTPException(400,"Montagem limitada a 3 minutos.")
        jid=str(body.visual_job_id);source=self.visual.get(id,jid)
        if source["kind"]!="movie" or source["status"]!="ready" or source["plan_id"]!=visual["plan_id"]:raise HTTPException(409,"Render visual desatualizado ou incompleto.")
        movie=self.visual.jobdir(jid)/"movie.mp4"
        if not movie.is_file():raise HTTPException(404,"Vídeo visual não encontrado.")
        mix=body.mix
        sound=None
        if mix.sound_mode=="adaptive":
            sound=self.sound.approved(id,plan["plan_id"],mix.sound_plan_id)
        if any(e.start_ms>=plan["duration_ms"] for e in mix.effects):raise HTTPException(400,"Efeito fora da timeline.")
        assets={}
        for aid in ([mix.music_id] if mix.music_id and mix.sound_mode=="manual" else [])+[e.asset_id for e in mix.effects]:
            self.asset(id,str(aid));assets[str(aid)]=self.asset_path(str(aid))
        local_assets=[self.asset(id,a) for a in assets]
        sound_assets=[]
        if sound:
            for cue in sound["cues"]:
                aid=cue["asset_id"]
                if aid and aid not in assets:
                    sound_assets.append(self.sound.asset(aid,active=True));assets[aid]=self.sound.path(aid)
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):raise HTTPException(503,"FFmpeg/FFprobe não encontrados.")
        with self.lock:
            if self.active:raise HTTPException(409,"Já existe montagem em execução.")
            job=str(uuid.uuid4());root=self.jobdir(job);root.mkdir()
            manifest={"version":VERSION,"project_id":id,"timeline":plan,"visual_plan_id":visual["plan_id"],"visual_job_id":jid,"mix":mix.model_dump(mode="json"),"assets":local_assets,"sound":sound,"sound_assets":sound_assets}
            manifest["assembly_id"]=fingerprint(manifest)
            (root/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf8")
            with self.store.connect() as db:db.execute("INSERT INTO assembly_jobs VALUES(?,?,?,?,?,?,?,NULL)",(job,id,plan["plan_id"],jid,"queued",utc(),utc()))
            self.active=job;self.cancelled=False
            self.worker=threading.Thread(target=self.run,args=(job,plan,mix,movie,assets,sound),daemon=True);self.worker.start()
        return self.get(id,job)
    def run(self,jid,plan,mix,movie,assets,sound=None):
        root=self.jobdir(jid);self.status(jid,"running")
        try:
            verify_video(movie,plan)
            paths={l["clip_id"]:self.timeline.voice.clip_path(l["clip_id"]).resolve() for l in plan["lines"]}
            assemble_master(plan,paths,root/"narration.wav")
            (root/"captions.ass").write_text(make_ass(plan,mix),encoding="utf8")
            (root/"captions.srt").write_text(subtitle_text(plan,"srt"),encoding="utf8")
            graph,inputs=filter_graph(plan,mix,assets,[Cue.model_validate(c) for c in sound["cues"]] if sound else None)
            cmd=["ffmpeg","-v","warning","-nostdin","-y","-threads","4","-i",str(movie.resolve()),"-i","narration.wav"]
            for path,loop in inputs:
                if loop:cmd+=["-stream_loop","-1"]
                cmd+=["-i",str(path)]
            cmd+=["-filter_complex_threads","2","-filter_complex",graph,"-map","[vout]","-map","[aout]","-c:v","libx264","-threads","4","-preset","fast","-crf",str(mix.crf),"-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-ar","48000","-t",str(secs(plan)),"-movflags","+faststart","-progress","pipe:1","-nostats","final.mp4"]
            with (root/"assembly.log").open("wb") as log:
                with self.lock:
                    if self.cancelled:raise RuntimeError("cancelled")
                    self.proc=subprocess.Popen(cmd,cwd=root,stdout=log,stderr=subprocess.STDOUT)
                if self.proc.wait()!=0:raise RuntimeError("FFmpeg falhou. Consulte o log.")
            if self.cancelled:raise RuntimeError("cancelled")
            result=verify_video(root/"final.mp4",plan,final=True)
            (root/"result.json").write_text(json.dumps(result,indent=2),encoding="utf8")
            with self.store.connect() as db:
                now=utc()
                self.sound.record_usage(db,plan["project_id"],jid,sound,now)
                db.execute("UPDATE assembly_jobs SET status='ready',updated_at=?,error=NULL WHERE id=?",(now,jid))
        except Exception as e:
            self.status(jid,"cancelled" if self.cancelled else "failed",None if self.cancelled else str(e)[:300])
        finally:
            with self.lock:self.active=None;self.proc=None;self.cancelled=False
    def stop(self,id,jid):
        self.get(id,jid)
        with self.lock:
            if self.active==jid:
                self.cancelled=True
                if self.proc and self.proc.poll() is None:
                    proc=self.proc;proc.terminate()
                    def kill():
                        try:proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:proc.kill()
                    threading.Thread(target=kill,daemon=True).start()
        return self.get(id,jid)
    def shutdown(self):
        with self.lock:
            worker=self.worker
            if self.active:
                self.cancelled=True
                if self.proc and self.proc.poll() is None:self.proc.terminate()
        if worker and worker.is_alive():worker.join(timeout=5)
        with self.lock:
            if self.proc and self.proc.poll() is None:self.proc.kill()
        if worker and worker.is_alive():worker.join(timeout=5)
    def artifact(self,id,jid,kind,download=False):
        job=self.get(id,jid);meta={"video":("final.mp4","video/mp4"),"srt":("captions.srt","text/plain"),"ass":("captions.ass","text/plain"),"manifest":("manifest.json","application/json"),"result":("result.json","application/json"),"log":("assembly.log","text/plain")}
        if kind not in ("manifest","log") and job["status"]!="ready":raise HTTPException(409,"Montagem não concluída.")
        name,mime=meta[kind];p=self.jobdir(jid)/name
        if not p.is_file():raise HTTPException(404,"Arquivo não disponível.")
        return FileResponse(p,media_type=mime,filename=name if download else None)

def assembly_router(service):
    r=APIRouter(prefix="/api/projects/{id}/assembly")
    @r.get("")
    def state(id:str):return service.state(id)
    @r.get("/assets")
    def assets(id:str):return service.list_assets(id)
    @r.post("/assets",status_code=201)
    async def upload(id:str,request:Request,name:str=Query(min_length=1,max_length=150)):return await service.upload(id,request,name)
    @r.get("/assets/{asset_id}")
    def audio(id:str,asset_id:uuid.UUID):
        service.asset(id,str(asset_id));return FileResponse(service.asset_path(str(asset_id)),media_type="audio/wav")
    @r.get("/jobs")
    def jobs(id:str):return service.list(id)
    @r.post("/jobs",status_code=202)
    def start(id:str,body:AssembleRequest):return service.start(id,body)
    @r.get("/jobs/{job_id}")
    def job(id:str,job_id:uuid.UUID):return service.get(id,str(job_id))
    @r.post("/jobs/{job_id}/cancel")
    def stop(id:str,job_id:uuid.UUID):return service.stop(id,str(job_id))
    @r.get("/jobs/{job_id}/artifact/{kind}")
    def artifact(id:str,job_id:uuid.UUID,kind:Literal["video","srt","ass","manifest","result","log"],download:bool=False):return service.artifact(id,str(job_id),kind,download)
    return r

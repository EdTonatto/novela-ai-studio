"""Persistent local production coordinator. Paid calls always need a fresh explicit quote."""
import asyncio
import json
import logging
import shutil
import time
import uuid
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from .store import utc
from .voice import QuoteRequest, ConfirmRequest, ProviderError
from .visual import RenderRequest
from .assembly import AssembleRequest, Mix
from .sound import SoundUpdate

log=logging.getLogger(__name__)
TERMINAL={"completed","cancelled"}
STAGES=("preflight","voice","sound","render","assembly","done")
ACTIVE={"queued","quoting","voice_queued","voicing","rendering","assembling","preparing"}
class ProductionRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    project_id:uuid.UUID
    revision:int=Field(ge=1)
    quality:Literal["draft","standard","full"]="standard"
    render_mode:Literal["economy","cinematic","hybrid","web"]="economy"
    confirm_ai:bool=False
    max_ai_shots:int=Field(default=0,ge=0,le=8)
    sound_mode:Literal["adaptive","voice_only"]="adaptive"
    subtitles:Literal["clean","pop","accent"]="pop"
class Action(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action:Literal["resume","cancel","approve_voice","approve_sound"]
    quote_id:uuid.UUID|None=None
    sound_plan_id:str|None=Field(default=None,pattern=r"^[0-9a-f]{64}$")
    confirm_paid:bool=False
    accept_unestimated:bool=False

class ProductionService:
    def __init__(self,store,voice,timeline,visual,assembly,intelligence):
        self.store,self.voice,self.timeline,self.visual,self.assembly,self.intelligence=store,voice,timeline,visual,assembly,intelligence
        self.sound=assembly.sound
        self.quote_progress={}
        with store.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS production_jobs(
              id TEXT PRIMARY KEY, project_id TEXT NOT NULL, revision INTEGER NOT NULL, settings TEXT NOT NULL,
              status TEXT NOT NULL, stage TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
              error TEXT, quote TEXT, timeline_id TEXT, visual_plan_id TEXT, visual_job_id TEXT,
              sound_plan_id TEXT, assembly_job_id TEXT, cancel_requested INTEGER NOT NULL DEFAULT 0,
              approved_quotes TEXT NOT NULL DEFAULT '[]'
            );
            CREATE INDEX IF NOT EXISTS production_queue ON production_jobs(status,created_at);
            UPDATE production_jobs SET status='paused',error='Backend reiniciado. Retome para verificar os artefatos; novas cobranças exigem nova aprovação.',quote=NULL
              WHERE status NOT IN ('completed','cancelled','paused');
            """)
    def raw(self,jid):
        with self.store.connect() as db:r=db.execute("SELECT * FROM production_jobs WHERE id=?",(jid,)).fetchone()
        if not r:raise HTTPException(404,"Produção não encontrada.")
        return dict(r)
    def change(self,jid,**fields):
        fields["updated_at"]=utc()
        with self.store.connect() as db:db.execute("UPDATE production_jobs SET "+",".join(k+"=?" for k in fields)+" WHERE id=?",(*fields.values(),jid))
    def costs(self,pid):
        # Quote estimates stored on the individual clip, not a provider invoice.
        totals={"ready":{},"uncertain":{},"failed":{},"generating":{}}
        with self.store.connect() as db:
            for r in db.execute("SELECT status,cost_unit,SUM(cost) AS amount FROM voice_clips WHERE project_id=? AND cost_unit IS NOT NULL GROUP BY status,cost_unit",(pid,)):
                totals.setdefault(r["status"],{})[r["cost_unit"]]=round(r["amount"] or 0,6)
        return totals
    def unestimated_costs(self,pid):
        with self.store.connect() as db:
            return {r["status"]:r["n"] for r in db.execute("SELECT status,COUNT(*) AS n FROM voice_clips WHERE project_id=? AND cost IS NULL GROUP BY status",(pid,))}
    def steps(self,r,visual=None,assembly=None):
        """Read real work units; unknown durations remain indeterminate."""
        stage,status=r["stage"],r["status"]
        index=STAGES.index(stage) if stage in STAGES else 0
        steps={}
        for i,name in enumerate(STAGES):
            state="done" if i<index or status=="completed" else "pending"
            if i==index and status!="completed":
                state=("paused" if status=="paused" else "cancelled" if status=="cancelled" else
                       "waiting" if status in ("awaiting_voice","awaiting_sound","queued","voice_queued") else "active")
            steps[name]={"state":state,"percent":100 if state=="done" else 0 if state=="pending" else None,"detail":None,"done":None,"total":None,"unit":None}
        def update(name,percent,detail,done=None,total=None,unit=None):
            steps[name].update(percent=percent,detail=detail,done=done,total=total,unit=unit)
        if stage=="preflight":
            update("preflight",None,"Verificando ferramentas, roteiro e vozes" if status=="preparing" else "Aguardando preparação" if status=="queued" else "Preparação interrompida")
        if r["settings"]["sound_mode"]=="voice_only" and index>=STAGES.index("sound"):
            steps["sound"].update(state="skipped",percent=None,detail="Somente narração")
        if stage=="voice" and r["current_revision"]==r["revision"]:
            if status=="quoting":
                done,total=self.quote_progress.get(r["id"],(0,0))
                update("voice",round(100*done/total) if total else None,"Consultando estimativas HeyGen",done if total else None,total or None,"estimativas")
            else:
                try:
                    v=self.voice.production_progress(r["project_id"])
                    d,t=v["done"],v["total"]
                    detail="Aguardando autorização" if status=="awaiting_voice" else "Geração de voz autorizada" if status=="voice_queued" else "Gerando fala no HeyGen" if v["generating"] else "Áudios validados em cache"
                    if status in ("paused","cancelled"):detail="Áudios concluídos antes da interrupção"
                    update("voice",round(100*d/t) if t else None,detail,d,t,"falas")
                except (HTTPException,OSError,ValueError):pass
        if stage=="sound" and steps["sound"]["state"]!="skipped":
            update("sound",None,"Aguardando aprovação da direção sonora" if status=="awaiting_sound" else "Preparando timeline, trilhas e efeitos")
        if stage=="render" and visual:
            update("render",visual.get("progress"),visual.get("progress_detail") or "Preparando cenas no Blender",visual.get("frames_done"),visual.get("frames_total"),"frames")
        elif stage=="render":
            update("render",None,"Aguardando renderizador local")
        if stage=="assembly" and assembly:
            update("assembly",assembly.get("progress"),assembly.get("progress_detail") or "Preparando áudio e legendas",assembly.get("seconds_done"),assembly.get("seconds_total"),"s")
        elif stage=="assembly":
            update("assembly",None,"Aguardando montagem local")
        if status=="completed":steps["done"]["detail"]="Vídeo final verificado"
        return steps
    def view(self,r):
        r=dict(r);p=self.store.get(r["project_id"])
        r["title"]=p["story"]["title"] if p else "Projeto indisponível"
        r["current_revision"]=p["revision"] if p else None
        for k in ("settings","quote","approved_quotes"):r[k]=json.loads(r[k]) if r[k] else None
        r["cancel_requested"]=bool(r["cancel_requested"]);r["project_estimated_cost"]=self.costs(r["project_id"]);r["project_unestimated_calls"]=self.unestimated_costs(r["project_id"])
        r["child_progress"]=None;visual=None;assembly=None
        try:
            if r["stage"]=="render" and r["visual_job_id"] and r["status"]!="queued":
                visual=self.visual.get(r["project_id"],r["visual_job_id"]);r["child_progress"]=visual["progress"]
            if r["stage"]=="assembly" and r["assembly_job_id"] and r["status"]!="queued":
                assembly=self.assembly.get(r["project_id"],r["assembly_job_id"]);r["child_progress"]=assembly["progress"]
        except HTTPException:pass
        r["steps"]=self.steps(r,visual,assembly)
        r["download_available"]=bool(r["status"]=="completed" and r["assembly_job_id"] and (self.assembly.jobdir(r["assembly_job_id"])/"final.mp4").is_file())
        return r
    def list(self):
        with self.store.connect() as db:rows=db.execute("SELECT * FROM production_jobs ORDER BY created_at DESC LIMIT 100").fetchall()
        return [self.view(r) for r in rows]
    def create(self,req):
        pid=str(req.project_id);p=self.store.get(pid)
        if not p:raise HTTPException(404,"Projeto não encontrado.")
        if p["revision"]!=req.revision:raise HTTPException(409,"Roteiro alterado; recarregue.")
        if p["issues"]:raise HTTPException(400,"Resolva a estrutura do roteiro antes da produção.")
        if req.render_mode=="hybrid":
            from .hybrid import check
            try:check(self.visual.plan(pid),req.max_ai_shots,req.confirm_ai)
            except ValueError as e:raise HTTPException(400,str(e))
        jid=str(uuid.uuid4());now=utc()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM production_jobs WHERE project_id=? AND status NOT IN ('completed','cancelled')",(pid,)).fetchone():raise HTTPException(409,"Já existe uma produção aberta para este projeto; retome ou cancele.")
            db.execute("INSERT INTO production_jobs(id,project_id,revision,settings,status,stage,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",(jid,pid,req.revision,req.model_dump_json(),"queued","preflight",now,now))
        return self.view(self.raw(jid))
    def current(self,j):
        p=self.store.get(j["project_id"])
        if not p or p["revision"]!=j["revision"]:raise HTTPException(409,"Roteiro mudou. Cancele esta produção e crie uma nova para a revisão atual.")
        return p
    def pause(self,jid,msg):
        self.change(jid,status="paused",error=str(msg)[:800],quote=None)
    def cancel_now(self,jid):
        self.change(jid,status="cancelled",quote=None,error=None,cancel_requested=0)
    def cancelled(self,jid):
        return bool(self.raw(jid)["cancel_requested"])
    def action(self,jid,req):
        j=self.raw(jid);status=j["status"]
        if status in TERMINAL:raise HTTPException(409,"Produção encerrada.")
        if req.action=="cancel":
            # The worker drains a running request/child before declaring cancellation.
            if status in ("paused","awaiting_voice","awaiting_sound","queued","voice_queued"):self.cancel_now(jid)
            else:self.change(jid,cancel_requested=1)
        elif req.action=="resume":
            if status not in ("paused","awaiting_voice","awaiting_sound"):raise HTTPException(409,"Produção não está pausada.")
            self.current(j)
            self.change(jid,status="queued",stage="preflight",quote=None,error=None,cancel_requested=0)
        elif req.action=="approve_voice":
            self.current(j)
            q=json.loads(j["quote"]) if j["quote"] else {}
            if status!="awaiting_voice" or not req.confirm_paid or str(req.quote_id)!=q.get("id"):raise HTTPException(409,"Confirme a estimativa atual explicitamente.")
            if q["expires_at"]<=time.time():raise HTTPException(409,"Estimativa expirada; solicite nova.")
            if q.get("unestimated_calls",0) and not req.accept_unestimated:raise HTTPException(409,"Confirme explicitamente a geração sem preço antecipado.")
            # Persist intent for audit, but never resume voice_queued after a restart.
            approvals=json.loads(j["approved_quotes"]);approvals.append({"id":q["id"],"totals":q["totals"],"new_calls":q["new_calls"],"unestimated_calls":q.get("unestimated_calls",0),"accept_unestimated":req.accept_unestimated,"approved_at":utc()})
            self.change(jid,status="voice_queued",stage="voice",approved_quotes=json.dumps(approvals),error=None)
        elif req.action=="approve_sound":
            self.current(j)
            if status!="awaiting_sound" or not req.sound_plan_id:raise HTTPException(409,"Direção sonora não está aguardando aprovação.")
            s=self.sound.state(j["project_id"])
            if s["sound_plan_id"]!=req.sound_plan_id or s["timeline_id"]!=j["timeline_id"]:raise HTTPException(409,"Direção sonora mudou; recarregue.")
            if not s["approved"]:s=self.sound.save(j["project_id"],SoundUpdate(timeline_id=s["timeline_id"],version=s["version"],cues=s["cues"]))
            self.change(jid,status="queued",stage="render",sound_plan_id=s["sound_plan_id"],error=None)
        return self.view(self.raw(jid))
    def check_renderer(self,j):
        mode=json.loads(j["settings"]).get("render_mode","economy")
        if not all(shutil.which(x) for x in ("ffmpeg","ffprobe")):raise HTTPException(503,"Instale FFmpeg e FFprobe antes de produzir.")
        if mode=="web":
            from .web_render import check_plan
            try:check_plan(self.visual.plan(j["project_id"]))
            except ValueError as e:raise HTTPException(400,str(e))
        elif not shutil.which("blender"):raise HTTPException(503,"Instale Blender para este motor ou selecione Web.")
    def preflight(self,j):
        pid=j["project_id"]
        p=self.current(j)
        if p["issues"]:raise HTTPException(400,"Roteiro estruturalmente inválido.")
        if not self.intelligence.state(pid)["effective_approved"]:raise HTTPException(400,"Aprove a revisão narrativa na aba História antes de produzir.")
        self.check_renderer(j)

        v=self.voice.state(pid)
        errors=[l["error"] for l in v["lines"] if l["error"]]
        if errors:raise HTTPException(400,"Configure as vozes dos personagens na aba Vozes: "+errors[0])
        if not v["lines"]:raise HTTPException(400,"Nenhuma fala.")
        if any(l["clip"] and l["clip"]["status"] in ("uncertain","generating") for l in v["lines"]):raise HTTPException(409,"Geração vocal incerta/pendente. Confira o uso no HeyGen e resolva manualmente na aba Vozes.")
        if any(not x["available"] for x in self.visual.plan(pid)["models"].values()):raise HTTPException(400,"Corrija modelos 3D ausentes na aba Visual 3D.")
        return v
    def ready_timeline(self,j):
        t=self.timeline.plan(j["project_id"])
        if t["revision"]!=j["revision"]:raise HTTPException(409,"Roteiro mudou.")
        if not t["render_ready"]:raise HTTPException(400,"Timeline não pronta: "+"; ".join(t["blockers"]))
        return t
    def prepared(self,j):
        self.change(j["id"],status="preparing",stage="sound")
        pid=j["project_id"];cfg=json.loads(j["settings"]);t=self.ready_timeline(j)
        v=self.visual.plan(pid)
        if v["timeline_id"]!=t["plan_id"]:raise HTTPException(409,"Timeline mudou durante a preparação.")
        if cfg["sound_mode"]=="adaptive":
            s=self.sound.state(pid)
            if s["timeline_id"]!=t["plan_id"]:raise HTTPException(409,"Timeline mudou na direção sonora.")
            if not s["approved"] and self.current(j)["story"].get("creative",{}):
                if self.current(j)["story"]["creative"]["mode"]=="auto":
                    s=self.sound.save(pid,SoundUpdate(timeline_id=s["timeline_id"],version=s["version"],cues=s["cues"]))
            if not s["approved"]:
                self.change(j["id"],status="awaiting_sound",stage="sound",timeline_id=t["plan_id"],visual_plan_id=v["plan_id"],sound_plan_id=s["sound_plan_id"],quote=None,error=None)
                return
            sid=s["sound_plan_id"]
        else:sid=None
        self.change(j["id"],status="queued",stage="render",timeline_id=t["plan_id"],visual_plan_id=v["plan_id"],sound_plan_id=sid,quote=None,error=None)
    def check_plans(self,j):
        self.current(j);t=self.ready_timeline(j);v=self.visual.plan(j["project_id"])
        if t["plan_id"]!=j["timeline_id"] or v["plan_id"]!=j["visual_plan_id"]:raise HTTPException(409,"Timeline ou direção visual mudou. Retome para recalcular.")
        if j["sound_plan_id"]:self.sound.approved(j["project_id"],j["timeline_id"],j["sound_plan_id"])
        return t,v
    def render(self,j):
        pid=j["project_id"];cfg=json.loads(j["settings"]);self.check_plans(j)
        if cfg.get("render_mode")=="hybrid" and j["visual_job_id"]:
            previous=self.visual.get(pid,j["visual_job_id"])
            if previous["plan_id"]!=j["visual_plan_id"]:
                raise HTTPException(409,"Direção híbrida mudou após iniciar render. Cancele e autorize uma nova produção para evitar cobranças duplicadas.")
        # Reuse only a ready movie of the exact plan, resolution and mode.
        found=next((v for v in self.visual.list(pid) if v["kind"]=="movie" and v["quality"]==cfg["quality"] and v.get("render_mode","economy")==cfg.get("render_mode","economy") and v["status"]=="ready" and v["plan_id"]==j["visual_plan_id"] and (self.visual.jobdir(v["id"])/"movie.mp4").is_file()),None)
        if found:
            self.change(j["id"],status="queued",stage="assembly",visual_job_id=found["id"]);return
        if self.visual.active:return
        child=self.visual.start(pid,RenderRequest(plan_id=j["visual_plan_id"],kind="movie",quality=cfg["quality"],render_mode=cfg.get("render_mode","economy"),confirm_ai=cfg.get("confirm_ai",False),max_ai_shots=cfg.get("max_ai_shots",0)))
        self.change(j["id"],status="rendering",stage="render",visual_job_id=child["id"],assembly_job_id=None)
    def assemble(self,j):
        pid=j["project_id"];cfg=json.loads(j["settings"]);self.check_plans(j)
        mix=Mix(sound_mode="adaptive" if j["sound_plan_id"] else "manual",sound_plan_id=j["sound_plan_id"],subtitles=cfg["subtitles"])
        if j["assembly_job_id"]:
            try:
                child=self.assembly.get(pid,j["assembly_job_id"]);root=self.assembly.jobdir(child["id"])
                manifest=json.loads((root/"manifest.json").read_text(encoding="utf8"))
                if child["status"]=="ready" and child["plan_id"]==j["timeline_id"] and child["visual_job_id"]==j["visual_job_id"] and manifest["mix"]==mix.model_dump(mode="json") and (root/"final.mp4").is_file() and (root/"result.json").is_file():
                    self.change(j["id"],status="completed",stage="done");return
            except (HTTPException,OSError,ValueError,KeyError):pass
        if self.assembly.active:return
        child=self.assembly.start(pid,AssembleRequest(plan_id=j["timeline_id"],visual_job_id=j["visual_job_id"],mix=mix))
        self.change(j["id"],status="assembling",stage="assembly",assembly_job_id=child["id"])
    async def tick(self):
        with self.store.connect() as db:
            row=db.execute("""SELECT * FROM production_jobs
                WHERE status IN ('queued','voice_queued','rendering','assembling')
                ORDER BY CASE WHEN status IN ('rendering','assembling') THEN 0 ELSE 1 END,created_at LIMIT 1""").fetchone()
        if not row:return
        j=dict(row);jid,pid,status=j["id"],j["project_id"],j["status"]
        try:
            if status in ("rendering","assembling"):
                service,child_id=(self.visual,j["visual_job_id"]) if status=="rendering" else (self.assembly,j["assembly_job_id"])
                child=service.get(pid,child_id)
                if child["status"] in ("queued","running"):
                    if j["cancel_requested"]:service.stop(pid,child_id)
                    return
                if j["cancel_requested"]:self.cancel_now(jid);return
                if child["status"]!="ready":raise HTTPException(409,child.get("error") or "Trabalho local interrompido; retome.")
                self.check_plans(j)
                artifact=service.jobdir(child_id)/("movie.mp4" if status=="rendering" else "final.mp4")
                if not artifact.is_file() or not artifact.stat().st_size:raise HTTPException(409,"Arquivo do trabalho concluído não encontrado; retome.")
                if status=="assembling" and not (service.jobdir(child_id)/"result.json").is_file():raise HTTPException(409,"Verificação da montagem ausente; retome.")
                self.change(jid,status="queued" if status=="rendering" else "completed",stage="assembly" if status=="rendering" else "done",error=None)
                return
            if j["cancel_requested"]:self.cancel_now(jid);return
            self.current(j)
            if status=="voice_queued":
                vocal=self.preflight(j)
                q=json.loads(j["quote"])
                selected={line["key"]:line["model"] for line in vocal["lines"]}
                if any(selected.get(item["line_key"])!=item["model"] for item in q["items"]):raise HTTPException(409,"Modelo vocal alterado; solicite nova estimativa.")
                self.change(jid,status="voicing")
                approval=next((a for a in reversed(json.loads(j["approved_quotes"])) if a["id"]==q["id"]),{})
                result=await self.voice.generate(pid,ConfirmRequest(quote_id=q["id"],confirm_paid=True,accept_unestimated=approval.get("accept_unestimated",False)),should_stop=lambda:self.cancelled(jid) or self.store.get(pid)["revision"]!=j["revision"])
                if self.cancelled(jid):self.cancel_now(jid);return
                if result["error"]:raise HTTPException(409,result["error"])
                self.current(j);self.prepared(self.raw(jid));return
            if j["stage"]=="render":self.render(j);return
            if j["stage"]=="assembly":self.assemble(j);return
            self.change(jid,status="preparing",stage="preflight")
            p=self.current(j);creative=p["story"].get("creative")
            if creative and creative["mode"]=="auto" and self.intelligence.state(pid)["effective_approved"]:
                self.check_renderer(j)
                if self.voice.provider.configured:await self.voice.auto_cast(pid,j["revision"])
            if self.cancelled(jid):self.cancel_now(jid);return
            v=self.preflight(j)
            if all(l["clip"] and l["clip"]["audio_available"] for l in v["lines"]):self.prepared(j);return
            if not self.voice.provider.configured:raise HTTPException(400,"Configure HeyGen na aba Vozes.")
            self.change(jid,status="quoting",stage="voice")
            try:
                quote=await self.voice.quote(pid,QuoteRequest(revision=j["revision"]),on_progress=lambda done,total:self.quote_progress.__setitem__(jid,(done,total)))
            finally:self.quote_progress.pop(jid,None)
            if self.cancelled(jid):self.cancel_now(jid);return
            self.current(j)
            self.change(jid,status="awaiting_voice",quote=json.dumps(quote),error=None)
        except (HTTPException,ProviderError) as e:
            if self.cancelled(jid):self.cancel_now(jid)
            else:self.pause(jid,e.detail if isinstance(e,HTTPException) else str(e))
        except asyncio.CancelledError:raise
        except Exception:
            log.exception("Erro no pipeline %s",jid)
            if self.cancelled(jid):self.cancel_now(jid)
            else:self.pause(jid,"Falha inesperada no pipeline; consulte os logs e retome.")
    async def run(self):
        while True:
            await self.tick()
            await asyncio.sleep(1)

def production_router(service):
    r=APIRouter(prefix="/api/production")
    @r.get("")
    def jobs():return service.list()
    @r.post("",status_code=202)
    async def create(req:ProductionRequest):return service.create(req)
    @r.get("/{job_id}")
    def job(job_id:uuid.UUID):return service.view(service.raw(str(job_id)))
    @r.post("/{job_id}/action")
    async def action(job_id:uuid.UUID,req:Action):return service.action(str(job_id),req)
    return r


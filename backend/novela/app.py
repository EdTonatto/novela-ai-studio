import asyncio, os, shutil, logging, secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse
import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import ValidationError
from .models import Story
from .store import Store
from .voice import VoiceService, voice_router
from .timeline import TimelineService, timeline_router
from .visual import VisualService, visual_router
from .visual_library import library_router
from .assembly import AssemblyService, assembly_router
from .sound import sound_router
from .story_intelligence import Intelligence, story_router
from .production import ProductionService, production_router
from .publishing import Publishing, publishing_router
from .setup import Setup, setup_router

log=logging.getLogger(__name__)
ORIGINS=["http://localhost:5173","http://127.0.0.1:5173","http://tauri.localhost","https://tauri.localhost","tauri://localhost","http://localhost:1420","http://127.0.0.1:1420"]
def make_app(db_path=None, voice_provider=None):
    store=Store(db_path or os.getenv("NOVELA_DB",str(Path.home()/".novela-ai"/"studio.sqlite3")))
    desktop_session=os.getenv("NOVELA_DESKTOP_SESSION","")
    setup=Setup(store.path.parent,bool(desktop_session))
    sync_lock=asyncio.Lock()
    async def sync():
        url=os.getenv("NOVELA_REMOTE_URL","").rstrip("/")
        token=os.getenv("NOVELA_WORKER_TOKEN","")
        if not url or not token: return {"configured":False,"imported":0}
        parsed=urlparse(url)
        if parsed.scheme!="https" and not (parsed.scheme=="http" and parsed.hostname in ("localhost","127.0.0.1")): raise ValueError("URL MCP deve usar HTTPS.")
        async with sync_lock, httpx.AsyncClient(timeout=15,headers={"Authorization":f"Bearer {token}"}) as client:
            response=await client.get(url+"/worker/jobs"); response.raise_for_status()
            imported=0
            for job in response.json()["jobs"]:
                try: story=Story.model_validate(job["story"])
                except ValidationError:
                    ack=await client.post(url+"/worker/ack",json={"id":job["id"],"status":"rejected","error":"Contrato de roteiro inválido"}); ack.raise_for_status(); continue
                if job.get("target"):
                    target=job["target"]
                    project_id=store.apply_remote_revision(job["id"],target["project_id"],target["revision"],story)
                    if not project_id:
                        ack=await client.post(url+"/worker/ack",json={"id":job["id"],"status":"rejected","error":"Revisão desatualizada ou direção criativa inválida"});ack.raise_for_status();continue
                else:
                    project_id=store.create(story,job["id"])["id"]
                ack=await client.post(url+"/worker/ack",json={"id":job["id"],"status":"imported","project_id":project_id}); ack.raise_for_status()
                imported+=1
            return {"configured":True,"imported":imported}
    async def poll():
        while True:
            try: await sync()
            except Exception: log.warning("Falha na sincronização remota; nova tentativa em 15 s")
            await asyncio.sleep(15)
    @asynccontextmanager
    async def lifespan(app):
        task=asyncio.create_task(poll())
        production_task=asyncio.create_task(production.run())
        try: yield
        finally:
            task.cancel()
            production_task.cancel()
            await asyncio.gather(task,production_task,return_exceptions=True)
            await asyncio.to_thread(visual.shutdown)
            await asyncio.to_thread(assembly.shutdown)
    app=FastAPI(title="Novela AI Studio",version="0.11.0",lifespan=lifespan)
    app.state.store=store
    voice=VoiceService(store,voice_provider)
    app.state.voice=voice
    app.include_router(voice_router(voice))
    timeline=TimelineService(voice)
    app.state.timeline=timeline
    app.include_router(timeline_router(timeline))
    intelligence=Intelligence(store,timeline)
    app.include_router(story_router(intelligence))
    visual=VisualService(timeline)
    app.state.visual=visual
    app.include_router(visual_router(visual))
    app.include_router(library_router(visual.library))
    assembly=AssemblyService(timeline,visual)
    app.state.assembly=assembly
    app.include_router(assembly_router(assembly))
    app.include_router(sound_router(assembly.sound))
    production=ProductionService(store,voice,timeline,visual,assembly,intelligence)
    app.state.production=production
    app.include_router(production_router(production))
    publishing=Publishing(store,assembly)
    app.state.publishing=publishing
    app.include_router(publishing_router(publishing))
    app.include_router(setup_router(setup))
    app.add_middleware(CORSMiddleware,allow_origins=ORIGINS,allow_methods=["GET","POST","PUT"],allow_headers=["Content-Type","X-Novela-Client","X-Novela-Session"])
    @app.middleware("http")
    async def local_guard(request:Request,call_next):
        origin=request.headers.get("origin")
        if origin and origin not in ORIGINS: return JSONResponse({"detail":"Origem não autorizada"},403)
        # Browser CORS preflight carries header names, not session credentials.
        # Only approved origins reach CORSMiddleware, which validates the method and headers.
        if request.method=="OPTIONS" and origin in ORIGINS and request.headers.get("access-control-request-method"):
            return await call_next(request)
        if desktop_session and (request.method in ("POST","PUT","DELETE","PATCH") or request.url.path.startswith("/api/setup") or request.url.path=="/api/health") and not secrets.compare_digest(request.headers.get("x-novela-session","").encode(),desktop_session.encode()):
            return JSONResponse({"detail":"Sessão desktop inválida"},403)
        if request.method in ("POST","PUT","DELETE","PATCH") and request.headers.get("x-novela-client")!="studio":
            return JSONResponse({"detail":"Cabeçalho X-Novela-Client obrigatório"},403)
        return await call_next(request)
    # Keep host validation outermost, including requests answered directly by CORS.
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=["localhost","127.0.0.1","testserver"])
    @app.get("/api/health")
    def health():
        from .web_render import browser_path
        return {"status":"ok","version":"0.13.0","mode":"hybrid","remote_configured":bool(os.getenv("NOVELA_REMOTE_URL") and os.getenv("NOVELA_WORKER_TOKEN")),"tools":{"web":bool(browser_path()),"blender":bool(shutil.which("blender")),"ffmpeg":bool(shutil.which("ffmpeg"))},"voice_providers":["heygen_turbo","heygen_instant"],"voice_status":"configured" if voice.provider.configured else "not_configured"}
    @app.get("/api/schema")
    def schema(): return Story.model_json_schema()
    @app.get("/api/projects")
    def projects(): return store.list()
    @app.post("/api/projects",status_code=201)
    def create(story:Story): return store.create(story)
    @app.get("/api/projects/{id}")
    def get(id:str):
        p=store.get(id)
        if not p: raise HTTPException(404,"Projeto não encontrado")
        return p
    @app.put("/api/projects/{id}")
    def update(id:str,story:Story,revision:int=Query(ge=1)):
        if not store.get(id): raise HTTPException(404,"Projeto não encontrado")
        p=store.update(id,story,revision)
        if not p: raise HTTPException(409,"Projeto alterado; recarregue antes de salvar")
        return p
    @app.get("/api/projects/{id}/events")
    def events(id:str):
        if not store.get(id): raise HTTPException(404,"Projeto não encontrado")
        return store.events(id)
    @app.post("/api/remote/sync")
    async def remote_sync():
        try: return await sync()
        except Exception: raise HTTPException(502,"Falha na comunicação com a fila remota; verifique configuração e logs.")
    return app


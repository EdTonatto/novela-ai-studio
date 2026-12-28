"""Local editorial library and explicit, private-only YouTube handoff."""
import json, os, re, shutil, subprocess, tempfile, uuid, zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.background import BackgroundTask
from PIL import Image, ImageOps, UnidentifiedImageError
from .store import utc

Platform=Literal["youtube","tiktok","instagram"]
PLATFORMS=("youtube","tiktok","instagram")
LINKS={"youtube":"https://studio.youtube.com/","tiktok":"https://www.tiktok.com/tiktokstudio/upload","instagram":"https://www.instagram.com/"}
HOSTS={"youtube":{"youtube.com","www.youtube.com","m.youtube.com","youtu.be","studio.youtube.com"},"tiktok":{"tiktok.com","www.tiktok.com","vm.tiktok.com","vt.tiktok.com"},"instagram":{"instagram.com","www.instagram.com"}}
MAX_IMAGE=10*1024*1024

class Editorial(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    title:str=Field(min_length=1,max_length=100)
    description:str=Field(default="",max_length=3000)
    hashtags:list[str]=Field(default_factory=list,max_length=15)
    series:str=Field(default="",max_length=100)
    season:int|None=Field(default=None,ge=1,le=999)
    episode:int|None=Field(default=None,ge=1,le=99999)
    tags:list[str]=Field(default_factory=list,max_length=20)
    archived:bool=False
    @field_validator("hashtags")
    @classmethod
    def clean_hashes(cls,values):
        out=[]
        for v in values:
            v=v.strip().lstrip("#")
            if not re.fullmatch(r"[\w]{1,50}",v,re.UNICODE):raise ValueError("Hashtags: somente letras, números e _ (até 50 caracteres).")
            if v.casefold() not in [x.casefold() for x in out]:out.append(v)
        return out
    @field_validator("tags")
    @classmethod
    def clean_tags(cls,values):
        if any(not x.strip() or len(x)>50 for x in values):raise ValueError("Tags de organização: 1–50 caracteres.")
        return list(dict.fromkeys(x.strip() for x in values))
    @model_validator(mode="after")
    def grouping(self):
        if (self.season or self.episode) and not self.series:raise ValueError("Informe uma série para numerar temporadas/episódios.")
        return self

class EditorialUpdate(Editorial):
    version:int=Field(ge=0)

class PublicationUpdate(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    version:int=Field(ge=0)
    metadata_version:int=Field(ge=0)
    status:Literal["draft","scheduled","published"]
    scheduled_at:datetime|None=None
    url:str=Field(default="",max_length=500)
    notes:str=Field(default="",max_length=2000)
    @field_validator("scheduled_at")
    @classmethod
    def timezone_required(cls,v):
        if v is not None and v.utcoffset() is None:raise ValueError("Informe um horário com fuso.")
        return v.astimezone(timezone.utc) if v else None
    @model_validator(mode="after")
    def schedule(self):
        if self.status=="scheduled" and not self.scheduled_at:raise ValueError("Escolha a data e hora planejadas.")
        if self.status=="published" and not self.url:raise ValueError("Informe o link da publicação já realizada.")
        return self

class CoverFrame(BaseModel):
    model_config=ConfigDict(extra="forbid")
    seconds:float=Field(ge=0,le=180)
class UploadRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    version:int=Field(ge=0)
    metadata_version:int=Field(ge=0)
    confirm_private:Literal[True]
    confirm_rights:Literal[True]
    made_for_kids:bool
    synthetic_media:bool

def texts(m):
    tags=" ".join("#"+h for h in m["hashtags"])
    description="\n\n".join(x for x in (m["description"],tags) if x)
    return {"youtube":{"title":m["title"],"description":description},
            "tiktok":{"caption":"\n\n".join(x for x in (m["title"],m["description"],tags) if x)},
            "instagram":{"caption":"\n\n".join(x for x in (m["title"],m["description"],tags) if x)}}
def validate_url(url,platform):
    try:u=urlsplit(url);port=u.port
    except ValueError:raise HTTPException(422,"Link inválido.")
    if u.scheme!="https" or u.hostname not in HOSTS[platform] or u.username or u.password or not u.path.strip("/") or port not in (None,443):raise HTTPException(422,"Informe um link HTTPS de publicação da plataforma selecionada.")

def read_json(path):
    try:
        data=json.loads(path.read_text(encoding="utf8"));return data if isinstance(data,dict) else {}
    except (OSError,ValueError):return {}

class YouTubeUploadError(Exception):
    def __init__(self,message,uncertain=True):super().__init__(message);self.uncertain=uncertain

class YouTubeUploader:
    """Explicit private upload via official resumable protocol; no automatic retries."""
    @property
    def configured(self):return bool(os.getenv("NOVELA_YOUTUBE_ACCESS_TOKEN","").strip())
    def upload(self,path,metadata,req):
        token=os.getenv("NOVELA_YOUTUBE_ACCESS_TOKEN","").strip()
        if not token:raise YouTubeUploadError("Token OAuth local não configurado.",False)
        size=path.stat().st_size
        body={"snippet":{"title":metadata["title"],"description":texts(metadata)["youtube"]["description"],"categoryId":"24"},
              "status":{"privacyStatus":"private","selfDeclaredMadeForKids":req.made_for_kids,"containsSyntheticMedia":req.synthetic_media}}
        auth={"Authorization":"Bearer "+token}
        with httpx.Client(timeout=httpx.Timeout(120,connect=20),follow_redirects=False) as client:
            try:
                init=client.post("https://www.googleapis.com/upload/youtube/v3/videos",params={"uploadType":"resumable","part":"snippet,status"},headers={**auth,"X-Upload-Content-Length":str(size),"X-Upload-Content-Type":"video/mp4"},json=body)
            except httpx.HTTPError:raise YouTubeUploadError("Falha ao iniciar sessão de upload; nenhum reenvio automático.",True)
            if init.status_code not in (200,201):raise YouTubeUploadError(f"YouTube recusou a inicialização (HTTP {init.status_code}).",init.status_code>=500)
            location=init.headers.get("location","")
            u=urlsplit(location)
            if u.scheme!="https" or u.hostname!="www.googleapis.com" or u.username or u.password or u.port not in (None,443) or u.path!="/upload/youtube/v3/videos":raise YouTubeUploadError("Sessão de upload retornou uma URL inesperada.",True)
            try:
                with path.open("rb") as f:
                    result=client.put(location,headers={**auth,"Content-Type":"video/mp4","Content-Length":str(size)},content=iter(lambda:f.read(1024*1024),b""))
                if result.status_code not in (200,201):raise YouTubeUploadError(f"Upload não confirmado (HTTP {result.status_code}); confira o YouTube Studio.",True)
                vid=result.json().get("id","")
                if not re.fullmatch(r"[\w-]{11}",vid):raise YouTubeUploadError("YouTube não retornou ID válido; confira o Studio.",True)
                if result.json().get("status",{}).get("privacyStatus")!="private":raise YouTubeUploadError("Privacidade não confirmada; confira o YouTube Studio.",True)
                return vid
            except (OSError,httpx.HTTPError,ValueError):raise YouTubeUploadError("Upload interrompido ou resposta inválida; confira o YouTube Studio antes de enviar novamente.",True)

class Publishing:
    def __init__(self,store,assembly,uploader=None):
        self.store,self.assembly=store,assembly;self.uploader=uploader or YouTubeUploader()
        self.root=store.path.parent/"publishing";self.root.mkdir(parents=True,exist_ok=True)
        with store.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS editorial_metadata(job_id TEXT PRIMARY KEY,version INTEGER NOT NULL,data TEXT NOT NULL,updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS publication_records(job_id TEXT NOT NULL,platform TEXT NOT NULL,version INTEGER NOT NULL,status TEXT NOT NULL,scheduled_at TEXT,url TEXT NOT NULL,notes TEXT NOT NULL,snapshot TEXT,updated_at TEXT NOT NULL,error TEXT,remote_id TEXT,PRIMARY KEY(job_id,platform));
            CREATE TABLE IF NOT EXISTS publication_events(id INTEGER PRIMARY KEY,job_id TEXT NOT NULL,platform TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL,details TEXT NOT NULL);
            """)
            for row in db.execute("SELECT job_id,platform FROM publication_records WHERE status='uploading'").fetchall():
                self.event(db,row["job_id"],row["platform"],"uncertain",{"error":"Backend interrompido; confira a plataforma antes de reenviar."})
            db.execute("UPDATE publication_records SET status='uncertain',version=version+1,error='Backend interrompido; confira a plataforma antes de reenviar.',updated_at=? WHERE status='uploading'",(utc(),))
    def ready(self,jid):
        with self.store.connect() as db:r=db.execute("SELECT * FROM assembly_jobs WHERE id=? AND status='ready'",(jid,)).fetchone()
        if not r:raise HTTPException(404,"Vídeo finalizado não encontrado.")
        return dict(r)
    def paths(self,jid):
        root=self.assembly.jobdir(jid)
        return root,root/"final.mp4",root/"manifest.json",root/"result.json"
    def cover_path(self,jid):return self.root/(str(uuid.UUID(jid))+".jpg")
    def source(self,jid):
        job=self.ready(jid);root,video,manifest,result=self.paths(jid)
        t=read_json(manifest).get("timeline",{});info=read_json(result)
        p=self.store.get(job["project_id"])
        return {"job_id":jid,"project_id":job["project_id"],"created_at":job["created_at"],"source_title":t.get("title") or (p["story"]["title"] if p else "Vídeo finalizado"),"revision":t.get("revision"),"current_revision":p["revision"] if p else None,"rule":t.get("rule",""),"duration_seconds":info.get("duration_seconds"),"width":info.get("width"),"height":info.get("height"),"available":video.is_file() and video.stat().st_size>0,"verified_result":bool(info.get("frames") and info.get("duration_seconds")),"cover":self.cover_path(jid).is_file()}
    def default(self,source):
        return Editorial(title=source["source_title"][:100],description=source["rule"][:3000],hashtags=["Historias","NovelaAI","Shorts"]).model_dump()
    def editor(self,jid,source=None,db=None):
        if db is None:
            with self.store.connect() as d:return self.editor(jid,source,d)
        r=db.execute("SELECT * FROM editorial_metadata WHERE job_id=?",(jid,)).fetchone()
        return {"version":r["version"],**json.loads(r["data"])} if r else {"version":0,**self.default(source or self.source(jid))}
    def records(self,jid,db=None):
        if db is None:
            with self.store.connect() as d:return self.records(jid,d)
        rows={r["platform"]:dict(r) for r in db.execute("SELECT * FROM publication_records WHERE job_id=?",(jid,))}
        out=[]
        for platform in PLATFORMS:
            r=rows.get(platform,{"job_id":jid,"platform":platform,"version":0,"status":"draft","scheduled_at":None,"url":"","notes":"","snapshot":None,"updated_at":None,"error":None,"remote_id":None})
            if r["snapshot"]:r["snapshot"]=json.loads(r["snapshot"])
            r["handoff_url"]=LINKS[platform];out.append(r)
        return out
    def item(self,jid):
        source=self.source(jid);m=self.editor(jid,source);records=self.records(jid)
        return {**source,"metadata":m,"texts":texts(m),"publications":records}
    def library(self):
        with self.store.connect() as db:ids=[r["id"] for r in db.execute("SELECT id FROM assembly_jobs WHERE status='ready' ORDER BY created_at DESC")]
        return [self.item(jid) for jid in ids]
    def save_metadata(self,jid,req):
        self.ready(jid);source=self.source(jid)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE");m=self.editor(jid,source,db)
            if m["version"]!=req.version:raise HTTPException(409,"Metadados alterados; recarregue.")
            db.execute("INSERT OR REPLACE INTO editorial_metadata VALUES(?,?,?,?)",(jid,req.version+1,req.model_dump_json(exclude={"version"}),utc()))
        return self.item(jid)
    def event(self,db,jid,platform,status,details):
        db.execute("INSERT INTO publication_events(job_id,platform,status,created_at,details) VALUES(?,?,?,?,?)",(jid,platform,status,utc(),json.dumps(details,ensure_ascii=False)))
    def history(self,jid):
        self.ready(jid)
        with self.store.connect() as db:return [{**dict(r),"details":json.loads(r["details"])} for r in db.execute("SELECT * FROM publication_events WHERE job_id=? ORDER BY id DESC",(jid,))]
    def save_record(self,jid,platform,req):
        source=self.source(jid)
        if req.url:validate_url(req.url,platform)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE");m=self.editor(jid,source,db);r=next(x for x in self.records(jid,db) if x["platform"]==platform)
            if r["version"]!=req.version or m["version"]!=req.metadata_version:raise HTTPException(409,"Registro ou metadados alterados; recarregue.")
            if r["status"]=="uploading":raise HTTPException(409,"Upload em andamento.")
            if r["status"] in ("uploaded_private","uncertain","published") and req.status!="published":raise HTTPException(409,"Registro enviado/incerto; confira a plataforma e registre o link publicado. Não repita o envio.")
            snapshot=r["snapshot"] if r["status"] in ("uploaded_private","published","uncertain") and r["snapshot"] else {"metadata":m,"text":texts(m)[platform]}
            when=req.scheduled_at.isoformat() if req.scheduled_at else None
            db.execute("INSERT OR REPLACE INTO publication_records VALUES(?,?,?,?,?,?,?,?,?,?,?)",(jid,platform,req.version+1,req.status,when,req.url,req.notes,json.dumps(snapshot,ensure_ascii=False),utc(),None,r["remote_id"]))
            self.event(db,jid,platform,req.status,{"scheduled_at":when,"url":req.url,"notes":req.notes,"metadata_version":m["version"],"manual":True})
        return self.item(jid)
    def cover_frame(self,jid,seconds):
        source=self.source(jid);video=self.paths(jid)[1];duration=source["duration_seconds"]
        if not source["available"] or not duration or not 0<=seconds<duration:raise HTTPException(400,"Escolha um instante dentro do vídeo.")
        if not shutil.which("ffmpeg"):raise HTTPException(503,"FFmpeg não encontrado.")
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            output=Path(tmp)/"cover.jpg"
            try:subprocess.run(["ffmpeg","-v","error","-nostdin","-y","-ss",str(seconds),"-i",str(video),"-frames:v","1","-vf","scale=1080:1920","-q:v","3",str(output)],check=True,timeout=30,capture_output=True)
            except (subprocess.SubprocessError,OSError):raise HTTPException(422,"Não foi possível extrair o quadro.")
            if not output.is_file():raise HTTPException(422,"Quadro indisponível; escolha um instante anterior.")
            output.replace(self.cover_path(jid))
        return self.item(jid)
    async def cover_upload(self,jid,request):
        self.ready(jid)
        if request.headers.get("content-type","").split(";")[0] not in ("image/jpeg","image/png","image/webp"):raise HTTPException(415,"Envie JPG, PNG ou WebP.")
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            path=Path(tmp)/"input";size=0
            with path.open("wb") as f:
                async for chunk in request.stream():
                    size+=len(chunk)
                    if size>MAX_IMAGE:raise HTTPException(413,"Capa limitada a 10 MiB.")
                    f.write(chunk)
            output=Path(tmp)/"cover.jpg"
            try:
                with Image.open(path) as im:
                    if im.format not in ("PNG","JPEG","WEBP") or im.width*im.height>20_000_000 or im.width<2 or im.height<2:raise ValueError()
                    im=ImageOps.exif_transpose(im).convert("RGB")
                    ImageOps.fit(im,(1080,1920),method=Image.Resampling.LANCZOS).save(output,format="JPEG",quality=90)
            except (ValueError,OSError,UnidentifiedImageError,Image.DecompressionBombError):raise HTTPException(422,"Imagem inválida ou grande demais.")
            output.replace(self.cover_path(jid))
        return self.item(jid)
    def package(self,jid,platform):
        item=self.item(jid)
        if not item["available"]:raise HTTPException(404,"Vídeo local indisponível.")
        root,video,_,_=self.paths(jid);temp=Path(tempfile.mkdtemp(dir=self.root));out=temp/"publicacao.zip"
        try:
            with zipfile.ZipFile(out,"w",zipfile.ZIP_STORED) as z:
                z.write(video,"video.mp4")
                if (root/"captions.srt").is_file():z.write(root/"captions.srt","legendas.srt")
                if item["cover"]:z.write(self.cover_path(jid),"capa.jpg")
                data=item["texts"][platform];z.writestr("texto.txt","\n\n".join(data.values()))
                z.writestr("publicacao.json",json.dumps({"platform":platform,"metadata":item["metadata"],"text":data,"publication":next(r for r in item["publications"] if r["platform"]==platform),"source_revision":item["revision"]},ensure_ascii=False,indent=2))
        except Exception:shutil.rmtree(temp,ignore_errors=True);raise
        return FileResponse(out,filename=f"novela-{platform}-{jid[:8]}.zip",media_type="application/zip",background=BackgroundTask(shutil.rmtree,temp,ignore_errors=True))
    def begin_upload(self,jid,req,background):
        source=self.source(jid)
        if not self.uploader.configured:raise HTTPException(503,"Configure o token OAuth do YouTube no ambiente local.")
        if not source["available"] or not source["verified_result"]:raise HTTPException(400,"Vídeo final verificado indisponível.")
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE");m=self.editor(jid,source,db);r=next(x for x in self.records(jid,db) if x["platform"]=="youtube")
            if r["version"]!=req.version or m["version"]!=req.metadata_version:raise HTTPException(409,"Registro ou metadados alterados.")
            if r["status"] not in ("draft","scheduled","failed"):raise HTTPException(409,"Upload já enviado ou incerto; confira no YouTube Studio.")
            if db.execute("SELECT 1 FROM publication_records WHERE status='uploading'").fetchone():raise HTTPException(409,"Já existe envio em andamento.")
            snapshot={"metadata":m,"text":texts(m)["youtube"],"privacy":"private","made_for_kids":req.made_for_kids,"synthetic_media":req.synthetic_media}
            db.execute("INSERT OR REPLACE INTO publication_records VALUES(?,?,?,?,?,?,?,?,?,?,?)",(jid,"youtube",req.version+1,"uploading",r["scheduled_at"],"",r["notes"],json.dumps(snapshot,ensure_ascii=False),utc(),None,None))
            self.event(db,jid,"youtube","uploading",{"metadata_version":m["version"],"privacy":"private"})
        background.add_task(self.upload,jid,m,req)
        return self.item(jid)
    def upload(self,jid,m,req):
        vid=None;error=None
        try:vid=self.uploader.upload(self.paths(jid)[1],m,req);status="uploaded_private"
        except YouTubeUploadError as e:status="uncertain" if e.uncertain else "failed";error=str(e)
        except Exception:status="uncertain";error="Envio não confirmado; confira o YouTube Studio."
        with self.store.connect() as db:
            db.execute("UPDATE publication_records SET status=?,version=version+1,url=?,remote_id=?,error=?,updated_at=? WHERE job_id=? AND platform='youtube' AND status='uploading'",(status,"https://www.youtube.com/watch?v="+vid if vid else "",vid,error,utc(),jid))
            self.event(db,jid,"youtube",status,{"remote_id":vid,"error":error})

def publishing_router(service):
    r=APIRouter(prefix="/api/publishing")
    @r.get("")
    def library():return {"videos":service.library(),"youtube_configured":service.uploader.configured,"platforms":LINKS}
    @r.get("/{job_id}")
    def item(job_id:uuid.UUID):return service.item(str(job_id))
    @r.put("/{job_id}/metadata")
    def metadata(job_id:uuid.UUID,body:EditorialUpdate):return service.save_metadata(str(job_id),body)
    @r.put("/{job_id}/platform/{platform}")
    def record(job_id:uuid.UUID,platform:Platform,body:PublicationUpdate):return service.save_record(str(job_id),platform,body)
    @r.get("/{job_id}/history")
    def history(job_id:uuid.UUID):return service.history(str(job_id))
    @r.post("/{job_id}/cover/frame")
    def frame(job_id:uuid.UUID,body:CoverFrame):return service.cover_frame(str(job_id),body.seconds)
    @r.post("/{job_id}/cover/upload")
    async def upload_cover(job_id:uuid.UUID,request:Request):return await service.cover_upload(str(job_id),request)
    @r.get("/{job_id}/cover")
    def cover(job_id:uuid.UUID,download:bool=False):
        service.ready(str(job_id));p=service.cover_path(str(job_id))
        if not p.is_file():raise HTTPException(404,"Capa não encontrada.")
        return FileResponse(p,media_type="image/jpeg",filename="capa.jpg" if download else None,headers={"Cache-Control":"no-store"})
    @r.get("/{job_id}/package/{platform}")
    def package(job_id:uuid.UUID,platform:Platform):return service.package(str(job_id),platform)
    @r.post("/{job_id}/youtube/upload",status_code=202)
    def youtube(job_id:uuid.UUID,body:UploadRequest,background:BackgroundTasks):return service.begin_upload(str(job_id),body,background)
    return r

"""Local reusable character presets and immutable static 3D model assets."""
from __future__ import annotations
import asyncio,hashlib,json,math,os,shutil,struct,subprocess,tempfile,threading,uuid
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,HTTPException,Query,Request
from fastapi.responses import FileResponse
from pydantic import BaseModel,ConfigDict,Field
from .voice import utc

Kind=Literal["character","prop","environment"]
MAX_UPLOAD=64*1024*1024
MAX_CANONICAL=128*1024*1024
FORMATS={".glb",".fbx",".blend"}
BUILTINS=[
 ("blue-child","Criança · azul",{"shirt":"#3578B7"}),
 ("school-child","Estudante",{"shirt":"#E4B84A","clothing":"uniform","accessory":"backpack"}),
 ("green-child","Criança · verde",{"shirt":"#40976A","hairstyle":"curly"}),
 ("adult","Adulto · casual",{"body":"adult","clothing":"jacket","shirt":"#597CA8"}),
 ("caregiver","Mãe / cuidadora",{"body":"adult","hairstyle":"long","clothing":"dress","shirt":"#DB83A3"}),
 ("grandparent","Avô / avó",{"body":"adult","hair":"#B4B2B4","accessory":"glasses","clothing":"sweater","shirt":"#8E72B8"}),
 ("stylized-kid","Criança arredondada",{"style":"stylized","shirt":"#DF9250","hairstyle":"curly"}),
 ("stylized-adult","Adulto arredondado",{"style":"stylized","body":"adult","clothing":"jacket","hair":"#51352B"}),
 *[(f"fruit-{fruit}",label,{"style":"fruit","fruit":fruit,"shirt":"#5F9D75"}) for fruit,label in (("apple","Maçã"),("strawberry","Morango"),("banana","Banana"),("orange","Laranja"),("pear","Pera"))],
]
class Meta(BaseModel):
    model_config=ConfigDict(extra="forbid")
    name:str=Field(min_length=1,max_length=150)
    kind:Kind
    origin:str=Field(default="",max_length=300)
    tags:list[str]=Field(default_factory=list,max_length=20)
    active:bool=True

def check_glb(path):
    """Only embedded/self-contained GLB is accepted; reject external URI references."""
    with path.open("rb") as f:
        h=f.read(12)
        if len(h)!=12:raise ValueError("Invalid GLB")
        magic,version,length=struct.unpack("<4sII",h)
        if magic!=b"glTF" or version!=2 or length!=path.stat().st_size:raise ValueError("Invalid GLB")
        h=f.read(8)
        if len(h)!=8:raise ValueError("Invalid GLB")
        size,typ=struct.unpack("<I4s",h)
        if typ!=b"JSON" or size>16*1024*1024 or size+20>length:raise ValueError("Invalid GLB JSON")
        data=json.loads(f.read(size))
        for entry in [*data.get("buffers",[]),*data.get("images",[])]:
            if "uri" in entry and not str(entry["uri"]).startswith("data:"):raise ValueError("External references not allowed")

def hash_file(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

class VisualLibrary:
    def __init__(self,store):
        self.store=store;self.root=store.path.parent/"visual-library";self.root.mkdir(parents=True,exist_ok=True);self.lock=threading.Lock()
        with store.connect() as db:db.executescript("""CREATE TABLE IF NOT EXISTS visual_assets(id TEXT PRIMARY KEY,name TEXT NOT NULL,kind TEXT NOT NULL,origin TEXT NOT NULL,tags TEXT NOT NULL,active INTEGER NOT NULL,source_format TEXT NOT NULL,source_hash TEXT NOT NULL,sha256 TEXT NOT NULL,info TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS visual_presets(id TEXT PRIMARY KEY,name TEXT NOT NULL,profile TEXT NOT NULL,active INTEGER NOT NULL,created_at TEXT NOT NULL);""")
    def path(self,aid):
        return self.root/(str(uuid.UUID(aid))+".glb")
    def thumbnail(self,aid):return self.root/(str(uuid.UUID(aid))+".png")
    def view(self,r):
        r=dict(r);r["active"]=bool(r["active"]);r["tags"]=json.loads(r["tags"]);r["info"]=json.loads(r["info"]);r["available"]=self.path(r["id"]).is_file();r["thumbnail"]=self.thumbnail(r["id"]).is_file();return r
    def models(self):
        with self.store.connect() as db:return [self.view(r) for r in db.execute("SELECT * FROM visual_assets ORDER BY kind,name,id")]
    def model(self,aid,kind=None):
        with self.store.connect() as db:r=db.execute("SELECT * FROM visual_assets WHERE id=?",(str(aid),)).fetchone()
        if not r:raise HTTPException(404,"Modelo não encontrado.")
        if kind and r["kind"]!=kind:raise HTTPException(400,"Tipo de modelo incompatível.")
        row=self.view(r)
        if not row["available"]:raise HTTPException(409,"Arquivo do modelo ausente.")
        return row
    def presets(self):
        from .visual import Profile
        standard=[{"id":key,"name":name,"profile":Profile.model_validate(profile).model_dump(mode="json"),"active":True,"builtin":True} for key,name,profile in BUILTINS]
        with self.store.connect() as db:
            custom=[{"id":r["id"],"name":r["name"],"profile":json.loads(r["profile"]),"active":bool(r["active"]),"builtin":False} for r in db.execute("SELECT * FROM visual_presets ORDER BY name,id")]
        return standard+custom
    def save_preset(self,name,profile):
        from .visual import Profile
        p=Profile.model_validate(profile)
        if p.style=="imported":self.model(p.model_id,"character")
        aid=str(uuid.uuid4())
        with self.store.connect() as db:db.execute("INSERT INTO visual_presets VALUES(?,?,?,?,?)",(aid,name,p.model_dump_json(),1,utc()))
        return next(x for x in self.presets() if x["id"]==aid)
    def archive_preset(self,aid):
        with self.store.connect() as db:
            if not db.execute("UPDATE visual_presets SET active=0 WHERE id=?",(aid,)).rowcount:raise HTTPException(404,"Preset não encontrado.")
        return {"id":aid,"active":False}
    def update(self,aid,meta):
        r=self.model(aid)
        if r["kind"]!=meta.kind:raise HTTPException(400,"O tipo de um modelo importado é imutável.")
        with self.store.connect() as db:db.execute("UPDATE visual_assets SET name=?,origin=?,tags=?,active=? WHERE id=?",(meta.name,meta.origin,json.dumps(meta.tags,ensure_ascii=False),int(meta.active),aid))
        return self.model(aid)
    def convert(self,src,stage,meta):
        sha=hash_file(src);suffix=src.suffix
        # One import process at a time; bytes, not filenames, determine duplicates.
        with self.lock:
            with self.store.connect() as db:
                r=db.execute("SELECT * FROM visual_assets WHERE kind=? AND source_hash=?",(meta.kind,sha)).fetchone()
                if r and self.path(r["id"]).is_file():return {**self.view(r),"duplicate":True}
            if suffix==".glb":
                try:check_glb(src)
                except Exception:raise HTTPException(400,"GLB inválido ou com referências externas.")
            try:
                result=subprocess.run([shutil.which("blender"),"-b","--factory-startup","--disable-autoexec","-t","4","--python-exit-code","1","--python",str(Path(__file__).with_name("model_import.py")),"--",str(src),str(stage)],cwd=stage,capture_output=True,timeout=180)
                dest=stage/"model.glb";info=json.loads((stage/"info.json").read_text())
                if result.returncode or not dest.is_file() or dest.stat().st_size>MAX_CANONICAL:raise ValueError()
                check_glb(dest)
                if not all(math.isfinite(d) and d>=0 for d in info["dimensions"]):raise ValueError()
            except Exception:raise HTTPException(400,"Modelo não pôde ser convertido. Use geometria local, sem bibliotecas vinculadas, até 200 meshes e 300 mil vértices.")
            aid=str(uuid.uuid4());digest=hash_file(dest)
            try:
                dest.replace(self.path(aid));thumb=stage/"preview.png"
                if thumb.is_file():thumb.replace(self.thumbnail(aid))
                with self.store.connect() as db:db.execute("INSERT INTO visual_assets VALUES(?,?,?,?,?,?,?,?,?,?,?)",(aid,meta.name,meta.kind,meta.origin,json.dumps(meta.tags,ensure_ascii=False),int(meta.active),suffix[1:],sha,digest,json.dumps(info),utc()))
            except Exception:
                self.path(aid).unlink(missing_ok=True);self.thumbnail(aid).unlink(missing_ok=True);raise
            return {**self.model(aid),"duplicate":False}
    async def upload(self,request,filename,meta):
        suffix=Path(filename.replace("\\","/")).suffix.lower()
        if suffix not in FORMATS:raise HTTPException(400,"Use GLB, FBX ou BLEND.")
        if not shutil.which("blender"):raise HTTPException(503,"Instale Blender e configure o PATH.")
        with tempfile.TemporaryDirectory(prefix=".model-",dir=self.root) as tmp:
            stage=Path(tmp).resolve();src=stage/("input"+suffix);size=0
            with src.open("wb") as out:
                async for chunk in request.stream():
                    size+=len(chunk)
                    if size>MAX_UPLOAD:raise HTTPException(413,"Limite de 64 MiB por modelo.")
                    out.write(chunk)
            if not size:raise HTTPException(400,"Arquivo vazio.")
            return await asyncio.to_thread(self.convert,src,stage,meta)
    def references(self,profiles,directions,strict=False):
        refs={}
        def add(aid,kind):
            if aid is None:return
            aid=str(aid)
            if aid in refs and refs[aid]["kind"]!=kind:raise HTTPException(400,"Referência 3D incompatível.")
            try:
                a=self.model(aid,kind);refs[aid]={"id":aid,"kind":kind,"sha256":a["sha256"],"available":True}
            except HTTPException:
                if strict:raise
                refs[aid]={"id":aid,"kind":kind,"sha256":None,"available":False}
        for p in profiles:
            if p.style=="imported":add(p.model_id,"character")
        for d in directions:
            add(d.environment_model_id,"environment")
            for p in d.custom_props:add(p.asset_id,"prop")
        return refs
    def snapshot(self,refs,root):
        if not refs:return
        dest=root/"models";dest.mkdir()
        for aid,r in refs.items():
            src=self.path(aid)
            if not src.is_file() or hash_file(src)!=r["sha256"]:raise HTTPException(409,"Modelo alterado ou ausente. Recarregue a biblioteca.")
            shutil.copyfile(src,dest/(aid+".glb"))

def library_router(service):
    from .visual import Profile
    # Globals for postponed annotation are unsuitable for nested Pydantic types;
    # use a module-level model with dict profile and validate explicitly.
    r=APIRouter(prefix="/api/visual/library")
    @r.get("")
    def catalog():return {"models":service.models(),"presets":service.presets()}
    @r.post("/models",status_code=201)
    async def upload(request:Request,filename:str=Query(min_length=1,max_length=180),name:str=Query(min_length=1,max_length=150),kind:Kind="prop",origin:str=Query("",max_length=300)):
        return await service.upload(request,filename,Meta(name=name,kind=kind,origin=origin))
    @r.put("/models/{aid}")
    def update(aid:uuid.UUID,body:Meta):return service.update(str(aid),body)
    @r.get("/models/{aid}/preview")
    def preview(aid:uuid.UUID):
        service.model(str(aid));p=service.thumbnail(str(aid))
        if not p.is_file():raise HTTPException(404,"Prévia indisponível.")
        return FileResponse(p,media_type="image/png")
    @r.post("/presets",status_code=201)
    def preset(body:PresetInput):
        try:p=Profile.model_validate(body.profile)
        except ValueError:raise HTTPException(400,"Perfil visual inválido.")
        return service.save_preset(body.name,p)
    @r.post("/presets/{aid}/archive")
    def archive(aid:uuid.UUID):return service.archive_preset(str(aid))
    return r

class PresetInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    name:str=Field(min_length=1,max_length=150)
    profile:dict

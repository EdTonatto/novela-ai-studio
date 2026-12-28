"""Bounded, transactional sound-pack import/export. Never extracts arbitrary ZIP paths."""
from __future__ import annotations

import asyncio
import json
import re
import stat
import shutil
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import ValidationError
from starlette.background import BackgroundTask

from .sound import Metadata

MAX_ZIP=512*1024*1024
MAX_EXPANDED=2*1024*1024*1024
MAX_ASSETS=500
MAX_MANIFEST=2*1024*1024
MAX_WAV=116*1024*1024 # ten minutes of canonical stereo PCM16 at 48 kHz

def fail(message,status=400):
    raise HTTPException(status,message)

def safe_name(name):
    p=PurePosixPath(name)
    return bool(name and not p.is_absolute() and not any(x in ("",".","..") for x in name.rstrip("/").split("/")) and not any(c in name for c in ("\\",":","\x00")))

def validate_archive(z):
    infos=z.infolist()
    if len(infos)>MAX_ASSETS+100:fail("Pacote com entradas demais.")
    if len({i.filename.casefold() for i in infos})!=len(infos):fail("Nomes duplicados no ZIP.")
    for i in infos:
        if not safe_name(i.filename) or stat.S_ISLNK(i.external_attr>>16) or i.flag_bits&1:fail("Entrada insegura ou criptografada no ZIP.")
        if i.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):fail("Compressão ZIP não suportada.")
    if sum(i.file_size for i in infos)>MAX_EXPANDED:fail("Pacote descompactado excede 2 GB.",413)
    try:
        info=z.getinfo("manifest.json")
        if info.file_size>MAX_MANIFEST:fail("Manifesto grande demais.",413)
        manifest=json.loads(z.read(info))
    except (KeyError,ValueError,UnicodeError):fail("Manifesto JSON ausente ou inválido.")
    if not isinstance(manifest,dict) or manifest.get("format")!="novela-sound-pack" or manifest.get("version")!=1:fail("Formato de pacote não suportado.")
    assets=manifest.get("assets")
    if not isinstance(assets,list) or not 1<=len(assets)<=MAX_ASSETS:fail("Pacote deve conter de 1 a 500 áudios.")
    return assets

def read_entries(service,z):
    from .assembly import FORMATS,MAX_UPLOAD
    rows=validate_archive(z);seen=set()
    for row in rows:
        if not isinstance(row,dict):fail("Entrada de áudio inválida.")
        path=row.get("path");sha=row.get("sha256")
        if not isinstance(path,str) or not safe_name(path) or path.casefold() in seen:fail("Caminho de áudio inválido ou duplicado.")
        seen.add(path.casefold())
        if not isinstance(sha,str) or not re.fullmatch(r"[0-9a-f]{64}",sha):fail("Checksum SHA-256 ausente ou inválido.")
        suffix=Path(path).suffix.lower()
        if suffix not in FORMATS:fail("Formato de áudio não suportado no pacote.")
        try:i=z.getinfo(path)
        except KeyError:fail("Arquivo listado no manifesto não encontrado.")
        limit=MAX_WAV if suffix==".wav" else MAX_UPLOAD
        if i.is_dir() or not 0<i.file_size<=limit:fail("Áudio vazio ou acima do limite.",413)
        try:m=Metadata.model_validate({k:v for k,v in row.items() if k in Metadata.model_fields})
        except ValidationError:fail("Metadados de áudio inválidos no manifesto.")
        service.validate_meta(m)
        yield i,m,sha,suffix

def process(service,path,stage):
    staged=[];created=[];total=0
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):fail("Instale FFmpeg e FFprobe.",503)
    try:
        with zipfile.ZipFile(path) as z:
            entries=list(read_entries(service,z))
            for index,(i,m,sha,suffix) in enumerate(entries):
                src=stage/(str(index)+suffix);dest=stage/(str(index)+".decoded.wav")
                with z.open(i) as inp,src.open("wb") as out:
                    remaining=i.file_size
                    while remaining:
                        b=inp.read(min(1024*1024,remaining))
                        if not b:fail("Arquivo ZIP truncado.")
                        out.write(b);remaining-=len(b)
                    if inp.read(1):fail("Tamanho de arquivo ZIP incompatível.")
                if service.hash_file(src)!=sha:fail("Checksum incompatível: "+m.name)
                # Existing source files can be skipped without another expensive conversion.
                with service.store.connect() as db:existing=service.find_duplicate(db,m,sha,sha)
                if existing:staged.append((m,sha,None,None,None));src.unlink();continue
                try:duration=service.assembly.convert_asset(src,dest,suffix)
                except Exception:fail("Áudio inválido ou superior a 10 minutos: "+m.name)
                src.unlink()
                total+=dest.stat().st_size
                if total>MAX_EXPANDED:fail("Áudio decodificado excede 2 GB.",413)
                staged.append((m,sha,dest,duration,service.hash_file(dest)))
        inserted=[];duplicates=[]
        with service.library_lock,service.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for m,sha,dest,duration,canonical in staged:
                existing=service.find_duplicate(db,m,canonical or sha,sha)
                if existing:duplicates.append({"id":existing,"name":m.name});continue
                if dest is None:fail("Biblioteca alterada durante importação; importe novamente.",409)
                aid=str(uuid.uuid4());target=service.path(aid)
                dest.replace(target);created.append(target)
                service.insert_asset(db,aid,m,duration,canonical,sha);inserted.append({"id":aid,"name":m.name})
        return {"total":len(staged),"imported":len(inserted),"duplicates":len(duplicates),"assets":inserted,"skipped":duplicates}
    except HTTPException:
        for p in created:p.unlink(missing_ok=True)
        raise
    except (zipfile.BadZipFile,RuntimeError,ValueError,NotImplementedError):
        for p in created:p.unlink(missing_ok=True)
        fail("ZIP corrompido ou incompatível.")
    except Exception:
        for p in created:p.unlink(missing_ok=True)
        raise

async def import_pack(service,request):
    # Stage on library disk, making final moves atomic on Windows and Linux.
    with tempfile.TemporaryDirectory(prefix=".sound-import-",dir=service.root) as temp:
        stage=Path(temp);path=stage/"package.zip";size=0
        with path.open("wb") as out:
            async for b in request.stream():
                size+=len(b)
                if size>MAX_ZIP:fail("ZIP acima de 512 MB.",413)
                out.write(b)
        if not size:fail("ZIP vazio.")
        return await asyncio.to_thread(process,service,path,stage)

def export_pack(service):
    rows=service.library()
    if not rows:fail("Biblioteca vazia.")
    if len(rows)>MAX_ASSETS:fail("Backup limitado a 500 áudios.",413)
    paths=[service.path(a["id"]) for a in rows]
    if not all(p.is_file() for p in paths):fail("Há áudio ausente; restaure os arquivos antes do backup.",409)
    if sum(p.stat().st_size for p in paths)>MAX_EXPANDED:fail("Biblioteca excede o limite de 2 GB descompactados.",413)
    tmp=tempfile.NamedTemporaryFile(prefix="novela-library-",suffix=".zip",dir=service.root,delete=False)
    tmp.close();path=Path(tmp.name)
    try:
        with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
            assets=[]
            for a,p in zip(rows,paths):
                name=f"{a['kind']}/{a['category']}/{a['id']}.wav"
                z.write(p,name)
                assets.append({**{k:a[k] for k in Metadata.model_fields},"path":name,"sha256":service.hash_file(p),"duration":a["duration"]})
            z.writestr("manifest.json",json.dumps({"format":"novela-sound-pack","version":1,"name":"Novela AI Library Backup","assets":assets},ensure_ascii=False,indent=2))
        if path.stat().st_size>MAX_ZIP:fail("Backup excede 512 MB compactados.",413)
        return FileResponse(path,media_type="application/zip",filename="Novela_AI_Sound_Library_Backup.zip",background=BackgroundTask(path.unlink,missing_ok=True))
    except Exception:
        path.unlink(missing_ok=True);raise

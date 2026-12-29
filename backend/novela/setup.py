"""Desktop first-run configuration; credentials are never returned by the API."""
import base64
import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

SECRET_KEYS={"heygen":"HEYGEN_API_KEY","worker":"NOVELA_WORKER_TOKEN","youtube":"NOVELA_YOUTUBE_ACCESS_TOKEN"}
TOOL_NAMES=("blender","ffmpeg","ffprobe")
class SetupUpdate(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    blender_dir:str|None=Field(default=None,max_length=1000)
    ffmpeg_dir:str|None=Field(default=None,max_length=1000)
    remote_url:str|None=Field(default=None,max_length=500)
    heygen:str|None=Field(default=None,max_length=4096)
    worker:str|None=Field(default=None,max_length=4096)
    youtube:str|None=Field(default=None,max_length=8192)

def dpapi(value:bytes,protect:bool)->bytes:
    if os.name!="nt":raise RuntimeError("DPAPI disponível somente no Windows.")
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_=[("cbData",wintypes.DWORD),("pbData",ctypes.POINTER(ctypes.c_ubyte))]
    raw=ctypes.create_string_buffer(value);src=Blob(len(value),ctypes.cast(raw,ctypes.POINTER(ctypes.c_ubyte)));dest=Blob()
    crypt=ctypes.WinDLL("crypt32",use_last_error=True);kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    func=crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    func.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    func.restype=wintypes.BOOL
    if not func(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dest)):raise OSError("Não foi possível acessar a proteção de credenciais do Windows.")
    try:return ctypes.string_at(dest.pbData,dest.cbData)
    finally:kernel.LocalFree(ctypes.cast(dest.pbData,ctypes.c_void_p))

def exe(name):return name+(".exe" if os.name=="nt" else "")
def check_directory(path,names):
    if not path:return ""
    p=Path(path).expanduser()
    if not p.is_absolute() or not p.is_dir() or any(not (p/exe(n)).is_file() for n in names):raise ValueError("Escolha uma pasta absoluta que contenha "+", ".join(exe(n) for n in names)+".")
    return str(p.resolve())
def url_ok(url):
    if not url:return True
    try:
        u=urlsplit(url);port=u.port
        return bool(u.hostname and not u.username and not u.password and not u.query and not u.fragment and u.path in ("","/") and (u.scheme=="https" or (u.scheme=="http" and u.hostname in ("localhost","127.0.0.1"))))
    except ValueError:return False

def hardware():
    result={"os":platform.system(),"architecture":platform.machine(),"cpu":platform.processor() or platform.machine(),"logical_cores":os.cpu_count(),"ram_gb":None,"gpu":[]}
    if os.name=="nt":
        try:
            # Fixed command only; no user input, secrets or child code.
            ps=Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
            cmd="[pscustomobject]@{ram=(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory;cpu=(Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name);gpu=@(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name)} | ConvertTo-Json -Compress"
            proc=subprocess.run([str(ps),"-NoProfile","-NonInteractive","-Command",cmd],capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=8,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),check=True)
            data=json.loads(proc.stdout);result["ram_gb"]=round(int(data["ram"])/1024**3,1);result["cpu"]=data.get("cpu") or result["cpu"];result["gpu"]=data.get("gpu") or []
        except (OSError,subprocess.SubprocessError,ValueError,KeyError):pass
    else:
        try:result["ram_gb"]=round(os.sysconf("SC_PHYS_PAGES")*os.sysconf("SC_PAGE_SIZE")/1024**3,1)
        except (ValueError,OSError,AttributeError):pass
    return result

class Setup:
    def __init__(self,root,managed):
        self.root=Path(root);self.path=self.root/"desktop-settings.json";self.managed=managed;self.base_path=os.environ.get("PATH","");self.lock=threading.RLock()
        self.data={"blender_dir":"","ffmpeg_dir":"","remote_url":"","secrets":{}}
        self.warning=None
        if managed and self.path.exists():
            try:
                d=json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(d,dict):raise ValueError()
                self.data.update({k:d[k] for k in self.data if k in d})
            except (OSError,ValueError):self.warning="Configuração local ilegível; salve novamente."
        if managed:self.apply()
    def discover(self):
        dirs=[]
        if os.name=="nt":
            for env in ("ProgramFiles","ProgramFiles(x86)"):
                base=Path(os.environ.get(env,"C:/Program Files"))/"Blender Foundation"
                dirs.extend(str(p) for p in sorted(base.glob("Blender*"),reverse=True) if (p/"blender.exe").is_file())
            local=os.environ.get("LOCALAPPDATA")
            if local:dirs.append(str(Path(local)/"Microsoft"/"WinGet"/"Links"))
            dirs.extend([r"C:\ffmpeg\bin",r"C:\Program Files\ffmpeg\bin"])
        return [d for d in dirs if Path(d).is_dir()]
    def apply(self):
        # Only the selected tool directories are prepended, no arbitrary command strings.
        dirs=[]
        for k,names in (("blender_dir",["blender"]),("ffmpeg_dir",["ffmpeg","ffprobe"])):
            try:
                val=check_directory(self.data.get(k,""),names)
                if val:dirs.append(val)
            except (ValueError,TypeError):self.warning="Uma pasta de ferramentas salva não está mais disponível."
        os.environ["PATH"]=os.pathsep.join([*dirs,*self.discover(),self.base_path])
        if self.data.get("remote_url") and url_ok(self.data["remote_url"]):os.environ["NOVELA_REMOTE_URL"]=self.data["remote_url"]
        for field,key in SECRET_KEYS.items():
            encrypted=self.data.get("secrets",{}).get(field)
            if encrypted:
                try:os.environ[key]=dpapi(base64.b64decode(encrypted,validate=True),False).decode("utf8")
                except (OSError,RuntimeError,ValueError,UnicodeError):self.warning="Uma credencial protegida não pôde ser lida. Informe-a novamente."
    def state(self,details=False):
        with self.lock:
            found={k:shutil.which(k) for k in TOOL_NAMES}
            from .web_render import browser_path
            result={"web_browser":browser_path(),"managed":self.managed,"secure_storage":self.managed and os.name=="nt","data_dir":str(self.root),"blender_dir":self.data.get("blender_dir",""),"ffmpeg_dir":self.data.get("ffmpeg_dir",""),"remote_url":os.environ.get("NOVELA_REMOTE_URL",""),"configured":{f:bool(os.environ.get(k)) for f,k in SECRET_KEYS.items()},"tools":found,"warning":self.warning}
        if details:
            result["hardware"]=hardware();result["recommended_quality"]="draft"
            checks={}
            for name,p in found.items():
                if not p:checks[name]={"ok":False,"version":""};continue
                try:
                    cp=subprocess.run([p,"--version" if name=="blender" else "-version"],capture_output=True,text=True,encoding="utf8",errors="replace",timeout=10,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),check=True)
                    checks[name]={"ok":True,"version":cp.stdout.splitlines()[0][:200] if cp.stdout else ""}
                except (OSError,subprocess.SubprocessError):checks[name]={"ok":False,"version":""}
            result["checks"]=checks
            result["ffmpeg_features"]={}
            if found["ffmpeg"] and checks["ffmpeg"]["ok"]:
                try:
                    answers={}
                    for flag in ("-encoders","-filters"):
                        answers[flag]=subprocess.run([found["ffmpeg"],"-hide_banner",flag],capture_output=True,text=True,timeout=10,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),check=True).stdout
                    result["ffmpeg_features"]={k:k in answers["-encoders"] for k in ("libx264","aac")}|{k:k in answers["-filters"] for k in ("ass","sidechaincompress","alimiter")}
                except (OSError,subprocess.SubprocessError):pass
        return result
    def save(self,req):
        if not self.managed:raise HTTPException(403,"Configuração persistente disponível no aplicativo desktop. Em desenvolvimento, use variáveis de ambiente.")
        with self.lock:
            data=json.loads(json.dumps(self.data))
            try:
                for k,names in (("blender_dir",["blender"]),("ffmpeg_dir",["ffmpeg","ffprobe"])):
                    value=getattr(req,k)
                    if value is not None:data[k]=check_directory(value,names)
                if req.remote_url is not None:
                    if not url_ok(req.remote_url):raise ValueError("URL MCP deve ser HTTPS (ou localhost HTTP), sem caminho, credenciais ou parâmetros.")
                    data["remote_url"]=req.remote_url.rstrip("/")
                for field,key in SECRET_KEYS.items():
                    value=getattr(req,field)
                    if value is None:continue
                    if value:
                        if os.name!="nt":raise ValueError("Armazenamento protegido de credenciais exige Windows.")
                        data["secrets"][field]=base64.b64encode(dpapi(value.encode("utf8"),True)).decode("ascii")
                    else:data["secrets"].pop(field,None)
                self.root.mkdir(parents=True,exist_ok=True)
                temp=self.path.with_suffix(".tmp");temp.write_text(json.dumps(data,ensure_ascii=False),encoding="utf8");temp.replace(self.path)
            except ValueError as e:raise HTTPException(422,str(e))
            except (OSError,RuntimeError):raise HTTPException(500,"Não foi possível salvar configuração protegida.")
            self.data=data
            if req.remote_url is not None:os.environ["NOVELA_REMOTE_URL"]=data["remote_url"]
            for field,key in SECRET_KEYS.items():
                value=getattr(req,field)
                if value is not None:
                    if value:os.environ[key]=value
                    else:os.environ.pop(key,None)
            self.apply()
        return self.state()

def setup_router(service):
    r=APIRouter(prefix="/api/setup")
    @r.get("")
    def state(details:bool=False):return service.state(details)
    @r.put("")
    def save(req:SetupUpdate):return service.save(req)
    return r

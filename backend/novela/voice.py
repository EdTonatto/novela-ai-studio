"""Local voice orchestration. No paid calls happen until a quote is confirmed."""
from __future__ import annotations
import asyncio, hashlib, io, json, math, os, re, time, uuid, wave
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import quote, urlsplit
import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from .models import Story, Line
from .store import Store, utc

MODELS={"turbo":"heygen-voice-1-turbo","instant":"heygen-voice-1"}
# Direction presets are editorial defaults, not proprietary emotion parameters.
EMOTION={
    "neutral":(.65,1.0,1.0),"curious":(.9,1.08,1.25),"happy":(.95,1.07,1.3),
    "joy":(.95,1.07,1.3),"excited":(1.,1.12,1.4),"hopeful":(.85,1.,1.15),
    "sad":(.5,.92,.85),"sadness":(.5,.92,.85),"worried":(.8,.96,1.15),
    "fear":(.85,1.02,1.25),"determined":(.85,1.03,1.1),"surprised":(1.,1.05,1.4),
    "relieved":(.7,.96,1.1),"tender":(.5,.94,.9),"angry":(.95,1.05,1.25),
    "humor":(.9,1.07,1.25),"desperate":(1.,1.04,1.4),
}
STAGE_EMOTION={"rule":"curious","example":"humor","problem":"worried","attempt":"determined","twist":"surprised","ending":"relieved"}
Model=Literal["turbo","instant"]

class VoiceProfile(BaseModel):
    model_config=ConfigDict(extra="forbid")
    voice_id:str=Field(min_length=1,max_length=150,pattern=r"^[A-Za-z0-9_-]+$")
    name:str=Field(min_length=1,max_length=150)
    mode:Literal["instant","professional"]="instant"
    preferred_model:Model="instant"
    speed:float=Field(default=1,ge=.75,le=1.25)
    pitch_shift:float=Field(default=0,ge=-4,le=4)
    expressiveness:float=Field(default=.85,ge=0,le=1)
    auto_direction:bool=True

class QuoteRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    revision:int=Field(ge=1)
    line_keys:list[str]|None=Field(default=None,max_length=300)
    model:Literal["auto","turbo","instant","both"]="auto"
    regenerate:bool=False

class ConfirmRequest(BaseModel):
    quote_id:str
    confirm_paid:Literal[True]
    accept_unestimated:bool=False

class ProviderError(Exception):
    def __init__(self,message,uncertain=False):
        super().__init__(message);self.uncertain=uncertain

class EstimateUnavailable(ProviderError):
    """A valid request whose cost HeyGen cannot quote in advance."""

class VoiceProvider(Protocol):
    @property
    def configured(self)->bool: ...
    async def voices(self,kind:str,language:str,search:str,token:str|None): ...
    async def voice(self,voice_id:str): ...
    async def estimate(self,payload:dict): ...
    async def synthesize(self,payload:dict): ...

class HeyGenProvider:
    base="https://api.heygen.com"
    @property
    def configured(self): return bool(os.getenv("HEYGEN_API_KEY","").strip())
    async def _request(self,method,path,**kwargs):
        if not self.configured: raise ProviderError("Configure HEYGEN_API_KEY no backend local.")
        try:
            async with httpx.AsyncClient(timeout=180,follow_redirects=False,headers={"X-Api-Key":os.environ["HEYGEN_API_KEY"].strip()}) as client:
                response=await client.request(method,self.base+path,**kwargs)
        except httpx.RequestError:
            raise ProviderError("Falha de comunicação com HeyGen. Confira o histórico de uso antes de repetir.",path.endswith("/tts"))
        if response.status_code>=300:
            # Keep diagnostics bounded; never forward arbitrary provider error text (may echo inputs).
            try:
                detail=response.json().get("error",{})
                if not isinstance(detail,dict):detail={}
            except (ValueError,AttributeError):detail={}
            def safe_id(value):
                return value if isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}",value) else ""
            code=safe_id(detail.get("code"))
            param=safe_id(detail.get("param"))
            request_id=safe_id(response.headers.get("X-HeyGen-Request-Id") or detail.get("request_id"))
            operation="estimativa" if path.endswith("/estimate") else "síntese" if path.endswith("/tts") else "catálogo de vozes"
            hints={400:"Parâmetros ou voz incompatíveis",401:"Chave HeyGen inválida",402:"Saldo insuficiente",403:"Permissão insuficiente",422:"Requisição não processável",429:"Limite de requisições"}
            diagnostic="; ".join(v for v in (f"código: {code}" if code else "",f"campo: {param}" if param else "",f"request ID: {request_id}" if request_id else "") if v)
            suffix=f" ({diagnostic})" if diagnostic else ""
            if path.endswith("/estimate") and response.status_code==422 and code=="not_estimable":
                raise EstimateUnavailable("HeyGen não informa preço antecipado para esta conta"+suffix+".")
            raise ProviderError(f"HeyGen HTTP {response.status_code} na {operation}: {hints.get(response.status_code,'serviço indisponível' if response.status_code>=500 else 'requisição recusada')}{suffix}.",path.endswith("/tts") and response.status_code>=500)
        try: return response.json(),response.headers.get("X-Request-Id")
        except ValueError: raise ProviderError("Resposta inválida do HeyGen.",path.endswith("/tts"))
    async def voices(self,kind,language,search,token):
        params={"type":kind,"limit":50}
        if kind=="public":
            if language:params["language"]=language
            if search:params["query"]=search
        if token:params["token"]=token
        data,_=await self._request("GET","/v3/models/audio/voices",params=params)
        return {"voices":[self.clean_voice(v) for v in data.get("data",[])],"next_token":data.get("next_token")}
    @staticmethod
    def clean_voice(v):
        return {k:v.get(k) for k in ("voice_id","name","mode","status","language","locale","gender","tags","preview_audio_url")}
    async def voice(self,voice_id):
        data,_=await self._request("GET","/v3/models/audio/voices/"+quote(voice_id,safe=""))
        return self.clean_voice(data["data"])
    async def estimate(self,payload):
        data,_=await self._request("POST","/v3/pricing/estimate",json={"type":"POST /v3/models/audio/tts","body":payload})
        try:
            cost=float(data["data"]["estimated_cost"]);unit=data["data"]["cost_unit"]
            if not math.isfinite(cost) or cost<0 or unit not in ("api_credit","usd","plan_credit"):raise ValueError()
            return {"amount":cost,"unit":unit}
        except (KeyError,TypeError,ValueError):raise ProviderError("O HeyGen não forneceu uma estimativa válida.")
    async def synthesize(self,payload):
        data,request_id=await self._request("POST","/v3/models/audio/tts",json=payload)
        try:
            data=data["data"];url=data["audio_url"];parsed=urlsplit(url)
            if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password:raise ValueError()
            # The URL is supplied by HeyGen, never by the story or browser. Do not forward API credentials.
            async with httpx.AsyncClient(timeout=90,follow_redirects=False) as client:
                async with client.stream("GET",url) as response:
                    response.raise_for_status()
                    audio=bytearray()
                    async for chunk in response.aiter_bytes():
                        audio.extend(chunk)
                        if len(audio)>64*1024*1024:raise ValueError("Audio too large")
            return bytes(audio),data,request_id
        except (KeyError,TypeError,ValueError,httpx.HTTPError):
            raise ProviderError("HeyGen respondeu à síntese, mas o WAV não pôde ser baixado. Não repita sem conferir o uso.",True)

def canonical(data):return json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def fingerprint(data):return hashlib.sha256(canonical(data).encode()).hexdigest()
def actual_duration(audio):
    with wave.open(io.BytesIO(audio),"rb") as f:
        if not f.getframerate() or not f.getnframes():raise ValueError("WAV vazio")
        n=f.getnframes()
        if len(f.readframes(n))!=n*f.getnchannels()*f.getsampwidth():raise ValueError("WAV truncado")
        return n/f.getframerate()

def timings(items,duration):
    if not isinstance(items,list):return []
    out=[]
    for item in items:
        try:
            a=float(item["start_time"]);b=float(item["end_time"]);text=item["text"]
            if isinstance(text,str) and math.isfinite(a) and math.isfinite(b) and 0<=a<=duration and a<=b<=duration+.25:
                out.append({"text":text,"start":a,"end":min(b,duration)})
        except (KeyError,ValueError,TypeError):continue
    return out

def payload_for(story:Story,scene,line:Line,profile:VoiceProfile,model:Model):
    if profile.mode=="professional" and model=="turbo":raise ValueError("Voz profissional não aceita Turbo.")
    lang=story.language.split("-")[0].lower()
    # Never send arbitrary acting notes or markup from an imported story as text.
    if not line.text.strip():raise ValueError("Fala vazia.")
    if re.search(r"\[[^\]]*\]|<[^>]*>",line.text):raise ValueError("Remova marcações de atuação do texto falado; use emotion/acting_note.")
    emotion=line.emotion.lower().strip()
    if emotion=="neutral":emotion=STAGE_EMOTION.get(scene.stage,emotion)
    boost,tempo,variance=EMOTION.get(emotion,EMOTION["neutral"])
    p= {"voice_id":profile.voice_id,"model":MODELS[model],"language":lang,"text":line.text,
        "with_timestamps":True,"speed":round(max(.75,min(1.25,profile.speed*({"slow":.9,"normal":1,"fast":1.1}[line.pace])*(tempo if profile.auto_direction else 1))),3),
        "pitch_shift":profile.pitch_shift,"pitch_variance":variance if profile.auto_direction else 1.0,"seed":int(fingerprint([profile.voice_id,line.text])[:8],16)}
    if profile.mode!="professional":p["expressiveness_boost"]=round(min(1,profile.expressiveness*boost/.85),3) if profile.auto_direction else profile.expressiveness
    return p

class VoiceService:
    def __init__(self,store:Store,provider:VoiceProvider|None=None):
        self.store=store;self.provider=provider or HeyGenProvider();self.root=store.path.parent/"voices";self.root.mkdir(parents=True,exist_ok=True)
        self.lock=asyncio.Lock()
        with store.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS voice_profiles(project_id TEXT,character_id TEXT,profile TEXT NOT NULL,PRIMARY KEY(project_id,character_id));
            CREATE TABLE IF NOT EXISTS voice_clips(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,line_key TEXT NOT NULL,signature TEXT NOT NULL,model TEXT NOT NULL,payload TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL,duration REAL,word_times TEXT,character_times TEXT,request_id TEXT,error TEXT,cost REAL,cost_unit TEXT);
            CREATE INDEX IF NOT EXISTS voice_clips_lookup ON voice_clips(project_id,signature,created_at);
            CREATE TABLE IF NOT EXISTS voice_quotes(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,revision INTEGER NOT NULL,expires REAL NOT NULL,items TEXT NOT NULL,consumed INTEGER NOT NULL DEFAULT 0);
            """)
            db.execute("UPDATE voice_clips SET status='uncertain',error='Processo interrompido; confira cobrança antes de tentar novamente.' WHERE status='generating'")
    def project(self,id):
        project=self.store.get(id)
        if not project:raise HTTPException(404,"Projeto não encontrado")
        return project,Story.model_validate(project["story"])
    def profiles(self,id):
        with self.store.connect() as db:return {r["character_id"]:VoiceProfile.model_validate_json(r["profile"]) for r in db.execute("SELECT * FROM voice_profiles WHERE project_id=?",(id,))}
    async def save_profile(self,id,character,profile):
        _,story=self.project(id)
        if character not in {c.id for c in story.characters}:raise HTTPException(404,"Personagem não encontrado")
        v=await self.provider.voice(profile.voice_id)
        if v.get("status")!="ACTIVE" or v.get("mode") not in ("instant","professional"):raise HTTPException(400,"A voz precisa estar ativa e suportada.")
        profile=profile.model_copy(update={"name":v.get("name") or profile.name,"mode":v["mode"]})
        if profile.mode=="professional" and profile.preferred_model=="turbo":raise HTTPException(400,"Voz profissional incompatível com Turbo.")
        with self.store.connect() as db:db.execute("INSERT INTO voice_profiles VALUES(?,?,?) ON CONFLICT(project_id,character_id) DO UPDATE SET profile=excluded.profile",(id,character,profile.model_dump_json()))
        return profile
    async def auto_cast(self,id,revision):
        """Use the provider's real public catalogue; never synthesize or override manual profiles."""
        async with self.lock:
            project,story=self.project(id)
            if project["revision"]!=revision:raise HTTPException(409,"Roteiro alterado.")
            if not story.creative:raise HTTPException(400,"Solicite a direção criativa ao ChatGPT primeiro.")
            profiles=self.profiles(id);needed={l.character_id for sc in story.scenes for l in sc.lines}
            missing=[c for c in story.characters if c.id in needed and c.id not in profiles]
            if not missing:return self.state(id)
            language=story.language.split("-")[0].lower()
            candidates=[];token=None
            for _ in range(4):
                page=await self.provider.voices("public",language,"",token)
                candidates.extend(page.get("voices",[]));token=page.get("next_token")
                if not token:break
            used={p.voice_id for p in profiles.values()};selected={}
            for c in missing:
                d=story.creative.characters[c.id]
                def compatible(v):
                    gender=str(v.get("gender") or "").lower()
                    lang=str(v.get("language") or "").lower()
                    return (v.get("voice_id") and v["voice_id"] not in used and v.get("status")=="ACTIVE"
                            and v.get("mode") in ("instant","professional")
                            and (story.voice_mode!="turbo" or v["mode"]=="instant")
                            and (d.voice_gender=="any" or gender==d.voice_gender)
                            and (not lang or lang.split("-")[0]==language or lang in {"en":"english","pt":"portuguese"}.get(language,"#").split("|")))
                pool=[v for v in candidates if compatible(v)]
                if not pool:raise HTTPException(400,"Não encontrei voz compatível no catálogo para "+c.name+". Escolha uma voz na aba Vozes.")
                def rank(v):
                    tags=str(v.get("tags") or "").lower()
                    return (str(v.get("locale") or "").lower()==story.language.lower(),d.voice_age!="any" and d.voice_age in tags,v["mode"]=="instant",str(v["voice_id"]))
                v=max(pool,key=rank)
                profile=VoiceProfile(voice_id=v["voice_id"],name=v.get("name") or v["voice_id"],mode=v["mode"],preferred_model="turbo" if v["mode"]=="instant" and story.voice_mode=="turbo" else "instant",speed=d.voice_speed,pitch_shift=d.voice_pitch,expressiveness=d.voice_expressiveness)
                selected[c.id]=profile;used.add(profile.voice_id)
            with self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                row=db.execute("SELECT revision FROM projects WHERE id=?",(id,)).fetchone()
                if not row or row["revision"]!=revision:raise HTTPException(409,"Roteiro alterado.")
                for cid,profile in selected.items():
                    db.execute("INSERT OR IGNORE INTO voice_profiles VALUES(?,?,?)",(id,cid,profile.model_dump_json()))
            return self.state(id)
    def choose(self,story,profile,requested):
        if requested!="auto":return requested
        return profile.preferred_model if story.voice_mode=="smart" else story.voice_mode
    def lines(self,story):
        return {f"{s.id}:{i}":(s,l) for s in story.scenes for i,l in enumerate(s.lines)}
    def clip_path(self,id):return self.root/f"{uuid.UUID(id)}.wav"
    def clip(self,row):
        if not row:return None
        r=dict(row);p=json.loads(r.pop("payload"));r["text"]=p["text"];r["voice_id"]=p["voice_id"];r["settings"]={k:v for k,v in p.items() if k not in ("text","voice_id")}
        for field in ("word_times","character_times"):r[field]=json.loads(r[field]) if r[field] else []
        r["audio_available"]=r["status"]=="ready" and self.clip_path(r["id"]).exists()
        return r
    def history(self,id):
        with self.store.connect() as db:return [self.clip(r) for r in db.execute("SELECT * FROM voice_clips WHERE project_id=? ORDER BY created_at DESC",(id,))]
    def find(self,id,sig):
        with self.store.connect() as db:
            rows=db.execute("SELECT * FROM voice_clips WHERE project_id=? AND signature=? ORDER BY created_at DESC",(id,sig)).fetchall()
        for row in rows:
            r=self.clip(row)
            if r["audio_available"]:return r
            if r["status"] in ("uncertain","generating"):return r
        return None
    def spec(self,id,story,key,scene,line,profile,model):
        payload=payload_for(story,scene,line,profile,model)
        return {"line_key":key,"model":model,"payload":payload,"signature":fingerprint([id,key,payload]),"characters":len(payload["text"])}
    def state(self,id):
        p,story=self.project(id);profiles=self.profiles(id);history=self.history(id);lines=[]
        for key,(scene,line) in self.lines(story).items():
            profile=profiles.get(line.character_id)
            entry={"key":key,"scene_id":scene.id,"stage":scene.stage,"text":line.text,"character_id":line.character_id,"emotion":line.emotion,"acting_note":line.acting_note,"pace":line.pace,"model":None,"clip":None,"error":None}
            if profile:
                model=self.choose(story,profile,"auto");entry["model"]=model
                try:entry["clip"]=self.find(id,self.spec(id,story,key,scene,line,profile,model)["signature"])
                except ValueError as e:entry["error"]=str(e)
            else:entry["error"]="Defina a voz do personagem."
            lines.append(entry)
        return {"revision":p["revision"],"mode":story.voice_mode,"profiles":profiles,"lines":lines,"history":history}
    def production_progress(self,id):
        """Count only ready WAVs that match the current line, voice and settings."""
        _,story=self.project(id);profiles=self.profiles(id);lines=self.lines(story)
        signatures={}
        for key,(scene,line) in lines.items():
            profile=profiles.get(line.character_id)
            if not profile:continue
            try:
                spec=self.spec(id,story,key,scene,line,profile,self.choose(story,profile,"auto"))
                signatures[spec["signature"]]=key
            except ValueError:continue
        ready=set();generating=set()
        with self.store.connect() as db:
            for row in db.execute("SELECT id,signature,status FROM voice_clips WHERE project_id=? AND status IN ('ready','generating')",(id,)):
                key=signatures.get(row["signature"])
                if key is None:continue
                if row["status"]=="ready" and self.clip_path(row["id"]).is_file():ready.add(key)
                elif row["status"]=="generating":generating.add(key)
        return {"done":len(ready),"total":len(lines),"generating":len(generating-ready)}
    async def quote(self,id,req,on_progress=None):
        p,story=self.project(id)
        if p["revision"]!=req.revision:raise HTTPException(409,"Roteiro alterado. Recarregue.")
        profiles=self.profiles(id);lines=self.lines(story);keys=req.line_keys if req.line_keys is not None else list(lines)
        if not keys or len(keys)>300 or len(set(keys))!=len(keys):raise HTTPException(400,"Selecione de 1 a 300 falas distintas.")
        if req.model=="both" and len(keys)>1:raise HTTPException(400,"A/B deve comparar uma fala por vez.")
        items=[]
        total=len(keys)*(2 if req.model=="both" else 1)
        if on_progress:on_progress(0,total)
        for key in keys:
            if key not in lines:raise HTTPException(400,"Fala não encontrada.")
            scene,line=lines[key];profile=profiles.get(line.character_id)
            if not profile:raise HTTPException(400,f"Defina a voz de {line.character_id}.")
            for model in (["turbo","instant"] if req.model=="both" else [self.choose(story,profile,req.model)]):
                try:spec=self.spec(id,story,key,scene,line,profile,model)
                except ValueError as e:raise HTTPException(400,str(e))
                old=self.find(id,spec["signature"])
                if old and not req.regenerate:
                    if not old["audio_available"]:raise HTTPException(409,"Existe tentativa pendente/incerta. Confira o uso e solicite regeneração explícita.")
                    spec.update(cached_id=old["id"],cost={"amount":0,"unit":None})
                else:
                    spec["cached_id"]=None
                    try:spec["cost"]=await self.provider.estimate(spec["payload"])
                    except EstimateUnavailable:
                        spec["cost"]={"amount":None,"unit":None}
                spec["regenerate"]=req.regenerate;items.append(spec)
                if on_progress:on_progress(len(items),total)
        qid=str(uuid.uuid4());expires=time.time()+600
        with self.store.connect() as db:
            db.execute("DELETE FROM voice_quotes WHERE expires<?",(time.time(),))
            db.execute("INSERT INTO voice_quotes VALUES(?,?,?,?,?,0)",(qid,id,p["revision"],expires,canonical(items)))
        totals={}
        for item in items:
            unit=item["cost"]["unit"]
            if unit:totals[unit]=totals.get(unit,0)+item["cost"]["amount"]
        return {"id":qid,"expires_at":expires,"unestimated_calls":sum(i["cost"]["amount"] is None for i in items),"count":len(items),"new_calls":sum(i["cached_id"] is None for i in items),"characters":sum(i["characters"] for i in items if i["cached_id"] is None),"totals":totals,"items":[{k:v for k,v in i.items() if k!="payload"} for i in items]}
    async def generate(self,id,req,should_stop=None):
        async with self.lock:
            p,story=self.project(id);profiles=self.profiles(id);lines=self.lines(story)
            with self.store.connect() as db:
                row=db.execute("SELECT * FROM voice_quotes WHERE id=? AND project_id=?",(req.quote_id,id)).fetchone()
                if not row or row["expires"]<time.time() or row["consumed"]:raise HTTPException(409,"Estimativa expirada ou já utilizada.")
                if row["revision"]!=p["revision"]:raise HTTPException(409,"Roteiro mudou; gere nova estimativa.")
                items=json.loads(row["items"])
                if any(i["cost"]["amount"] is None for i in items) and not req.accept_unestimated:
                    raise HTTPException(409,"Confirme explicitamente a geração sem preço antecipado.")
                for item in items:
                    scene,line=lines[item["line_key"]];profile=profiles.get(line.character_id)
                    try:current=self.spec(id,story,item["line_key"],scene,line,profile,item["model"])["signature"] if profile else None
                    except ValueError:current=None
                    if current!=item["signature"]:raise HTTPException(409,"Perfil vocal mudou; gere nova estimativa.")
                db.execute("UPDATE voice_quotes SET consumed=1 WHERE id=?",(req.quote_id,))
            results=[]
            for item in items:
                if should_stop and should_stop():return {"clips":results,"error":"Produção interrompida antes da próxima fala."}
                prior=self.find(id,item["signature"])
                if not item["regenerate"] and prior:
                    if not prior["audio_available"]:return {"clips":results,"error":"Tentativa anterior incerta; confira o uso."}
                    results.append(prior);continue
                if item["cached_id"]:return {"clips":results,"error":"Arquivo em cache indisponível. Solicite nova estimativa."}
                cid=str(uuid.uuid4());cost=item["cost"]
                with self.store.connect() as db:
                    db.execute("INSERT INTO voice_clips(id,project_id,line_key,signature,model,payload,status,created_at,cost,cost_unit) VALUES(?,?,?,?,?,?,?,?,?,?)",(cid,id,item["line_key"],item["signature"],item["model"],canonical(item["payload"]),"generating",utc(),cost["amount"],cost["unit"]))
                try:
                    audio,meta,request_id=await self.provider.synthesize(item["payload"])
                    duration=actual_duration(audio);words=timings(meta.get("original_words"),duration);chars=timings(meta.get("original_characters"),duration)
                    path=self.clip_path(cid);tmp=path.with_suffix(".tmp");tmp.write_bytes(audio);tmp.replace(path)
                    with self.store.connect() as db:db.execute("UPDATE voice_clips SET status='ready',duration=?,word_times=?,character_times=?,request_id=? WHERE id=?",(duration,canonical(words),canonical(chars),request_id,cid))
                except asyncio.CancelledError:
                    with self.store.connect() as db:db.execute("UPDATE voice_clips SET status='uncertain',error='Geração interrompida; confira o uso.' WHERE id=?",(cid,))
                    raise
                except Exception as e:
                    uncertain=not isinstance(e,ProviderError) or e.uncertain
                    message=str(e) if isinstance(e,ProviderError) else "Não foi possível validar ou salvar o áudio; confira a cobrança."
                    with self.store.connect() as db:db.execute("UPDATE voice_clips SET status=?,error=? WHERE id=?",("uncertain" if uncertain else "failed",message,cid))
                    return {"clips":results,"error":message}
                with self.store.connect() as db:results.append(self.clip(db.execute("SELECT * FROM voice_clips WHERE id=?",(cid,)).fetchone()))
            return {"clips":results,"error":None}
    def audio(self,project_id,clip_id):
        with self.store.connect() as db:r=db.execute("SELECT * FROM voice_clips WHERE project_id=? AND id=?",(project_id,clip_id)).fetchone()
        if not r or r["status"]!="ready" or not self.clip_path(clip_id).exists():raise HTTPException(404,"Áudio não encontrado.")
        return FileResponse(self.clip_path(clip_id),media_type="audio/wav",headers={"Cache-Control":"private, no-store"})

def voice_router(service):
    router=APIRouter(prefix="/api")
    async def safe(call):
        try:return await call
        except ProviderError as e:raise HTTPException(502,str(e))
    @router.get("/voice/config")
    def config():return {"configured":service.provider.configured,"provider":"heygen","models":MODELS}
    @router.get("/voice/catalog")
    async def catalog(kind:Literal["public","private"]="public",language:str=Query("pt",max_length=2),search:str=Query("",max_length=256),token:str|None=Query(None,max_length=4096)):
        return await safe(service.provider.voices(kind,language,search,token))
    @router.get("/projects/{id}/voice")
    def state(id:str):return service.state(id)
    @router.put("/projects/{id}/voice/profiles/{character_id}")
    async def profile(id:str,character_id:str,body:VoiceProfile):
        async with service.lock:return await safe(service.save_profile(id,character_id,body))
    @router.post("/projects/{id}/voice/auto-cast")
    async def auto_cast(id:str,revision:int=Query(ge=1)):return await safe(service.auto_cast(id,revision))
    @router.post("/projects/{id}/voice/quote")
    async def quote_voice(id:str,body:QuoteRequest):return await safe(service.quote(id,body))
    @router.post("/projects/{id}/voice/generate")
    async def generate(id:str,body:ConfirmRequest):return await safe(service.generate(id,body))
    @router.get("/projects/{id}/voice/audio/{clip_id}")
    def audio(id:str,clip_id:uuid.UUID):return service.audio(id,str(clip_id))
    return router


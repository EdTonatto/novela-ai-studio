"""Optional paid image-to-video replacement of selected, silent visual shots."""
import json, math, os, time
from pathlib import Path
from urllib.parse import urlparse
import httpx

MODEL="fal-ai/kling-video/o3/standard/image-to-video"
QUEUE="https://queue.fal.run/"
MAX_SHOTS=8

def candidates(plan,scene_id=None):
    result=[]
    fps=plan["fps"]
    for scene in plan["scenes"]:
        if scene_id and scene["id"]!=scene_id:continue
        for shot in scene["shots"]:
            if not shot.get("ai_prompt","").strip():continue
            a,b=shot["start_frame"],shot["end_frame"]
            if b-a+1>fps*5:raise ValueError("Plano IA excede 5 segundos após sincronizar a voz; divida-o.")
            if any(l["kind"]=="dialogue" and l["start_ms"]<b*1000/fps and l["end_ms"]>(a-1)*1000/fps for l in scene["lines"]):
                raise ValueError("Plano IA sobreposto a diálogo: mantenha o lip-sync local.")
            result.append((scene,shot))
    return result

def check(plan,limit,confirmed,scene_id=None):
    selected=candidates(plan,scene_id)
    if not selected:raise ValueError("Nenhum plano IA indicado no roteiro (ai_prompt).")
    if not confirmed or not 1<=limit<=MAX_SHOTS or len(selected)>limit:
        raise ValueError(f"Autorize explicitamente até {len(selected)} gerações pagas (limite {MAX_SHOTS}).")
    if not os.environ.get("FAL_KEY"):raise ValueError("Configure FAL_KEY no computador do Studio.")
    try:import fal_client
    except ImportError:raise ValueError("SDK fal-client não instalado; atualize o backend.") from None
    return selected

def queue_url(value):
    u=urlparse(value or "")
    if u.scheme!="https" or u.hostname!="queue.fal.run" or u.username or u.password:raise RuntimeError("URL de fila inválida.")
    return value

def generate(reference,target,marker,prompt,seconds,cancel):
    """Persist submission intent before any paid request; uncertain requests are not retried."""
    import fal_client
    if target.is_file() and target.stat().st_size:return
    if marker.exists():raise RuntimeError("Plano IA já solicitado sem resultado local. Confira a cobrança no fal antes de tentar novamente.")
    if cancel():raise RuntimeError("cancelled")
    ref=fal_client.upload_file(str(reference))
    if cancel():raise RuntimeError("cancelled")
    marker.write_text(json.dumps({"state":"submitting","model":MODEL}),encoding="utf8")
    headers={"Authorization":"Key "+os.environ["FAL_KEY"]}
    with httpx.Client(timeout=30,follow_redirects=False) as client:
        r=client.post(QUEUE+MODEL,headers=headers,json={"image_url":ref,"prompt":prompt,"duration":str(max(3,math.ceil(seconds))),"generate_audio":False})
        r.raise_for_status();data=r.json()
        marker.write_text(json.dumps({"state":"submitted","request_id":data["request_id"],"model":MODEL}),encoding="utf8")
        status_url=queue_url(data["status_url"]);response_url=queue_url(data["response_url"]);deadline=time.monotonic()+900
        while time.monotonic()<deadline:
            if cancel():
                if data.get("cancel_url"):
                    try:client.put(queue_url(data["cancel_url"]),headers=headers)
                    except httpx.HTTPError:pass
                raise RuntimeError("cancelled")
            r=client.get(status_url,headers=headers);r.raise_for_status();status=r.json()
            if status.get("error"):raise RuntimeError("Fal informou falha no plano IA.")
            if status["status"]=="COMPLETED":break
            time.sleep(3)
        else:raise RuntimeError("Tempo limite da geração IA; verifique a solicitação no fal.")
        r=client.get(response_url,headers=headers);r.raise_for_status()
        url=r.json()["video"]["url"];parsed=urlparse(url)
        if parsed.scheme!="https" or not (parsed.hostname=="fal.media" or (parsed.hostname or "").endswith(".fal.media")):raise RuntimeError("URL de vídeo IA inválida.")
        tmp=target.with_suffix(".part")
        try:
            with client.stream("GET",url) as response:
                response.raise_for_status();size=0
                with tmp.open("wb") as out:
                    for chunk in response.iter_bytes():
                        if cancel():raise RuntimeError("cancelled")
                        size+=len(chunk)
                        if size>150*1024*1024:raise RuntimeError("Vídeo IA excede limite de 150 MiB.")
                        out.write(chunk)
            tmp.replace(target)
        finally:tmp.unlink(missing_ok=True)
    marker.write_text(json.dumps({"state":"downloaded","request_id":data["request_id"],"model":MODEL}),encoding="utf8")

def replace_shots(plan,root,source,output,cache,quality,scene_id,run,cancel,report):
    """Exact frame count, silent H264, one uniform stream for every interval."""
    fps=plan["fps"];width,height={"draft":(360,640),"standard":(720,1280),"full":(1080,1920)}[quality]
    chosen=candidates(plan,scene_id);cache.mkdir(parents=True,exist_ok=True)
    a0=next(s["frame_start"] for s in plan["scenes"] if s["id"]==scene_id) if scene_id else 1
    last=next(s["frame_end"] for s in plan["scenes"] if s["id"]==scene_id) if scene_id else plan["frame_end"]
    cursor=a0;parts=[]
    def encode(inp,offset,count):
        name=f"hybrid_{len(parts):03d}.mp4"
        vf=f"fps={fps},scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,tpad=stop_mode=clone:stop_duration=5"
        run(["-ss",str(offset/fps),"-i",str(inp),"-an","-vf",vf,"-frames:v",str(count),"-c:v","libx264","-pix_fmt","yuv420p","-preset","fast",name]);parts.append(name)
    for i,(scene,shot) in enumerate(chosen):
        a,b=shot["start_frame"],shot["end_frame"];count=b-a+1
        if a>cursor:encode(source,cursor-a0,a-cursor)
        report(i,len(chosen))
        stem=f"{a}_{b}";ref=root/(stem+".png");target=cache/(stem+".mp4");marker=cache/(stem+".json")
        run(["-ss",str((a-a0)/fps),"-i",str(source),"-frames:v","1",str(ref)])
        generate(ref,target,marker,"Preserve the original character identity, costume, setting and vertical composition. Silent shot, no text. "+shot["ai_prompt"],count/fps,cancel)
        encode(target,0,count);cursor=b+1
    if cursor<=last:encode(source,cursor-a0,last-cursor+1)
    listing=root/"hybrid_concat.txt";listing.write_text("".join(f"file '{n}'\n" for n in parts),encoding="ascii")
    run(["-f","concat","-safe","1","-i",str(listing),"-c","copy","-movflags","+faststart",str(output)])
    report(len(chosen),len(chosen))

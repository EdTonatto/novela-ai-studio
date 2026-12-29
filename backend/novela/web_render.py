"""Offline HTML/JavaScript renderer. Launches an isolated installed Chromium browser via CDP."""
from __future__ import annotations
import base64
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.request import build_opener, ProxyHandler
from websockets.sync.client import connect

QUALITY={"draft":(360,640),"standard":(720,1280),"full":(1080,1920)}
def browser_path():
    override=os.environ.get("NOVELA_BROWSER_PATH")
    if override and Path(override).is_file():return str(Path(override).resolve())
    if os.name=="nt":
        for root in (os.environ.get("ProgramFiles(x86)"),os.environ.get("ProgramFiles"),os.environ.get("LOCALAPPDATA")):
            if root:
                for rel in ("Microsoft/Edge/Application/msedge.exe","Google/Chrome/Application/chrome.exe"):
                    p=Path(root)/rel
                    if p.is_file():return str(p)
    if os.name=="posix":
        for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome","/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
            if Path(p).is_file():return p
    return next((p for name in ("msedge","microsoft-edge","google-chrome","chromium","chromium-browser") if (p:=shutil.which(name))),None)

def check_plan(plan,kind="movie"):
    if kind=="blend":raise ValueError("Arquivos .blend pertencem ao motor Blender; selecione-o.")
    if plan.get("models") or any(c["profile"].get("style")=="imported" for c in plan["characters"]):
        raise ValueError("Modelos externos GLB/FBX/BLEND ainda exigem Blender. Selecione o motor Blender para este projeto.")
    if "realist" in plan.get("style","").casefold():
        raise ValueError("Personagens humanos realistas ainda exigem modelos próprios no Blender.")
    if not browser_path():raise ValueError("Instale Microsoft Edge ou Google Chrome para usar o motor Web (ou configure NOVELA_BROWSER_PATH).")
    if kind!="preview" and not shutil.which("ffmpeg"):raise ValueError("FFmpeg necessário para exportar o vídeo Web.")

def write_html(root,plan,quality):
    w,h=QUALITY[quality]
    (root/"web_plan.js").write_text("window.NOVELA_PLAN="+json.dumps(plan,ensure_ascii=True)+";\n",encoding="utf8")
    shutil.copyfile(Path(__file__).with_name("web_engine.js"),root/"web_engine.js")
    (root/"web.html").write_text(f'<!doctype html><meta charset="utf-8"><style>body{{margin:0;background:#000}}canvas{{display:block}}#gl{{display:none}}</style><canvas id="screen" width="{w}" height="{h}"></canvas><canvas id="gl" width="{w}" height="{h}"></canvas><script src="web_plan.js"></script><script src="web_engine.js"></script>',encoding="utf8")
    return root/"web.html"

def render(plan,root,body,start_proc,cancel,log):
    """No timing dependency on wall clock. Render exactly one frame per timeline index."""
    check_plan(plan,body.kind)
    root=root.resolve()
    html=write_html(root,plan,body.quality);profile=root/"browser_profile";profile.mkdir(exist_ok=True)
    browser=ff=None
    try:
        browser=start_proc([browser_path(),"--headless=new","--remote-debugging-address=127.0.0.1","--remote-debugging-port=0",
                            "--user-data-dir="+str(profile),"--no-first-run","--no-default-browser-check","--disable-background-networking",
                            "--disable-component-update","--disable-extensions","--disable-sync","--enable-unsafe-swiftshader",html.as_uri()],stdout=log,stderr=log)
        deadline=time.monotonic()+25;portfile=profile/"DevToolsActivePort"
        opener=build_opener(ProxyHandler({}));target=None
        while time.monotonic()<deadline:
            if cancel():raise RuntimeError("cancelled")
            if browser.poll() is not None:raise RuntimeError("Navegador encerrou. Confira o log ou selecione Blender.")
            try:
                port=int(portfile.read_text().splitlines()[0])
                with opener.open(f"http://127.0.0.1:{port}/json/list",timeout=1) as r:pages=json.load(r)
                target=next((p["webSocketDebuggerUrl"] for p in pages if p["type"]=="page" and p["url"].startswith("file:")),None)
                if target:break
            except (OSError,ValueError,KeyError):pass
            time.sleep(.2)
        if not target:raise RuntimeError("Não foi possível iniciar renderizador Web. Use Blender como alternativa.")
        # Only an isolated loopback browser target created by this job is authorized.
        if not target.startswith(f"ws://127.0.0.1:{port}/"):raise RuntimeError("Endereço de renderizador inesperado.")
        with connect(target,proxy=None,open_timeout=5,close_timeout=1,max_size=32*1024*1024) as ws:
            seq=0
            def evaluate(expr):
                nonlocal seq
                seq+=1;ws.send(json.dumps({"id":seq,"method":"Runtime.evaluate","params":{"expression":expr,"returnByValue":True,"awaitPromise":True}}))
                while True:
                    if cancel():raise RuntimeError("cancelled")
                    msg=json.loads(ws.recv(timeout=30))
                    if msg.get("id")!=seq:continue
                    if "error" in msg or msg.get("result",{}).get("exceptionDetails"):raise RuntimeError("Erro ao interpretar cena Web. Confira o plano ou selecione Blender.")
                    return msg["result"]["result"].get("value")
            while time.monotonic()<deadline and not evaluate("window.novelaReady===true"):time.sleep(.2)
            if not evaluate("window.novelaReady===true"):raise RuntimeError("Motor Web não carregou.")
            chosen=next((s for s in plan["scenes"] if s["id"]==body.scene_id),None) if body.kind in ("preview","scene") else None
            a,b=(chosen["frame_start"],chosen["frame_end"]) if chosen else (1,plan["frame_end"])
            def frame(f,mime):
                enc=evaluate(f'window.novelaRenderFrame({f});document.getElementById("screen").toDataURL("{mime}",0.96).split(",")[1]')
                if not enc:raise RuntimeError("Frame Web vazio.")
                return base64.b64decode(enc,validate=True)
            if body.kind=="preview":
                f=a if a==b else a+(b-a)//2
                (root/"preview.png").write_bytes(frame(f,"image/png"))
                return
            name="scene.mp4" if body.kind=="scene" else "movie.mp4"
            ff=subprocess.Popen([shutil.which("ffmpeg"),"-v","error","-y","-f","image2pipe","-framerate",str(plan["fps"]),"-vcodec","mjpeg","-i","-","-an","-c:v","libx264","-preset","fast","-crf","18","-pix_fmt","yuv420p","-movflags","+faststart",str(root/name)],stdin=subprocess.PIPE,stdout=log,stderr=log)
            for f in range(a,b+1):
                if cancel():raise RuntimeError("cancelled")
                ff.stdin.write(frame(f,"image/jpeg"))
                log.write(f"NOVELA_FRAME_RENDERED {f}\n".encode());log.flush()
            ff.stdin.close()
            if ff.wait(timeout=60):raise RuntimeError("Falha no FFmpeg ao codificar frames Web.")
    finally:
        for proc in (ff,browser):
            if proc and proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=4)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()

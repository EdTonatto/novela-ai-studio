"""Launch the packaged backend, exercise authenticated API, and shut down cleanly."""
import json,os,secrets,socket,subprocess,sys,tempfile,time,urllib.request,urllib.error
from pathlib import Path

def request(base,path,token=None,data=None,method=None):
    headers={"X-Novela-Client":"studio","Content-Type":"application/json"}
    if token:headers["X-Novela-Session"]=token
    req=urllib.request.Request(base+path,headers=headers,data=json.dumps(data).encode() if data is not None else None,method=method)
    with urllib.request.urlopen(req,timeout=5) as response:return json.load(response)
def main():
    root=Path(__file__).resolve().parents[1];binary=root/"frontend"/"src-tauri"/"backend-bundle"/("novela-backend.exe" if os.name=="nt" else "novela-backend")
    source="--source" in sys.argv
    command=[sys.executable,"-m","novela"] if source else [str(binary)]
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);stop=d/"stop.flag";token=secrets.token_hex(32)
        with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
        base=f"http://127.0.0.1:{port}"
        env={**os.environ,"PYTHONPATH":str(root/"backend"),"NOVELA_PORT":str(port),"NOVELA_DB":str(d/"studio.sqlite3"),"NOVELA_DESKTOP_SESSION":token,"NOVELA_SHUTDOWN_FILE":str(stop),"NOVELA_REMOTE_URL":"","NOVELA_WORKER_TOKEN":"","HEYGEN_API_KEY":"","NOVELA_YOUTUBE_ACCESS_TOKEN":""}
        if not source:env.pop("PYTHONPATH",None)
        with (d/"backend.log").open("wb") as log:
            p=subprocess.Popen(command,env=env,cwd=d,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            try:
                deadline=time.monotonic()+60
                while time.monotonic()<deadline:
                    if p.poll() is not None:raise RuntimeError("Sidecar saiu antes de ficar pronto.")
                    try:
                        health=request(base,"/api/health",token);break
                    except (OSError,urllib.error.URLError):time.sleep(.5)
                else:raise RuntimeError("Sidecar não respondeu.")
                assert health["status"]=="ok" and health["version"]=="0.11.0"
                # WebView2 sends this preflight before its authenticated health GET.
                origin="http://tauri.localhost"
                headers={"Origin":origin,"Access-Control-Request-Method":"GET","Access-Control-Request-Headers":"content-type,x-novela-client,x-novela-session"}
                with urllib.request.urlopen(urllib.request.Request(base+"/api/health",headers=headers,method="OPTIONS"),timeout=5) as response:
                    assert response.status==200 and response.headers.get("Access-Control-Allow-Origin")==origin
                    assert "x-novela-session" in response.headers.get("Access-Control-Allow-Headers","").lower()
                headers={"Origin":origin,"Content-Type":"application/json","X-Novela-Client":"studio","X-Novela-Session":token}
                with urllib.request.urlopen(urllib.request.Request(base+"/api/health",headers=headers),timeout=5) as response:
                    assert response.headers.get("Access-Control-Allow-Origin")==origin and json.load(response)["status"]=="ok"
                try:urllib.request.urlopen(urllib.request.Request(base+"/api/health",headers={"Origin":origin}),timeout=5);raise AssertionError("WebView sem sessão foi aceita.")
                except urllib.error.HTTPError as e:assert e.code==403
                try:request(base,"/api/setup");raise AssertionError("Sessão ausente foi aceita.")
                except urllib.error.HTTPError as e:assert e.code==403
                setup=request(base,"/api/setup",token);assert setup["managed"]
                draft=request(base,"/api/story-intelligence/draft",token,{"template":"holiday","target":150})
                created=request(base,"/api/projects",token,draft["story"])
                assert not created["issues"] and len(created["story"]["scenes"])==11
                if os.name=="nt":
                    # Validate same-user DPAPI persistence without a real credential.
                    updated=request(base,"/api/setup",token,{"heygen":"smoke-test-not-a-real-key"},method="PUT")
                    assert updated["configured"]["heygen"] and "smoke-test-not-a-real-key" not in (d/"desktop-settings.json").read_text()
                    request(base,"/api/setup",token,{"heygen":""},method="PUT")
                stop.write_text("stop");p.wait(timeout=20);assert p.returncode==0
                print("Backend smoke: authenticated health, setup, story generation, shutdown OK")
            except Exception:
                log.flush();print((d/"backend.log").read_text(errors="replace"));raise
            finally:
                if p.poll() is None:p.kill();p.wait()
if __name__=="__main__":main()

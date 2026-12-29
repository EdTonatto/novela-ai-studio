"""Build the Windows x64 one-folder Python runtime for the Tauri NSIS installer."""
import shutil,subprocess,sys
from pathlib import Path
from PIL import Image,ImageDraw

ROOT=Path(__file__).resolve().parents[1]
TAURI=ROOT/"frontend"/"src-tauri"
def icons():
    dest=TAURI/"icons";dest.mkdir(exist_ok=True)
    # Original compact mark matching the Studio sidebar.
    im=Image.new("RGBA",(256,256),(0,0,0,0));d=ImageDraw.Draw(im)
    d.rounded_rectangle((6,6,250,250),radius=55,fill="#a28bf9")
    d.polygon([(70,64),(98,64),(158,146),(158,64),(186,64),(186,192),(158,192),(98,110),(98,192),(70,192)],fill="#18122d")
    im.save(dest/"icon.png");im.save(dest/"icon.ico",sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
def build():
    icons()
    output=TAURI/"backend-bundle";work=TAURI/"backend-build"
    shutil.rmtree(work,ignore_errors=True);shutil.rmtree(output,ignore_errors=True);work.mkdir(parents=True)
    backend=ROOT/"backend"
    cmd=[sys.executable,"-m","PyInstaller","--noconfirm","--clean","--onedir","--name","novela-backend",
         "--distpath",str(work/"dist"),"--workpath",str(work/"work"),"--specpath",str(work),"--paths",str(backend),
         "--collect-submodules","uvicorn","--hidden-import","uvicorn.protocols.http.h11_impl","--hidden-import","uvicorn.loops.asyncio","--hidden-import","uvicorn.lifespan.on"]
    for name in ("blender_import.py","visual_blender.py","model_import.py","web_engine.js"):
        cmd+=["--add-data",str(backend/"novela"/name)+":novela"]
    cmd+=[str(backend/"novela"/"desktop_entry.py")]
    subprocess.run(cmd,check=True,cwd=ROOT)
    shutil.copytree(work/"dist"/"novela-backend",output)
    binary=output/("novela-backend.exe" if sys.platform=="win32" else "novela-backend")
    assert binary.is_file()
    for name in ("blender_import.py","visual_blender.py","model_import.py","web_engine.js"):
        assert (output/"_internal"/"novela"/name).is_file(),name
    print("Backend bundle:",output)
if __name__=="__main__":
    if "--icons-only" in sys.argv:icons()
    else:build()

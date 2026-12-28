"""Offline render smoke: generate the first frame of an original 150-second story.
No paid calls. It verifies Blender rendering, not a full animated episode.
"""
import sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
from novela.app import make_app
from novela.story_templates import make_story
from novela.visual import RenderRequest

def main():
    with tempfile.TemporaryDirectory() as tmp:
        app=make_app(Path(tmp)/"studio.sqlite3")
        try:
            p=app.state.store.create(make_story("holiday","Lia","blocky-original-3d",150))
            v=app.state.visual;plan=v.plan(p["id"])
            j=v.start(p["id"],RenderRequest(plan_id=plan["plan_id"],kind="preview",scene_id=plan["scenes"][0]["id"],quality="draft"))
            deadline=time.monotonic()+90
            while time.monotonic()<deadline:
                state=v.get(p["id"],j["id"])
                if state["status"]=="ready":
                    preview=v.jobdir(j["id"])/"preview.png"
                    assert preview.is_file() and preview.stat().st_size>0
                    print("Real Blender preview OK:",preview.stat().st_size,"bytes; no paid calls.")
                    return
                if state["status"] not in ("queued","running"):
                    raise RuntimeError(str(state)+"\n"+(v.jobdir(j["id"])/"render.log").read_text(errors="replace")[-4000:])
                time.sleep(.5)
            raise RuntimeError("Preview exceeded 90 seconds")
        finally:app.state.visual.shutdown();app.state.assembly.shutdown()
if __name__=="__main__":main()

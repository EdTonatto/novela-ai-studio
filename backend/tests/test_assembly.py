import io
import json
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid
import wave
from pathlib import Path

from fastapi.testclient import TestClient
from novela.app import make_app
from novela.assembly import Mix, make_ass, filter_graph, verify_video
from novela.voice import utc
from test_voice import Fake

H={"X-Novela-Client":"studio"}

def wav_bytes():
    out=io.BytesIO()
    with wave.open(out,"wb") as f:
        f.setparams((1,2,8000,0,"NONE",""));f.writeframes(bytes(8000))
    return out.getvalue()

class AssemblyUnitTests(unittest.TestCase):
    def test_ass_escape_and_styles(self):
        plan={"rule":"Regra {\\pos(0,0)}","duration_ms":3000,"captions":[{"start_ms":0,"end_ms":900,"text":"Eu {\\b0} vou."}]}
        a=make_ass(plan,Mix())
        self.assertIn(r"{\fscx93",a);self.assertNotIn(r"{\b0}",a);self.assertNotIn(r"{\pos",a)
        self.assertIn("0:00:02.00,Hook",a)
        self.assertNotIn("Dialogue:",make_ass(plan,Mix(subtitles="none",hook=False)))
        self.assertIn("&H006BE2FF&",make_ass(plan,Mix(subtitles="accent")))
    def test_graph_mix_and_cut(self):
        a=str(uuid.uuid4())
        p={"frame_end":90,"fps":30,"scenes":[{"frame_start":1,"frame_end":30},{"frame_start":31,"frame_end":90}]}
        g,inputs=filter_graph(p,Mix(music_id=a,effects=[{"asset_id":a,"start_ms":500}],transition="dip"),{a:Path("asset.wav")})
        self.assertIn("sidechaincompress",g);self.assertIn("adelay=500",g);self.assertIn("amix=inputs=3",g);self.assertIn("enable='between(n,27,29)'",g);self.assertEqual(len(inputs),2)

@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
class AssemblyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.app=make_app(Path(self.tmp.name)/"db.sqlite",Fake())
        self.client=TestClient(self.app,headers=H)
        self.story={"title":"Assembly test","rule":"Nesta cidade, todos ajudam.","new_rule":"Sempre juntos.","characters":[{"id":"kid","name":"Criança"}],"scenes":[{"id":"s1","stage":"rule","duration_seconds":1.1,"lines":[{"character_id":"kid","text":"Oi, mundo."}]},{"id":"s2","stage":"ending","duration_seconds":1.1,"lines":[{"character_id":"kid","text":"Eu consegui."}]}]}
        self.p=self.client.post("/api/projects",json=self.story).json();self.path="/api/projects/"+self.p["id"];self.a=self.path+"/assembly"
    def tearDown(self):
        self.app.state.assembly.shutdown();self.client.close();self.tmp.cleanup()
    def voices(self):
        self.assertEqual(self.client.put(self.path+"/voice/profiles/kid",json={"voice_id":"test","name":"Test"}).status_code,200)
        q=self.client.post(self.path+"/voice/quote",json={"revision":1}).json()
        self.assertIsNone(self.client.post(self.path+"/voice/generate",json={"quote_id":q["id"],"confirm_paid":True}).json()["error"])
    def source(self,frames=None):
        p=self.app.state.visual.plan(self.p["id"]);jid=str(uuid.uuid4());root=self.app.state.visual.jobdir(jid);root.mkdir()
        (root/"plan.json").write_text(json.dumps(p))
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",f"color=c=blue:s=360x640:r={p['fps']}","-frames:v",str(frames or p["frame_end"]),"-c:v","libx264","-threads","2","-pix_fmt","yuv420p",str(root/"movie.mp4")],check=True)
        with self.app.state.store.connect() as db:db.execute("INSERT INTO visual_jobs VALUES(?,?,?,?,?,?,?,?,?,NULL)",(jid,self.p["id"],p["plan_id"],"movie",None,"draft","ready",utc(),utc()))
        return jid
    def upload(self):
        r=self.client.post(self.a+"/assets?name=test.wav",content=wav_bytes(),headers={"Content-Type":"application/octet-stream"})
        self.assertEqual(r.status_code,201,r.text);return r.json()["id"]
    def start(self,jid,mix=None):
        p=self.client.get(self.a).json()
        r=self.client.post(self.a+"/jobs",json={"plan_id":p["plan_id"],"visual_job_id":jid,"mix":mix or {}})
        self.assertEqual(r.status_code,202,r.text);return r.json()["id"]
    def wait(self,jid):
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            j=self.client.get(self.a+"/jobs/"+jid).json()
            if j["status"] not in ("running","queued"):return j
            time.sleep(.15)
        self.fail("Montagem excedeu 30s")
    def test_real_mux_with_music_effect_and_captions(self):
        self.voices();src=self.source();aid=self.upload();p=self.client.get(self.a).json()
        self.assertTrue(p["audio_complete"]);self.assertEqual(p["sources"][0]["id"],src)
        jid=self.start(src,{"music_id":aid,"effects":[{"asset_id":aid,"start_ms":300}],"transition":"dip"})
        j=self.wait(jid)
        root=self.app.state.assembly.jobdir(jid)
        self.assertEqual(j["status"],"ready",(root/"assembly.log").read_text(errors="replace") if (root/"assembly.log").exists() else j)
        result=json.loads((root/"result.json").read_text())
        self.assertEqual(result["frames"],self.app.state.timeline.plan(self.p["id"])["frame_end"])
        self.assertEqual((result["width"],result["height"]),(360,640))
        self.assertEqual(self.client.get(self.a+"/jobs/"+jid+"/artifact/video?download=true").status_code,200)
        self.assertIn("Eu consegui",self.client.get(self.a+"/jobs/"+jid+"/artifact/srt").text)
    def test_draft_and_stale_source_rejected(self):
        src=self.source();state=self.client.get(self.a).json()
        self.assertEqual(self.client.post(self.a+"/jobs",json={"plan_id":state["plan_id"],"visual_job_id":src}).status_code,400)
        self.voices();state=self.client.get(self.a).json()
        self.assertFalse(state["sources"])
        self.assertEqual(self.client.post(self.a+"/jobs",json={"plan_id":state["plan_id"],"visual_job_id":src}).status_code,409)
    def test_upload_scope_and_invalid(self):
        self.assertEqual(self.client.post(self.a+"/assets?name=bad.exe",content=b"bad").status_code,400)
        self.assertEqual(self.client.post(self.a+"/assets?name=bad.wav",content=b"bad").status_code,400)
        aid=self.upload()
        other=self.client.post("/api/projects",json={"title":"Outro"}).json()["id"]
        self.assertEqual(self.client.get(f"/api/projects/{other}/assembly/assets/{aid}").status_code,404)
    def test_wrong_frame_count_fails(self):
        self.voices();src=self.source(frames=2);jid=self.start(src);j=self.wait(jid);self.assertEqual(j["status"],"failed");self.assertIn("frames",j["error"])

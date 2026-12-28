import io, json, tempfile, unittest, wave, zipfile
from pathlib import Path
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.timeline import captions_for, Settings, subtitle_text, assemble_master
from test_voice import Fake

H={"X-Novela-Client":"studio"}
SAMPLE=Path(__file__).resolve().parents[2]/"examples"/"abracos.json"

class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.fake=Fake()
        self.client=TestClient(make_app(Path(self.tmp.name)/"db.sqlite",self.fake),headers=H)
        self.story=json.loads(SAMPLE.read_text(encoding="utf-8"))
        self.project=self.client.post("/api/projects",json=self.story).json()
        self.path=f"/api/projects/{self.project['id']}"
    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()
    def plan(self):return self.client.get(self.path+"/timeline").json()
    def settings(self,p,**kwargs):
        return self.client.put(self.path+"/timeline/settings",json={"revision":p["revision"],"settings_version":p["settings_version"],"settings":{**p["settings"],**kwargs}})
    def voices(self):
        for c in self.story["characters"]:
            self.assertEqual(self.client.put(self.path+"/voice/profiles/"+c["id"],json={"voice_id":"test","name":"Test"}).status_code,200)
        q=self.client.post(self.path+"/voice/quote",json={"revision":1}).json()
        r=self.client.post(self.path+"/voice/generate",json={"quote_id":q["id"],"confirm_paid":True})
        self.assertIsNone(r.json()["error"])
    def download(self,p,fmt):
        return self.client.get(self.path+"/timeline/download/"+fmt,params={"plan_id":p["plan_id"]})
    def test_draft_safe_deterministic(self):
        p=self.plan(); self.assertEqual(p["plan_id"],self.plan()["plan_id"])
        self.assertFalse(p["audio_complete"]);self.assertFalse(p["render_ready"]);self.assertEqual(len(self.fake.paid),0)
        self.assertGreater(p["missing_audio"],0)
        self.assertEqual(self.download(p,"zip").status_code,409)
        self.assertIn("draft",self.download(p,"srt").headers["content-disposition"])
        self.assertTrue(self.download(p,"vtt").text.startswith("WEBVTT"))
        for a,b in zip(p["scenes"],p["scenes"][1:]):
            self.assertEqual(a["end_ms"],b["start_ms"]);self.assertEqual(a["frame_end"]+1,b["frame_start"])
        for a,b in zip(p["lines"],p["lines"][1:]):self.assertLessEqual(a["end_ms"],b["start_ms"])
        for a,b in zip(p["captions"],p["captions"][1:]):self.assertLessEqual(a["end_ms"],b["start_ms"])
    def test_real_package_and_preview(self):
        self.voices();p=self.plan();self.assertTrue(p["audio_complete"])
        self.assertTrue(p["render_ready"],p["blockers"])
        self.assertEqual(p["missing_audio"],0);self.assertEqual(p["duration_ms"],150000)
        r=self.download(p,"zip");self.assertEqual(r.status_code,200,r.text[:100] if r.status_code!=200 else "")
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            self.assertEqual(json.loads(z.read("timeline.json"))["plan_id"],p["plan_id"])
            self.assertIn("blender_import.py",z.namelist())
            self.assertIn("captions.vtt",z.namelist())
            with wave.open(io.BytesIO(z.read("narration.wav")),"rb") as w:
                self.assertEqual(w.getnframes()/w.getframerate(),150)
            for l in p["lines"]:self.assertIn(l["audio_file"],z.namelist())
        self.assertTrue(self.download(p,"wav").content.startswith(b"RIFF"))
    def test_stale_exports_and_settings(self):
        p=self.plan();r=self.settings(p,fps=24,scene_seconds={"s01":1.0})
        self.assertEqual(r.status_code,200,r.text);q=r.json();self.assertNotEqual(q["plan_id"],p["plan_id"])
        self.assertEqual(q["fps"],24)
        self.assertEqual(self.download(p,"json").status_code,409)
        self.assertEqual(self.settings(p).status_code,409)
        self.assertEqual(self.settings(q,scene_seconds={"missing":2}).status_code,400)
        self.assertEqual(self.settings(q,scene_seconds={"s01":-1}).status_code,400)
        with TestClient(make_app(Path(self.tmp.name)/"db.sqlite",self.fake),headers=H) as c:
            self.assertEqual(c.get(self.path+"/timeline").json()["plan_id"],q["plan_id"])
    def test_changed_voice_invalidates_timeline(self):
        p=self.plan();self.voices();self.assertEqual(self.download(p,"json").status_code,409)
        q=self.plan();self.client.put(self.path+"/voice/profiles/lucas",json={"voice_id":"test","name":"Test","speed":1.1})
        self.assertEqual(self.download(q,"zip").status_code,409)
    def test_hook_overflow_not_truncated(self):
        p=self.plan();q=self.settings(p,scene_seconds={"s01":4}).json()
        self.assertGreater(q["scenes"][0]["duration_ms"],2000)
        self.assertTrue(any("regra" in b.lower() for b in q["blockers"]))

class CaptionsTests(unittest.TestCase):
    def test_provider_word_times(self):
        cues,source=captions_for("Oi, mundo!",1600,2000,"s:0",Settings(words_per_caption=1),{"word_times":[{"text":"Oi","start":.1,"end":.5},{"text":"mundo","start":.7,"end":1.4}],"character_times":[]})
        self.assertEqual(source,"word");self.assertEqual(cues[0]["start_ms"],2100);self.assertEqual(cues[-1]["end_ms"],3400)
        self.assertEqual(" ".join(c["text"] for c in cues),"Oi, mundo!")
    def test_character_times(self):
        text="Eu vou";chars=[{"text":c,"start":i*.1,"end":(i+1)*.1} for i,c in enumerate(text)]
        cues,source=captions_for(text,1000,0,"s:0",Settings(),{"word_times":[],"character_times":chars})
        self.assertEqual(source,"character");self.assertEqual(cues[0]["end_ms"],600)
    def test_fallback_preserves_text(self):
        cues,source=captions_for("Oi, mundo!",1000,0,"s:0",Settings(),{"word_times":[{"text":"Wrong","start":0,"end":1}],"character_times":[]})
        self.assertEqual(source,"estimated");self.assertEqual(" ".join(c["text"] for c in cues),"Oi, mundo!")
        self.assertIn("00:00:00,000 --> 00:00:01,000",subtitle_text({"captions":cues},"srt"))
    def test_master_audio_exact_alignment(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);a=root/"a.wav";out=root/"out.wav"
            with wave.open(str(a),"wb") as w:w.setparams((1,2,8000,0,"NONE",""));w.writeframes(b"\x01\x00"*800)
            assemble_master({"duration_ms":500,"lines":[{"clip_id":"a","start_ms":200}]},{"a":a},out)
            with wave.open(str(out),"rb") as w:
                self.assertEqual(w.getnframes(),4000)
                self.assertEqual(w.readframes(1600),bytes(3200))
                self.assertEqual(w.readframes(800),b"\x01\x00"*800)
                self.assertEqual(w.readframes(1600),bytes(3200))

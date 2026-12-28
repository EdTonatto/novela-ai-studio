import io, json, shutil, tempfile, unittest, uuid, wave
from pathlib import Path
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.sound import Cue, propose, region_windows
import test_assembly

H={"X-Novela-Client":"studio"}
SAMPLE=Path(__file__).resolve().parents[2]/"examples"/"abracos.json"

class SoundUnitTests(unittest.TestCase):
    def test_emotional_arc_deterministic(self):
        with tempfile.TemporaryDirectory() as root:
            a=make_app(Path(root)/"test.sqlite");c=TestClient(a,headers=H)
            p=c.post("/api/projects",json=json.loads(SAMPLE.read_text())).json()
            plan=a.state.timeline.plan(p["id"])
            moods=[c.category for c in propose(plan,[]) if c.kind=="music"]
            self.assertEqual(moods,["curiosity","comedy","sadness","hope","triumph","tension","curiosity","happy"])
            self.assertEqual(propose(plan,[]),propose(plan,[]))
            self.assertTrue(any(c.category=="suspense" for c in propose(plan,[])))
            self.assertTrue(all(c.asset_id is None for c in propose(plan,[])))
            c.close()
    def test_crossfade_bounds_and_continuity(self):
        a,b=uuid.uuid4(),uuid.uuid4()
        c1=Cue(kind="music",category="hope",label="a",asset_id=a,start_ms=0,end_ms=2000,gain=.12)
        c2=Cue(kind="music",category="happy",label="b",asset_id=b,start_ms=2000,end_ms=4000,gain=.12)
        w=region_windows([c1,c2]);self.assertEqual(w[0][2]-w[1][1],650)
        self.assertEqual(w[0][1],0);self.assertEqual(w[1][2],4000);self.assertEqual(w[0][4],w[1][3])
        self.assertEqual(len(region_windows([c1,c2.model_copy(update={"asset_id":a})])),1)

@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
class SoundIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.f=test_assembly.AssemblyTests("test_real_mux_with_music_effect_and_captions");self.f.setUp()
        self.c=self.f.client;self.path=self.f.path+"/sound"
    def tearDown(self):self.f.tearDown()
    def asset(self,kind,category,name=None):
        r=self.c.post("/api/sound/library",params={"filename":"test.wav","name":name or category,"kind":kind,"category":category,"origin":"synthetic test signal"},content=test_assembly.wav_bytes(),headers={"Content-Type":"application/octet-stream"})
        self.assertEqual(r.status_code,201,r.text);return r.json()
    def save(self,s,cues=None):
        return self.c.put(self.path,json={"timeline_id":s["timeline_id"],"version":s["version"],"cues":s["cues"] if cues is None else cues})
    def test_library_and_approval_staleness(self):
        a=self.asset("music","curiosity");b=self.asset("music","happy")
        self.assertEqual(self.c.get("/api/sound/library/"+a["id"]+"/audio").status_code,200)
        s=self.c.get(self.path).json();self.assertFalse(s["approved"])
        self.assertEqual({c["asset_id"] for c in s["cues"] if c["kind"]=="music"},{a["id"],b["id"]})
        r=self.save(s);self.assertEqual(r.status_code,200,r.text);self.assertTrue(r.json()["approved"])
        self.assertEqual(self.save(s).status_code,409)
        self.c.put("/api/sound/library/"+a["id"],json={"name":"archived","kind":"music","category":"curiosity","origin":"","active":False})
        self.assertFalse(self.c.get(self.path).json()["approved"])
        self.f.voices()
        self.assertFalse(self.c.get(self.path).json()["approved"])
    def test_invalid_category_and_overlap(self):
        a=self.asset("effect","hook")
        self.assertEqual(self.c.post("/api/sound/library",params={"filename":"test.wav","name":"bad","kind":"music","category":"hook"},content=test_assembly.wav_bytes()).status_code,400)
        s=self.c.get(self.path).json()
        cues=[dict(c) for c in s["cues"]]
        m=next(c for c in cues if c["kind"]=="music");m["asset_id"]=a["id"]
        self.assertEqual(self.save(s,cues).status_code,400)
        cues=[dict(c) for c in s["cues"]];m=next(c for c in cues if c["kind"]=="music");cues.append(m)
        self.assertEqual(self.save(s,cues).status_code,400)
    def test_real_adaptive_ffmpeg(self):
        self.f.voices();source=self.f.source()
        self.asset("music","curiosity");self.asset("music","happy")
        effect=self.asset("effect","hook");ambient=self.asset("ambience","neutral")
        s=self.c.get(self.path).json()
        # Explicit ambience cue exercises the independent layer.
        cues=s["cues"]+[{"kind":"ambience","category":"neutral","label":"amb","asset_id":ambient["id"],"start_ms":0,"end_ms":s["duration_ms"],"gain":.08,"fade_ms":100,"loop":True}]
        self.assertEqual(self.save(s,cues).status_code,200)
        s=self.c.get(self.path).json();self.assertTrue(s["approved"])
        bad=self.c.post(self.f.a+"/jobs",json={"plan_id":s["timeline_id"],"visual_job_id":source,"mix":{"sound_mode":"adaptive","sound_plan_id":"0"*64}})
        self.assertEqual(bad.status_code,409)
        j=self.f.start(source,{"sound_mode":"adaptive","sound_plan_id":s["sound_plan_id"]})
        result=self.f.wait(j);root=self.f.app.state.assembly.jobdir(j)
        self.assertEqual(result["status"],"ready",(root/"assembly.log").read_text(errors="replace") if (root/"assembly.log").exists() else result)
        manifest=json.loads((root/"manifest.json").read_text())
        self.assertEqual(manifest["sound"]["sound_plan_id"],s["sound_plan_id"])
        self.assertGreaterEqual(len(manifest["sound_assets"]),4)
        self.assertTrue((root/"final.mp4").is_file())
        self.assertTrue(all(a["usage_count"]==1 for a in self.c.get("/api/sound/library").json()["assets"]))

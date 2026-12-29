import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.visual import VisualService

SAMPLE=Path(__file__).resolve().parents[2]/"examples"/"abracos.json"
H={"X-Novela-Client":"studio"}

class VisualTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.app=make_app(Path(self.tmp.name)/"test.sqlite")
        self.client=TestClient(self.app,headers=H)
        self.p=self.client.post("/api/projects",json=json.loads(SAMPLE.read_text(encoding="utf-8"))).json()
        self.path=f"/api/projects/{self.p['id']}/visual"
    def tearDown(self):
        self.client.close();self.app.state.visual.shutdown();self.tmp.cleanup()
    def plan(self):return self.client.get(self.path).json()
    def save(self,p,settings):
        return self.client.put(self.path+"/settings",json={"revision":p["revision"],"version":p["version"],"settings":settings})
    def test_deterministic_plan(self):
        p=self.plan();self.assertEqual(p["plan_id"],self.plan()["plan_id"]);self.assertEqual(len(p["scenes"]),11)
        self.assertEqual(p["characters"][0]["profile"]["body"],"child")
        self.assertEqual(p["characters"][0]["profile"]["shirt"],"#3578B7")
        self.assertEqual(p["characters"][1]["profile"]["body"],"adult")
        end=p["scenes"][-1]["direction"];self.assertEqual(end["mood"],"warm");self.assertEqual(end["camera"],"auto");self.assertEqual(p["scenes"][-1]["shots"][-1]["mode"],"close");self.assertIn("mae",end["cast"])
        self.assertEqual(p["frame_end"],self.app.state.timeline.plan(self.p["id"])["frame_end"])
    def test_updates_stale_and_restart(self):
        p=self.plan();profile={**p["characters"][0]["profile"],"shirt":"#112233"}
        direction={**p["scenes"][0]["direction"],"action":"celebrate"}
        r=self.save(p,{"characters":{"lucas":profile},"scenes":{"s01":direction}})
        self.assertEqual(r.status_code,200,r.text);q=r.json();self.assertNotEqual(p["plan_id"],q["plan_id"])
        self.assertEqual(q["characters"][0]["profile"]["shirt"],"#112233")
        self.assertEqual(q["scenes"][0]["direction"]["action"],"celebrate")
        self.assertEqual(self.save(p,{}).status_code,409)
        self.assertEqual(self.client.post(self.path+"/jobs",json={"plan_id":p["plan_id"],"scene_id":"s01"}).status_code,409)
        with TestClient(make_app(Path(self.tmp.name)/"test.sqlite"),headers=H) as c:self.assertEqual(c.get(self.path).json()["plan_id"],q["plan_id"])
    def test_cinematic_settings_and_legacy_render_invalidation(self):
        p=self.plan();self.assertEqual(p["engine_version"],"visual-4.0")
        self.assertEqual(p["scenes"][0]["rule_effect"],"coins")
        self.assertEqual(p["scenes"][-1]["rule_effect"],"none")
        d={**p["scenes"][0]["direction"],"camera":"detail","motion":"static","focus":"lucas","expression":"worried","rule_effect":"clock","lip_sync":False}
        r=self.save(p,{"scenes":{"s01":d}});self.assertEqual(r.status_code,200,r.text)
        scene=r.json()["scenes"][0]
        self.assertEqual(scene["rule_effect"],"clock");self.assertEqual(scene["shots"][0]["motion"],"static")
        self.assertEqual(scene["performance"]["lucas"]["expressions"][0]["emotion"],"worried")
        self.assertEqual(scene["performance"]["lucas"]["visemes"],[])
        self.assertNotEqual(p["plan_id"],r.json()["plan_id"])
    def test_validation(self):
        p=self.plan();profile={**p["characters"][0]["profile"],"skin":"no"}
        self.assertEqual(self.save(p,{"characters":{"lucas":profile}}).status_code,422)
        direction={**p["scenes"][0]["direction"],"cast":["unknown"]}
        self.assertEqual(self.save(p,{"scenes":{"s01":direction}}).status_code,400)
        self.assertEqual(self.client.post(self.path+"/jobs",json={"plan_id":p["plan_id"],"scene_id":"../../secret"}).status_code,400)
        with patch("novela.visual.shutil.which",return_value=None):
            self.assertEqual(self.client.post(self.path+"/jobs",json={"plan_id":p["plan_id"],"scene_id":"s01"}).status_code,503)
    def test_job_scope_and_guard(self):
        p=self.plan()
        with patch("novela.visual.shutil.which", return_value="blender"), patch("novela.visual.VisualService.run"):
            j=self.client.post(self.path+"/jobs",json={"plan_id":p["plan_id"],"scene_id":"s01"});self.assertEqual(j.status_code,202)
            jid=j.json()["id"];self.assertEqual(self.client.get(self.path+"/jobs/"+jid).json()["status"],"queued")
            self.assertEqual(self.client.post(self.path+"/jobs",json={"plan_id":p["plan_id"],"scene_id":"s01"}).status_code,409)
            self.assertEqual(self.client.get(self.path+"/jobs/"+jid+"/artifact/preview").status_code,409)
            p2=self.client.post("/api/projects",json={"title":"other"}).json()
            self.assertEqual(self.client.get(f"/api/projects/{p2['id']}/visual/jobs/{jid}").status_code,404)
            self.assertEqual(self.client.get(self.path+"/jobs/"+jid+"/artifact/plan").status_code,200)
            self.assertEqual(self.client.post(self.path+"/jobs/"+jid+"/cancel").status_code,200)

import json,tempfile,unittest,uuid
from pathlib import Path
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.models import Story
from novela.story_templates import make_story
from novela.story_intelligence import CHECKS,BIBLE
from novela.sound import propose
from test_voice import Fake,H

def package(mode="auto"):
    s=make_story("holiday","Lia","blocky-original-3d",150).model_dump()
    s["creative"]={"mode":mode,"bible":{k:"Editorial explanation: "+k for k in BIBLE},"checks":{k:True for k in CHECKS},"notes":"Reviewed by AI director.",
        "characters":{c["id"]:{"body":"child","skin":"#CC9675","shirt":"#FFCC00","hair":"#51352B","pants":"#34415B","voice_gender":"any"} for c in s["characters"]},
        "scenes":{sc["id"]:{"location":"park","action":"wave","camera":"close","cast":[s["characters"][0]["id"]],"focus":s["characters"][0]["id"],"music":"hope","music_gain":.16,"effect":"none","ambience":"none"} for sc in s["scenes"]}}
    return s

class CreativeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.fake=Fake()
        self.app=make_app(Path(self.tmp.name)/"db.sqlite",self.fake)
        self.c=TestClient(self.app,headers=H)
    def tearDown(self):self.c.close();self.tmp.cleanup()
    def create(self,s):
        r=self.c.post("/api/projects",json=s);self.assertEqual(r.status_code,201,r.text);return r.json()
    def test_creative_import_and_engines(self):
        p=self.create(package());pid=p["id"]
        st=self.c.get(f"/api/projects/{pid}/story-intelligence").json()
        self.assertTrue(st["effective_approved"]);self.assertEqual(st["review"]["source"],"ai")
        self.assertTrue(st["review"]["bible"]["trigger"])
        v=self.app.state.visual.plan(pid)
        self.assertEqual(v["characters"][0]["profile"]["shirt"],"#FFCC00")
        self.assertEqual(v["scenes"][0]["direction"]["camera"],"close")
        t=self.app.state.timeline.plan(pid)
        cues=propose(t,[])
        self.assertEqual(len(cues),1);self.assertEqual(cues[0].category,"hope");self.assertEqual(cues[0].gain,.16)
        self.assertEqual(self.fake.paid,[])
    def test_review_mode_and_invalid_direction(self):
        d=package("review");p=self.create(d);pid=p["id"]
        self.assertFalse(self.c.get(f"/api/projects/{pid}/story-intelligence").json()["effective_approved"])
        d["creative"]["scenes"].pop(d["scenes"][0]["id"])
        self.assertEqual(self.c.post("/api/projects",json=d).status_code,422)
        d=package();d["creative"]["checks"]["twist"]=False
        p=self.create(d)
        self.assertFalse(self.c.get(f"/api/projects/{p['id']}/story-intelligence").json()["effective_approved"])
    def test_revision_idempotent_and_optimistic(self):
        p=self.create(make_story("holiday","Lia","blocky-original-3d",150).model_dump());pid=p["id"]
        store=self.app.state.store
        j=str(uuid.uuid4());s=Story.model_validate(package())
        self.assertEqual(store.apply_remote_revision(j,pid,1,s),pid)
        self.assertEqual(store.apply_remote_revision(j,pid,1,s),pid)
        self.assertEqual(store.get(pid)["revision"],2)
        self.assertIsNone(store.apply_remote_revision(str(uuid.uuid4()),pid,1,s))
        r=self.c.get(f"/api/projects/{pid}/story-intelligence/creative-prompt")
        self.assertIn(pid,r.json()["prompt"]);self.assertIn("target",r.json()["prompt"])
        data=store.get(pid)["story"];data["title"]="Edited"
        r=self.c.put(f"/api/projects/{pid}?revision=2",json=data)
        self.assertEqual(r.status_code,200,r.text)
        self.assertFalse(self.c.get(f"/api/projects/{pid}/story-intelligence").json()["effective_approved"])
    def test_auto_cast_without_paid_requests(self):
        d=package()
        # The test template has one speaking character. Fake catalogue returns a real mocked catalogue ID.
        p=self.create(d);pid=p["id"]
        r=self.c.post(f"/api/projects/{pid}/voice/auto-cast?revision=1")
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.fake.paid,[]);self.assertTrue(r.json()["profiles"])

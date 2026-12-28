import tempfile, unittest
from pathlib import Path
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.story_templates import TEMPLATES,make_story
from novela.story_intelligence import CHECKS,evaluate,matches
H={"X-Novela-Client":"studio"}
class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.app=make_app(Path(self.tmp.name)/"db.sqlite")
        self.client=TestClient(self.app)
    def tearDown(self):
        self.client.close();self.tmp.cleanup()
    def draft(self,template="auto"):
        return self.client.post("/api/story-intelligence/draft",headers=H,json={"template":template})
    def create(self,template="holiday"):
        d=self.draft(template);self.assertEqual(d.status_code,200,d.text)
        p=self.client.post("/api/projects",headers=H,json=d.json()["story"])
        self.assertEqual(p.status_code,201,p.text);return p.json()
    def test_templates(self):
        for k in TEMPLATES:
            with self.subTest(k=k):
                s=make_story(k,"Lia","blocky-original-3d",150)
                self.assertEqual(s.readiness(),[])
                self.assertEqual(len(s.scenes),11)
                self.assertLessEqual(len(s.scenes[0].lines[0].text.split()),5)
                self.assertTrue(s.scenes[6].duration_seconds<s.scenes[7].duration_seconds<s.scenes[8].duration_seconds)
                p=self.create(k)
                a=self.client.get(f"/api/projects/{p['id']}/story-intelligence").json()["audit"]
                self.assertFalse([i for i in a["issues"] if i["level"]=="blocker"],a)
    def test_memory_and_exhaustion(self):
        for _ in TEMPLATES:
            d=self.draft();self.assertEqual(d.status_code,200,d.text)
            self.client.post("/api/projects",headers=H,json=d.json()["story"])
        self.assertEqual(self.draft().status_code,409)
        self.assertTrue(self.draft("holiday").json()["audit"]["similar"])
        self.assertEqual(len(self.client.get("/api/story-intelligence/memory").json()["entries"]),4)
    def test_review_revision_and_conflict(self):
        p=self.create();path=f"/api/projects/{p['id']}/story-intelligence"
        req={"revision":1,"version":0,"checks":{},"approve":True}
        self.assertEqual(self.client.put(path+"/review",headers=H,json=req).status_code,400)
        req["checks"]={k:True for k in CHECKS}
        s=self.client.put(path+"/review",headers=H,json=req)
        self.assertEqual(s.status_code,200,s.text);self.assertTrue(s.json()["effective_approved"])
        self.assertEqual(self.client.put(path+"/review",headers=H,json=req).status_code,409)
        story={**p["story"],"title":"Outro título"}
        self.assertEqual(self.client.put(f"/api/projects/{p['id']}?revision=1",headers=H,json=story).status_code,200)
        self.assertFalse(self.client.get(path).json()["effective_approved"])
        self.assertEqual(self.client.put(path+"/review",headers=H,json=req).status_code,409)
        records=self.client.get("/api/story-intelligence/memory").json()["entries"]
        self.assertTrue(any(m["revision"]==1 and m["approved"] for m in records))
    def test_brief_and_invalid(self):
        p=self.create()
        b=self.client.post("/api/story-intelligence/brief",headers=H,json={"theme":"Amor"}).json()["prompt"]
        for phrase in ("Amor","get_story_schema",p["story"]["title"],"11 beats","20s"):self.assertIn(phrase,b)
        self.assertEqual(self.draft("unknown").status_code,422)
        p=self.client.post("/api/projects",headers=H,json={"title":"Rascunho"}).json()
        a=self.client.get(f"/api/projects/{p['id']}/story-intelligence").json()["audit"]
        self.assertTrue(any(x["level"]=="blocker" for x in a["issues"]))

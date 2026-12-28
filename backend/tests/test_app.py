import tempfile, unittest, json
from pathlib import Path
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.models import Story

SAMPLE=Path(__file__).resolve().parents[2]/"examples"/"abracos.json"
H={"X-Novela-Client":"studio"}
class AppTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.app=make_app(Path(self.tmp.name)/"db.sqlite")
        self.client=TestClient(self.app)
    def tearDown(self):
        self.client.close(); self.tmp.cleanup()
    def test_create_update_conflict(self):
        p=self.client.post("/api/projects",json={"title":"Teste"},headers=H)
        self.assertEqual(p.status_code,201)
        p=p.json(); self.assertEqual(p["status"],"draft")
        self.assertEqual(len(self.client.get("/api/projects").json()),1)
        self.assertEqual(self.client.put(f"/api/projects/{p['id']}?revision=1",json={"title":"Novo"},headers=H).status_code,200)
        self.assertEqual(self.client.put(f"/api/projects/{p['id']}?revision=1",json={"title":"Conflito"},headers=H).status_code,409)
        self.assertEqual(len(self.client.get(f"/api/projects/{p['id']}/events").json()),2)
    def test_example(self):
        story=json.loads(SAMPLE.read_text(encoding="utf-8"))
        p=self.client.post("/api/projects",json=story,headers=H)
        self.assertEqual(p.status_code,201,p.text); self.assertEqual(p.json()["issues"],[])
    def test_validation(self):
        self.assertEqual(self.client.post("/api/projects",json={"title":"x","aspect_ratio":"16:9"},headers=H).status_code,422)
        story={"title":"X","scenes":[{"id":"s","stage":"rule","duration_seconds":2,"lines":[{"character_id":"missing","text":"hi"}]}]}
        self.assertEqual(self.client.post("/api/projects",json=story,headers=H).status_code,422)
    def test_idempotent_remote(self):
        story=Story(title="remote")
        a=self.app.state.store.create(story,"remote-1")
        b=self.app.state.store.create(story,"remote-1")
        self.assertEqual(a["id"],b["id"])
        self.assertEqual(len(self.app.state.store.list()),1)
    def test_browser_guard(self):
        self.assertEqual(self.client.post("/api/projects",json={"title":"X"}).status_code,403)
        self.assertEqual(self.client.get("/api/projects",headers={"Origin":"https://evil.example"}).status_code,403)
    def test_persistence(self):
        self.client.post("/api/projects",json={"title":"Persistente"},headers=H)
        reopened=make_app(Path(self.tmp.name)/"db.sqlite")
        self.assertEqual(reopened.state.store.list()[0]["story"]["title"],"Persistente")
if __name__=="__main__": unittest.main()

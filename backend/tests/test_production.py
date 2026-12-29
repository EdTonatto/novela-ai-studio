import asyncio,json,tempfile,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.story_templates import make_story
from novela.story_intelligence import CHECKS
from novela.store import utc
from novela.production import Action
from test_voice import Fake,H

class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=Path(self.tmp.name)/"db.sqlite"
        self.fake=Fake();self.app=make_app(self.db,self.fake);self.c=TestClient(self.app,headers=H);self.s=self.app.state.production
        self.tools=patch("novela.production.shutil.which",side_effect=lambda n:"/fake/"+n);self.tools.start()
    def tearDown(self):
        self.tools.stop();self.c.close();self.tmp.cleanup()
    def project(self,template="holiday"):
        story=make_story(template,"Lia","blocky-original-3d",150)
        p=self.c.post("/api/projects",json=story.model_dump()).json()
        path=f"/api/projects/{p['id']}"
        self.assertEqual(self.c.put(path+"/voice/profiles/child",json={"voice_id":"test","name":"Test"}).status_code,200)
        r=self.c.put(path+"/story-intelligence/review",json={"revision":1,"version":0,"checks":{k:True for k in CHECKS},"approve":True})
        self.assertEqual(r.status_code,200,r.text)
        return p
    def create(self,p,mode="adaptive"):
        r=self.c.post("/api/production",json={"project_id":p["id"],"revision":p["revision"],"quality":"draft","sound_mode":mode})
        self.assertEqual(r.status_code,202,r.text);return r.json()["id"]
    def tick(self):asyncio.run(self.s.tick())
    def get(self,j):return self.c.get("/api/production/"+j).json()
    def action(self,j,a,**kw):return self.c.post("/api/production/"+j+"/action",json={"action":a,**kw})
    def authorize(self,j):
        q=self.get(j)["quote"];self.assertIsNotNone(q)
        r=self.action(j,"approve_voice",quote_id=q["id"],confirm_paid=True);self.assertEqual(r.status_code,200,r.text)
    def test_paid_gate_queue_and_sound(self):
        p=self.project();j=self.create(p);self.tick()
        self.assertEqual(self.get(j)["status"],"awaiting_voice");self.assertEqual(self.fake.paid,[])
        p2=self.project("friendship");k=self.create(p2);self.tick()
        self.assertEqual(self.get(k)["status"],"awaiting_voice")
        q=self.get(j)["quote"];self.assertEqual(self.action(j,"approve_voice",quote_id=q["id"]).status_code,409)
        self.assertEqual(self.action(j,"approve_voice",quote_id=str(uuid.uuid4()),confirm_paid=True).status_code,409)
        self.authorize(j);self.assertEqual(self.fake.paid,[]);self.tick()
        self.assertEqual(len(self.fake.paid),11)
        self.assertEqual(self.get(j)["status"],"awaiting_sound")
        s=self.app.state.assembly.sound.state(p["id"])
        self.assertEqual(self.action(j,"approve_sound",sound_plan_id="0"*64).status_code,409)
        self.assertEqual(self.action(j,"approve_sound",sound_plan_id=s["sound_plan_id"]).status_code,200)
        self.assertEqual(self.get(j)["stage"],"render");self.assertEqual(len(self.get(j)["approved_quotes"]),1)
    def test_unestimated_production_requires_separate_permission(self):
        from novela.voice import EstimateUnavailable
        async def unavailable(p):raise EstimateUnavailable("not_estimable")
        self.fake.estimate=unavailable
        p=self.project();j=self.create(p,"voice_only");self.tick()
        q=self.get(j)["quote"];self.assertEqual(q["unestimated_calls"],11)
        self.assertEqual(self.action(j,"approve_voice",quote_id=q["id"],confirm_paid=True).status_code,409)
        self.assertEqual(self.fake.paid,[])
        r=self.action(j,"approve_voice",quote_id=q["id"],confirm_paid=True,accept_unestimated=True)
        self.assertEqual(r.status_code,200,r.text);self.tick()
        self.assertEqual(len(self.fake.paid),11)
        self.assertEqual(self.get(j)["project_unestimated_calls"]["ready"],11)
        self.assertTrue(self.get(j)["approved_quotes"][0]["accept_unestimated"])
    def test_restart_drops_paid_authorization(self):
        p=self.project();j=self.create(p);self.tick();self.authorize(j)
        reopened=make_app(self.db,self.fake).state.production
        self.assertEqual(reopened.raw(j)["status"],"paused")
        asyncio.run(reopened.tick());self.assertEqual(self.fake.paid,[])
        reopened.action(j,Action(action="resume"))
        asyncio.run(reopened.tick());self.assertEqual(reopened.raw(j)["status"],"awaiting_voice");self.assertEqual(self.fake.paid,[])
    def test_uncertain_not_retried(self):
        p=self.project();j=self.create(p);self.tick();self.authorize(j);self.fake.fail=True;self.tick()
        self.assertEqual(len(self.fake.paid),1);self.assertEqual(self.get(j)["status"],"paused")
        self.fake.fail=False;self.assertEqual(self.action(j,"resume").status_code,200);self.tick()
        self.assertEqual(self.get(j)["status"],"paused");self.assertEqual(len(self.fake.paid),1)
    def test_revision_duplicate_cancel(self):
        p=self.project();j=self.create(p)
        self.assertEqual(self.c.post("/api/production",json={"project_id":p["id"],"revision":1}).status_code,409)
        self.tick();self.c.put(f"/api/projects/{p['id']}?revision=1",json={**p["story"],"title":"Alterado"})
        self.assertEqual(self.action(j,"approve_voice",quote_id=self.get(j)["quote"]["id"],confirm_paid=True).status_code,409)
        self.assertEqual(self.action(j,"cancel").status_code,200);self.assertEqual(self.get(j)["status"],"cancelled");self.assertEqual(self.fake.paid,[])
    def test_resume_reuses_ready_render_and_completes(self):
        p=self.project();pid=p["id"];j=self.create(p,"voice_only");self.tick();self.authorize(j);self.tick()
        self.assertEqual(self.get(j)["stage"],"render")
        vp=self.app.state.visual.plan(pid);vid=str(uuid.uuid4());root=self.app.state.visual.jobdir(vid);root.mkdir();(root/"movie.mp4").write_bytes(b"mock")
        with self.app.state.store.connect() as db:db.execute("INSERT INTO visual_jobs VALUES(?,?,?,?,?,?,?,?,?,NULL)",(vid,pid,vp["plan_id"],"movie",None,"draft","ready",utc(),utc()))
        self.tick();self.assertEqual(self.get(j)["stage"],"assembly");self.assertEqual(self.get(j)["visual_job_id"],vid)
        aid=str(uuid.uuid4());aroot=self.app.state.assembly.jobdir(aid);aroot.mkdir()
        def assembly_start(pid,body):
            with self.app.state.store.connect() as db:db.execute("INSERT INTO assembly_jobs VALUES(?,?,?,?,?,?,?,NULL)",(aid,pid,body.plan_id,vid,"running",utc(),utc()))
            return {"id":aid}
        with patch.object(self.app.state.assembly,"start",side_effect=assembly_start):self.tick()
        self.assertEqual(self.get(j)["status"],"assembling")
        (aroot/"final.mp4").write_bytes(b"mock");(aroot/"result.json").write_text("{}")
        self.app.state.assembly.status(aid,"ready");self.tick()
        self.assertEqual(self.get(j)["status"],"completed");self.assertTrue(self.get(j)["download_available"])
        self.assertEqual(len(self.fake.paid),11)
    def test_quote_expired(self):
        p=self.project();j=self.create(p);self.tick();q=self.get(j)["quote"];q["expires_at"]=time.time()-1
        self.s.change(j,quote=json.dumps(q))
        self.assertEqual(self.action(j,"approve_voice",quote_id=q["id"],confirm_paid=True).status_code,409)
        self.assertEqual(self.fake.paid,[])
    def test_cancel_during_voice_stops_before_next_call(self):
        p=self.project();j=self.create(p);self.tick();self.authorize(j)
        original=self.fake.synthesize
        async def synth(payload):
            result=await original(payload)
            self.s.action(j,Action(action="cancel"))
            return result
        self.fake.synthesize=synth
        self.tick()
        self.assertEqual(len(self.fake.paid),1)
        self.assertEqual(self.get(j)["status"],"cancelled")
    def test_changed_model_requires_new_quote(self):
        p=self.project();j=self.create(p);self.tick();self.authorize(j)
        self.c.put(f"/api/projects/{p['id']}/voice/profiles/child",json={"voice_id":"test","name":"Test","preferred_model":"turbo"})
        self.tick()
        self.assertEqual(self.get(j)["status"],"paused")
        self.assertEqual(self.fake.paid,[])

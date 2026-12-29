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
    def test_live_quote_and_voice_progress(self):
        p=self.project();j=self.create(p,"voice_only")
        initial=self.get(j)["steps"];self.assertEqual(initial["preflight"]["state"],"waiting")
        self.assertEqual(initial["voice"]["state"],"pending")
        observed=[]
        estimate=self.fake.estimate
        async def tracked_estimate(payload):
            stage=self.s.view(self.s.raw(j))["steps"]["voice"];observed.append(stage)
            return await estimate(payload)
        self.fake.estimate=tracked_estimate;self.tick()
        self.assertEqual(len(observed),11)
        self.assertEqual(observed[0]["done"],0)
        self.assertEqual(observed[-1]["done"],10)
        self.assertTrue(all(v["total"]==11 and v["unit"]=="estimativas" for v in observed))
        waiting=self.get(j)["steps"]["voice"];self.assertEqual(waiting["state"],"waiting")
        self.assertEqual(waiting["done"],0);self.assertEqual(waiting["unit"],"falas")
        self.authorize(j)
        synthesis=self.fake.synthesize;live=[]
        async def tracked_synthesize(payload):
            live.append(self.s.view(self.s.raw(j))["steps"]["voice"])
            return await synthesis(payload)
        self.fake.synthesize=tracked_synthesize;self.tick()
        self.assertEqual([v["done"] for v in live],list(range(11)))
        self.assertTrue(all(v["state"]=="active" and v["total"]==11 for v in live))
        steps=self.get(j)["steps"];self.assertEqual(steps["voice"]["percent"],100)
        self.assertEqual(steps["sound"]["state"],"skipped")
    def test_child_progress_uses_logs_and_retains_failure_progress(self):
        p=self.project();j=self.create(p)
        vid=str(uuid.uuid4());root=self.s.visual.jobdir(vid);root.mkdir()
        (root/"plan.json").write_text(json.dumps({"frame_end":100,"scenes":[{"frame_start":1,"frame_end":50},{"frame_start":51,"frame_end":100}]}))
        (root/"render.log").write_text("NOVELA_FRAME_RENDERED 60\n")
        with self.app.state.store.connect() as db:
            db.execute("INSERT INTO visual_jobs VALUES(?,?,?,?,?,?,?,?,?,NULL)",(vid,p["id"],"x","movie",None,"draft","running",utc(),utc()))
        self.s.change(j,status="rendering",stage="render",visual_job_id=vid)
        render=self.get(j)["steps"]["render"];self.assertEqual(render["percent"],60)
        self.assertEqual(render["done"],60);self.assertEqual(render["total"],100)
        self.assertIn("2/2",render["detail"])
        self.s.visual.set_status(vid,"failed","erro");self.s.pause(j,"erro")
        render=self.get(j)["steps"]["render"];self.assertEqual(render["state"],"paused")
        self.assertEqual(render["percent"],60)
        (root/"concat.txt").write_text("file shot_000.mp4")
        self.assertEqual(self.get(j)["steps"]["render"]["percent"],99)
        aid=str(uuid.uuid4());aroot=self.s.assembly.jobdir(aid);aroot.mkdir()
        (aroot/"manifest.json").write_text(json.dumps({"timeline":{"duration_ms":10000,"frame_end":240,"fps":24}}))
        (aroot/"assembly.log").write_text("out_time_us=2500000\nprogress=continue\n")
        with self.app.state.store.connect() as db:
            db.execute("INSERT INTO assembly_jobs VALUES(?,?,?,?,?,?,?,NULL)",(aid,p["id"],"x",vid,"running",utc(),utc()))
        self.s.change(j,status="assembling",stage="assembly",assembly_job_id=aid)
        assembly=self.get(j)["steps"]["assembly"];self.assertEqual(assembly["percent"],25)
        self.assertEqual(assembly["done"],2.5);self.assertEqual(assembly["total"],10)
        self.s.change(j,status="completed",stage="done")
        self.assertEqual(self.get(j)["steps"]["done"]["percent"],100)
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

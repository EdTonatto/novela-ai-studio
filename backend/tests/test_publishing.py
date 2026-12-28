import io,json,tempfile,unittest,uuid,zipfile,os,shutil,subprocess
from pathlib import Path
from unittest.mock import patch
import httpx
from PIL import Image
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.store import utc
from novela.publishing import YouTubeUploader,YouTubeUploadError,UploadRequest
from test_voice import H

class FakeUpload:
    configured=True
    def __init__(self):self.calls=[];self.fail=False
    def upload(self,path,m,req):
        self.calls.append((path,m,req))
        if self.fail:raise YouTubeUploadError("Resposta perdida.",True)
        return "abcdefghijk"

class PublishingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=Path(self.tmp.name)/"db.sqlite";self.app=make_app(self.db)
        self.c=TestClient(self.app,headers=H);self.fake=FakeUpload();self.app.state.publishing.uploader=self.fake
        self.p=self.c.post("/api/projects",json={"title":"Atual"}).json();self.job=str(uuid.uuid4());self.root=self.app.state.assembly.jobdir(self.job);self.root.mkdir()
        (self.root/"final.mp4").write_bytes(b"fake video")
        (self.root/"captions.srt").write_text("caption")
        (self.root/"manifest.json").write_text(json.dumps({"timeline":{"title":"Título renderizado","revision":1,"rule":"Nessa cidade, todos ajudam."}}),encoding="utf8")
        (self.root/"result.json").write_text(json.dumps({"width":360,"height":640,"frames":4500,"duration_seconds":150}))
        with self.app.state.store.connect() as db:db.execute("INSERT INTO assembly_jobs VALUES(?,?,?,?,?,?,?,NULL)",(self.job,self.p["id"],"a"*64,str(uuid.uuid4()),"ready",utc(),utc()))
        self.path="/api/publishing/"+self.job
    def tearDown(self):self.c.close();self.tmp.cleanup()
    def get(self):return self.c.get(self.path).json()
    def test_discovery_snapshot_metadata_conflict(self):
        lib=self.c.get("/api/publishing").json();self.assertEqual(len(lib["videos"]),1)
        self.assertEqual(lib["videos"][0]["metadata"]["title"],"Título renderizado")
        m={**self.get()["metadata"],"title":"Episódio 1","series":"Cidade","season":1,"episode":1,"hashtags":["#Historias","Historias","Feliz"]}
        result=self.c.put(self.path+"/metadata",json=m);self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json()["metadata"]["hashtags"],["Historias","Feliz"])
        self.assertEqual(self.c.put(self.path+"/metadata",json=m).status_code,409)
        self.c.put("/api/projects/"+self.p["id"]+"?revision=1",json={"title":"Editado"})
        self.assertEqual(self.get()["source_title"],"Título renderizado");self.assertEqual(self.get()["current_revision"],2)
    def test_schedule_manual_link_and_history(self):
        path=self.path+"/platform/tiktok"
        r={"version":0,"metadata_version":0,"status":"scheduled","scheduled_at":"2026-12-29T10:00:00-03:00"}
        q=self.c.put(path,json=r);self.assertEqual(q.status_code,200,q.text)
        record=q.json()["publications"][1];self.assertEqual(record["scheduled_at"],"2026-12-29T13:00:00+00:00")
        self.assertEqual(self.c.put(path,json=r).status_code,409)
        r.update(version=1,status="published",url="https://evil.example/video")
        self.assertEqual(self.c.put(path,json=r).status_code,422)
        r["url"]="https://www.tiktok.com/@test/video/123"
        self.assertEqual(self.c.put(path,json=r).status_code,200)
        self.assertEqual(len(self.c.get(self.path+"/history").json()),2)
    def test_cover_package(self):
        image=io.BytesIO();Image.new("RGB",(100,100),"blue").save(image,"PNG")
        r=self.c.post(self.path+"/cover/upload",content=image.getvalue(),headers={"Content-Type":"image/png"})
        self.assertEqual(r.status_code,200,r.text);self.assertTrue(r.json()["cover"])
        cover=self.c.get(self.path+"/cover");self.assertEqual(Image.open(io.BytesIO(cover.content)).size,(1080,1920))
        self.assertEqual(self.c.post(self.path+"/cover/upload",content=b"bad",headers={"Content-Type":"image/png"}).status_code,422)
        r=self.c.get(self.path+"/package/instagram");self.assertEqual(r.status_code,200)
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            self.assertEqual(set(z.namelist()),{"video.mp4","legendas.srt","capa.jpg","texto.txt","publicacao.json"})
            self.assertIn("Nessa cidade",z.read("texto.txt").decode())
        self.assertEqual(list(self.app.state.publishing.root.glob("tmp*")),[])
    def req(self):
        return {"version":0,"metadata_version":0,"confirm_private":True,"confirm_rights":True,"made_for_kids":False,"synthetic_media":False}
    def test_upload_explicit_private_and_no_duplicate(self):
        req=self.req()
        self.assertEqual(self.c.post(self.path+"/youtube/upload",json={**req,"confirm_private":False}).status_code,422)
        self.assertEqual(len(self.fake.calls),0)
        self.assertEqual(self.c.post(self.path+"/youtube/upload",json=req).status_code,202)
        r=self.get()["publications"][0];self.assertEqual(r["status"],"uploaded_private");self.assertEqual(r["remote_id"],"abcdefghijk")
        self.assertEqual(self.c.post(self.path+"/youtube/upload",json={**req,"version":r["version"]}).status_code,409)
        self.assertEqual(len(self.fake.calls),1)
    def test_uncertain_never_retries(self):
        self.fake.fail=True;r=self.c.post(self.path+"/youtube/upload",json=self.req());self.assertEqual(r.status_code,202)
        record=self.get()["publications"][0];self.assertEqual(record["status"],"uncertain")
        self.assertEqual(self.c.post(self.path+"/youtube/upload",json={**self.req(),"version":record["version"]}).status_code,409)
    def test_missing_file_and_guard(self):
        (self.root/"final.mp4").unlink();self.assertFalse(self.get()["available"])
        self.assertEqual(self.c.get(self.path+"/package/youtube").status_code,404)
        self.assertEqual(self.c.post(self.path+"/youtube/upload",json=self.req()).status_code,400)
        self.assertEqual(self.c.put(self.path+"/metadata",json=self.get()["metadata"],headers={"Origin":"https://evil.example"}).status_code,403)

    def test_restart_marks_pending_upload_uncertain(self):
        self.c.post(self.path+"/youtube/upload",json=self.req())
        with self.app.state.store.connect() as db:db.execute("UPDATE publication_records SET status='uploading' WHERE job_id=?",(self.job,))
        re=make_app(self.db).state.publishing
        self.assertEqual(re.item(self.job)["publications"][0]["status"],"uncertain")
        self.assertEqual(re.history(self.job)[0]["status"],"uncertain")
    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg required")
    def test_extract_real_cover_frame(self):
        subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","color=blue:s=360x640:d=1:r=24","-c:v","libx264","-threads","2","-pix_fmt","yuv420p",str(self.root/"final.mp4")],check=True)
        r=self.c.post(self.path+"/cover/frame",json={"seconds":0})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(Image.open(io.BytesIO(self.c.get(self.path+"/cover").content)).size,(1080,1920))

class YouTubeContract(unittest.TestCase):
    def test_private_stream_contract(self):
        calls=[]
        def handler(req):
            calls.append(req)
            if req.method=="POST":
                body=json.loads(req.content);self.assertEqual(body["status"]["privacyStatus"],"private");self.assertTrue(body["status"]["selfDeclaredMadeForKids"]);self.assertFalse(body["status"]["containsSyntheticMedia"])
                return httpx.Response(200,headers={"Location":"https://www.googleapis.com/upload/youtube/v3/videos?upload_id=test"})
            self.assertEqual(req.content,b"video")
            return httpx.Response(201,json={"id":"abcdefghijk","status":{"privacyStatus":"private"}})
        original=httpx.Client
        with tempfile.TemporaryDirectory() as t,patch.dict(os.environ,{"NOVELA_YOUTUBE_ACCESS_TOKEN":"fake"}),patch("novela.publishing.httpx.Client",side_effect=lambda **kw:original(transport=httpx.MockTransport(handler),**kw)):
            path=Path(t)/"video.mp4";path.write_bytes(b"video")
            req=UploadRequest(version=0,metadata_version=0,confirm_private=True,confirm_rights=True,made_for_kids=True,synthetic_media=False)
            self.assertEqual(YouTubeUploader().upload(path,{"title":"Test","description":"Test","hashtags":[]},req),"abcdefghijk")
        self.assertEqual(len(calls),2)

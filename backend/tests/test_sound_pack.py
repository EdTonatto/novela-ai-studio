import hashlib, io, json, os, shutil, tempfile, unittest, uuid, zipfile
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.sound import pick
from test_assembly import wav_bytes

H={"X-Novela-Client":"studio"}
def pack(items,extra=None,corrupt=False):
    b=io.BytesIO();assets=[]
    with zipfile.ZipFile(b,"w") as z:
        for n,(kind,cat,data,meta) in enumerate(items):
            path=f"{kind}/{cat}/{n}.wav"
            z.writestr(path,data)
            assets.append({"path":path,"name":f"item {n}","kind":kind,"category":cat,"sha256":("0"*64 if corrupt and n==len(items)-1 else hashlib.sha256(data).hexdigest()),**meta})
        z.writestr("manifest.json",json.dumps({"format":"novela-sound-pack","version":1,"assets":assets}))
        if extra:z.writestr(extra,b"bad")
    return b.getvalue()

@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
class SoundPackTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"studio.sqlite"
        self.app=make_app(self.path);self.c=TestClient(self.app,headers=H)
    def tearDown(self):
        self.c.close();self.temp.cleanup()
    def put(self,data):
        return self.c.post("/api/sound/library/import-pack",content=data)
    def library(self):
        return self.c.get("/api/sound/library").json()["assets"]
    def test_pack_dedup_and_metadata(self):
        data=pack([("music","hope",wav_bytes(),{"favorite":True,"tags":["piano"],"intensity":"low","rhythm":"slow","instruments":"piano"}),("music","happy",wav_bytes(),{})])
        r=self.put(data);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()["imported"],2)
        self.assertEqual(self.put(data).json()["duplicates"],2)
        a=next(a for a in self.library() if a["category"]=="hope")
        self.assertEqual(a["tags"],["piano"]);self.assertTrue(a["favorite"]);self.assertEqual(a["intensity"],"low");self.assertEqual(a["usage_count"],0)
        # Exact same audio in a different category is intentional, not a duplicate.
        self.assertEqual(len(self.library()),2)
        r=self.c.post("/api/sound/library",params={"filename":"x.wav","name":"same","kind":"music","category":"hope"},content=wav_bytes())
        self.assertTrue(r.json()["duplicate"]);self.assertEqual(len(self.library()),2)
    def test_atomic_invalid_pack_and_traversal(self):
        good=[("music","hope",wav_bytes(),{}),("effect","hook",wav_bytes(),{})]
        self.assertEqual(self.put(pack(good,corrupt=True)).status_code,400)
        self.assertEqual(self.library(),[])
        self.assertEqual(self.put(pack(good,extra="../escape.wav")).status_code,400)
        self.assertEqual(self.library(),[])
        self.assertEqual(self.put(pack(good+[("music","hope",b"not audio",{})])).status_code,400)
        self.assertEqual(self.library(),[])
        self.assertEqual(list((self.path.parent/"assembly"/"sound-library").glob("*.wav")),[])
    def test_backup_restore(self):
        r=self.put(pack([("music","hope",wav_bytes(),{"active":False,"favorite":True,"tags":["test"]})]));self.assertEqual(r.status_code,200)
        r=self.c.get("/api/sound/library/export-pack");self.assertEqual(r.status_code,200,r.text if r.status_code!=200 else "")
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            self.assertIsNone(z.testzip());self.assertEqual(json.loads(z.read("manifest.json"))["assets"][0]["tags"],["test"])
        self.assertEqual(self.put(r.content).json()["duplicates"],1)
        with tempfile.TemporaryDirectory() as temp:
            with TestClient(make_app(Path(temp)/"other.sqlite"),headers=H) as c:
                actual=c.post("/api/sound/library/import-pack",content=r.content)
                self.assertEqual(actual.json()["imported"],1)
                a=c.get("/api/sound/library").json()["assets"][0];self.assertFalse(a["active"]);self.assertTrue(a["favorite"])
    def test_usage_and_variety(self):
        self.put(pack([("music","hope",wav_bytes(),{})]))
        a=self.library()[0];service=self.app.state.assembly.sound
        # Idempotent history per successfully completed job.
        pid,jid=str(uuid.uuid4()),str(uuid.uuid4())
        sound={"cues":[{"asset_id":a["id"],"gain":.12}]*2}
        with service.store.connect() as db:
            service.record_usage(db,pid,jid,sound,"2026-01-01T00:00:00Z");service.record_usage(db,pid,jid,sound,"2026-01-01T00:00:00Z")
        self.assertEqual(self.library()[0]["usage_count"],1)
        history=self.c.get("/api/sound/library/"+a["id"]+"/usage").json()
        self.assertEqual(len(history),1);self.assertEqual(history[0]["job_id"],jid)
        options=[{**a,"usage_count":1,"favorite":True},{**a,"id":"other","usage_count":0}]
        self.assertEqual(pick(options,"music","hope","seed"),"other")
    def test_storage_configuration(self):
        custom=Path(self.temp.name)/"custom"
        with patch.dict(os.environ,{"NOVELA_SOUND_LIBRARY_DIR":str(custom)}):
            with TestClient(make_app(Path(self.temp.name)/"new"/"studio.sqlite"),headers=H) as c:
                r=c.post("/api/sound/library/import-pack",content=pack([("effect","hook",wav_bytes(),{})]))
                self.assertEqual(r.status_code,200,r.text)
                self.assertTrue((custom/(r.json()["assets"][0]["id"]+".wav")).exists())
                self.assertEqual(c.get("/api/sound/library").json()["storage_path"],str(custom))

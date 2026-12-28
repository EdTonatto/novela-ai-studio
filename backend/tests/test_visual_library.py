import hashlib,json,struct,tempfile,unittest,uuid
from pathlib import Path
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.visual import Profile,Direction,auto_profile
from novela.visual_library import check_glb,hash_file
from pydantic import ValidationError

H={"X-Novela-Client":"studio"}
def glb(doc):
    body=json.dumps(doc).encode();body+=b" "*((-len(body))%4)
    return struct.pack("<4sII",b"glTF",2,20+len(body))+struct.pack("<I4s",len(body),b"JSON")+body

class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/"db.sqlite";self.app=make_app(self.path);self.c=TestClient(self.app,headers=H)
        self.lib=self.app.state.visual.library
    def tearDown(self):self.c.close();self.tmp.cleanup()
    def seed(self,kind):
        aid=str(uuid.uuid4());p=self.lib.path(aid);p.write_bytes(glb({"asset":{"version":"2.0"}}));sha=hash_file(p)
        with self.app.state.store.connect() as db:db.execute("INSERT INTO visual_assets VALUES(?,?,?,?,?,?,?,?,?,?,?)",(aid,"Test model",kind,"test","[]",1,"glb",sha,sha,json.dumps({"dimensions":[1,1,1],"mesh_count":1,"vertices":8}),"2026-01-01"))
        return aid
    def test_builtin_and_custom_presets(self):
        items=self.c.get("/api/visual/library").json()["presets"];self.assertEqual(len(items),13)
        self.assertEqual({a["profile"]["style"] for a in items},{"blocky","stylized","fruit"})
        r=self.c.post("/api/visual/library/presets",json={"name":"My orange","profile":{"style":"fruit","fruit":"orange","accessory":"glasses"}});self.assertEqual(r.status_code,201,r.text)
        aid=r.json()["id"];self.assertEqual(self.c.post("/api/visual/library/presets/"+aid+"/archive").status_code,200)
        self.assertFalse(next(a for a in self.c.get("/api/visual/library").json()["presets"] if a["id"]==aid)["active"])
        self.assertEqual(self.c.post("/api/visual/library/presets",json={"name":"Invalid","profile":{"style":"imported"}}).status_code,400)
    def test_ref_and_snapshot(self):
        model=self.seed("character");prop=self.seed("prop");env=self.seed("environment")
        p=Profile(style="imported",model_id=model);d=Direction(environment_model_id=env,custom_props=[{"asset_id":prop}])
        refs=self.lib.references([p],[d],strict=True);self.assertEqual(set(refs),{model,prop,env})
        root=Path(self.tmp.name)/"job";root.mkdir();self.lib.snapshot(refs,root)
        self.assertEqual((root/"models"/(model+".glb")).read_bytes(),self.lib.path(model).read_bytes())
        self.lib.path(model).unlink();self.assertFalse(self.lib.references([p],[d])[model]["available"])
    def test_model_metadata_archive_type_immutable(self):
        aid=self.seed("prop")
        r=self.c.put("/api/visual/library/models/"+aid,json={"name":"Renamed","kind":"prop","origin":"my asset","tags":["toy"],"active":False})
        self.assertEqual(r.status_code,200);self.assertFalse(r.json()["active"]);self.assertEqual(r.json()["tags"],["toy"])
        self.assertEqual(self.c.put("/api/visual/library/models/"+aid,json={"name":"Wrong","kind":"character"}).status_code,400)
        self.assertEqual(self.lib.model(aid,"prop")["name"],"Renamed")
    def test_invalid_external_glb_and_limits(self):
        p=Path(self.tmp.name)/"external.glb";p.write_bytes(glb({"asset":{"version":"2.0"},"buffers":[{"uri":"../other.bin"}]}))
        with self.assertRaises(ValueError):check_glb(p)
        from unittest.mock import patch
        with patch("novela.visual_library.shutil.which",return_value="/usr/bin/blender"):
            r=self.c.post("/api/visual/library/models",params={"filename":"bad.glb","name":"Bad","kind":"prop"},content=p.read_bytes());self.assertEqual(r.status_code,400)
        self.assertEqual(self.c.get("/api/visual/library").json()["models"],[])
        with self.assertRaises(ValidationError):Direction(props=["coin","ball","gift","phone"],custom_props=[{"asset_id":str(uuid.uuid4())}])
    def test_plan_library_style_and_wrong_kind(self):
        aid=self.seed("prop")
        story={"title":"Fruit","style":"fruit-humanoid","characters":[{"id":"kid","name":"Morango","visual":"morango com moletom"}],"scenes":[{"id":"s1","stage":"rule","duration_seconds":1,"location":"Praia","visual_direction":"bola e celular"}]}
        pid=self.c.post("/api/projects",json=story).json()["id"];url=f"/api/projects/{pid}/visual";p=self.c.get(url).json()
        profile=p["characters"][0]["profile"];self.assertEqual(profile["style"],"fruit");self.assertEqual(profile["fruit"],"strawberry");self.assertEqual(profile["clothing"],"hoodie");self.assertEqual(p["scenes"][0]["direction"]["location"],"beach")
        d={**p["scenes"][0]["direction"],"environment_model_id":aid}
        r=self.c.put(url+"/settings",json={"revision":p["revision"],"version":p["version"],"settings":{"scenes":{"s1":d}}});self.assertEqual(r.status_code,400)
        d={**p["scenes"][0]["direction"],"custom_props":[{"asset_id":aid}]}
        r=self.c.put(url+"/settings",json={"revision":p["revision"],"version":p["version"],"settings":{"scenes":{"s1":d}}});self.assertEqual(r.status_code,200,r.text);self.assertIn(aid,r.json()["models"])
        self.assertNotEqual(p["plan_id"],r.json()["plan_id"])

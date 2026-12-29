import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.setup import Setup,SetupUpdate,dpapi,exe,url_ok
from test_voice import H

class SetupTests(unittest.TestCase):
    def test_managed_session_and_tool_paths(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"NOVELA_DESKTOP_SESSION":"test-session","NOVELA_REMOTE_URL":"","NOVELA_WORKER_TOKEN":""}):
            root=Path(tmp);tools=root/"tools";tools.mkdir()
            for n in ("blender","ffmpeg","ffprobe"):(tools/exe(n)).touch()
            app=make_app(root/"studio.sqlite3");c=TestClient(app,headers=H)
            try:
                self.assertEqual(c.get("/api/health").status_code,403)
                self.assertEqual(c.get("/api/setup").status_code,403)
                self.assertEqual(c.post("/api/projects",json={"title":"x"}).status_code,403)
                headers={"X-Novela-Session":"test-session"}
                self.assertEqual(c.get("/api/health",headers=headers).status_code,200)
                self.assertEqual(c.put("/api/setup",json={"remote_url":"https://user:pass@example.com"},headers=headers).status_code,422)
                self.assertEqual(c.put("/api/setup",json={"blender_dir":"relative"},headers=headers).status_code,422)
                r=c.put("/api/setup",json={"blender_dir":str(tools),"ffmpeg_dir":str(tools),"remote_url":"https://example.com/"},headers=headers)
                self.assertEqual(r.status_code,200,r.text)
                self.assertEqual(r.json()["remote_url"],"https://example.com")
                self.assertEqual(json.loads((root/"desktop-settings.json").read_text())["blender_dir"],str(tools.resolve()))
                self.assertEqual(c.post("/api/projects",json={"title":"x"},headers=headers).status_code,201)
            finally:c.close()
    def test_desktop_webview_cors_preflight_requires_no_session_but_actual_requests_do(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"NOVELA_DESKTOP_SESSION":"test-session","NOVELA_REMOTE_URL":"","NOVELA_WORKER_TOKEN":""}):
            with TestClient(make_app(Path(tmp)/"studio.sqlite3")) as c:
                for origin in ("http://tauri.localhost","https://tauri.localhost","tauri://localhost","http://127.0.0.1:5173"):
                    with self.subTest(origin=origin):
                        preflight={"Origin":origin,"Access-Control-Request-Method":"GET","Access-Control-Request-Headers":"content-type,x-novela-client,x-novela-session"}
                        r=c.options("/api/health",headers=preflight)
                        self.assertEqual(r.status_code,200,r.text)
                        self.assertEqual(r.headers["access-control-allow-origin"],origin)
                        self.assertIn("x-novela-session",r.headers["access-control-allow-headers"].lower())
                        self.assertEqual(c.get("/api/health",headers={"Origin":origin}).status_code,403)
                        self.assertEqual(c.get("/api/health",headers={"Origin":origin,"X-Novela-Session":"wrong"}).status_code,403)
                        actual={"Origin":origin,"X-Novela-Session":"test-session",**H}
                        self.assertEqual(c.get("/api/health",headers=actual).status_code,200)
                        self.assertEqual(c.options("/api/setup",headers={**preflight,"Access-Control-Request-Method":"PUT"}).status_code,200)
                        self.assertEqual(c.put("/api/setup",headers={"Origin":origin,**H},json={}).status_code,403)
                        self.assertEqual(c.put("/api/setup",headers=actual,json={}).status_code,200)
                self.assertEqual(c.options("/api/health",headers={**preflight,"Origin":"https://evil.example"}).status_code,403)
                self.assertEqual(c.options("/api/health",headers={**preflight,"Access-Control-Request-Method":"TRACE"}).status_code,400)
                self.assertEqual(c.options("/api/health",headers={**preflight,"Access-Control-Request-Headers":"x-unknown"}).status_code,400)
                self.assertEqual(c.options("/api/health",headers={**preflight,"Host":"evil.example"}).status_code,400)
                self.assertEqual(c.options("/api/health",headers={"Origin":origin}).status_code,403)
    def test_development_cannot_store_secrets(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"NOVELA_DESKTOP_SESSION":""}):
            c=TestClient(make_app(Path(tmp)/"studio.sqlite3"),headers=H)
            self.assertEqual(c.put("/api/setup",json={"heygen":"secret"}).status_code,403)
            self.assertFalse((Path(tmp)/"desktop-settings.json").exists());c.close()
    @unittest.skipUnless(os.name=="nt","Windows DPAPI required")
    def test_dpapi_per_user_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{}):
            service=Setup(tmp,True)
            service.save(SetupUpdate(heygen="fake-local-test-secret"))
            self.assertNotIn("fake-local-test-secret",service.path.read_text())
            self.assertNotIn("fake-local-test-secret",json.dumps(service.state()))
            os.environ.pop("HEYGEN_API_KEY",None);Setup(tmp,True)
            self.assertEqual(os.environ["HEYGEN_API_KEY"],"fake-local-test-secret")
            service.save(SetupUpdate(heygen=""));self.assertNotIn("HEYGEN_API_KEY",os.environ)
    def test_url(self):
        self.assertTrue(url_ok("https://example.com"));self.assertTrue(url_ok("http://127.0.0.1:8787"))
        for v in ("http://example.com","https://example.com/mcp","https://example.com?q=secret","https://a:b@example.com","https://example.com:bad"):self.assertFalse(url_ok(v),v)

import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from novela import web_render
from novela.visual import RenderRequest

class WebRenderTests(unittest.TestCase):
    def setUp(self):
        self.plan={"characters":[{"profile":{"style":"blocky"}}],"style":"blocky-original-3d","models":{},"scenes":[]}
    def test_assets_self_contained(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            html=web_render.write_html(root,self.plan,"standard")
            self.assertIn('width="720" height="1280"',html.read_text())
            self.assertIn('src="web_engine.js"',html.read_text())
            self.assertEqual(json.loads((root/"web_plan.js").read_text().split("=",1)[1].strip().removesuffix(";")),self.plan)
            self.assertIn("novelaRenderFrame",(root/"web_engine.js").read_text())
    def test_preflight_web_without_blender(self):
        with patch("novela.web_render.browser_path",return_value="/browser"),patch("novela.web_render.shutil.which",side_effect=lambda x:"/ffmpeg" if x=="ffmpeg" else None):
            web_render.check_plan(self.plan)
            self.assertEqual(RenderRequest(render_mode="web",plan_id="a"*64).render_mode,"web")
            with self.assertRaisesRegex(ValueError,"Blender"):web_render.check_plan(self.plan,"blend")
            with self.assertRaisesRegex(ValueError,"Blender"):web_render.check_plan({**self.plan,"models":{"a":{}}})
            with self.assertRaisesRegex(ValueError,"realistas"):web_render.check_plan({**self.plan,"style":"human-realistic"})
    def test_missing_dependencies(self):
        with patch("novela.web_render.browser_path",return_value=None):
            with self.assertRaisesRegex(ValueError,"Chrome"):web_render.check_plan(self.plan)
        with patch("novela.web_render.browser_path",return_value="/browser"),patch("novela.web_render.shutil.which",return_value=None):
            web_render.check_plan(self.plan,"preview")
            with self.assertRaisesRegex(ValueError,"FFmpeg"):web_render.check_plan(self.plan)

    @unittest.skipUnless(__import__("os").environ.get("NOVELA_WEB_SMOKE")=="1","Navegador real: habilite NOVELA_WEB_SMOKE=1")
    def test_real_browser_preview(self):
        import subprocess
        from novela.app import make_app
        from fastapi.testclient import TestClient
        from novela.story_templates import make_story
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            app=make_app(root/"db.sqlite")
            with TestClient(app,headers={"X-Novela-Client":"studio"}) as client:
                p=client.post("/api/projects",json=make_story("holiday","Lia","blocky-original-3d",150).model_dump()).json()
                plan=app.state.visual.plan(p["id"])
                body=RenderRequest(plan_id=plan["plan_id"],render_mode="web",kind="preview",scene_id=plan["scenes"][0]["id"])
                with (root/"render.log").open("wb") as log:
                    web_render.render(plan,root,body,subprocess.Popen,lambda:False,log)
                data=(root/"preview.png").read_bytes()
                self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
                self.assertGreater(len(data),1000)

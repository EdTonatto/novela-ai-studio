"""Exercise Blender 4/5 settings without importing bpy in the backend process."""
import ast
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from novela.visual import blender_failure

SCRIPT=Path(__file__).resolve().parents[1]/"novela"/"visual_blender.py"

class Image5:
    media_type="IMAGE"
    def __setattr__(self,key,value):
        if key=="file_format":
            if value=="FFMPEG" and self.media_type!="VIDEO":raise ValueError("expected VIDEO")
            if value=="PNG" and self.media_type!="IMAGE":raise ValueError("expected IMAGE")
        super().__setattr__(key,value)

class CompatTests(unittest.TestCase):
    def settings(self,version):
        ns={"bpy":NS(app=NS(version=version))}
        tree=ast.parse(SCRIPT.read_text(encoding="utf-8"))
        tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ("configure","configure_video")]
        exec(compile(tree,str(SCRIPT),"exec"),ns)
        modern=version[0]>=5
        scene=NS(render=NS(image_settings=Image5() if modern else NS(),ffmpeg=NS()),view_settings=NS())
        ns["configure"](scene,{"fps":30},"standard")
        self.assertEqual(scene.render.engine,"BLENDER_EEVEE" if modern else "BLENDER_EEVEE_NEXT")
        self.assertEqual(scene.render.image_settings.file_format,"PNG")
        self.assertEqual(scene.render.resolution_x,720)
        ns["configure_video"](scene)
        self.assertEqual(scene.render.image_settings.file_format,"FFMPEG")
        self.assertEqual(scene.render.ffmpeg.codec,"H264")
        if modern:self.assertEqual(scene.render.image_settings.media_type,"VIDEO")
        ns["configure"](scene,{"fps":30},"standard")
        self.assertEqual(scene.render.image_settings.file_format,"PNG")
    def test_blender4(self):self.settings((4,3,2))
    def test_blender5(self):self.settings((5,3,0))
    def test_error_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            log=Path(tmp)/"render.log"
            log.write_text("Traceback (most recent call last):\n  File test.py, line 4\nTypeError: engine invalid\nBlender quit\n")
            self.assertIn("TypeError: engine invalid",blender_failure(log,1))
            self.assertIn("saída 42",blender_failure(log.with_name("missing"),42))

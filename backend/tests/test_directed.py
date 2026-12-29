import unittest
from novela.cinema import shots
from novela.visual import Direction, RenderRequest
from novela.hybrid import candidates,check,queue_url
from pydantic import ValidationError
from unittest.mock import patch

class DirectedTests(unittest.TestCase):
    def scene(self):
        d=Direction(cast=["kid","mom"],cinematic={"shots":[
            {"weight":1,"camera":"over_shoulder","focus":"kid","actors":[{"character_id":"kid","action":"run","look_at":"mom","x":-1,"end_x":-.5}]},
            {"weight":2,"camera":"two_shot","focus":"mom","ai_prompt":"Warm embrace","actors":[{"character_id":"mom","action":"kneel","look_at":"kid","x":1}]}]})
        s={"stage":"ending","frame_start":1,"frame_end":180,"direction":d.model_dump(),"lines":[]}
        s["shots"]=shots(s,30,"kid")
        return s
    def test_weighted_shots(self):
        q=self.scene()["shots"]
        self.assertEqual([(a["start_frame"],a["end_frame"]) for a in q],[(1,60),(61,180)])
        self.assertEqual(q[0]["mode"],"over_shoulder")
        self.assertEqual(q[0]["actors"][0]["look_at"],"mom")
        self.assertEqual(q[1]["mode"],"two_shot")
    def test_cast(self):
        with self.assertRaises(ValidationError):
            Direction(cast=["kid"],cinematic={"shots":[{"actors":[{"character_id":"kid","look_at":"missing"}]}]})
    def test_hybrid_safety(self):
        s=self.scene();p={"fps":30,"scenes":[s]}
        self.assertEqual(len(candidates(p)),1)
        with self.assertRaisesRegex(ValueError,"Autorize"):check(p,1,False)
        with self.assertRaisesRegex(ValueError,"FAL_KEY"):
            with patch.dict("os.environ",{},clear=True):check(p,1,True)
        s["lines"]=[{"kind":"dialogue","start_ms":2200,"end_ms":2300}]
        with self.assertRaisesRegex(ValueError,"diálogo"):candidates(p)
        with self.assertRaises(RuntimeError):queue_url("https://queue.fal.run.evil.example/path")
        self.assertEqual(RenderRequest(plan_id="0"*64).render_mode,"economy")

class HybridMediaTests(unittest.TestCase):
    def test_replace_exact_frames(self):
        import tempfile,subprocess,shutil
        from pathlib import Path
        from novela.hybrid import replace_shots
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):self.skipTest("FFmpeg unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def run(args):
                subprocess.run(["ffmpeg","-v","error","-nostdin","-y",*args],cwd=root,check=True,capture_output=True)
            source=root/"source.mp4";run(["-f","lavfi","-i","color=red:s=360x640:r=24","-frames:v","48","-c:v","libx264",str(source)])
            scene={"id":"s","frame_start":1,"frame_end":48,"lines":[],"shots":[{"start_frame":13,"end_frame":36,"ai_prompt":"wave"}]}
            plan={"fps":24,"frame_end":48,"scenes":[scene]}
            def fake(ref,target,marker,prompt,seconds,cancel):
                run(["-f","lavfi","-i","color=blue:s=360x640:r=24","-frames:v","24","-c:v","libx264",str(target)])
            out=root/"out.mp4"
            with patch("novela.hybrid.generate",side_effect=fake):
                replace_shots(plan,root,source,out,root/"cache","draft",None,run,lambda:False,lambda *x:None)
            n=subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-count_frames","-show_entries","stream=nb_read_frames","-of","csv=p=0",str(out)],text=True)
            self.assertEqual(int(n.strip()),48)

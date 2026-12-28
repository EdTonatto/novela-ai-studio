import unittest
from novela.cinema import shots,visemes,performance
from novela.visual import Direction

class CinemaTests(unittest.TestCase):
    def scene(self,stage="ending",direction=None,lines=None):
        return {"stage":stage,"frame_start":1,"frame_end":600,"direction":Direction(cast=["kid","mom"],props=["gift"],**(direction or {})).model_dump(),"lines":lines or []}
    def test_shots_contiguous_and_final_face_light(self):
        s=self.scene()
        result=shots(s,30,"kid")
        self.assertEqual(result[0]["start_frame"],1);self.assertEqual(result[-1]["end_frame"],600)
        self.assertTrue(all(a["end_frame"]+1==b["start_frame"] for a,b in zip(result,result[1:])))
        self.assertTrue(all(r["end_frame"]-r["start_frame"]+1<=135 for r in result))
        self.assertEqual(result[-1]["mode"],"close");self.assertEqual(result[-1]["focus"],"kid");self.assertTrue(result[-1]["final_light"])
        self.assertFalse(any(r["final_light"] for r in result[:-1]))
    def test_dialogue_cut_and_explicit_settings(self):
        s=self.scene("problem",lines=[{"kind":"dialogue","character_id":"mom","start_ms":3000,"end_ms":4500}])
        result=shots(s,30,"kid");self.assertTrue(any(r["focus"]=="mom" and r["start_frame"]==91 for r in result))
        s=self.scene("ending",{"camera":"wide","motion":"static","focus":"mom","end_face_light":False})
        result=shots(s,30,"kid");self.assertTrue(all(r["mode"]=="wide" and r["motion"]=="static" and r["focus"]=="mom" and not r["final_light"] for r in result))
    def test_visemes_and_narration(self):
        line={"kind":"dialogue","character_id":"kid","text":"ma","start_ms":1000,"end_ms":1600,"duration_ms":600,"emotion":"happy","key":"a"}
        clip={"character_times":[{"text":"m","start":0,"end":.2},{"text":"a","start":.2,"end":.6}],"word_times":[]}
        out=visemes(line,clip,30,1,300);self.assertIn({"frame":31,"shape":"closed"},out);self.assertIn({"frame":37,"shape":"open"},out);self.assertEqual(out[-1],{"frame":49,"shape":"rest"})
        self.assertEqual(visemes({**line,"kind":"narration"},clip,30,1,300),[])
        s=self.scene("attempt",lines=[line]);p=performance(s,{"a":clip},30,3)
        self.assertAlmostEqual(p["kid"]["energy"],1.4);self.assertTrue(p["kid"]["visemes"]);self.assertEqual(p["mom"]["visemes"],[])
    def test_legacy_fields_and_disable_lip_sync(self):
        d=Direction.model_validate({"location":"street","action":"talk","camera":"wide","mood":"day","cast":["kid"],"props":[]})
        self.assertTrue(d.lip_sync);self.assertEqual(d.expression,"auto")
        line={"kind":"dialogue","character_id":"kid","text":"Oi","start_ms":0,"end_ms":300,"duration_ms":300,"emotion":"happy","key":"a"}
        s=self.scene("rule",{"lip_sync":False,"expression":"worried"},lines=[line])
        p=performance(s,{},30,0);self.assertEqual(p["kid"]["visemes"],[]);self.assertEqual(p["kid"]["expressions"],[{"frame":1,"emotion":"worried"}])

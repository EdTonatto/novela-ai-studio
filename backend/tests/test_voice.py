import io, tempfile, unittest, wave
from pathlib import Path
from fastapi.testclient import TestClient
from novela.app import make_app
from novela.voice import ProviderError, EstimateUnavailable

H={"X-Novela-Client":"studio"}
class Fake:
    configured=True
    def __init__(self):self.paid=[];self.estimates=[];self.fail=False
    async def voices(self,*a):return {"voices":[await self.voice("test")],"next_token":None}
    async def voice(self,id):return {"voice_id":id,"name":"Test","status":"ACTIVE","mode":"professional" if id=="pro" else "instant"}
    async def estimate(self,p):self.estimates.append(p);return {"amount":.5,"unit":"api_credit"}
    async def synthesize(self,p):
        self.paid.append(p)
        if self.fail:raise ProviderError("Indeterminado",True)
        b=io.BytesIO()
        with wave.open(b,"wb") as f:
            f.setnchannels(1);f.setsampwidth(2);f.setframerate(8000);f.writeframes(bytes(16000))
        return b.getvalue(),{"original_words":[{"text":"Oi","start_time":0,"end_time":.5}],"original_characters":[]},"test-request"

class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.fake=Fake()
        self.app=make_app(Path(self.tmp.name)/"db.sqlite",self.fake)
        self.client=TestClient(self.app,headers=H)
        self.story={"title":"Teste","characters":[{"id":"kid","name":"Criança"}],"scenes":[{"id":"hook","stage":"rule","duration_seconds":2,"lines":[{"character_id":"kid","text":"Oi, nessa cidade.","emotion":"curious"}]}]}
        self.project=self.client.post("/api/projects",json=self.story).json()
        self.path=f"/api/projects/{self.project['id']}/voice";self.profile={"voice_id":"test","name":"Test"}
        self.assertEqual(self.client.put(self.path+"/profiles/kid",json=self.profile).status_code,200)
    def tearDown(self):self.client.close();self.tmp.cleanup()
    def quote(self,**kwargs):return self.client.post(self.path+"/quote",json={"revision":1,**kwargs})
    def generate(self,q):return self.client.post(self.path+"/generate",json={"quote_id":q["id"],"confirm_paid":True})
    def test_quote_confirmation_cache_and_audio(self):
        q=self.quote().json();self.assertEqual(q["totals"],{"api_credit":.5});self.assertEqual(len(self.fake.paid),0)
        self.assertEqual(self.client.post(self.path+"/generate",json={"quote_id":q["id"]}).status_code,422)
        r=self.generate(q);self.assertEqual(r.status_code,200,r.text);clip=r.json()["clips"][0]
        self.assertEqual(clip["duration"],1);self.assertEqual(clip["word_times"][0]["end"],.5)
        self.assertTrue(self.client.get(self.path+"/audio/"+clip["id"]).content.startswith(b"RIFF"))
        self.assertEqual(self.generate(q).status_code,409)
        q2=self.quote().json();self.assertEqual(q2["new_calls"],0);self.generate(q2);self.assertEqual(len(self.fake.paid),1)
        self.assertEqual(self.client.get(self.path).json()["lines"][0]["clip"]["id"],clip["id"])
    def test_unestimated_requires_explicit_confirmation_and_reuses_cache(self):
        async def unavailable(p):raise EstimateUnavailable("not_estimable")
        self.fake.estimate=unavailable
        q=self.quote().json()
        self.assertEqual(q["unestimated_calls"],1);self.assertEqual(q["totals"],{})
        self.assertEqual(self.generate(q).status_code,409)
        self.assertEqual(self.fake.paid,[])
        r=self.client.post(self.path+"/generate",json={"quote_id":q["id"],"confirm_paid":True,"accept_unestimated":True})
        self.assertEqual(r.status_code,200,r.text)
        self.assertIsNone(r.json()["clips"][0]["cost"])
        self.assertEqual(self.quote().json()["unestimated_calls"],0)
        self.assertEqual(len(self.fake.paid),1)
    def test_ab_and_stable_choice(self):
        q=self.quote(model="both",line_keys=["hook:0"]).json()
        self.assertEqual(q["new_calls"],2)
        r=self.generate(q).json();self.assertEqual(len(r["clips"]),2)
        a,b=self.fake.paid;self.assertNotEqual(a.pop("model"),b.pop("model"));self.assertEqual(a,b)
        self.client.put(self.path+"/profiles/kid",json={**self.profile,"preferred_model":"turbo"})
        self.assertEqual(self.client.get(self.path).json()["lines"][0]["clip"]["model"],"turbo")
    def test_revision_and_profile_change(self):
        q=self.quote().json()
        self.client.put(self.path+"/profiles/kid",json={**self.profile,"speed":1.1})
        self.assertEqual(self.generate(q).status_code,409)
        q=self.quote().json()
        self.client.put(self.path.split("/voice")[0]+"?revision=1",json={**self.story,"title":"Novo"})
        self.assertEqual(self.generate(q).status_code,409);self.assertEqual(len(self.fake.paid),0)
    def test_uncertain_stops_repeat(self):
        self.fake.fail=True;self.assertTrue(self.generate(self.quote().json()).json()["error"])
        self.assertEqual(self.quote().status_code,409)
        self.fake.fail=False;self.assertEqual(self.generate(self.quote(regenerate=True).json()).json()["clips"][0]["status"],"ready")
    def test_professional_rejects_turbo(self):
        self.assertEqual(self.client.put(self.path+"/profiles/kid",json={"voice_id":"pro","name":"Pro","preferred_model":"turbo"}).status_code,400)
        self.assertEqual(self.client.put(self.path+"/profiles/kid",json={"voice_id":"pro","name":"Pro"}).status_code,200)
        self.assertEqual(self.quote(model="both").status_code,400)
    def test_restart_cache(self):
        clip=self.generate(self.quote().json()).json()["clips"][0]
        with TestClient(make_app(Path(self.tmp.name)/"db.sqlite",self.fake),headers=H) as c:
            self.assertEqual(c.get(self.path).json()["lines"][0]["clip"]["id"],clip["id"])
    def test_private_catalog_and_guard(self):
        self.assertEqual(self.client.get("/api/voice/catalog?kind=private").json()["voices"][0]["voice_id"],"test")
        self.assertEqual(self.client.post(self.path+"/quote",json={"revision":1},headers={"Origin":"https://evil.example"}).status_code,403)

class ProviderContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_422_classifies_only_documented_estimate_error(self):
        from unittest.mock import patch
        import httpx
        from novela.voice import HeyGenProvider
        code="not_estimable"
        def handler(req):
            return httpx.Response(422,json={"error":{"code":code,"message":"private echo","param":"model"}},headers={"X-HeyGen-Request-Id":"safe-request"})
        original=httpx.AsyncClient
        with patch.dict("os.environ",{"HEYGEN_API_KEY":"fake-only"}),patch("novela.voice.httpx.AsyncClient",side_effect=lambda **kw:original(transport=httpx.MockTransport(handler),**kw)):
            provider=HeyGenProvider()
            with self.assertRaises(EstimateUnavailable):await provider.estimate({})
            with self.assertRaises(ProviderError) as err:await provider.synthesize({})
            self.assertNotIsInstance(err.exception,EstimateUnavailable)
            self.assertIn("síntese",str(err.exception))
            code="invalid_parameter"
            with self.assertRaises(ProviderError) as err:await provider.estimate({})
            self.assertNotIsInstance(err.exception,EstimateUnavailable)
            self.assertIn("safe-request",str(err.exception))
            self.assertIn("model",str(err.exception))
            self.assertNotIn("private echo",str(err.exception))
    async def test_http_contract(self):
        from unittest.mock import patch
        import httpx, json
        from novela.voice import HeyGenProvider
        requests=[]
        def handler(req):
            requests.append(req)
            if req.url.host=="audio.example":
                self.assertNotIn("X-Api-Key",req.headers)
                return httpx.Response(200,content=b"wave")
            self.assertEqual(req.headers["X-Api-Key"],"fake-only")
            if req.url.path.endswith("/estimate"):
                self.assertEqual(json.loads(req.content),{"type":"POST /v3/models/audio/tts","body":payload})
                return httpx.Response(200,json={"data":{"estimated_cost":.12,"cost_unit":"api_credit"}})
            if req.url.path.endswith("/tts"):
                self.assertEqual(json.loads(req.content),payload)
                return httpx.Response(200,json={"data":{"audio_url":"https://audio.example/clip.wav","original_words":[]}},headers={"X-Request-Id":"req"})
            if req.url.path.endswith("/voices"):
                self.assertEqual(req.url.params["type"],"public")
                return httpx.Response(200,json={"data":[{"voice_id":"demo","name":"Demo","mode":"instant","status":"ACTIVE"}],"next_token":"more"})
            return httpx.Response(200,json={"data":{"voice_id":"demo","name":"Demo","mode":"instant","status":"ACTIVE"}})
        payload={"voice_id":"demo","model":"heygen-voice-1","text":"Oi","with_timestamps":True}
        original=httpx.AsyncClient
        with patch.dict("os.environ",{"HEYGEN_API_KEY":"fake-only"}),patch("novela.voice.httpx.AsyncClient",side_effect=lambda **kw:original(transport=httpx.MockTransport(handler),**kw)):
            provider=HeyGenProvider()
            self.assertEqual((await provider.voices("public","pt","",None))["next_token"],"more")
            self.assertEqual((await provider.voice("demo"))["status"],"ACTIVE")
            self.assertEqual(await provider.estimate(payload),{"amount":.12,"unit":"api_credit"})
            self.assertEqual((await provider.synthesize(payload))[0],b"wave")
        self.assertEqual(len(requests),5)

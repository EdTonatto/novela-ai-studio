"""Deterministic, local timeline. All offsets use integer milliseconds; visual cuts use frames."""
from __future__ import annotations

import html
import json
import math
import re
import shutil
import subprocess
import tempfile
import wave
import zipfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask

from .voice import fingerprint, canonical, VoiceService

STAGES = ["rule"] + ["example"] * 4 + ["problem"] + ["attempt"] * 3 + ["twist", "ending"]
MAX_LINES = 300
MAX_EXPORT_MS = 600_000


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fps: Literal[24, 30, 60] = 30
    line_gap_ms: int = Field(default=120, ge=0, le=2000)
    lead_ms: int = Field(default=0, ge=0, le=2000)
    tail_ms: int = Field(default=200, ge=0, le=3000)
    words_per_caption: int = Field(default=5, ge=1, le=10)
    estimated_wpm: int = Field(default=155, ge=80, le=250)
    scene_seconds: dict[str, float] = Field(default_factory=dict, max_length=200)


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    settings_version: int = Field(ge=0)
    settings: Settings


def ms(seconds):
    return round(seconds * 1000)


def clock(milliseconds, comma=False):
    h, rem = divmod(milliseconds, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{',' if comma else '.'}{milli:03d}"


def normalized(word):
    return re.sub(r"[^\w]", "", word, flags=re.UNICODE).casefold()


def timed_tokens(text, duration, word_times, character_times):
    """Preserve script spelling; only use provider timestamps when all tokens align."""
    tokens = re.findall(r"\S+", text)
    if not tokens:
        return [], "estimated"
    if len(tokens) == len(word_times) and all(normalized(t) == normalized(w["text"]) for t, w in zip(tokens, word_times)):
        ranges = [(ms(w["start"]), ms(w["end"])) for w in word_times]
        if valid_ranges(ranges, duration):
            return list(zip(tokens, ranges)), "word"
    # Character timestamps are useful if the provider preserves the text exactly.
    if character_times and "".join(c["text"] for c in character_times) == text and all(len(c["text"]) == 1 for c in character_times):
        ranges = [(ms(character_times[m.start()]["start"]), ms(character_times[m.end()-1]["end"])) for m in re.finditer(r"\S+", text)]
        if valid_ranges(ranges, duration):
            return list(zip(tokens, ranges)), "character"
    # Proportional fallback has exact line bounds, not exact spoken word boundaries.
    total = sum(max(1, len(t)) for t in tokens)
    acc = 0
    ranges = []
    for t in tokens:
        start = round(duration * acc / total)
        acc += max(1, len(t))
        ranges.append((start, round(duration * acc / total)))
    return list(zip(tokens, ranges)), "estimated"


def valid_ranges(ranges, duration):
    return bool(ranges) and all(0 <= a < b <= duration and (i == 0 or a >= ranges[i-1][1]) for i, (a, b) in enumerate(ranges))


def captions_for(text, duration, offset, line_key, settings, clip):
    words, source = timed_tokens(text, duration, clip["word_times"] if clip else [], clip["character_times"] if clip else [])
    cues = []
    group = []
    def flush():
        if group:
            a, b = group[0][1][0], group[-1][1][1]
            if b > a:
                cues.append({"line_key":line_key,"start_ms":offset+a,"end_ms":offset+b,"text":" ".join(t[0] for t in group),"timing":source})
            group.clear()
    for token in words:
        if group and (len(group) >= settings.words_per_caption or len(" ".join([t[0] for t in group]+[token[0]]))>38 or token[1][1]-group[0][1][0]>2500 or token[1][0]-group[-1][1][1]>500):
            flush()
        group.append(token)
        if token[0].endswith((".", "!", "?")):
            flush()
    flush()
    # Very short clips can contain more tokens than milliseconds. Never silently lose text.
    if " ".join(c["text"] for c in cues) != " ".join(text.split()) and duration > 0:
        cues = [{"line_key":line_key,"start_ms":offset,"end_ms":offset+duration,"text":" ".join(text.split()),"timing":"estimated"}]
        source = "estimated"
    return cues, source


def subtitle_text(plan, fmt):
    out = ["WEBVTT", ""] if fmt == "vtt" else []
    for i, cue in enumerate(plan["captions"], 1):
        if fmt == "srt":
            out.append(str(i))
        out.append(f'{clock(cue["start_ms"],fmt=="srt")} --> {clock(cue["end_ms"],fmt=="srt")}')
        out.append(html.escape(cue["text"], quote=False))
        out.append("")
    return "\n".join(out) + "\n"


class TimelineService:
    def __init__(self, voice: VoiceService):
        self.voice = voice
        self.store = voice.store
        with self.store.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS timeline_settings(project_id TEXT PRIMARY KEY, version INTEGER NOT NULL, settings TEXT NOT NULL)")

    def settings(self, project_id):
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM timeline_settings WHERE project_id=?", (project_id,)).fetchone()
        return (row["version"], Settings.model_validate_json(row["settings"])) if row else (0, Settings())

    def update(self, project_id, body):
        project, story = self.voice.project(project_id)
        if project["revision"] != body.revision:
            raise HTTPException(409, "Roteiro alterado; recarregue a timeline.")
        ids = {s.id for s in story.scenes}
        if any(k not in ids or not math.isfinite(v) or not .1 <= v <= 180 for k,v in body.settings.scene_seconds.items()):
            raise HTTPException(400, "Duração de cena inválida; escolha 0,1–180 s para cenas existentes.")
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT version FROM timeline_settings WHERE project_id=?", (project_id,)).fetchone()
            if (current["version"] if current else 0) != body.settings_version:
                raise HTTPException(409, "Configuração alterada; recarregue.")
            db.execute("INSERT INTO timeline_settings VALUES(?,?,?) ON CONFLICT(project_id) DO UPDATE SET version=excluded.version,settings=excluded.settings",
                       (project_id, body.settings_version+1, body.settings.model_dump_json()))
        return self.plan(project_id)

    def plan(self, project_id):
        project, story = self.voice.project(project_id)
        version, settings = self.settings(project_id)
        settings = settings.model_copy(update={"scene_seconds":{k:v for k,v in settings.scene_seconds.items() if k in {s.id for s in story.scenes}}})
        if sum(len(s.lines) for s in story.scenes) > MAX_LINES:
            raise HTTPException(400, f"Timeline suporta até {MAX_LINES} falas.")
        voice = self.voice.state(project_id)
        if voice["revision"] != project["revision"]:
            raise HTTPException(409, "Roteiro alterado durante o cálculo.")
        by_key = {l["key"]:l for l in voice["lines"]}
        fps = settings.fps
        frame = 0
        scenes, lines, captions, warnings = [], [], [], []
        missing, estimated = 0, 0
        for scene in story.scenes:
            start = round(frame * 1000 / fps)
            position = start + (0 if scene.stage == "rule" else settings.lead_ms)
            scene_lines = []
            for i, line in enumerate(scene.lines):
                key = f"{scene.id}:{i}"
                entry = by_key[key]
                clip = entry["clip"]
                if not clip or not clip["audio_available"]:
                    clip = None
                    missing += 1
                duration = max(1, math.ceil(clip["duration"]*1000)) if clip else max(300, round(len(line.text.split()) * 60000 / settings.estimated_wpm))
                if i:
                    position += settings.line_gap_ms
                end = position + duration
                cues, source = captions_for(line.text, duration, position, key, settings, clip)
                estimated += source == "estimated"
                data = {"key":key,"scene_id":scene.id,"character_id":line.character_id,"kind":line.kind,"emotion":line.emotion,"acting_note":line.acting_note,"text":line.text,
                        "start_ms":position,"end_ms":end,"duration_ms":duration,"clip_id":clip["id"] if clip else None,"audio_file":f'audio/{clip["id"]}.wav' if clip else None,"timing":source}
                lines.append(data); scene_lines.append(data); captions.extend(cues)
                position = end
            budget = ms(settings.scene_seconds.get(scene.id, scene.duration_seconds))
            tail = 0 if scene.stage == "rule" else settings.tail_ms
            needed = max(budget, position-start+tail if scene_lines else 0, 1)
            end_frame = frame + max(1, math.ceil(needed*fps/1000))
            end_ms = round(end_frame*1000/fps)
            if end_ms < position:
                end_frame += 1; end_ms = round(end_frame*1000/fps)
            if needed > budget:
                warnings.append(f"{scene.id}: cena estendida para preservar todas as falas e pausas.")
            scenes.append({"id":scene.id,"stage":scene.stage,"location":scene.location,"visual_direction":scene.visual_direction,
                           "start_ms":start,"end_ms":end_ms,"duration_ms":end_ms-start,"requested_ms":budget,
                           "frame_start":frame+1,"frame_end":end_frame,"line_keys":[l["key"] for l in scene_lines]})
            frame = end_frame
        total = round(frame*1000/fps)
        blockers = []
        if [s.stage for s in story.scenes] != STAGES or not story.rule.strip() or not story.new_rule.strip() or not story.characters:
            blockers.append("Estrutura narrativa incompleta.")
        if not lines or missing:
            blockers.append(f"Áudio real ausente em {missing} fala(s)." if lines else "Nenhuma fala.")
        if not scenes or scenes[0]["stage"] != "rule" or scenes[0]["end_ms"] > 2000:
            blockers.append("A regra deve aparecer em uma cena de até 2 s; revise a fala ou o orçamento.")
        if not scenes or scenes[-1]["stage"] != "ending" or scenes[-1]["duration_ms"] < 20000:
            blockers.append("Reserve pelo menos 20 s ao final.")
        if not 120000 <= total <= 180000:
            blockers.append("Duração fora de 2–3 minutos.")
        if total != story.target_duration_seconds * 1000:
            warnings.append(f"Alvo {story.target_duration_seconds}s; timeline {total/1000:.2f}s.")
        if estimated:
            warnings.append(f"{estimated} fala(s) com legendas estimadas; revise os tempos antes de publicar.")
        plan = {"schema_version":"1.0","project_id":project_id,"revision":project["revision"],"settings_version":version,"settings":settings.model_dump(),
                "title":story.title,"language":story.language,"style":story.style,"rule":story.rule,"new_rule":story.new_rule,
                "characters":[c.model_dump() for c in story.characters],"fps":fps,"width":1080,"height":1920,
                "frame_start":1,"frame_end":frame,"duration_ms":total,"target_ms":story.target_duration_seconds*1000,
                "scenes":scenes,"lines":lines,"captions":captions,"missing_audio":missing,"estimated_caption_lines":estimated,
                "audio_complete":bool(lines) and not missing,"render_ready":not blockers,"blockers":blockers,"warnings":warnings}
        if story.creative:
            plan["creative"]=story.creative.model_dump(mode="json")
        plan["plan_id"] = fingerprint(plan)
        return plan

    def checked(self, project_id, plan_id):
        plan = self.plan(project_id)
        if plan_id != plan["plan_id"]:
            raise HTTPException(409, "Timeline mudou; recalcule antes de exportar.")
        return plan

    def export(self, project_id, plan_id, preview=False):
        plan = self.checked(project_id, plan_id)
        if not plan["audio_complete"]:
            raise HTTPException(409, "Gere todas as vozes antes de exportar o pacote.")
        if plan["duration_ms"] > MAX_EXPORT_MS:
            raise HTTPException(400, "Pacote limitado a 10 minutos.")
        root = Path(tempfile.mkdtemp(prefix="novela-timeline-"))
        try:
            paths = {}
            for line in plan["lines"]:
                clip_id = line["clip_id"]
                if clip_id not in paths:
                    dst = root / f"{clip_id}.wav"
                    shutil.copyfile(self.voice.clip_path(clip_id), dst)
                    paths[clip_id] = dst
            master = root/"narration.wav"
            assemble_master(plan, paths, master)
            if preview:
                return FileResponse(master, media_type="audio/wav", background=BackgroundTask(shutil.rmtree, root, ignore_errors=True), headers={"Cache-Control":"private, no-store"})
            bundle = root/"timeline.zip"
            with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as z:
                z.writestr("timeline.json", json.dumps(plan, ensure_ascii=False, indent=2))
                z.writestr("captions.srt", subtitle_text(plan, "srt"))
                z.writestr("captions.vtt", subtitle_text(plan, "vtt"))
                z.write(master, "narration.wav")
                z.write(Path(__file__).with_name("blender_import.py"), "blender_import.py")
                for cid, path in paths.items():
                    z.write(path, f"audio/{cid}.wav")
            return FileResponse(bundle, filename=f"novela-{project_id}-timeline.zip", media_type="application/zip", background=BackgroundTask(shutil.rmtree, root, ignore_errors=True))
        except Exception:
            shutil.rmtree(root, ignore_errors=True)
            raise HTTPException(500, "Não foi possível montar o pacote WAV. Confira os arquivos e o FFmpeg.")


def assemble_master(plan, paths, dest):
    """Sample accurate placement; no time stretching, overlaps, cuts or music."""
    with wave.open(str(next(iter(paths.values()))), "rb") as first:
        rate = first.getframerate()
    if not 8000 <= rate <= 192000:
        raise ValueError("Invalid sample rate")
    cursor = 0
    def silence(out, frames):
        if frames < 0:
            raise ValueError("Overlapping audio")
        while frames:
            n = min(frames, rate)
            out.writeframesraw(b"\0"*(2*n))
            frames -= n
    with wave.open(str(dest), "wb") as out:
        out.setparams((1,2,rate,0,"NONE","not compressed"))
        for line in plan["lines"]:
            path = paths[line["clip_id"]]
            with wave.open(str(path), "rb") as src:
                if src.getnchannels() == 1 and src.getsampwidth() == 2 and src.getframerate() == rate:
                    raw = src.readframes(src.getnframes())
                else:
                    raw = None
            if raw is None:
                raw = subprocess.run(["ffmpeg","-v","error","-nostdin","-i",str(path),"-f","s16le","-ac","1","-ar",str(rate),"-"], check=True, capture_output=True, timeout=60).stdout
            start = round(line["start_ms"]*rate/1000)
            silence(out,start-cursor)
            out.writeframesraw(raw)
            cursor = start+len(raw)//2
        silence(out, round(plan["duration_ms"]*rate/1000)-cursor)


def timeline_router(service):
    router = APIRouter(prefix="/api/projects/{project_id}/timeline")
    @router.get("")
    def plan(project_id: str):
        return service.plan(project_id)
    @router.put("/settings")
    def settings(project_id: str, body: SettingsUpdate):
        return service.update(project_id, body)
    @router.get("/download/{fmt}")
    def download(project_id: str, fmt: Literal["json","srt","vtt","zip","wav"], plan_id: str=Query(pattern=r"^[0-9a-f]{64}$")):
        if fmt in ("zip","wav"):
            return service.export(project_id, plan_id, preview=fmt=="wav")
        p = service.checked(project_id, plan_id)
        draft = "-draft" if not p["audio_complete"] or p["estimated_caption_lines"] else ""
        content = json.dumps(p, ensure_ascii=False, indent=2) if fmt=="json" else subtitle_text(p,fmt)
        return Response(content, media_type="application/json" if fmt=="json" else ("text/vtt" if fmt=="vtt" else "text/plain"), headers={"Content-Disposition":f'attachment; filename="timeline{draft}.{fmt}"'})
    return router


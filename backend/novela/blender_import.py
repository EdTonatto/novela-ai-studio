"""Run with Blender, not regular Python. Creates a timing-only .blend from a timeline package.

blender -b --factory-startup --python blender_import.py -- timeline.json timing.blend
"""
import json
import sys
from pathlib import Path

import bpy


def main():
    args = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    if len(args) not in (1,2):
        raise ValueError("Provide timeline.json and optionally a .blend output path.")
    manifest = Path(args[0]).resolve()
    output = Path(args[1]).resolve() if len(args)==2 else manifest.parent/"timing.blend"
    plan = json.loads(manifest.read_text(encoding="utf-8"))
    if plan.get("schema_version")!="1.0" or not plan.get("audio_complete"):
        raise ValueError("Expected a complete timeline v1 package.")
    audio = manifest.parent/"narration.wav"
    if not audio.is_file():
        raise FileNotFoundError(audio)
    if output.suffix.lower()!=".blend":
        raise ValueError("Output must be a .blend file.")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = "Novela - Timing"
    scene.render.fps = int(plan["fps"])
    scene.render.fps_base = 1
    scene.render.resolution_x = int(plan["width"])
    scene.render.resolution_y = int(plan["height"])
    scene.render.resolution_percentage = 100
    scene.frame_start = 1
    scene.frame_end = int(plan["frame_end"])
    for item in plan["scenes"]:
        scene.timeline_markers.new(f'{item["id"]} · {item["stage"]}', frame=int(item["frame_start"]))
    editor = scene.sequence_editor_create()
    strips = editor.strips if hasattr(editor,"strips") else editor.sequences
    strip = strips.new_sound("Narração sincronizada",str(audio),1,1)
    if strip.frame_final_end > scene.frame_end+1:
        strip.frame_final_end = scene.frame_end+1
    # Preserve the bundle-relative reference in the saved file.
    strip.sound.filepath = bpy.path.relpath(str(audio),start=str(output.parent))
    text = bpy.data.texts.new("NOVELA_TIMELINE.json")
    text.write(json.dumps(plan,ensure_ascii=False,indent=2))
    scene["novela_plan_id"] = plan["plan_id"]
    scene["novela_render_ready"] = bool(plan["render_ready"])
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    print(f"NOVELA_TIMING_OK {scene.frame_end} frames {len(scene.timeline_markers)} markers")


if __name__=="__main__":
    main()

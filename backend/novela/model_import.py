"""Run in a separate Blender process with auto-execution disabled.
Convert user-provided models to static, portable GLB geometry. No rig execution.
"""
import json, math, sys
from pathlib import Path
import bpy
from mathutils import Vector

MAX_VERTICES=300_000
MAX_MESHES=200

def bounds(objects):
    pts=[o.matrix_world @ Vector(v) for o in objects for v in o.bound_box]
    low=Vector(tuple(min(p[i] for p in pts) for i in range(3)))
    high=Vector(tuple(max(p[i] for p in pts) for i in range(3)))
    if not all(math.isfinite(v) for v in (*low,*high)) or max(high-low)<1e-6:raise ValueError("Invalid model bounds")
    return low,high

def main():
    source,out=map(Path,sys.argv[sys.argv.index("--")+1:])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    suffix=source.suffix.lower()
    if suffix==".glb":bpy.ops.import_scene.gltf(filepath=str(source))
    elif suffix==".fbx":bpy.ops.import_scene.fbx(filepath=str(source),use_image_search=False)
    elif suffix==".blend":
        bpy.ops.wm.open_mainfile(filepath=str(source),load_ui=False,use_scripts=False)
        if len(bpy.data.libraries):raise ValueError("Linked libraries are not supported")
    else:raise ValueError("Invalid format")
    old=list(bpy.context.scene.objects)
    meshes=[o for o in old if o.type=="MESH" and len(o.data.vertices)]
    if not 1<=len(meshes)<=MAX_MESHES or sum(len(o.data.vertices) for o in meshes)>MAX_VERTICES:raise ValueError("Model must have 1–200 meshes and at most 300000 vertices")
    # Copy raw geometry and transforms, not drivers, armatures, constraints, scripts or animation.
    scene=bpy.data.scenes.new("Static asset")
    bpy.context.window.scene=scene
    clean=[]
    for src in meshes:
        data=src.data.copy()
        data.animation_data_clear()
        for m in data.materials:
            if not m:continue
            m.animation_data_clear()
            if m.node_tree:
                m.node_tree.animation_data_clear()
                # Do not read external texture paths; only embedded textures are portable.
                for node in list(m.node_tree.nodes):
                    if node.type=="TEX_IMAGE" and node.image and not node.image.packed_file:
                        m.node_tree.nodes.remove(node)
                    elif node.type in ("GROUP","SCRIPT"):
                        m.node_tree.nodes.remove(node)
        obj=bpy.data.objects.new(src.name,data);scene.collection.objects.link(obj)
        obj.matrix_world=src.matrix_world.copy()
        clean.append(obj)
    bpy.context.view_layer.update()
    low,high=bounds(clean);extent=high-low
    for o in clean:o.select_set(True)
    bpy.context.view_layer.objects.active=clean[0]
    bpy.ops.export_scene.gltf(filepath=str(out/"model.glb"),export_format="GLB",use_selection=True,
        export_animations=False,export_skins=False,export_morph=False,export_cameras=False,export_lights=False)
    (out/"info.json").write_text(json.dumps({"dimensions":list(extent),"mesh_count":len(clean),"vertices":sum(len(o.data.vertices) for o in clean)}))
    # Preview is optional; generated from the imported static mesh, not a placeholder image.
    try:
        center=(low+high)/2;size=max(extent)
        if not 1e-5<size<1e6:raise ValueError()
        scene.world=bpy.data.worlds.new("Preview world");scene.world.color=(.25,.25,.25)
        camera=bpy.data.objects.new("Preview camera",bpy.data.cameras.new("Preview camera"));scene.collection.objects.link(camera)
        camera.location=center+Vector((1.1,-2.25,1.15))*size;camera.rotation_euler=(center-camera.location).to_track_quat("-Z","Y").to_euler();camera.data.type="ORTHO";camera.data.ortho_scale=size*1.65;camera.data.clip_end=max(100,size*10);scene.camera=camera
        for i,offset in enumerate(((-1,-2,3),(2,-1,1),(0,2,2))):
            light=bpy.data.objects.new("Preview light",bpy.data.lights.new("Preview light","AREA"));scene.collection.objects.link(light);light.location=center+Vector(offset)*size;light.rotation_euler=(center-light.location).to_track_quat("-Z","Y").to_euler();light.data.energy=300*size**2;light.data.size=size*2
        scene.render.engine="BLENDER_EEVEE_NEXT";scene.render.resolution_x=320;scene.render.resolution_y=320;scene.render.resolution_percentage=100;scene.render.image_settings.file_format="PNG";scene.render.filepath=str(out/"preview.png")
        if hasattr(scene,"eevee") and hasattr(scene.eevee,"taa_render_samples"):scene.eevee.taa_render_samples=8
        bpy.ops.render.render(write_still=True)
    except Exception as e:print("Thumbnail unavailable:",str(e)[:150],flush=True)
    print("NOVELA_MODEL_OK",flush=True)
if __name__=="__main__":main()

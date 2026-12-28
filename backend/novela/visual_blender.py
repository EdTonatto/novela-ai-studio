"""Original stylized 3D scene generator, executed only inside Blender."""
import json
import math
import os
import random
import sys
from pathlib import Path

import bpy
from mathutils import Vector

PI=math.pi
MATS={}

def rgb(h):
    v=[int(h[i:i+2],16)/255 for i in (1,3,5)]
    return tuple(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in v)

def material(h):
    if h not in MATS:
        m=bpy.data.materials.new(h);m.diffuse_color=(*rgb(h),1);m.use_nodes=True
        p=m.node_tree.nodes.get("Principled BSDF");p.inputs["Base Color"].default_value=(*rgb(h),1);p.inputs["Roughness"].default_value=.76
        MATS[h]=m
    return MATS[h]

def finish(o,name,color,parent=None):
    o.name=name
    if parent:o.parent=parent
    o.data.materials.append(material(color))
    return o

def box(name,loc,size,color,bevel=.04,parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1)
    o=bpy.context.object;o.dimensions=size;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    finish(o,name,color,parent);o.location=loc
    if bevel:
        b=o.modifiers.new("Soft corners","BEVEL");b.width=min(bevel,min(size)*.35);b.segments=3
        o.modifiers.new("Weighted normals","WEIGHTED_NORMAL")
    return o

def sphere(name,loc,size,color,parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16,ring_count=8,radius=1)
    o=bpy.context.object;finish(o,name,color,parent);o.location=loc;o.scale=size
    for p in o.data.polygons:p.use_smooth=True
    return o

def cyl(name,loc,r,depth,color,parent=None,rotation=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=24,radius=r,depth=depth)
    o=bpy.context.object;finish(o,name,color,parent);o.location=loc
    if rotation:o.rotation_euler=rotation
    return o

def empty(name,loc,parent=None):
    o=bpy.data.objects.new(name,None);bpy.context.collection.objects.link(o);o.parent=parent;o.location=loc;return o

def curve_mouth(parent,points,color="#482B32"):
    c=bpy.data.curves.new("Expression","CURVE");c.dimensions="3D";c.bevel_depth=.024;c.bevel_resolution=3
    s=c.splines.new("POLY");s.points.add(len(points)-1)
    for p,co in zip(s.points,points):p.co=(*co,1)
    o=bpy.data.objects.new("Smile",c);bpy.context.collection.objects.link(o);o.parent=parent;c.materials.append(material(color));return o

def character(c,x,y,action,stage):
    p=c["profile"];root=empty("CHAR_"+c["id"],(x,y,0));root["character_id"]=c["id"]
    sc=.92 if p["body"]=="child" else 1.12;root.scale=(sc,sc,sc)
    skin,hair,shirt,pants=[p[k] for k in ("skin","hair","shirt","pants")]
    torso=empty("Torso",(0,0,1.06),root)
    box("Sweater",(0,0,.3),(.85,.52,.72),shirt,.11,torso)
    box("Collar",(0,-.005,.66),(.38,.36,.1),skin,.03,torso)
    box("Waist",(0,0,.02),(.76,.5,.18),pants,.05,torso)
    head=empty("Head",(0,0,.75),torso)
    box("Head shape",(0,0,.38),(.86,.73,.81),skin,.19,head)
    box("Hair cap",(0,.025,.72),(.91,.78,.27),hair,.13,head)
    box("Hair back",(0,.29,.43),(.85,.22,.63),hair,.09,head)
    if p["hairstyle"]=="long":
        for side in (-1,1):box("Hair strands",(side*.405,.15,.24),(.21,.42,.75),hair,.085,head)
    elif p["hairstyle"]=="curly":
        for i in range(5):sphere("Curl",(-.34+i*.17,-.13,.78),(.18,.27,.17),hair,head)
    else:
        for i in range(3):box("Fringe",(-.27+i*.24,-.31,.62-i*.035),(.27,.19,.25),hair,.07,head)
    for side in (-1,1):
        sphere("Ear",(side*.44,0,.36),(.105,.105,.135),skin,head)
        sphere("Eye",(side*.18,-.354,.41),(.077,.033,.106),"#332D37",head)
        sphere("Eye glint",(side*.18-.018,-.382,.445),(.022,.012,.028),"#FFFFFF",head)
        brow=box("Brow",(side*.18,-.36,.56),(.16,.045,.032),hair,.016,head)
        if stage=="problem":brow.rotation_euler.y=side*.20
        sphere("Cheek",(side*.29,-.337,.28),(.063,.019,.035),"#D58C85",head)
    sphere("Nose",(0,-.379,.32),(.045,.05,.046),skin,head)
    smile=stage not in ("problem","attempt")
    curve_mouth(head,[(-.115,-.368,.22),(0,-.388,.17 if smile else .24),(.115,-.368,.22)])
    mouth=sphere("Speech mouth",(0,-.39,.202),(.095,.016,.047),"#482B32",head);mouth.scale.z=.004
    arms=[];legs=[]
    for side in (-1,1):
        a=empty("Shoulder",(side*.54,0,.58),torso)
        box("Sleeve",(0,0,-.15),(.31,.35,.32),shirt,.075,a)
        box("Forearm",(0,0,-.43),(.25,.28,.38),skin,.055,a)
        sphere("Hand",(0,0,-.65),(.145,.15,.16),skin,a);arms.append(a)
        leg=empty("Hip",(side*.22,0,1.03),root)
        box("Trouser leg",(0,0,-.36),(.36,.41,.72),pants,.06,leg)
        box("Sneaker",(0,-.09,-.85),(.41,.56,.28),"#F4EEE4",.07,leg);legs.append(leg)
    return {"root":root,"torso":torso,"head":head,"arms":arms,"legs":legs,"mouth":mouth,"base":(x,y,0),"action":action}

def pose(r,frame,phase,action):
    root,head,torso=r["root"],r["head"],r["torso"];arms=r["arms"];legs=r["legs"]
    x,y,z=r["base"];s=math.sin(phase)
    root.location=(x+(.12*s if action=="walk" else 0),y,.035*(1-math.cos(phase)))
    torso.rotation_euler=(.025*s,0,.035*s);head.rotation_euler=(.02*s,.035*s,.045*s)
    for idx,a in enumerate(arms):
        side=-1 if idx==0 else 1;a.rotation_euler=(.09*s*side,side*.12,.025*s)
    for idx,l in enumerate(legs):l.rotation_euler=(.02*s*(-1 if idx==0 else 1),0,0)
    if action=="walk":
        for idx,l in enumerate(legs):l.rotation_euler.x=.42*s*(-1 if idx==0 else 1)
        for idx,a in enumerate(arms):a.rotation_euler.x=-.36*s*(-1 if idx==0 else 1)
    elif action=="wave":
        arms[1].rotation_euler=(.25,.0,-2.25+.35*s)
    elif action=="talk":
        arms[0].rotation_euler=(-.55+.25*s,.1,.2);head.rotation_euler.z=.12*s
    elif action=="sad":
        head.rotation_euler.x=.24;torso.rotation_euler.x=.10;arms[0].rotation_euler.x=-.16
    elif action=="celebrate":
        arms[0].rotation_euler.z=2.2+.14*s;arms[1].rotation_euler.z=-2.2-.14*s;root.location.z=.10*(1-math.cos(phase))
    elif action=="hug":
        arms[0].rotation_euler=(-1.3,.15,.26);arms[1].rotation_euler=(-1.3,-.15,-.26)
        head.rotation_euler.y=.09*s
    for o in (root,head,torso,*arms,*legs):
        o.keyframe_insert(data_path="location" if o==root else "rotation_euler",frame=frame)

def animate(r,s,fps,lines,cid):
    start,end=s["frame_start"],s["frame_end"];step=max(1,round(fps/4))
    for frame in sorted(set([*range(start,end+1,step),end])):
        pose(r,frame,(frame-start)/fps*PI*(2 if r["action"]=="walk" else 1.2),r["action"])
    mouth=r["mouth"];mouth.scale.z=.004;mouth.keyframe_insert(data_path="scale",frame=start)
    for l in lines:
        if l["character_id"]!=cid or l["kind"]!="dialogue":continue
        a=max(start,min(end,round(l["start_ms"]*fps/1000)+1));b=max(a,min(end,round(l["end_ms"]*fps/1000)))
        for f in range(a,b+1,max(1,round(fps/8))):
            mouth.scale.z=.045 if ((f-a)//max(1,round(fps/8)))%2==0 else .007;mouth.keyframe_insert(data_path="scale",frame=f)
        mouth.scale.z=.004;mouth.keyframe_insert(data_path="scale",frame=b)

def tree(x,y):
    cyl("Tree trunk",(x,y,.8),.18,1.6,"#8B6547")
    for dx,dy,z in [(-.35,0,1.8),(.35,.15,2.1),(0,-.15,2.45)]:sphere("Foliage",(x+dx,y+dy,z),(.73,.65,.82),"#70AA78")

def house(x,y,color):
    box("House",(x,y,1.65),(2.6,1.8,3.3),color,.09)
    box("Roof",(x,y,3.46),(2.8,2.0,.35),"#56697A",.08)
    box("Door",(x,y-.94,.85),(.56,.06,1.7),"#7D665A",.04)
    for dx in (-.85,.85):
        box("Window",(x+dx,y-.95,2.15),(.63,.08,.8),"#E8F3F2",.05)
        box("Window pane",(x+dx,y-1.0,2.15),(.04,.03,.73),"#7795AB",0)

def environment(loc):
    outdoor=loc in ("street","park","mansion")
    if outdoor:
        box("Ground",(0,2,-.12),(35,30,.2),"#88B68A" if loc=="park" else "#B1C0BE",.01)
        box("Path",(0,-.15,-.006),(7,2.6,.06),"#DDCBB4",.03)
        if loc!="park":
            for i,(x,col) in enumerate([(-3.4,"#D5B6A0"),(0,"#B1C6D6"),(3.4,"#D7C4D0")]):house(x,4.2,col)
        for x,y in [(-3,1.8),(3.4,2.3),(-4.2,5.2),(4.5,5.4)]:tree(x,y)
        if loc=="park":
            box("Bench",(2.1,2,.65),(1.7,.42,.16),"#A87952",.04)
            for x in (1.45,2.75):box("Bench foot",(x,2,.32),(.14,.35,.65),"#51636A",.03)
    else:
        floor="#D3C0AA" if loc=="home" else "#C5D5D7"
        box("Floor",(0,1,-.12),(16,15,.2),floor,.01)
        box("Back wall",(0,3.3,2.45),(12,.2,5),"#E5D8C9" if loc=="home" else "#D7E5E6",.03)
        box("Baseboard",(0,3.16,.15),(12,.12,.25),"#A5B5B5",.02)
        box("Window frame",(-2.1,3.13,2.7),(2.25,.16,2.3),"#F3F0E4",.07)
        box("Window daylight",(-2.1,3.03,2.7),(1.99,.06,2.05),"#90C6E4",.02)
        box("Window divider",(-2.1,2.98,2.7),(.08,.06,2.05),"#F3F0E4",0)
        if loc=="hospital":
            box("Bed frame",(2,2.15,.51),(1.6,1.9,.24),"#739CA7",.06)
            box("Mattress",(2,2.15,.77),(1.6,1.9,.3),"#EEF4F5",.12)
            box("Pillow",(2,2.77,.98),(1.27,.5,.23),"#FFFFFF",.09)
            box("Blanket",(2,1.99,.96),(1.6,1.34,.12),"#8ABBC6",.07)
            box("Medical cross vertical",(2.5,3.14,3.3),(.22,.07,.72),"#CA6969",.02)
            box("Medical cross horizontal",(2.5,3.14,3.3),(.72,.07,.22),"#CA6969",.02)
        elif loc=="school":
            box("Board",(1.2,3.13,2.6),(3,.12,1.45),"#427B71",.05)
            for x in (-2.2,2.2):
                box("Desk",(x,1.85,1.03),(1.1,.7,.12),"#B98D64",.04)
                for dx in (-.42,.42):box("Desk leg",(x+dx,1.85,.5),(.1,.1,1),"#69797B",.01)
        else:
            box("Sofa base",(1.9,2.2,.49),(2.5,1.0,.75),"#9D9BBD",.16)
            box("Sofa back",(1.9,2.65,1.08),(2.5,.33,1.15),"#9D9BBD",.13)
            for x in (.85,2.95):box("Sofa arm",(x,2.15,.85),(.25,1.05,.62),"#9D9BBD",.10)
            box("Rug",(0,.25,.015),(4.5,2.3,.04),"#CDAA92",.02)

def prop(p,x,y):
    if p=="coin":
        for i in range(3):cyl("Coin",(x+.22*i,y,.12),.16,.07,"#E3B646",rotation=(PI/2,0,0))
    elif p=="gift":
        box("Gift",(x,y,.33),(.6,.6,.65),"#C97087",.07);box("Ribbon",(x,y,.34),(.13,.61,.66),"#F6D481",.02)
    elif p=="teddy":
        sphere("Teddy body",(x,y,.41),(.28,.19,.32),"#B78860");sphere("Teddy head",(x,y,.78),(.28,.23,.25),"#B78860")
        for d in (-1,1):sphere("Teddy ear",(x+d*.22,y,.99),(.11,.1,.11),"#B78860");sphere("Teddy eye",(x+d*.1,y-.21,.81),(.035,.026,.037),"#332D37")
    elif p=="dog":
        box("Puppy body",(x,y,.37),(.75,.4,.48),"#C49A72",.13);box("Puppy head",(x-.43,y,.63),(.46,.49,.45),"#C49A72",.12)
        for d in (-1,1):
            box("Puppy ear",(x-.47,y+d*.25,.65),(.2,.12,.27),"#8C6244",.06)
            for dx in (-.25,.25):box("Puppy leg",(x+dx,y+d*.13,.15),(.13,.13,.3),"#C49A72",.04)
        sphere("Nose",(x-.64,y-.08,.6),(.06,.09,.07),"#513E38")
    elif p=="lemonade":
        box("Stand",(x,y,.58),(.95,.6,1.16),"#CFA06D",.06);box("Counter",(x,y,1.18),(1.1,.72,.12),"#F1D2A1",.04)
        for i in range(3):cyl("Lemonade cup",(x-.3+i*.3,y,1.36),.105,.25,"#E8CF63")
    elif p=="books":
        for i in range(3):box("Book",(x,y,.07+i*.14),(.58,.42,.13),["#729ABF","#D3908B","#D7B36D"][i],.02)

def aim(o,target):o.rotation_euler=(Vector(target)-o.location).to_track_quat("-Z","Y").to_euler()
def area(name,loc,target,power,color,size):
    data=bpy.data.lights.new(name,"AREA");data.energy=power;data.color=rgb(color);data.shape="DISK";data.size=size
    o=bpy.data.objects.new(name,data);bpy.context.collection.objects.link(o);o.location=loc;aim(o,target)

def lighting(scene,mood):
    scene.world=bpy.data.worlds.new("Soft world");scene.world.use_nodes=True
    bg=scene.world.node_tree.nodes.get("Background");bg.inputs[0].default_value=(*rgb("#C5D8EE"),1);bg.inputs[1].default_value=.37
    palette={"day":("#FFF0DA","#D5E8FF",1050),"cool":("#D3E8FF","#B0C6EE",850),"warm":("#FFD0A0","#FFEFC9",1300),"dramatic":("#F6D4A8","#91ABEC",950)}
    key,fill,power=palette[mood];area("Key",(-3,-4,6),(0,0,1.5),power,key,5);area("Fill",(4,-2,4),(0,0,1.3),650,fill,5);area("Rim",(1,3,5),(0,0,1.6),1000,key,3)

def camera(scene,name,mode,targetx,frame,end,count,side):
    d=bpy.data.cameras.new(name);o=bpy.data.objects.new(name,d);bpy.context.collection.objects.link(o)
    distance={"wide":8.8,"medium":6.9,"close":4.35}[mode]
    if count>2 and mode!="close":distance+=1.2
    tx=targetx if mode=="close" else 0;z=2.08 if mode=="close" else 1.45
    d.lens=43;d.sensor_fit="VERTICAL";d.sensor_height=32
    for f,delta in ((frame,0),(end,-.28)):
        o.location=(tx+side*.65,-distance+(-delta),z+.35);aim(o,(tx,0,z));o.keyframe_insert(data_path="location",frame=f);o.keyframe_insert(data_path="rotation_euler",frame=f)
    m=scene.timeline_markers.new(name,frame=frame);m.camera=o
    return o

def configure(scene,plan,quality):
    scene.render.engine="BLENDER_EEVEE_NEXT";scene.render.resolution_x,scene.render.resolution_y={"draft":(360,640),"standard":(720,1280),"full":(1080,1920)}[quality]
    scene.render.resolution_percentage=100;scene.render.fps=plan["fps"];scene.render.fps_base=1
    scene.render.image_settings.file_format="PNG";scene.render.film_transparent=False
    scene.view_settings.view_transform="AgX"
    if hasattr(scene,"eevee") and hasattr(scene.eevee,"taa_render_samples"):scene.eevee.taa_render_samples=16 if quality=="draft" else 32
    scene.render.image_settings.color_mode="RGB"

def build_scene(plan,s,quality):
    scene=bpy.data.scenes.new(s["id"]+" · "+s["stage"]);bpy.context.window.scene=scene;configure(scene,plan,quality)
    scene.frame_start=s["frame_start"];scene.frame_end=s["frame_end"];scene["novela_scene_id"]=s["id"]
    scene["visual_direction"]=s["visual_direction"];d=s["direction"];environment(d["location"]);lighting(scene,d["mood"])
    chars={c["id"]:c for c in plan["characters"]};cast=d["cast"];count=len(cast)
    spacing=1.3 if d["action"]=="hug" else 1.48
    target=-(count-1)*spacing/2
    for idx,cid in enumerate(cast):
        x=(idx-(count-1)/2)*spacing;r=character(chars[cid],x,0,d["action"],s["stage"])
        if d["action"]=="hug" and count>=2:
            r["root"].rotation_euler.z=(.28 if idx==0 else -.28)
        animate(r,s,plan["fps"],s["lines"],cid)
    for i,p in enumerate(d["props"]):prop(p,(-1 if i%2==0 else 1)*(1.7+(i//2)*.65),-.25)
    # Multiple camera cuts keep long beats from remaining one static shot.
    first=s["frame_start"];last=s["frame_end"];step=plan["fps"]*6
    starts=list(range(first,last+1,step));cams=[]
    for i,fr in enumerate(starts):
        mode=d["camera"]
        if mode=="auto":mode=("close" if i%3==2 else "medium" if i%3==0 else "wide") if s["stage"]!="rule" else "medium"
        if s["stage"]=="ending" and i==len(starts)-1:mode="close"
        if count>=3 and mode=="medium":mode="wide"
        cams.append(camera(scene,f"Camera {i+1} {mode}",mode,target,fr,(starts[i+1]-1 if i+1<len(starts) else last),count,(-1)**i))
    scene.camera=cams[0];scene.frame_set(first)
    return scene

def video(scene,path):
    scene.render.image_settings.file_format="FFMPEG";scene.render.ffmpeg.format="MPEG4";scene.render.ffmpeg.codec="H264";scene.render.ffmpeg.constant_rate_factor="MEDIUM";scene.render.ffmpeg.audio_codec="NONE"
    scene.render.filepath=str(path);scene.render.use_file_extension=True
    bpy.context.window.scene=scene;bpy.ops.render.render(animation=True,scene=scene.name)
    matches=list(path.parent.glob(path.name+"*.mp4"))
    if path.with_suffix(".mp4") not in matches:
        if len(matches)!=1:raise RuntimeError("Expected one video output")
        matches[0].rename(path.with_suffix(".mp4"))

def main():
    args=sys.argv[sys.argv.index("--")+1:];manifest,root,kind,sid,quality=args
    root=Path(root);plan=json.loads(Path(manifest).read_text(encoding="utf8"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    master=bpy.context.scene;master.name="NOVELA · timeline";configure(master,plan,quality);master.frame_start=1;master.frame_end=plan["frame_end"]
    selected=[s for s in plan["scenes"] if s["id"]==sid] if kind in ("preview","scene") else plan["scenes"]
    if not selected:raise RuntimeError("No scenes")
    scenes=[]
    for s in selected:scenes.append(build_scene(plan,s,quality))
    if kind=="preview":
        scene=scenes[0];scene.frame_set(scene.frame_start+min(8,(scene.frame_end-scene.frame_start)//2));scene.render.filepath=str(root/"preview.png")
        bpy.context.window.scene=scene;bpy.ops.render.render(write_still=True,scene=scene.name)
    elif kind=="blend":
        bpy.context.window.scene=master;seq=master.sequence_editor_create();strips=seq.strips if hasattr(seq,"strips") else seq.sequences
        for s,scene in zip(selected,scenes):
            master.timeline_markers.new(s["id"]+" · "+s["stage"],frame=s["frame_start"])
            strip=strips.new_scene(s["id"],scene,1,s["frame_start"]);strip.frame_final_end=s["frame_end"]+1
        text=bpy.data.texts.new("NOVELA_VISUAL_PLAN.json");text.write(json.dumps(plan,ensure_ascii=False,indent=2))
        master["novela_plan_id"]=plan["plan_id"];bpy.context.window.scene=scenes[0]
        bpy.ops.wm.save_as_mainfile(filepath=str(root/"visual.blend"))
    elif kind=="scene":
        video(scenes[0],root/"scene")
    else:
        names=[]
        for i,scene in enumerate(scenes):
            stem=f"shot_{i:03d}";video(scene,root/stem);names.append(f"file '{stem}.mp4'")
        (root/"concat.txt").write_text("\n".join(names)+"\n",encoding="ascii")
    print("NOVELA_VISUAL_OK",kind,flush=True)

if __name__=="__main__":main()

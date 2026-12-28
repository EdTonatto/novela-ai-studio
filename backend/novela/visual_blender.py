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
    if len(points)==3:
        a,b,d=map(Vector,points);points=[tuple((1-t)**2*a+2*(1-t)*t*b+t*t*d) for t in (i/12 for i in range(13))]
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
        for i in range(3):box("Fringe",(-.27+i*.24,-.31,.71-i*.02),(.27,.19,.16),hair,.07,head)
    eyes=[];brows=[];tears=[]
    for side in (-1,1):
        sphere("Ear",(side*.44,0,.36),(.105,.105,.135),skin,head)
        eye=empty("Eye pivot",(side*.18,-.354,.41),head);eyes.append(eye)
        sphere("Eye",(0,0,0),(.077,.033,.106),"#332D37",eye)
        sphere("Eye glint",(-.018,-.028,.035),(.022,.012,.028),"#FFFFFF",eye)
        brow=box("Brow",(side*.18,-.36,.56),(.16,.045,.032),hair,.016,head);brows.append(brow)
        sphere("Cheek",(side*.29,-.337,.28),(.063,.019,.035),"#D58C85",head)
        tear=sphere("Tear",(side*.18,-.39,.26),(.028,.012,.062),"#97D9EE",head);tears.append(tear);tear.scale=(0,0,0)
    sphere("Nose",(0,-.379,.32),(.045,.05,.046),skin,head)
    expression_root=empty("Expression pivot",(0,-.37,.22),head)
    smile=curve_mouth(expression_root,[(-.115,0,0),(0,-.018,-.05),(.115,0,0)])
    frown=curve_mouth(expression_root,[(-.115,0,-.035),(0,-.018,.02),(.115,0,-.035)])
    flat=curve_mouth(expression_root,[(-.09,0,0),(.09,0,0)])
    mouth=sphere("Speech viseme",(0,-.392,.202),(.095,.018,.004),"#482B32",head)
    arms=[];elbows=[];hands=[];legs=[];knees=[]
    for side in (-1,1):
        a=empty("Shoulder",(side*.54,0,.58),torso)
        box("Sleeve",(0,0,-.16),(.31,.35,.34),shirt,.075,a)
        e=empty("Elbow",(0,0,-.33),a)
        box("Forearm",(0,0,-.15),(.25,.28,.32),skin,.055,e)
        hand=empty("Hand socket",(0,0,-.34),e)
        sphere("Hand",(0,0,0),(.145,.15,.16),skin,hand)
        arms.append(a);elbows.append(e);hands.append(hand)
        leg=empty("Hip",(side*.22,0,1.03),root)
        box("Upper leg",(0,0,-.21),(.36,.41,.43),pants,.06,leg)
        knee=empty("Knee",(0,0,-.42),leg)
        box("Lower leg",(0,0,-.19),(.35,.39,.39),pants,.06,knee)
        box("Sneaker",(0,-.09,-.43),(.41,.56,.28),"#F4EEE4",.07,knee)
        legs.append(leg);knees.append(knee)
    return {"root":root,"torso":torso,"head":head,"arms":arms,"elbows":elbows,"hands":hands,"legs":legs,"knees":knees,"mouth":mouth,"eyes":eyes,"brows":brows,"tears":tears,"faces":{"smile":smile,"frown":frown,"flat":flat},"base":(x,y,0),"action":action,"scale":sc}

def smooth(t):
    t=max(0,min(1,t));return t*t*(3-2*t)

def pose(r,frame,t,phase,action,energy,idx,count):
    root,head,torso=r["root"],r["head"],r["torso"];arms=r["arms"];legs=r["legs"];elbows=r["elbows"];knees=r["knees"]
    x,y,z=r["base"];s=math.sin(phase);c=math.cos(phase);weight=smooth(min(t*5,(1-t)*5))
    root.location=(x,y,.014*(1-c));root.rotation_euler=(0,0,0)
    torso.rotation_euler=(.022*s,0,.035*s);head.rotation_euler=(.02*s,.035*s,.045*s)
    for i,a in enumerate(arms):
        side=-1 if i==0 else 1;a.rotation_euler=(.08*s*side,side*.10,.015*s);elbows[i].rotation_euler=(-.12,0,0)
    for i,l in enumerate(legs):l.rotation_euler=(.015*s*(-1 if i==0 else 1),0,0);knees[i].rotation_euler=(.04,0,0)
    if action in ("walk","run"):
        stride=.57 if action=="run" else .34
        root.location=(x+.24*math.sin(t*PI*2),y+.42*math.cos(t*PI)*weight,.035*(1-math.cos(phase*2))*energy)
        torso.rotation_euler.x=.15 if action=="run" else .065
        for i,l in enumerate(legs):
            k=(-1 if i==0 else 1);l.rotation_euler.x=stride*s*k*energy;knees[i].rotation_euler.x=max(.025,-s*k)*(.62 if action=="run" else .34)
            arms[i].rotation_euler.x=-stride*s*k;elbows[i].rotation_euler.x=-.85 if action=="run" else -.30
    elif action=="wave":
        arms[1].rotation_euler=(.15,.0,-2.05+.20*s);elbows[1].rotation_euler=(-.48+.26*s,0,0)
    elif action=="talk":
        arms[0].rotation_euler=(-.45+.25*s,.08,.12);elbows[0].rotation_euler.x=-.48+.25*c;head.rotation_euler.z=.10*s
    elif action in ("sad","cry"):
        head.rotation_euler.x=.22+.055*s;torso.rotation_euler.x=.12
        if action=="cry":
            arms[0].rotation_euler=(-1.50,.0,.14);elbows[0].rotation_euler.x=-.85;head.rotation_euler.z=.04*s
    elif action in ("celebrate","play"):
        arms[0].rotation_euler.z=(1.9+.25*s if action=="celebrate" else 1.0+.35*s);arms[1].rotation_euler.z=(-1.9-.25*s if action=="celebrate" else -1.0+.35*c)
        root.location.z=.10*(1-c)*weight;head.rotation_euler.y=.11*s
    elif action=="hug" and count>=2 and idx<2:
        # Turn the first two toward each other, approach, embrace, stay in contact.
        side=1 if idx==0 else -1;approach=smooth(t*3)*(1-.85*smooth((t-.72)/.28))
        root.location.x=x+side*.20*approach;root.rotation_euler.z=side*(.15+1.11*approach)
        for i,a in enumerate(arms):a.rotation_euler=(-1.22*approach,0,(-1 if i==0 else 1)*.35*approach);elbows[i].rotation_euler.x=-.48*approach
        head.rotation_euler.y=-side*.08;torso.rotation_euler.x=.06*approach
    elif action in ("give","pick_up"):
        active=idx==0 or (action=="give" and idx==1)
        if active:
            reach=smooth(t*4)
            if action=="pick_up":torso.rotation_euler.x=.28*math.sin(PI*min(1,t*2));knees[0].rotation_euler.x=.2;head.rotation_euler.x=.16
            arms[1].rotation_euler.x=-.95*reach;elbows[1].rotation_euler.x=-.55*reach
            if action=="give" and count>1:root.rotation_euler.z=(1 if idx==0 else -1)*.65
    elif action=="react":
        head.rotation_euler.x=-.13*weight;arms[0].rotation_euler=(-.7*weight,0,.15);arms[1].rotation_euler=(-.7*weight,0,-.15);elbows[0].rotation_euler.x=-.55*weight;elbows[1].rotation_euler.x=-.55*weight
    root.keyframe_insert(data_path="location",frame=frame);root.keyframe_insert(data_path="rotation_euler",frame=frame)
    for o in (head,torso,*arms,*elbows,*legs,*knees):o.keyframe_insert(data_path="rotation_euler",frame=frame)

VISEMES={"rest":(0,0,0),"closed":(.10,.018,.003),"bite":(.095,.019,.018),"round":(.047,.022,.055),"wide":(.125,.019,.029),"open":(.079,.022,.073),"small":(.075,.019,.027)}
def facial(r,emotion,frame):
    face="smile" if emotion in ("happy","tender") else "frown" if emotion in ("sad","worried","angry") else "flat"
    for name,obj in r["faces"].items():
        obj.scale=(1,1,1) if name==face else (0,0,0);obj.keyframe_insert(data_path="scale",frame=frame)
    for i,(eye,brow,tear) in enumerate(zip(r["eyes"],r["brows"],r["tears"])):
        side=-1 if i==0 else 1
        brow.location.z=.59 if emotion in ("surprised","worried") else .535 if emotion in ("angry","determined") else .56
        brow.rotation_euler.y=side*(.28 if emotion in ("sad","worried") else -.30 if emotion in ("angry","determined") else .02)
        brow.keyframe_insert(data_path="rotation_euler",frame=frame);brow.keyframe_insert(data_path="location",frame=frame)
        eye.scale=(1,1,1.17 if emotion=="surprised" else .78 if emotion in ("sad","angry","determined") else 1)
        eye.keyframe_insert(data_path="scale",frame=frame)
        tear.scale=(.028,.012,.062) if r["action"]=="cry" and emotion in ("sad","worried") else (0,0,0)
        tear.keyframe_insert(data_path="scale",frame=frame)

def animate(r,s,fps,cid,idx,count):
    start,end=s["frame_start"],s["frame_end"];step=max(1,round(fps/8))
    perf=s.get("performance",{}).get(cid,{})
    energy=perf.get("energy",1);action=r["action"];freq=2.4 if action=="run" else 1.65 if action=="walk" else .9
    dialogue=[l for l in s.get("lines",[]) if l["kind"]=="dialogue"]
    for f in sorted(set([*range(start,end+1,step),end])):
        speaker=next((l["character_id"] for l in dialogue if l["start_ms"]<=round((f-1)*1000/fps)<l["end_ms"]),None)
        current="idle" if action=="talk" and dialogue and speaker!=cid else action
        pose(r,f,(f-start)/max(1,end-start),(f-start)/fps*2*PI*freq,current,energy,idx,count)
        if current=="idle" and speaker and speaker!=cid:
            target=s["direction"]["cast"].index(speaker) if speaker in s["direction"]["cast"] else idx
            r["head"].rotation_euler.z=.28*(1 if target>idx else -1 if target<idx else 0)
            r["head"].keyframe_insert(data_path="rotation_euler",frame=f)
    expressions=perf.get("expressions") or [{"frame":start,"emotion":"neutral"}]
    for e in expressions:facial(r,e["emotion"],e["frame"])
    # Blinks restore current emotion's eye scale; never move a speaking mouth for narration.
    for f in range(start+fps+idx*4,end-3,max(1,round(fps*3.4))):
        e=next((e["emotion"] for e in reversed(expressions) if e["frame"]<=f),"neutral")
        z=1.17 if e=="surprised" else .78 if e in ("sad","angry","determined") else 1
        for eye in r["eyes"]:
            for fr,sc in ((f-1,z),(f+1,.05),(f+3,z)):
                eye.scale=(1,1,sc);eye.keyframe_insert(data_path="scale",frame=fr)
    mouth=r["mouth"];events={start:"rest",end:"rest"}
    for event in perf.get("visemes",[]):events[event["frame"]]=event["shape"]
    for f,shape in sorted(events.items()):
        mouth.scale=VISEMES.get(shape,VISEMES["rest"]);mouth.keyframe_insert(data_path="scale",frame=f)
    # Suppress the static expression mouth while a dialogue viseme is visible.
    for l in s.get("lines",[]):
        if l["character_id"]!=cid or l["kind"]!="dialogue" or not perf.get("visemes"):continue
        a=max(start,min(end,round(l["start_ms"]*fps/1000)+1));b=max(a,min(end,round(l["end_ms"]*fps/1000)+1))
        e=next((e["emotion"] for e in reversed(expressions) if e["frame"]<=a),"neutral")
        face="smile" if e in ("happy","tender") else "frown" if e in ("sad","worried","angry") else "flat"
        for name,obj in r["faces"].items():
            if a>start:obj.scale=(1,1,1) if name==face else (0,0,0);obj.keyframe_insert(data_path="scale",frame=a-1)
            obj.scale=(0,0,0);obj.keyframe_insert(data_path="scale",frame=a)
            obj.keyframe_insert(data_path="scale",frame=max(a,b-1))
            obj.scale=(1,1,1) if name==face else (0,0,0);obj.keyframe_insert(data_path="scale",frame=b)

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
    o=bpy.data.objects.new(name,data);bpy.context.collection.objects.link(o);o.location=loc;aim(o,target);return o

def lighting(scene,mood):
    scene.world=bpy.data.worlds.new("Soft world");scene.world.use_nodes=True
    bg=scene.world.node_tree.nodes.get("Background");bg.inputs[0].default_value=(*rgb("#C5D8EE"),1);bg.inputs[1].default_value=.37
    palette={"day":("#FFF0DA","#D5E8FF",1050),"cool":("#D3E8FF","#B0C6EE",850),"warm":("#FFD0A0","#FFEFC9",1300),"dramatic":("#F6D4A8","#91ABEC",950)}
    key,fill,power=palette[mood];area("Key",(-3,-4,6),(0,0,1.5),power,key,5);area("Fill",(4,-2,4),(0,0,1.3),650,fill,5);area("Rim",(1,3,5),(0,0,1.6),1000,key,3)

def camera(scene,name,shot,rigs,props,count):
    mode=shot["mode"];f0,f1=shot["start_frame"],shot["end_frame"]
    d=bpy.data.cameras.new(name);o=bpy.data.objects.new(name,d);bpy.context.collection.objects.link(o)
    r=rigs.get(shot.get("focus"));x=r["base"][0] if r else 0;sc=r["scale"] if r else 1
    distance={"wide":8.6,"medium":6.8,"close":3.1,"detail":2.7}[mode]
    if count>2 and mode=="wide":distance=max(distance,9+count*1.5)
    tx=x if mode=="close" else 0;z=2.15*sc if mode=="close" else 1.50
    if mode=="detail" and props:
        tx,_,z=props[0].location;z=max(.45,z+.45)
    d.lens=46;d.sensor_fit="VERTICAL";d.sensor_height=32
    if mode=="close":d.dof.use_dof=True;d.dof.focus_distance=distance;d.dof.aperture_fstop=5.6
    side=shot["angle"];motion=shot["motion"]
    for f,t in ((f0,0),(f1,1)):
        scene.frame_set(f)
        current_x,current_y,current_z=tx,0,z
        if mode=="close" and r:
            head=r["head"].matrix_world @ Vector((0,0,.35));current_x,current_y,current_z=head
        if mode=="detail" and props:
            pos=props[0].matrix_world.translation;current_x,current_y,current_z=pos.x,pos.y,max(.35,pos.z+.45)
        side_offset=side*(.34 if mode=="close" else .65);dy=0;dx=0
        if motion=="push":dy=.28*t
        elif motion=="pull":dy=-.40*t
        elif motion=="track":dx=side*.45*t
        elif motion=="orbit":dx=side*.65*(2*t-1)
        o.location=(current_x+side_offset+dx,current_y-distance+dy,current_z+.16);aim(o,(current_x,current_y,current_z));o.keyframe_insert(data_path="location",frame=f);o.keyframe_insert(data_path="rotation_euler",frame=f)
        if d.dof.use_dof:d.dof.focus_distance=distance-dy;d.keyframe_insert(data_path="dof.focus_distance",frame=f)
    marker=scene.timeline_markers.new(name,frame=f0);marker.camera=o
    if shot.get("final_light") and r:
        light=area("Final face light",(x-.6,-3,3.5),(x,0,z),500,"#FFD8AC",3)
        if f0>scene.frame_start:
            light.data.energy=0;light.data.keyframe_insert(data_path="energy",frame=scene.frame_start);light.data.keyframe_insert(data_path="energy",frame=f0-1)
            light.data.energy=500;light.data.keyframe_insert(data_path="energy",frame=f0)
    return o

def group_prop(name,x,y):
    before=set(bpy.context.collection.objects)
    prop(name,x,y)
    new=[o for o in bpy.context.collection.objects if o not in before]
    root=empty("PROP_"+name,(x,y,0))
    for o in new:o.parent=root;o.location.x-=x;o.location.y-=y
    return root

def transfer_prop(root,rigs,action,start,end):
    if action not in ("give","pick_up") or not rigs:return
    # Copy the hand's world position with animated influence. Only compact movable props use it.
    actors=list(rigs.values());duration=end-start
    if duration<3:return
    hand=actors[0]["hands"][1]
    c=root.constraints.new("COPY_LOCATION");c.target=hand;c.influence=0
    a=start+round(duration*.22);b=start+round(duration*.40)
    for f,v in ((start,0),(a,0),(b,1),(end,1)):c.influence=v;c.keyframe_insert(data_path="influence",frame=f)
    if action=="give" and len(actors)>1:
        c2=root.constraints.new("COPY_LOCATION");c2.target=actors[1]["hands"][1]
        for f,v in ((start,0),(start+round(duration*.55),0),(start+round(duration*.72),1),(end,1)):c2.influence=v;c2.keyframe_insert(data_path="influence",frame=f)

def rule_effect(scene,kind,stage,fps,rigs):
    if kind=="none":return
    a,b=scene.frame_start,scene.frame_end;t=min(b,a+max(1,round(1.7*fps)));r=next(iter(rigs.values()),None);x=r["base"][0] if r else 0
    anchor=empty("Rule effect "+kind,(x+.48,-.6,1.28))
    if kind=="coins":
        for i in range(3):
            c=cyl("Animated rule coin",(-.3+i*.18,0,i*.11),.10,.055,"#E7B947",anchor,(PI/2,0,0))
            for fr,v in ((a,0),(min(t,a+max(1,fps//5)),1),(t,0)):
                c.scale=(v,v,v);c.rotation_euler.z=(fr-a)/max(1,fps)*PI;c.keyframe_insert(data_path="scale",frame=fr);c.keyframe_insert(data_path="rotation_euler",frame=fr)
    elif kind=="clock":
        cyl("Rule clock",(0,0,0),.22,.06,"#E8E0D1",anchor,(PI/2,0,0))
        h=empty("Clock hand pivot",(0,-.045,0),anchor)
        box("Clock hand",(0,0,.075),(.035,.025,.15),"#414956",.01,h)
        for fr,rot in ((a,0),(t,-2*PI)):h.rotation_euler.y=rot;h.keyframe_insert(data_path="rotation_euler",frame=fr)
    elif kind=="glow":
        for i in range(5):
            ang=i*2*PI/5
            sphere("Rule glimmer",(.19*math.cos(ang),0,.19*math.sin(ang)),(.047,.025,.047),"#FFE68F",anchor)
    elif kind=="barrier":
        for i in range(4):box("Rule barrier segment",(i*.075-.11,0,0),(.04,.045,.42),"#88C5E8",.012,anchor)
    if kind!="coins":
        for fr,v in ((a,0),(min(t,a+max(1,fps//5)),1),(t,0)):
            anchor.scale=(v,v,v);anchor.keyframe_insert(data_path="scale",frame=fr)
    for fr,dz in ((a,0),(t,.45 if stage in ("twist","ending") else .15)):
        anchor.location.z=1.28+dz;anchor.keyframe_insert(data_path="location",frame=fr)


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
    spacing=1.24 if d["action"]=="hug" else 1.48;rigs={}
    for idx,cid in enumerate(cast):
        x=(idx-(count-1)/2)*spacing;r=character(chars[cid],x,0,d["action"],s["stage"]);rigs[cid]=r
        animate(r,s,plan["fps"],cid,idx,count)
    props=[]
    for i,p in enumerate(d["props"]):
        obj=group_prop(p,(-1 if i%2==0 else 1)*(1.55+(i//2)*.65),-.25);props.append(obj)
        if i==0 and p in ("coin","gift","teddy","books"):transfer_prop(obj,rigs,d["action"],s["frame_start"],s["frame_end"])
    rule_effect(scene,s.get("rule_effect","none"),s["stage"],plan["fps"],rigs)
    first=s["frame_start"];last=s["frame_end"];cams=[]
    shots=s.get("shots") or [{"start_frame":first,"end_frame":last,"mode":"medium","focus":cast[0] if cast else None,"motion":"push","angle":1}]
    for i,shot in enumerate(shots):
        cams.append(camera(scene,f"Shot {i+1} {shot['mode']}",shot,rigs,props,count))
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
        scene=scenes[0];scene.frame_set(scene.frame_end if selected[0]["stage"]=="ending" else scene.frame_start+min(8,(scene.frame_end-scene.frame_start)//2));scene.render.filepath=str(root/"preview.png")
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

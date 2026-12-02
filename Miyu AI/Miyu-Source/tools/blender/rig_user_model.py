#!/usr/bin/env python3
"""Prepare the user-supplied Miyu GLB: preserve its artwork, add a lightweight deforming rig and clips."""
import bpy, math, os
from mathutils import Vector
from math import sin, cos, pi

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '../..'))
SOURCE = os.environ.get('MIYU_USER_MODEL', os.path.join(ROOT, 'tools/blender/user-design-source.glb'))
OUTPUT = os.environ.get('MIYU_USER_RIGGED', os.path.join(ROOT, 'public/assets/miyu-user-rigged.glb'))

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=SOURCE)
scene = bpy.context.scene
meshes = [o for o in scene.objects if o.type == 'MESH']
if not meshes:
    raise RuntimeError('No mesh found in supplied GLB')

# Blender imports glTF as Z-up. Raise the feet to y=0 in the exported Y-up runtime model.
for mesh in meshes:
    for v in mesh.data.vertices:
        v.co.z += 0.5001083
    for p in mesh.data.polygons:
        p.use_smooth = True
    mesh.data.update()

arm_data = bpy.data.armatures.new('MiyuRig')
arm = bpy.data.objects.new('MiyuRig', arm_data)
scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
arm.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')

# Coordinates in Blender Z-up, front faces -Y. Proportions follow the supplied full-body mesh bounds.
bones = {}
def add(name, head, tail, parent=None, connected=False):
    b = arm_data.edit_bones.new(name)
    b.head = Vector(head); b.tail = Vector(tail)
    if parent: b.parent = bones[parent]
    b.use_connect = connected
    bones[name] = b
    return b

add('root', (0, 0, 0), (0, 0, 0.08))
add('hips', (0, 0, 0.02), (0, 0, 0.12), 'root')
add('spine', (0, 0, 0.12), (0, 0, 0.22), 'hips', True)
add('chest', (0, 0, 0.22), (0, 0, 0.29), 'spine', True)
add('neck', (0, 0, 0.29), (0, 0, 0.345), 'chest', True)
add('head', (0, 0, 0.345), (0, 0, 0.485), 'neck', True)
for side, tag in ((-1, 'L'), (1, 'R')):
    x = side
    add('upper_arm.'+tag, (x*.095, 0, .245), (x*.15, 0, .12), 'chest')
    add('forearm.'+tag, (x*.15, 0, .12), (x*.18, 0, -.015), 'upper_arm.'+tag, True)
    add('hand_'+tag, (x*.18, 0, -.015), (x*.19, 0, -.085), 'forearm.'+tag, True)
    add('thigh.'+tag, (x*.047, 0, .025), (x*.052, 0, -.205), 'hips')
    add('shin.'+tag, (x*.052, 0, -.205), (x*.056, 0, -.405), 'thigh.'+tag, True)
    add('foot.'+tag, (x*.056, 0, -.405), (x*.056, -.075, -.465), 'shin.'+tag, True)
bpy.ops.object.mode_set(mode='OBJECT')

# Bind with smooth distance weights. This is deterministic, unlike Blender's heat solver on a single
# atlas-textured shell; the four nearest bone segments receive smooth normalized influence.
segments=[]
for name in bones:
    b=arm_data.bones[name]
    a=Vector(b.head_local); z=Vector(b.tail_local)
    # Small weighting radii tailored to torso, limb and head regions.
    sigma = .105 if name in ('hips','spine','chest') else .072 if name in ('head','neck') else .062 if 'arm' in name or 'forearm' in name or 'hand' in name else .070
    segments.append((name,a,z,sigma))

def segment_distance(p,a,b):
    d=b-a; den=d.length_squared
    t=0.0 if den < 1e-10 else max(0.0,min(1.0,(p-a).dot(d)/den))
    return (p-(a+d*t)).length

for mesh in meshes:
    groups={name:mesh.vertex_groups.new(name=name) for name,_,_,_ in segments}
    for v in mesh.data.vertices:
        p=v.co
        scores=[]
        for name,a,b,sigma in segments:
            d=segment_distance(p,a,b)
            score=math.exp(-0.5*(d/sigma)**2)
            scores.append((score,name))
        scores.sort(reverse=True)
        active=scores[:4]
        total=sum(s for s,_ in active) or 1.0
        for score,name in active:
            weight=score/total
            if weight>.008: groups[name].add([v.index],weight,'REPLACE')
    mesh.parent=arm
    mod=mesh.modifiers.new('Miyu Deformation','ARMATURE');mod.object=arm;mod.use_vertex_groups=True

# Single-frame keyed cycles. Face details are baked into the supplied texture; the rig drives body,
# head, hands, and legs while the existing hand-authored chibi remains available as fallback.
def make_action(name, duration, keys):
    bpy.context.view_layer.objects.active=arm
    bpy.ops.object.mode_set(mode='POSE')
    for pb in arm.pose.bones:
        pb.rotation_mode='XYZ'
        pb.rotation_euler=(0,0,0); pb.location=(0,0,0)
    action=bpy.data.actions.new(name)
    arm.animation_data_create();arm.animation_data.action=action
    for frame, values in keys:
        for bone_name, rotation in values.items():
            pb=arm.pose.bones.get(bone_name)
            if pb is None: continue
            pb.rotation_euler=rotation
            pb.keyframe_insert(data_path='rotation_euler',frame=frame,group=bone_name)
    for fc in action.fcurves:
        for kp in fc.keyframe_points: kp.interpolation='BEZIER'
    arm.animation_data.action=None
    bpy.ops.object.mode_set(mode='OBJECT')
    return action

def R(x=0,y=0,z=0): return (x,y,z)
# Keep loop endpoints identical. Every clip remains a real glTF animation with articulated motion.
clips=[]
clips.append(make_action('Idle',60,[(1,{}),(15,{'chest':R(.012),'head':R(.008)}),(30,{}),(45,{'chest':R(-.01),'head':R(-.006)}),(60,{})]))
clips.append(make_action('Hello',42,[(1,{}),(12,{'upper_arm.R':R(0,0,-.22),'forearm.R':R(0,0,-.38)}),(22,{'upper_arm.R':R(0,0,-.30),'forearm.R':R(0,0,-.8)}),(32,{'upper_arm.R':R(0,0,-.16),'forearm.R':R(0,0,-.4)}),(42,{})]))
clips.append(make_action('Pat',48,[(1,{}),(12,{'head':R(.12)}),(24,{'head':R(-.04)}),(36,{'head':R(.06)}),(48,{})]))
clips.append(make_action('Cheer',60,[(1,{}),(15,{'upper_arm.L':R(0,0,.72),'upper_arm.R':R(0,0,-.72),'chest':R(-.07)}),(30,{'upper_arm.L':R(0,0,.82),'upper_arm.R':R(0,0,-.82),'chest':R(-.1)}),(45,{'upper_arm.L':R(0,0,.6),'upper_arm.R':R(0,0,-.6)}),(60,{})]))
clips.append(make_action('Dance',120,[(1,{}),(30,{'chest':R(0,.12,.05),'upper_arm.L':R(0,0,.35),'upper_arm.R':R(0,0,-.35)}),(60,{'chest':R(0,-.12,-.05),'upper_arm.L':R(0,0,.65),'upper_arm.R':R(0,0,-.65)}),(90,{'chest':R(0,.12,.05),'upper_arm.L':R(0,0,.35),'upper_arm.R':R(0,0,-.35)}),(120,{})]))
clips.append(make_action('Rest',90,[(1,{}),(30,{'chest':R(.05),'head':R(.05)}),(60,{'chest':R(.035),'head':R(.02)}),(90,{})]))
clips.append(make_action('Talk',72,[(1,{}),(18,{'head':R(.02),'chest':R(-.012)}),(36,{}),(54,{'head':R(-.015),'chest':R(.01)}),(72,{})]))
clips.append(make_action('Hold',90,[(1,{}),(20,{'upper_arm.L':R(0,0,.25),'upper_arm.R':R(0,0,-.25),'forearm.L':R(0,0,-.1),'forearm.R':R(0,0,.1)}),(45,{'upper_arm.L':R(0,0,.25),'upper_arm.R':R(0,0,-.25)}),(70,{'upper_arm.L':R(0,0,.25),'upper_arm.R':R(0,0,-.25)}),(90,{})]))
clips.append(make_action('Sad',90,[(1,{}),(25,{'head':R(.10),'chest':R(.06),'upper_arm.L':R(0,0,.08),'upper_arm.R':R(0,0,-.08)}),(55,{'head':R(.08),'chest':R(.04)}),(90,{})]))
clips.append(make_action('Sleep',240,[(1,{}),(60,{'head':R(.14),'chest':R(.02)}),(120,{'head':R(.12),'chest':R(.015)}),(180,{'head':R(.14),'chest':R(.02)}),(240,{'head':R(.14),'chest':R(.02)})]))
clips.append(make_action('Think',90,[(1,{}),(24,{'head':R(-.06,.03),'upper_arm.R':R(0,0,-.15),'forearm.R':R(0,0,-.22)}),(50,{'head':R(-.04,.02),'upper_arm.R':R(0,0,-.12),'forearm.R':R(0,0,-.16)}),(90,{})]))
clips.append(make_action('Surprise',42,[(1,{}),(12,{'chest':R(-.11),'upper_arm.L':R(0,0,.35),'upper_arm.R':R(0,0,-.35),'head':R(-.04)}),(24,{'chest':R(-.07),'upper_arm.L':R(0,0,.28),'upper_arm.R':R(0,0,-.28)}),(42,{})]))
clips.append(make_action('Focus',90,[(1,{}),(30,{'head':R(.04),'chest':R(.015)}),(60,{'head':R(.03)}),(90,{})]))

# Set a clean default pose and export the textured model, armature, and the full clip set.
scene.frame_start=1;scene.frame_end=60;scene.render.fps=30
scene.frame_set(1)
for o in bpy.context.selected_objects:o.select_set(False)
for o in meshes+[arm]:o.select_set(True)
bpy.context.view_layer.objects.active=arm
os.makedirs(os.path.dirname(OUTPUT),exist_ok=True)
bpy.ops.export_scene.gltf(filepath=OUTPUT,export_format='GLB',use_selection=True,export_animations=True,export_skins=True,export_yup=True,export_apply=True,export_texcoords=True,export_normals=True,export_materials='EXPORT')
print('RIGGED_EXPORT',OUTPUT,round(os.path.getsize(OUTPUT)/1024/1024,2),'MB','bones',len(bones),'clips',len(clips))

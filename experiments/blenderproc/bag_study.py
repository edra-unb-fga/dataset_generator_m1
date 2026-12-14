import bpy
import sys
from math import radians
import json
from mathutils import Vector
from pathlib import Path

folder=Path(sys.argv[-1]).resolve()
bpy.ops.wm.read_factory_settings(use_empty=True)
scene=bpy.context.scene
scene.render.engine='CYCLES'
scene.cycles.samples=24
scene.cycles.sample_clamp_indirect=2
scene.cycles.use_denoising=False
scene.cycles.max_bounces=2
scene.render.resolution_percentage=100
scene.render.image_settings.file_format='PNG'
scene.world=bpy.data.worlds.new('Sky')
scene.world.use_nodes=True
scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=.28
scene.view_settings.exposure=-.48
scene.view_settings.view_transform='AgX'
scene.view_settings.look='AgX - Medium High Contrast'

source=Path(__file__).resolve().parent
sys.path.insert(0,str(source))
from bag_asset import bag_materials, build, surface
materials=bag_materials(folder)
variants=json.loads((source/'lipobags.json').read_text())

bags=[build(name,variants[name],materials) for name in ('nominal','compressed','pinched')]
bpy.ops.mesh.primitive_plane_add(size=8,location=(0,0,-.003))
floor=bpy.context.object
floor.data.materials.append(surface('Ground'))
bpy.ops.mesh.primitive_cube_add(size=1,location=(0,0,-.0015))
pad=bpy.context.object
pad.name='Landing pad / 1 m'
pad.scale=(1,1,.003)
uv=pad.data.uv_layers.active
for polygon in pad.data.polygons:
    for loop in polygon.loop_indices:
        coord=pad.data.vertices[pad.data.loops[loop].vertex_index].co
        uv.data[loop].uv=(coord.x+.5,coord.y+.5)
pad.data.materials.append(surface('Landing artwork',Path.cwd()/'foregrounds/landing_pad_foregrounds/landing-base.png'))
for location,power,size in [((-.6,-.7,1.4),50,1.2),((.4,.8,1.1),28,.85)]:
    bpy.ops.object.light_add(type='AREA',location=location)
    lamp=bpy.context.object
    lamp.data.energy=power
    lamp.data.size=size
    lamp.rotation_euler=(-lamp.location).to_track_quat('-Z','Y').to_euler()
bpy.ops.object.camera_add()
camera=bpy.context.object
scene.camera=camera
camera.data.lens=50
camera.data.clip_start=.01

def photograph(name,location,target,resolution):
    camera.location=location
    camera.rotation_euler=(Vector(target)-camera.location).to_track_quat('-Z','Y').to_euler()
    scene.render.resolution_x,scene.render.resolution_y=resolution
    scene.render.filepath=str(folder/(name+'.png'))
    bpy.ops.render.render(write_still=True)

def select(index):
    for number,bag in enumerate(bags):
        bag.hide_render=bag.hide_viewport=number!=index

def distractors(offset,base):
    props=[]
    for number,(shift,span,color,angle) in enumerate([
            ((0,0),(.13,.065,.035),(.042,.048,.064,1),-20),
            ((.012,.12),(.108,.038,.02),(.64,.26,.06,1),21)]):
        bpy.ops.mesh.primitive_cube_add(size=1,location=(offset[0]+shift[0],offset[1]+shift[1],base+span[2]/2))
        prop=bpy.context.object
        prop.name=f'Distractor {number}'
        prop.scale=span
        bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
        prop.rotation_euler.z=radians(angle)
        mat=surface(prop.name)
        mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value=color
        prop.data.materials.append(mat)
        bevel=prop.modifiers.new('Rounded edges','BEVEL')
        bevel.width=.004
        bevel.segments=3
        props.append(prop)
    return props

bpy.context.view_layer.update()
print('Bag sizes:',[tuple(round(value*1000,1) for value in bag.dimensions) for bag in bags])
for index,bag in enumerate(bags):
    select(index)
    pad.hide_render=True
    floor.location.z=0
    photograph(bag['variant'],(-.132,-.294,.176),(0,0,.026),(560,350))
    floor.location.z=-.003
    pad.hide_render=False
    bag.rotation_euler.z=radians([32,114,-19][index])
    bag.location.xy=[(-.21,.19),(.13,-.08),(.27,.17)][index]
    props=[]
    if index==1:props=distractors((.605,-.12),-.003)
    if index==2:props=distractors((-.16,-.19),0)
    photograph('scene-'+str(index),[(0,0,1.72),(.14,-.88,1.88),(.28,-.31,1.05)][index],(0,0,0),(512,512))
    for prop in props:prop.hide_render=prop.hide_viewport=True
select(-1)
photograph('negative',(0,-.37,1.68),(0,0,0),(512,512))
select(0)
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(folder/'lipobag.blend'),compress=True)

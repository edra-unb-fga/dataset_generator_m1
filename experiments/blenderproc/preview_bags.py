import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bag_library import BagLibrary

folder = Path(sys.argv[-1]).resolve()
bpy.ops.wm.read_factory_settings(use_empty=True)
library = BagLibrary(folder)
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.samples = 12
scene.cycles.max_bounces = 2
scene.cycles.use_denoising = False
scene.cycles.sample_clamp_indirect = 2
scene.render.resolution_percentage = 100
scene.render.resolution_x = 480
scene.render.resolution_y = 300
scene.world = bpy.data.worlds.new('Sky')
scene.world.use_nodes = True
scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value = .3
scene.view_settings.exposure = -.5
scene.view_settings.look = 'AgX - Medium High Contrast'
bpy.ops.mesh.primitive_plane_add(size=5)
ground = bpy.data.materials.new('Studio')
ground.diffuse_color = (.21,.25,.31,1)
bpy.context.object.data.materials.append(ground)
for location, power, size in [((-.6,-.7,1.4),50,1.2),((.4,.8,1.1),28,.85)]:
    bpy.ops.object.light_add(type='AREA',location=location)
    lamp = bpy.context.object
    lamp.data.energy = power
    lamp.data.size = size
    lamp.rotation_euler = (-lamp.location).to_track_quat('-Z','Y').to_euler()
bpy.ops.object.camera_add(location=(-.102,-.295,.198))
scene.camera = bpy.context.object
scene.camera.data.lens = 50
scene.camera.data.clip_start = .01
scene.camera.rotation_euler = (Vector((0,0,.026))-scene.camera.location).to_track_quat('-Z','Y').to_euler()
for name in library.entries:
    for face in ('front','back','top','bottom'):
        obj = library.place(name, (0,0,0), 0 if face=='bottom' else 37, face)
        bpy.context.view_layer.update()
        if abs(min((obj.matrix_world @ vertex.co).z for vertex in obj.data.vertices)) > 1e-6:
            raise ValueError(f'Support failure: {name} / {face}')
        if obj.modifiers or obj.data.shape_keys or obj['variant'] != name:
            raise ValueError('Expected static named geometry')
        if face=='bottom':
            scene.render.filepath = str(folder/'previews'/(name+'.png'))
            bpy.ops.render.render(write_still=True)
        bpy.data.objects.remove(obj, do_unlink=True)
print('Checked four support faces for',len(library.entries),'baked variants')

"""Blender-side assembly for the Lipobag pilot, in local pad coordinates."""
from math import cos, radians, sin

import bpy
from mathutils import Vector
from bag_library import BagLibrary


def tiled_floor(ground, spec):
    mat = ground.data.materials[0]
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    shader = next(n for n in nodes if n.type == 'BSDF_PRINCIPLED')
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    mapping.inputs["Rotation"].default_value[2] = spec["tile_yaw"]
    tile = nodes.new("ShaderNodeTexBrick")
    tile.offset = 0
    for key, value in {"Color1": (.46,.43,.40,1), "Color2": (.61,.59,.57,1),
                       "Mortar": (.14,.13,.12,1), "Scale": 1, "Mortar Size": .0016,
                       "Mortar Smooth": .65, "Brick Width": spec["tile_m"],
                       "Row Height": spec["tile_m"]}.items():
        tile.inputs[key].default_value = value
    links.new(coord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], tile.inputs["Vector"])
    links.new(tile.outputs["Color"], shader.inputs["Base Color"])
    for key, value in [("Metallic", 0), ("Roughness", .32)]:
        socket = shader.inputs[key]
        for link in list(socket.links):
            links.remove(link)
        socket.default_value = value
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Distance"].default_value = .001
    bump.invert = True
    links.new(tile.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], shader.inputs["Normal"])


def prop_mesh(kind, position, angle, material, scale, tone):
    if kind == "cone":
        bpy.ops.mesh.primitive_cone_add(vertices=32, radius1=.056, radius2=.013, depth=.116, location=position)
        obj = bpy.context.object
        obj.location.z += .058
    elif kind == "roll":
        bpy.ops.mesh.primitive_torus_add(major_radius=.051, minor_radius=.017, location=position)
        obj = bpy.context.object
        obj.location.z += .017
    elif kind == "cord":
        curve = bpy.data.curves.new("cord", "CURVE")
        curve.dimensions = "3D"
        curve.bevel_depth = .010
        curve.bevel_resolution = 3
        spline = curve.splines.new("POLY")
        spline.points.add(40)
        for index, point in enumerate(spline.points):
            point.co = (.004*index-.08, .031*sin(index*.21), .010, 1)
        obj = bpy.data.objects.new(kind, curve)
        bpy.context.collection.objects.link(obj)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.ops.object.convert(target="MESH")
        obj = bpy.context.object
        obj.location = position
    else:
        size = {"phone": (.145,.071,.011), "pack": (.125,.056,.036),
                "case": (.162,.070,.046), "remote": (.15,.047,.022)}[kind]
        bpy.ops.mesh.primitive_cube_add(size=1, location=position)
        obj = bpy.context.object
        obj.location.z += size[2]/2
        obj.scale = size
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        modifier = obj.modifiers.new("Rounded edges", "BEVEL")
        modifier.width = .017 if kind == "case" else .004
        modifier.segments = 3
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    obj.name = "prop-" + kind

    color = {"cone": (.9,.10,.01,1), "roll": (.03,.54,.16,1), "phone": (.018,.022,.028,1), "pack": (.82,.52,.025,1), "cord": (.014,.012,.018,1),
             "case": (.28,.30,.33,1), "remote": (.052,.05,.048,1)}
    obj.data.materials.append(material(kind, tuple(c*tone for c in color[kind][:3])+(1,), .34)[0])
    if kind not in {"cord", "cone", "roll"}:
        dark = material("rubber", (.012,.012,.013,1), .65)[0]
        silver = material("alloy", (.42,.43,.44,1), .22)[0]
        details = {
            "case": [(0,0,0, .163,.071,.004,dark)],
            "phone": [(0,0,.0055, .135,.064,.001,silver)],
            "pack": [(x,0,0,.014,.057,.036,dark) for x in (-.036,.036)],
            "remote": [(x*.018,y*.011,.011,.011,.007,.003,silver)
                       for x in range(-3,4) for y in range(-1,2)],
        }
        parts = [obj]
        for x,y,z,w,d,h,mat in details[kind]:
            bpy.ops.mesh.primitive_cube_add(size=1, location=obj.location + Vector((x,y,z)))
            part = bpy.context.object
            part.scale = (w,d,h)
            part.data.materials.append(mat)
            parts.append(part)
        bpy.ops.object.select_all(action='DESELECT')
        for part in parts:
            part.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.join()
    obj.location.z = position[2] + (obj.location.z-position[2])*scale
    obj.scale *= scale
    obj.rotation_euler.z = angle
    return obj.name


def assemble(study, spec, pad, material):
    angle = radians(spec["angle"])
    origin = pad.location if pad else (0, 0, 0)
    height = study["config"]["thickness_metres"]
    def position(center, support):
        along, across = center
        return (origin[0]+along*cos(angle)-across*sin(angle),
                origin[1]+along*sin(angle)+across*cos(angle), support)
    targets = []
    if spec["variant"]:
        library = BagLibrary(study["contract"]["bag_library"]["folder"])
        bag = library.place(spec["variant"], position(spec["center"], height),
                            spec["angle"]+spec["yaw"], spec["face"])
        for mat in bag.data.materials:
            mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = spec["fabric"]
            if "tint" in spec:
                tree = mat.node_tree
                socket = tree.nodes["Principled BSDF"].inputs["Base Color"]
                src = socket.links[0].from_socket
                mix = tree.nodes.new("ShaderNodeMixRGB")
                mix.blend_type = "MULTIPLY"
                mix.inputs[0].default_value = 1
                mix.inputs[2].default_value = (spec["tint"],)*3+(1,)
                tree.links.new(src, mix.inputs[1])
                tree.links.new(mix.outputs[0], socket)
        targets.append(bag.name)
    props = [prop_mesh(item["kind"], position(item["center"], height if spec["kind"] in {"inside","empty"} else 0),
                       angle+radians(item["yaw"]), material, item.get("scale",1), item.get("tone",1)) for item in spec["props"]]
    return targets, props

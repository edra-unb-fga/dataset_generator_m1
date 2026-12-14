"""Bake independent static objects. Invoke with Blender --background --python."""
import argparse
import hashlib
import json
import random
import re
import struct
import sys
from pathlib import Path

import bpy
import bmesh
from mathutils.bvhtree import BVHTree

source = Path(__file__).resolve().parent
sys.path.insert(0, str(source))
from bag_asset import bag_materials, build, resolve

def unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f'Duplicate key: {name}')
        result[name] = value
    return result

def recipes(args):
    data = json.loads(args.recipes.read_text(), object_pairs_hook=unique)
    if not isinstance(data, dict) or not data or not 0 <= args.extra <= 64:
        raise ValueError('Expected named recipes and 0–64 extra shapes')
    for index in range(args.extra):
        name = f'extra-{args.seed}-{index:02}'
        if name in data:
            raise ValueError(f'Reserved generated name: {name}')
        rng = random.Random(name)
        ranges = dict(flatten=(0,.22), pinch=(.02,.19), bend_mm=(-7,7),
                      center=(-.66,.66), width=(.26,.54), slope=(-.28,.28),
                      squeeze=(0,.12), taper=(-.1,.1), twist=(-.085,.085),
                      belly_mm=(0,2.5), bulge_mm=(0,2), wrinkle_mm=(.35,.95))
        data[name] = {key: round(rng.uniform(*bounds), 5) for key,bounds in ranges.items()}
    for name, recipe in data.items():
        if not re.fullmatch('[a-z0-9][a-z0-9-]{0,39}', name):
            raise ValueError(f'Invalid variant name: {name}')
        yield name, resolve(recipe)

def inspect(obj):
    mesh = obj.data
    if mesh.validate() or obj.modifiers or mesh.shape_keys or obj.animation_data:
        raise ValueError(f'Invalid or dynamic geometry: {obj.name}')
    check = bmesh.new()
    try:
        check.from_mesh(mesh)
        if any(not edge.is_contiguous for edge in check.edges) or check.calc_volume(signed=True) <= 0:
            raise ValueError(f'Open or inverted mesh: {obj.name}')
        tree = BVHTree.FromBMesh(check)
        check.faces.ensure_lookup_table()
        for first, second in tree.overlap(tree):
            if not set(check.faces[first].verts).intersection(check.faces[second].verts):
                raise ValueError(f'Self intersection: {obj.name}, faces {first}, {second}')
    finally:
        check.free()
    if abs(min(vertex.co.z for vertex in mesh.vertices)) > 1e-7:
        raise ValueError('Support plane must be local Z=0')
    digest = hashlib.sha256()
    for vertex in mesh.vertices:
        digest.update(struct.pack('<3f', *vertex.co))
    return digest.hexdigest()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('--recipes', type=Path, default=source/'lipobags.json')
    parser.add_argument('--extra', type=int, default=0)
    parser.add_argument('--seed', type=int, default=1212)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    folder = args.folder.resolve()
    target = folder/'lipobags.blend'
    if target.exists() or (folder/'catalog.json').exists():
        raise FileExistsError('Bake into a fresh folder')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    materials = bag_materials(folder)
    entries = {}
    signatures = set()
    for index, (name, params) in enumerate(recipes(args)):
        obj = build(name, params, materials)
        obj.asset_mark()
        obj.asset_data.description = f'Lipobag · {name} · metres, support at local Z = 0'
        obj['recipe'] = json.dumps(params, sort_keys=True)
        obj.location = (.24*(index%4), -.13*(index//4), 0)
        bpy.context.view_layer.update()
        signature = inspect(obj)
        if signature in signatures:
            raise ValueError(f'Duplicate shape: {name}')
        signatures.add(signature)
        entries[name] = dict(object=obj.name, parameters=params, vertices_sha256=signature,
                             dimensions_mm=[round(value*1000,2) for value in obj.dimensions])
        print(name, entries[name]['dimensions_mm'], flush=True)
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(target),compress=True)
    catalog = dict(schema_version=1, library=target.name, variants=entries,
                   sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    (folder/'catalog.json').write_text(json.dumps(catalog, indent=2)+'\n')

if __name__ == '__main__':
    main()

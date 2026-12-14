"""Load a pre-baked bag without importing the procedural builder."""
import hashlib
import json
from math import radians
from pathlib import Path

import bpy

class BagLibrary:
    def __init__(self, folder):
        folder = Path(folder).resolve()
        catalog = json.loads((folder/'catalog.json').read_text())
        self.path = folder/catalog['library']
        if catalog['schema_version'] != 1 or hashlib.sha256(self.path.read_bytes()).hexdigest() != catalog['sha256']:
            raise ValueError('Unexpected Lipobag library version or digest')
        self.entries = catalog['variants']
        self.templates = {}

    def place(self, name, position, yaw_degrees=0, resting_face='bottom'):
        entry = self.entries[name]
        roll = {'bottom': 0, 'front': 90, 'back': -90, 'top': 180}[resting_face]
        if name not in self.templates:
            with bpy.data.libraries.load(str(self.path), link=False) as (available, selected):
                if entry['object'] not in available.objects:
                    raise ValueError(f'Missing baked object: {name}')
                selected.objects = [entry['object']]
            self.templates[name] = selected.objects[0]
        obj = self.templates[name].copy()
        obj.asset_clear()
        obj.rotation_euler = (radians(roll), 0, radians(yaw_degrees))
        rotation = obj.rotation_euler.to_matrix()
        low = min((rotation @ vertex.co).z for vertex in obj.data.vertices)
        obj.location = (position[0], position[1], position[2]-low)
        obj['resting_face'] = resting_face
        bpy.context.scene.collection.objects.link(obj)
        return obj

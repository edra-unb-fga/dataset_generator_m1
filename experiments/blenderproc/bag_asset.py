import bpy
from math import sin, cos, exp
from mathutils import Vector

def surface(label,texture=None,metal=0,rough=.55):
    mat=bpy.data.materials.new(label)
    mat.use_nodes=True
    nodes=mat.node_tree.nodes
    shader=nodes['Principled BSDF']
    shader.inputs['Metallic'].default_value=metal
    shader.inputs['Roughness'].default_value=rough
    shader.inputs['Base Color'].default_value=(.23,.26,.29,1)
    if texture:
        node=nodes.new('ShaderNodeTexImage')
        node.image=bpy.data.images.load(str(texture),check_existing=True)
        node.extension='EXTEND'
        mat.node_tree.links.new(node.outputs['Color'],shader.inputs['Base Color'])
        if metal:
            noise=nodes.new('ShaderNodeTexNoise')
            noise.inputs['Scale'].default_value=96
            # Broad creases under the finer woven relief.
            folds=nodes.new('ShaderNodeTexNoise')
            folds.inputs['Scale'].default_value=6
            folds.inputs['Detail'].default_value=3
            folds.inputs['Distortion'].default_value=.38
            crease=nodes.new('ShaderNodeBump')
            crease.inputs['Strength'].default_value=.56
            crease.inputs['Distance'].default_value=.0024
            mat.node_tree.links.new(folds.outputs['Fac'],crease.inputs['Height'])
            shader.inputs['Sheen Weight'].default_value=.18
            bump=nodes.new('ShaderNodeBump')
            mat.node_tree.links.new(crease.outputs['Normal'],bump.inputs['Normal'])
            bump.inputs['Strength'].default_value=.19
            bump.inputs['Distance'].default_value=.00022
            mat.node_tree.links.new(noise.outputs['Fac'],bump.inputs['Height'])
            mat.node_tree.links.new(bump.outputs['Normal'],shader.inputs['Normal'])
    return mat

def bag_materials(folder):
    return {face:surface('Lipobag '+face,folder/(face+'.png'),.43,.38)
            for face in ['front','top','end','bottom','back']}

dimensions=(.185,.075,.060)
steps=(64,28,24)
faces=[('front',0,2,1,0),('back',0,2,1,1),('top',0,1,2,1),('bottom',0,1,2,0),('end',1,2,0,0),('end',1,2,0,1)]
controls = {
    'flatten': (0, -.05, .28), 'pinch': (0, 0, .24), 'bend_mm': (0, -10, 10),
    'center': (.22, -.8, .8), 'width': (.27, .2, .65), 'slope': (0, -.35, .35),
    'squeeze': (0, 0, .22), 'taper': (0, -.18, .18), 'twist': (0, -.14, .14),
    'belly_mm': (0, 0, 4), 'bulge_mm': (0, 0, 3), 'wrinkle_mm': (.6, .2, 1.1)
}

def resolve(recipe):
    if not isinstance(recipe, dict) or recipe.keys() - controls.keys():
        raise ValueError(f'Unknown shape parameters: {recipe}')
    result = {}
    for name, (default, low, high) in controls.items():
        value = recipe.get(name, default)
        if type(value) not in (float, int) or not low <= value <= high:
            raise ValueError(f'{name} must be in [{low}, {high}]')
        result[name] = value
    return result

def point(key,params):
    length,depth,vertical=[2*value/count-1 for value,count in zip(key,steps)]
    vector=Vector([amount*span/2 for amount,span in zip((length,depth,vertical),dimensions)])
    core=Vector([max(-span/2+.006,min(span/2-.006,value)) for value,span in zip(vector,dimensions)])
    coord=core+(vector-core).normalized()*.006
    flatten,pinch,bend=params['flatten'],params['pinch'],params['bend_mm']/1000
    fraction=(vertical+1)/2
    fold=exp(-((length-params['center']-params['slope']*depth)/params['width'])**2)
    ripple=params['wrinkle_mm']/1000*sin(12*length+4*depth+vertical)*cos(5*depth-3*vertical)
    coord.z=(coord.z+.03)*(1-flatten-pinch*fold*(1-.33*depth))
    coord.z+=fraction*(.0025*(1-depth**2)*(1-length**2)+ripple)
    coord.y+=bend*(length**2-.5)+depth*(ripple+.002*flatten*fold)
    coord.x-=length**7*.004*(1-depth**2)*(1-vertical**2)
    coord.z*=1+length*(params['taper']+depth*params['twist'])
    coord.z+=fraction*params['belly_mm']/1000*(1-depth**2)*(1-length**2)
    coord.y+=depth*(params['bulge_mm']/1000*(1-length**2)-.0375*params['squeeze']*fold)
    return coord

def build(variant, recipe, materials):
    params=resolve(recipe)
    vertices={}
    quads=[]
    mapping=[]
    for face,axis_u,axis_v,fixed,side in faces:
        count_u,count_v=steps[axis_u],steps[axis_v]
        for row in range(count_v):
            for col in range(count_u):
                quad=[]
                coords=[]
                for horiz,vert in [(col,row),(col+1,row),(col+1,row+1),(col,row+1)]:
                    key=[0,0,0]
                    key[axis_u],key[axis_v],key[fixed]=horiz,vert,side*steps[fixed]
                    quad.append(vertices.setdefault(tuple(key),len(vertices)))
                    coords.append((horiz/count_u,vert/count_v))
                if (1 if fixed!=1 else -1)!=(1 if side else -1):
                    quad.reverse()
                    coords.reverse()
                quads.append(quad)
                mapping.append((face,coords))
    mesh=bpy.data.meshes.new(variant)
    points=[point(key,params) for key in vertices]
    if params==resolve({}):
        for axis,extent in enumerate(dimensions):
            low=min(vertex[axis] for vertex in points)
            high=max(vertex[axis] for vertex in points)
            for vertex in points:
                vertex[axis]=extent*((vertex[axis]-low)/(high-low)-(0 if axis==2 else .5))
    floor=min(vertex.z for vertex in points)
    for vertex in points:
        vertex.z-=floor
    mesh.from_pydata(points,[],quads)
    mesh.update()
    for mat in materials.values():mesh.materials.append(mat)
    uv=mesh.uv_layers.new()
    for polygon,(face,coords) in zip(mesh.polygons,mapping):
        polygon.material_index=list(materials).index(face)
        polygon.use_smooth=True
        for loop,coord in zip(polygon.loop_indices,coords):uv.data[loop].uv=coord
    obj=bpy.data.objects.new('Lipobag / '+variant,mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj['variant']=variant
    obj['class_name']='Lipobag'
    obj.pass_index=1
    return obj

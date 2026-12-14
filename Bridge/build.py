# Run using the bundled Blender in background mode. Inputs are data only.
import bpy,sys,json,math,struct,base64,hashlib
from pathlib import Path
from mathutils import Vector,Matrix
args=sys.argv[sys.argv.index('--')+1:]
recipe,dest=map(lambda s:Path(s).resolve(),args)
r=json.loads(recipe.read_text(encoding='utf-8-sig'))
dest.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc=bpy.context.scene
im=None
if r.get('image'):
    source=(recipe.parent/r['image']).resolve()
    im=bpy.data.images.load(str(source))
    iw,ih=im.size
    assert iw>0 and ih>0,'image decode failed'
    pixels=im.pixels[:]
    if r.get('sha256'):assert hashlib.sha256(source.read_bytes()).hexdigest()==r['sha256'],'Image changed'
else:iw,ih=r.get('size',[1280,720])
w,h=[max(256,min(8192,16*round(v/16))) for v in r.get('size',[iw,ih])]
cfg=r.get('camera',{})
eye=Vector(cfg.get('p',[0,-6,1.55]));mm=float(cfg.get('mm',35));a,b,t=[math.radians(cfg.get(k,0)) for k in ('yaw','pitch','roll')]
s,c=math.sin,math.cos
R=Vector((c(a),-s(a),0));U=Vector((-s(a)*s(b),-c(a)*s(b),c(b)));F=Vector((s(a)*c(b),c(a)*c(b),s(b)))
R,U=R*c(t)+U*s(t),U*c(t)-R*s(t)
rot=Matrix((R,U,-F)).transposed();cam=bpy.data.cameras.new('Reference');cam.lens=mm;cam.sensor_width=36;cam.sensor_fit='HORIZONTAL';co=bpy.data.objects.new('Reference',cam);sc.collection.objects.link(co);co.location=eye;co.rotation_euler=rot.to_euler();sc.camera=co
sc.render.resolution_x=w;sc.render.resolution_y=h;sc.render.resolution_percentage=100
if im:
    cam.show_background_images=True;bg=cam.background_images.new();bg.image=im;bg.alpha=.42;im.pack()
sc.unit_settings.system='METRIC'
def channel(v):return max(0,min(255,round(255*(12.92*v if v<=.0031308 else 1.055*v**(1/2.4)-.055))))
def sample(box):
    if not im:return '#91a7b2'
    x,y,X,Y=box;vals=[[],[],[]]
    for i in range(1,8):
        for j in range(1,8):
            u=int(x+(X-x)*i/8);v=ih-1-int(y+(Y-y)*j/8);k=4*(u+v*iw)
            for l in range(3):vals[l].append(channel(pixels[k+l]))
    return '#'+''.join('%02x'%sorted(v)[24] for v in vals)
def primitive(d,default):
    kind=d.get('kind','box');box=d.get('bbox');align=False
    if box:
        x,y,X,Y=box;assert 0<=x<X<=iw and 0<=y<Y<=ih,box
        z=float(d['depth']);th=float(d.get('thickness',.12));assert 0<th<2*z
        unit=z*36/mm
        p=eye+F*z+R*(((X+x)/2/iw-.5)*unit)+U*((.5-(y+Y)/2/ih)*unit*h/w)
        size=[(X-x)/iw*unit,th,(Y-y)/ih*unit*h/w];align=d.get('align',True)
    else:p=Vector(d['p']);size=d['d']
    assert min(size)>=.001
    if kind=='box':bpy.ops.mesh.primitive_cube_add(size=1)
    elif kind=='cylinder':bpy.ops.mesh.primitive_cylinder_add(vertices=24,radius=.5,depth=1)
    elif kind=='sphere':bpy.ops.mesh.primitive_uv_sphere_add(segments=16,ring_count=10,radius=.5)
    elif kind=='cone':bpy.ops.mesh.primitive_cone_add(vertices=24,radius1=.5,radius2=.03,depth=1)
    elif kind=='torus':bpy.ops.mesh.primitive_torus_add(major_segments=32,minor_segments=8,major_radius=.425,minor_radius=.075)
    else:raise ValueError('Unsupported primitive '+kind)
    o=bpy.context.object;o.name=d.get('name','piece');o.dimensions=size;o.location=p
    if align:o.rotation_euler=Matrix((R,F,U)).transposed().to_euler()
    if 'r' in d:o.rotation_euler=[math.radians(i) for i in d['r']]
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    if d.get('bevel'):
        m=o.modifiers.new('Soft edges','BEVEL');m.width=min(float(d['bevel']),min(size)*.42);m.segments=3;bpy.ops.object.modifier_apply(modifier=m.name)
    col=d.get('color') or default or (sample(box) if box else '#99a6af');rgb=bytes.fromhex(col[1:]);assert col.startswith('#') and len(rgb)==3
    mat=bpy.data.materials.get(col) or bpy.data.materials.new(col);mat.diffuse_color=tuple((v/255)**2.2 for v in rgb)+(1,);o.data.materials.append(mat);o.color=mat.diffuse_color
    return o,col,rgb
layers=[];meshes=[];names=set();info=[]
for layer in r['objects']:
    name=layer['name'];assert name not in names and name.strip();names.add(name)
    group=bpy.data.collections.new(name);sc.collection.children.link(group);parts=[];raw=bytearray();vertices=[]
    for attr in layer.get('parts',[layer]):
        o,col,rgb=primitive(attr,layer.get('color'));bpy.context.view_layer.update();group.objects.link(o);sc.collection.objects.unlink(o)
        if not parts:base=col
        o['frustum_layer']=name;o['description']=layer['caption'];o.data.calc_loop_triangles();vs=[o.matrix_world@v.co for v in o.data.vertices];vertices.extend(vs)
        for tri in o.data.loop_triangles:
            for idx in tri.vertices:
                v=vs[idx];assert max(map(abs,v))<65.53,'Scene exceeds compact mesh range (+/-65.53 m)';raw.extend(struct.pack('<hhh',*[round(k*500) for k in v]))
            raw.extend(rgb)
        parts.append(dict(n=attr.get('name',name)[:80],p=list(o.location),d=list(o.dimensions),r=[math.degrees(x) for x in o.rotation_euler],tag=''))
    if layer.get('proxy')=='bounds' or len(parts)>32:
        lo=[min(v[i] for v in vertices) for i in range(3)];hi=[max(v[i] for v in vertices) for i in range(3)];parts=[dict(n=name,p=[(a+b)/2 for a,b in zip(lo,hi)],d=[b-a for a,b in zip(lo,hi)],r=[0,0,0],tag='')]
    role=layer.get('role','support');assert role in ['lead','support','detail']
    art=dict(role=role,tone=layer.get('tone',1),weight=layer.get('weight',{'lead':85,'support':32,'detail':12}[role]),edge='sharp' if role=='lead' else 'soft',detail='hint' if role=='detail' else 'broad',cluster='',palette=[])
    layers.append(dict(n=name,col=base,caption=layer['caption'],parts=parts,type='object',visible=True,parent=-1,text='',showBox=layer.get('box',True),showSolid=layer.get('solid',True),art=art));meshes.append([name,base,parts,base64.b64encode(raw).decode()]);info.append([name,len(raw)//21,layer.get('bbox')])
assert layers
camera=dict(p=list(eye),mm=mm,lens='rect',pitch=math.degrees(b),yaw=math.degrees(a),roll=math.degrees(t),span=4,fov=104)
scene=dict(format='FrustumStudio/1',title=r['title'],width=w,height=h,cam=camera,summary=r['summary'],memory=None,layers=layers,design={'enabled':True})
bpy.ops.object.light_add(type='SUN',location=(0,0,6));bpy.context.object.data.energy=2;bpy.context.object.rotation_euler=(.54,-.38,-.35)
sc.render.engine='CYCLES';sc.cycles.samples=4
bpy.ops.wm.save_as_mainfile(filepath=str(dest/'source.blend'),check_existing=False)
(dest/'built.json').write_text(json.dumps(dict(scene=scene,meshes=meshes),ensure_ascii=False,allow_nan=False),encoding='utf8')
print('BLENDER_BUILD',iw,ih,info)

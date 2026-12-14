"""Read a trusted scene in Blender background mode. No rendering, scripts or inference."""
import bpy, sys, math, json, base64, re
import numpy as np
from mathutils import Vector
from pathlib import Path
from math import sin,cos,atan2,asin,degrees,radians
src,out,mode,quality=sys.argv[sys.argv.index('--')+1:]
budget={'light':40000,'normal':120000,'fine':260000}[quality]
if 'FINISHED' not in bpy.ops.wm.open_mainfile(filepath=src,load_ui=False,use_scripts=False):
    raise ValueError('OPEN')
s=bpy.context.scene
g=bpy.context.evaluated_depsgraph_get()
warnings=[]
def clean(t):
    return re.sub(r'[^\w .()\-]+','_',t,flags=re.UNICODE).strip()[:36] or 'Object'
def rgb(m):
    col=(.44,.49,.55)
    if m:
        col=m.diffuse_color[:3]
        if m.use_nodes and m.node_tree:
            node=next((a for a in m.node_tree.nodes if a.type=='BSDF_PRINCIPLED'),None)
            if node: col=node.inputs['Base Color'].default_value[:3]
    return [int(round(255*(12.92*x if x<=.0031308 else 1.055*x**(1/2.4)-.055))) for x in (min(1,max(0,float(a))) for a in col)]
def hexcol(a):return '#'+bytes(map(int,a)).hex()
# Cluster vertices in world space and keep a representative of each non-degenerate face.
def simplify(x,tri,mat,limit):
    if len(tri)<=limit:return x,tri,mat
    lo=x.min(0); unit=(x-lo)/max(1e-12,float(np.ptp(x,axis=0).max()))
    best=None
    for level in (256,150,90,55,32,20,12,8,5,3,2,1):
        grid=np.rint(unit*level).astype(np.int64)
        keys=grid[:,0]*1000000+grid[:,1]*1000+grid[:,2]
        _,inv=np.unique(keys,return_inverse=True);inv=inv.reshape(-1)
        faces=inv[tri]; keep=np.flatnonzero((faces[:,0]!=faces[:,1])&(faces[:,1]!=faces[:,2])&(faces[:,0]!=faces[:,2]))
        if not len(keep):continue
        if len(keep)>limit*4 and level>2: continue
        f=np.sort(faces[keep],axis=1).astype(np.int64); k=int(inv.max())+1
        _,idx=np.unique((f[:,0]*k+f[:,1])*k+f[:,2],return_index=True)
        keep=keep[idx]; best=(inv,keep,faces)
        if len(keep)<=limit:break
    if best is None:
        ids=np.linspace(0,len(tri)-1,limit,dtype=int);return x,tri[ids],mat[ids]
    inv,keep,faces=best
    if len(keep)>limit:keep=keep[np.linspace(0,len(keep)-1,limit,dtype=int)]
    count=np.bincount(inv)
    pts=np.column_stack([np.bincount(inv,weights=x[:,i])/count for i in range(3)])
    return pts,faces[keep],mat[keep]
objects=[];total=0;skipped=0
for inst in g.object_instances:
    ob=inst.object
    if ob.type not in {'MESH','CURVE','FONT','SURFACE','META'} or not inst.show_self or (not inst.is_instance and not ob.original.visible_get()): continue
    matrix=np.array(inst.matrix_world,dtype=np.float64)
    mesh=None
    try:
        mesh=ob.to_mesh()
        if not mesh or not len(mesh.polygons):skipped+=1;continue
        mesh.calc_loop_triangles(); n=len(mesh.loop_triangles)
        if n==0:skipped+=1;continue
        if n>4500000 or total+n>18000000 or len(objects)>=12000:raise RuntimeError('FS_LIMIT')
        pts=np.empty(len(mesh.vertices)*3,dtype=np.float32);mesh.vertices.foreach_get('co',pts)
        pts=pts.reshape(-1,3)@matrix[:3,:3].T+matrix[:3,3]
        if not np.isfinite(pts).all():skipped+=1;continue
        tri=np.empty(n*3,dtype=np.int32);mesh.loop_triangles.foreach_get('vertices',tri);tri=tri.reshape(-1,3)
        mats=np.empty(n,dtype=np.int32);mesh.loop_triangles.foreach_get('material_index',mats)
        colors=np.array([rgb(a.material) for a in ob.material_slots] or [rgb(None)],dtype=np.uint8)
        lo=pts.min(0);hi=pts.max(0);total+=n
        if n>budget:pts,tri,mats=simplify(pts,tri,mats,budget)
        objects.append((clean(ob.name),pts[tri],colors[np.clip(mats,0,len(colors)-1)],lo,hi))
    finally:
        if mesh is not None:ob.to_mesh_clear()
if not objects: raise ValueError('FS_EMPTY')
lo=np.min([o[3] for o in objects],axis=0);hi=np.max([o[4] for o in objects],axis=0);mid=(hi+lo)/2
size=max(1e-8,float((hi-lo).max()));scale=90/size if size>110 else 10/size if size<.5 else 1.
if scale!=1:warnings.append('已等比例缩放场景')
if skipped:warnings.append('跳过空对象 '+str(skipped))
if any(lib.is_missing for lib in bpy.data.libraries):warnings.append('有外链库缺失，请在 Blender 中打包资源')
if bpy.app.version[:2]<bpy.data.version[:2]:warnings.append('源文件比内置 Blender 新，建议另存兼容版本')
render=s.render; aspect=(render.resolution_x*render.pixel_aspect_x)/(render.resolution_y*render.pixel_aspect_y)
aspect=min(8,max(.125,aspect));long=1280 if quality=='light' else 1536
W,H=(long,max(256,round(long/aspect/16)*16)) if aspect>=1 else (max(256,round(long*aspect/16)*16),long)
ratio=W/H
# Stable spatial grouping for dense files. Keep all triangles within the project limits.
if len(objects)>100:
    objects.sort(key=lambda t:tuple(np.round(((t[3]+t[4])/2-lo)/size*12).astype(int)))
    warnings.append('超过 100 个对象，已按空间邻近分组')
groups=np.array_split(np.arange(len(objects)),min(100,len(objects)))
weights=[sum(len(objects[i][1]) for i in ids) for ids in groups];sumw=sum(weights)
layers=[];rows=[];used=set();actual=0
for gi,ids in enumerate(groups):
    xx=np.concatenate([objects[i][1] for i in ids]);cc=np.concatenate([objects[i][2] for i in ids]);n=len(xx)
    limit=int((budget-12*len(groups))*n/sumw)+12 if sumw>budget else n
    if n>limit:
        pts,tr,cc=simplify(xx.reshape(-1,3),np.arange(n*3).reshape(-1,3),cc,limit);xx=pts[tr]
    xx=(xx-mid)*scale
    verts=np.rint(xx*500)
    if np.max(np.abs(verts))>32767: raise ValueError('FS_LIMIT')
    raw=np.empty((len(xx),21),dtype=np.uint8);raw[:,:18]=np.ascontiguousarray(verts,dtype='<i2').reshape(-1,9).view(np.uint8);raw[:,18:]=cc
    actual+=len(xx)
    left=(np.min([objects[i][3] for i in ids],axis=0)-mid)*scale;right=(np.max([objects[i][4] for i in ids],axis=0)-mid)*scale
    name=objects[ids[0]][0] if len(ids)==1 else 'Group %03d - '%(gi+1)+objects[ids[0]][0]
    while name in used:name=name[:42]+'_'+str(gi+1)+'_'+str(len(used));gi+=1
    used.add(name);col=hexcol(np.mean(cc,axis=0).round());parts=[dict(n=name,p=((left+right)/2).tolist(),d=np.maximum(.004,right-left).tolist(),r=[0,0,0],tag='')]
    layers.append(dict(n=name,col=col,parts=parts,caption=name,type='object',parent=-1,visible=True,text=''))
    rows.append([name,col,parts,base64.b64encode(raw.tobytes()).decode('ascii')])
if actual<total:warnings.append('已轻量化')
def fit():
    # Fit a bounding sphere in the smaller dimension of the perspective frame.
    a,b=radians(32),radians(-24);rad=max(.05,float(np.linalg.norm(hi-lo)*scale/2));distance=rad*math.sqrt(1+(2*max(1,ratio))**2)*1.08
    v=np.array([sin(a)*cos(b),cos(a)*cos(b),sin(b)])
    return dict(p=(-distance*v).tolist(),yaw=32,pitch=-24,roll=0,lens='rect',mm=36,fov=60,span=6)
cam=fit();source='自动取景'
if mode=='camera' and s.camera:
    c=s.camera.evaluated_get(g);data=c.data;mw=c.matrix_world;q=mw.to_quaternion();v=q@Vector((0,0,-1));r=q@Vector((1,0,0))
    a=atan2(v.x,v.y);b=asin(max(-1,min(1,v.z)));t=atan2(r.dot(Vector((-sin(a)*sin(b),-cos(a)*sin(b),cos(b)))),r.dot(Vector((cos(a),-sin(a),0))))
    p=(np.array(mw.translation)-mid)*scale;frame=data.view_frame(scene=s);width=max(x.x for x in frame)-min(x.x for x in frame)
    ortho=data.type=='ORTHO';mm=36 if ortho else 36*abs(frame[0].z)/max(width,1e-8);span=width*scale if ortho else 6
    if data.type not in {'PERSP','ORTHO'} or max(abs(p))>999 or not 10<=mm<=155 or not .5<=span<=30 or abs(data.shift_x)+abs(data.shift_y)>.00001:
        warnings.append('原镜头超出支持范围或含移轴，改用自动取景')
    else:
        if abs(degrees(b))>89:warnings.append('垂直俯仰限制至 89°')
        cam=dict(p=p.tolist(),yaw=degrees(a),pitch=min(89,max(-89,degrees(b))),roll=degrees(t),lens='ortho' if ortho else 'rect',mm=mm,span=span,fov=60);source='原相机 · '+clean(c.name)
elif mode=='camera':warnings.append('无活动相机')
scene=dict(format='FrustumStudio/1',title=clean(s.name),width=W,height=H,cam=cam,memory=fit(),summary='Scene from Blender. Preserve the composition and relative positions.',layers=layers)
report=dict(objects=len(objects),layers=len(rows),before=total,after=actual,camera=source,scale=scale,center=mid.tolist(),warnings=warnings,frame=s.frame_current)
Path(out).write_text(json.dumps(dict(format='FrustumProject/1',active=0,scenes=[dict(scene=scene,meshes=rows)],blendReport=report),ensure_ascii=False,allow_nan=False,separators=(',',':')),encoding='utf8')

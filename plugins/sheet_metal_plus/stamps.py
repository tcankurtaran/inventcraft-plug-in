"""Use a verified 2017 coupon as a local, rigid punch. No COM on document load."""
from base64 import b64decode,b64encode
from pathlib import Path
import json,math
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.gp import gp_Ax3,gp_Trsf
from inventcraft.core import kernel as k,features as F
from inventcraft.core.printfeatures import _plane_axes,_sketch_points
from .geometry import precise_volume,validate


def label(row):
    dims=[key.split(':')[-1]+'='+str(round(v['value']*10,5))
          for key,v in row['inputs'].items() if v['unit']=='mm']
    return f"{row['file']}  ·  {row['t']:g} mm  " + '  '.join(dims)


def library(folder):
    path=Path(folder)/'punches.json'
    return json.loads(path.read_text('utf8')) if path.is_file() else []


def encode(shape):
    return b64encode(F.brep_bytes(shape)).decode('ascii')


def decode(geometry):
    if not isinstance(geometry,str) or len(geometry)>4000000:
        raise ValueError('Zımba kaydı geçersiz.')
    return validate(F.read_brep_bytes(b64decode(geometry,validate=True)),None)


def place(body,row,points,x,n,angle,t):
    if not math.isclose(row['t'],t,abs_tol=1e-6):
        raise ValueError('Katalogdan mevcut kalınlık için üretilmiş zımbayı seçin.')
    operations=[]
    for op in ('cut','join'):
        if row.get(op):
            part=decode(row[op])
            operations.append((op,part,precise_volume(part)))
    if not operations:
        raise ValueError('Zımba geometrisi eksik.')
    volume=precise_volume(body)
    for pt in points:
        frame=gp_Ax3(k.pnt(pt),k.direction(n),k.direction(x))
        pose=gp_Trsf()
        pose.SetTransformation(frame)
        for op,part,vol in operations:
            shape=BRepBuilderAPI_Transform(part,pose.Inverted(),True).Shape()
            if angle:
                shape=k.rotate(shape,pt,n,angle)
            body=k.boolean(body,shape,op)
            volume+=vol*(1 if op=='join' else -1)
            if abs(precise_volume(body)-volume)>max(.0003,vol*.00001):
                raise ValueError('Zımba sac sınırını aşıyor, yönü ters veya başka bir unsurla kesişiyor.')
        validate(body)
    return body


def bind(item,source):
    """Record the side of an attached sketch separately from OCC surface orientation."""
    item.anchors.pop('skin',None)
    if getattr(source,'face_ref',None) and item.settings.get('adapt') and item.settings['recipe'].get('join'):
        x,_,n=_plane_axes(source.sketch.plane,item.settings['flip'])
        item.anchors['skin']={'normal':list(map(float,n)),'x':list(map(float,x))}


def follow(item,body,points,x,n,t):
    from .geometry import plane,add,sub,mul,dot
    skin=item.anchors.get('skin')
    if not skin:
        return points
    if dot(skin['x'],x)<.999999 or dot(skin['normal'],n)<.999999:
        raise ValueError('Zımba yüzünün eksen yönü değişti. Yüzü ve eskizi denetleyin.')
    # InventCraft 0.6.7 may follow the stationary back face on a gauge jump.
    # Correct only a proven opposite skin exactly one gauge away. No nearest-face search.
    planes=[(k.face_normal(f),k.shape_centre(f),f) for f in k.faces(body) if plane(f)]
    def surface(pt,sign):
        return any(dot(normal,n)*sign>.999999 and abs(dot(sub(c,pt),n))<1.e-6
                   and k.distance_to_point(f,pt)<1.e-6 for normal,c,f in planes)
    out=[]
    for point in points:
        if surface(point,1):
            out.append(point)
        elif surface(point,-1) and surface(add(point,mul(n,t)),1):
            out.append(add(point,mul(n,t)))
        else:
            raise ValueError('Zımba merkezi doğrulanmış bir sac yüzünde olmalı.')
    return out


def apply(ctx,item,t,size):
    from .tools import resized
    from .geometry import sub,mul
    ctx.require_shape(item.name)
    p=item.settings
    _,plane,points=_sketch_points(ctx,item.sources[0],item.name)
    x,_,n=_plane_axes(plane,p['flip'])
    row=resized(p,size,t)
    points=follow(item,ctx.shape,points,x,n,t)
    if p.get('across_bends'):
        from .cross_stamp import crossed
        return crossed(ctx,item,row,t,points,x,n,size('angle',True),ctx.sketches[item.sources[0]])
    groups={}
    for centre in points:
        indices=[i for i,b in enumerate(ctx.live) if k.point_inside(b.shape,sub(centre,mul(n,t/2)))]
        if len(indices)!=1:
            raise ValueError('Zımba yönü veya merkez konumu tek bir gövdeyi belirlemiyor.')
        groups.setdefault(indices[0],[]).append(centre)
    for i,pts in groups.items():
        owner=ctx.live[i]
        owner.shape=place(owner.shape,row,pts,x,n,size('angle',True),t)
        owner.tags=None

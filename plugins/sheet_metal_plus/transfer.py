"""Reapply local blank edits to an exact folded source in imported documents.

The snapshots belong to the rebuild cache. A changed upstream model rebuilds
both. There are no source file paths or external loaders in this operation.
"""
from base64 import b64encode,b64decode
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from inventcraft.core import kernel as k,features as F,warp
from .geometry import precise_volume,validate,dot,mul
from OCP.gp import gp_Trsf
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common


def encode(s):
    return b64encode(F.brep_bytes(s)).decode('ascii')


def zone(face,tr,hinge=None):
    inverse=tr.Inverted()
    return dict(face=encode(face),box=k.exact_bounding_box(face),hinge=hinge,
                inverse=[inverse.Value(i,j) for i in range(1,4) for j in range(1,5)])


def source(folded,opened,panels,patches,n,t):
    from inventcraft.core.sheet import through_face
    zones=[zone(strip,tr,hinge) for strip,tr,hinge in patches]
    for face,tr in panels:
        whole,_=through_face(folded,face)
        zones.append(zone(BRepBuilderAPI_Transform(whole,tr,True).Shape(),tr))
    return dict(folded=encode(folded),opened=encode(opened),zones=zones,n=n,t=t)


def minus(left,right):
    op=BRepAlgoAPI_Cut(left,right)
    if not op.IsDone():
        raise ValueError('Açınım farkı hesaplanamadı.')
    return [p for p in k.solids(op.Shape()) if precise_volume(p)>1.e-6]


def map_change(s,lines):
    # Transport each portion through the one web or bend on which it lies.
    # This also handles parallel but discontinuous tongues on opposite sides.
    ref=lines[0]['reference']
    box=k.exact_bounding_box(s)
    n,t=ref['n'],ref['t']
    mapped=[]
    total=0
    for region in ref['zones']:
        bounds=region['box']
        if any(box[i]>bounds[i+3]+t or box[i+3]<bounds[i]-t for i in range(3)):
            continue
        face=F.read_brep_bytes(b64decode(region['face'],validate=True))
        n=region.get('n',ref['n'])
        mask=k.extrude(k.translate(face,mul(n,.1*t)),n,-1.2*t)
        op=BRepAlgoAPI_Common(s,mask)
        if not op.IsDone():
            raise ValueError('Kesim bölgesi ayrılamadı.')
        tr=gp_Trsf()
        tr.SetValues(*region['inverse'])
        for part in k.solids(op.Shape()):
            vol=precise_volume(part)
            if vol<1.e-7:
                continue
            total+=vol
            m=region['hinge']
            if m:
                bend=warp.Bend(m['start'],m['along'],m['toward'],m['up'],m['radius'],m['radians'])
                part=warp.carry(part,bend)[0]
            mapped.append(BRepBuilderAPI_Transform(part,tr,True).Shape())
    if not mapped or abs(precise_volume(s)-total)>max(.0001,total*1.e-6):
        raise ValueError('Kesim tekil sac bölgelerine ayrılamadı.')
    return validate(k.unify_h(k.fuse_all(mapped))[0])


def refold(shape,lines):
    reference=lines[0]['reference']
    folded=validate(F.read_brep_bytes(b64decode(reference['folded'],validate=True)))
    if encode(shape)==reference['opened']:
        return folded
    opened=validate(F.read_brep_bytes(b64decode(reference['opened'],validate=True)))
    removed=minus(opened,shape)
    loss=precise_volume(opened)-precise_volume(shape)
    if abs(loss-sum(precise_volume(p) for p in removed))>max(.0001,abs(loss)*1.e-6):
        raise ValueError('İçe aktarılan açınıma malzeme eklenemez. Yalnız kesim yapın.')
    for piece in removed:
        tool=map_change(piece,lines)
        before=folded
        folded=validate(k.boolean(before,tool,'cut'))
        expected=precise_volume(tool)
        error=abs(precise_volume(before)-precise_volume(folded)-expected)
        tol=max(.001,expected*1.e-5)
        if error>tol:
            # Subtracting two integrals on a large BRep loses precision.
            # Independently isolate the change and require the same location,
            # shape and volume as the mapped tool, with no added material.
            removed=minus(before,folded)
            if not removed or minus(folded,before):
                raise ValueError('Kesim gövdenin başka bir bölgesini değiştirdi.')
            delta=k.compound(removed)
            residual=sum(precise_volume(q) for q in minus(delta,tool)+minus(tool,delta))
            if residual>tol or abs(precise_volume(delta)-expected)>tol:
                raise ValueError(f'Kesim dönüşündeki hacim farkı {error:g} mm³. Model korunuyor.')
    return folded

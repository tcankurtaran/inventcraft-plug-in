"""Create normal-sided cuts from a projection or from the selected sheet skin."""
from OCP.TopAbs import TopAbs_WIRE
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from inventcraft.core import kernel as k,features as F
from .geometry import (add,sub,mul,dot,cross,unit,length,plane,straight,panel,
                       validate,precise_volume)


def inside_faces(face,tool):
    hit=BRepAlgoAPI_Common(face,tool)
    if not hit.IsDone():
        raise ValueError('Profil yüze izdüşürülemedi.')
    return k.faces(hit.Shape())


def skin(face,t):
    if plane(face):
        return k.extrude(face,mul(k.face_normal(face),-1),t)
    return k.thicken_face(face,-t)


def point_slot(face,sketch,t,gap,side):
    if not plane(face):
        raise ValueError('Noktalı yarık için düz bir yüz seçin.')
    n=k.face_normal(face)
    points=[sketch.plane.to_3d(p.x,p.y) for p in sketch.points.values()]
    if len(points) not in (1,2):
        raise ValueError('Yalnız bir veya iki noktalı eskiz seçin.')
    edges=k.edges(face)
    chosen=[]
    for p in points:
        choices=[e for e in edges if k.distance_to_point(e,p)<1e-5 and straight(e)]
        if not choices:
            raise ValueError('Her noktayı seçilen yüzün düz sınır kenarına koyun.')
        chosen.append(max(choices,key=lambda e:length(sub(*k.edge_ends(e)))))
    a=points[0]
    box=k.exact_bounding_box(face)
    reach=length(sub(box[3:],box[:3]))+gap
    if len(points)==1:
        along=unit(cross(n,sub(*k.edge_ends(chosen[0]))))
        if k.distance_to_point(face,add(a,mul(along,1e-4)))>1e-6:
            along=mul(along,-1)
    else:
        if chosen[0].IsSame(chosen[1]):
            raise ValueError('Aynı kenardaki iki nokta yarık belirleyemez.')
        along=unit(sub(points[1],a))
    across=unit(cross(n,along))
    left={'Orta':-.5,'Sol':0,'Sağ':-1}[side]*gap
    def at(u,v):
        return add(add(a,mul(along,u)),mul(across,v))
    outline=panel([at(-reach,left),at(reach,left),at(reach,left+gap),at(-reach,left+gap)])
    block=k.extrude(k.translate(outline,mul(n,-t)),n,2*t)
    patches=inside_faces(face,block)
    if len(patches)!=1 or len(k.explore(patches[0],TopAbs_WIRE))!=1:
        raise ValueError('Yarık bir deliği veya kesintiyi geçemez.')
    return skin(patches[0],t)


def projected(faces,sketch,depth):
    profiles=k.sketch_faces(sketch)
    if not profiles:
        raise ValueError('En az bir kapalı profil çizin.')
    direction=sketch.plane.normal
    tools=[]
    for f in faces:
        bounds=k.exact_bounding_box(f)
        reach=max(length(sub(c,sketch.plane.origin)) for c in (bounds[:3],bounds[3:]))
        reach+=length(sub(bounds[:3],bounds[3:]))+1
        pieces=[]
        for profile in profiles:
            prism=k.extrude(k.translate(profile,mul(direction,-reach)),direction,2*reach)
            pieces.extend(skin(piece,depth) for piece in inside_faces(f,prism))
        if not pieces:
            raise ValueError('İzdüşüm seçili yüzlerden birine ulaşmıyor.')
        tools.extend(pieces)
    tool=tools[0]
    for piece in tools[1:]:
        tool=k.boolean(tool,piece,'join')
    return tool


def apply(ctx,item,t,picked,size):
    body=ctx.require_shape(item.name)
    if not picked or (item.kind!='normal_cut' and len(picked)!=1):
        raise ValueError('Uygun bir sac yüzü seçin.')
    p=item.settings
    if item.kind=='rip_face':
        tool=skin(picked[0],t)
    elif item.kind=='rip_point':
        tool=point_slot(picked[0],ctx.sketches[item.sources[0]],t,size('gap'),p['side'])
    else:
        depth=t if p['mode']=='Kalınlık' else size('depth')
        if depth>t+1e-7:
            raise ValueError('Derinlik sac kalınlığını aşamaz.')
        tool=projected(picked,ctx.sketches[item.sources[0]],depth)
    validate(tool,None)
    before=precise_volume(body)
    ctx.apply(tool,F.CUT,item.id,targets=item.solids)
    validate(ctx.shape,None)
    volume=precise_volume(tool)
    if abs(before-precise_volume(ctx.shape)-volume)>max(.0001,volume*1e-5):
        raise ValueError('Kesim sac kalınlığının dışına taştı. Yüzü ve yönü kontrol edin.')

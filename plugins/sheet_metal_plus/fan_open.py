"""Unfold and refold a chain of oblique press-brake bends."""
from inventcraft.core import kernel as k,surfaces,sheetmetal as sm
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from .geometry import plane,validate,dot,sub,precise_volume
from .forming import world_frame,transform,bend_graph,axis,same_axis,xyz,GeomAbs_Cylinder
from . import transfer


def moved(face,tr):
    return BRepBuilderAPI_Transform(face,tr,True).Shape()


def open_selected(body,base,t,factor,selected,table=None):
    _,n=world_frame(base)
    panels,layout=[],[]
    moves=bend_graph(body,base,n,t,factor,selected,panels,table,layout=layout)
    sheets=[moved(face,tr) for face,tr in panels]
    for curved,tr,strip,m in layout:
        sheets.append(strip if m['selected'] else moved(curved,tr))
    layer=surfaces.stitch(sheets,1.e-6,False)
    layer=k.unify_h(layer)[0]
    result=validate(surfaces.thicken(layer,t,'in'))
    # Inclined shells can have planar end trims, so the sheet volume
    # alone is not a reliable measure of the material on the chosen skin.
    expected=sum(k.face_area(f)*t for f,tr in panels)
    for _,_,strip,m in layout:
        ratio=1. if m['selected'] else (m['info']['radius']+.5*t)/m['radius']
        expected+=k.face_area(strip)*t*ratio
    if (abs(precise_volume(result)-expected)>max(.01,expected*2.e-5)
            or abs(precise_volume(body)-expected)>.03*expected):
        raise ValueError('Panel açılırken malzeme kaybı saptandı.')
    if not moves:
        raise ValueError('Geçişte açık büküm kalmadı.')
    from inventcraft.core.sheet import through_face
    regions=[]
    active=[]
    for f,tr in panels:
        whole,blind=through_face(body,f)
        if blind:
            raise ValueError('Kör cep içeren panel açılamaz.')
        patch=moved(whole,tr)
        regions.append(dict(transfer.zone(patch,tr),n=k.face_normal(patch)))
    for curved,tr,strip,m in layout:
        if m['selected']:
            normal=m['up'] if m['info']['toward']=='front' else tuple(-x for x in m['up'])
            regions.append(dict(transfer.zone(strip,tr,dict(m)),n=normal))
            a=axis(curved)
            active.append(dict(m,pivot=xyz(a.Location()),axis=xyz(a.Direction())))
    if not active:
        raise ValueError('Geçişte büküm seçilmedi.')
    active[0]['reference']=dict(folded=transfer.encode(body),opened=transfer.encode(result),
                                n=n,t=t,zones=regions,seat=k.shape_centre(base),
                                webs=True,factor=factor,table=table)
    return result,active


def partial(shape,lines,ids):
    from OCP.gp import gp_Ax1,gp_Pnt,gp_Dir
    ref=lines[0]['reference']
    if not ids.issubset({m['id'] for m in lines}):
        raise ValueError('Seçilen geçiş bükümü açık değil.')
    body=transfer.refold(shape,lines)
    anchor=[f for f in k.faces(body) if plane(f) and dot(k.face_normal(f),ref['n'])>1-1.e-10
            and abs(dot(sub(k.shape_centre(f),ref['seat']),ref['n']))<1.e-6]
    if not anchor:
        raise ValueError('Sabit panel kesimden sonra bulunamadı.')
    base=min(anchor,key=lambda f:k.distance_to_point(f,ref['seat']))
    remaining=[m for m in lines if m['id'] not in ids]
    def original(m):
        return gp_Ax1(gp_Pnt(*m['pivot']),gp_Dir(*m['axis']))
    cylinders=[f for f in k.faces(body) if sm._kind(f)==GeomAbs_Cylinder]
    selected=[]
    for m in remaining:
        matches=[f for f in cylinders if same_axis(axis(f),original(m))]
        if not matches:
            raise ValueError('Geçiş bükümü artık modelde yok.')
        selected.append(matches[0])
    result,opened=open_selected(body,base,ref['t'],ref['factor'],selected,ref['table'])
    for m in opened:
        m['id']=next(q['id'] for q in remaining if same_axis(original(m),original(q)))
    return result,opened

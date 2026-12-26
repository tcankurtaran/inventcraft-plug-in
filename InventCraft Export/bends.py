"""Recreate edge bends with the host's editable sheet-metal features."""
import math
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Cylinder
from inventcraft.core import kernel
from inventcraft.core.features import FlangeFeature, SketchFeature, ExtrudeFeature
from inventcraft.core.sketch import Sketch, SketchPlane
from inventcraft.core.naming import RefSet
from inventcraft_plugin_ipt_bridge.ipt_history import box


def relief(cut, z, t, name, ends=None):
    """An end relief removes the adjacent cylindrical strips up to the bend line."""
    sk = Sketch(SketchPlane((0,0,z)), name)
    for face in kernel.faces(cut):
        surface = BRepAdaptor_Surface(face)
        if surface.GetType()!=GeomAbs_Cylinder:
            continue
        c = surface.Cylinder()
        if abs(c.Axis().Direction().Z())<.999999:
            continue
        # Each corner has two concentric walls. Use just the outer one.
        low,high = surface.FirstUParameter(),surface.LastUParameter()
        r = c.Radius()
        if r<=t+1e-6:
            continue
        origin = np.array(c.Location().Coord()[:2])
        angles = np.linspace(low,high,10)
        dirs = [(np.array(surface.Value(u,0).Coord()[:2])-origin)/r for u in angles]
        if ends is not None and not any(min(math.dist(origin+rr*direction,pt[:2]) for rr in (r,r-t))<1e-5
                                         for direction in (dirs[0],dirs[-1]) for pt in ends):
            continue
        points = [origin+a*(r+.04) for a in dirs]+[origin+a*(r-t-.04) for a in reversed(dirs)]
        for a,b in zip(points,points[1:]+points[:1]):
            sk.add_line(tuple(a),tuple(b))
    return sk


def add(d,f):
    d.add_feature(f)
    report = d.rebuild()
    if not report.ok or report.warnings:
        raise ValueError(f.name, report.errors,report.warnings)
    return f


def form(d,row,cut,t,height,radius,angle,sign=1, gap='0'):
    name = row['name'] if sign==1 else row['name']+' (ayna)'
    z = row['edges'][0][0][2]*sign
    sk = relief(cut,z,t,name+' rahatlatma')
    if sk.entities:
        profile = add(d,SketchFeature(name=sk.name, sketch=sk))
        add(d,ExtrudeFeature(name=name+' kesim',sketch_id=profile.id,operation='cut',
                             distance=f'({radius}+Thickness)*tan({angle}/2)',reversed=z>0))
    if not d.rebuild().ok:
        raise ValueError('Cannot locate bend on failed body')
    edges = []
    for a,b in row['edges']:
        values = [min(p) for p in zip(a,b)]+[max(p) for p in zip(a,b)]
        values[2] = values[5] = z
        hit, = [e for e in kernel.edges(d.shape) if math.dist(box(e),values)<1e-4]
        edges.append(hit)
    refs = RefSet()
    refs.capture_from(d.shape,'edge',edges)
    return add(d,FlangeFeature(edges=refs,name=name,height=height,angle=angle,bend_radius=radius,
                              flipped=row['flipped'],position=row['position'],miter_gap=gap))

def upgrade(d,record,meta):
    from editable import unpack
    from inventcraft.core.features import MirrorFeature
    attrs = {f['Name']:f for f in meta['Features']}
    params = {p['Name']:p for p in meta['Parameters']}
    rows = {f['name']:f for f in record['features']}
    mapped = {}
    saved = {}
    skip = set()
    chain = list(d.features)
    for i,f in enumerate(chain):
        if f.type_name!='ipt_solid_tool' or f.operation!='cut' or f.source_kind!='flange':
            continue
        if not f.name.endswith(' kesim'):
            continue
        name = f.name.removesuffix(' kesim')
        row = rows[name]
        if len(row['edges'])!=1 or row['position']!='inside':
            continue
        spec = attrs[name]
        radius,angle = spec['bendParameter'],spec['angleParameter']
        pr,pa = params[radius],params[angle]
        d.params.add('IC_'+radius,pr['Expression'].replace(',','.'),comment=radius)
        d.params.add('IC_'+angle,pa['Expression'].replace(',','.'),unit='deg',comment=angle)
        block = chain[i:i+4]
        if block[-1].name!=name:
            raise ValueError('Unexpected bend chain')
        mapped[f.id] = (row,unpack(f.payload),record['thickness'],'IC_'+spec['heightParameter'],
                        'IC_'+radius,'IC_'+angle)
        saved[f.id] = [part.id for part in block]
        skip.update(saved[f.id][1:])
    if not mapped:
        return []
    d.features = chain[:min(i for i,f in enumerate(chain) if f.type_name=="ipt_solid_tool")]
    prefix = len(d.features)
    for row,cut,t,height,radius,angle in mapped.values():
        a,b = row['edges'][0]
        depth = f'({radius}+Thickness)*tan({angle}/2)'
        for other in chain:
            if (other.type_name!='ipt_solid_tool' or other.operation!='cut'
                    or other.source_kind!='flange' or other.id in mapped):
                continue
            # Shared corner clearances follow the deeper of the two setbacks.
            for sign in (1,-1):
                label = row['name']+' kesişim '+str(sign)
                sk = relief(unpack(other.payload),a[2]*sign,t,label,(a,b))
                if not sk.entities:
                    continue
                sf = add(d,SketchFeature(name=label,sketch=sk))
                add(d,ExtrudeFeature(name=label+' kesim',sketch_id=sf.id,operation='cut',
                                     reversed=a[2]*sign>0,distance=f'max(BendRadius+Thickness,{depth})'))
        # A punch dimensioned from the end of the flat wall follows the setback.
        for item in record['features']:
            if item['kind']!='punch' or len(item['centres'])!=1:
                continue
            center = item['centres'][0]
            gap = abs(a[2])-abs(center[2])-record['radius']-t
            if not any(p['Type']=='50348544' and p['Units']=='mm' and
                       abs(float(p['Value'])*10-gap)<1e-6 for p in params.values()):
                continue
            if np.linalg.norm(np.cross(np.subtract(b[:2],a[:2]),np.subtract(center[:2],a[:2])))>1e-4:
                continue
            sketch = next(f.sketch for f in chain if f.name==item['sketch'])
            zaxis = sketch.plane.xdir[2]
            if abs(zaxis)<.999999:
                continue
            point, = [p for p in sketch.points.values() if
                      math.dist(sketch.plane.to_3d(*p.as_tuple()),center)<1e-4]
            direction = math.copysign(1,zaxis*center[2])
            sketch.add_constraint('distance_x',points=[sketch.ensure_origin_point(),point.id],
                expression=f'{point.x} - ({direction})*({depth} - {record["radius"]+t})')
    for f in chain[prefix:]:
        if f.id in skip:
            continue
        if f.id in mapped:
            form(d,*mapped[f.id])
            continue
        if isinstance(f,MirrorFeature) and any(i in mapped for i in f.parents):
            if f.plane!='XY':
                raise ValueError('Unsupported mirror plane')
            repeats = [i for i in f.parents if i in mapped]
            f.parents = [p for p in f.parents if not any(p in saved[i] for i in repeats)]
            if f.parents:
                d.features.append(f)
            for i in repeats:
                form(d,*mapped[i],sign=-1)
            continue
        d.features.append(f)
    report = d.rebuild()
    if not report.ok or report.warnings:
        raise ValueError(report.errors,report.warnings)
    return [args[0]['name'] for args in mapped.values()]

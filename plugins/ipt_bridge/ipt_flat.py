"""Verify the regenerated flat solid and bend lines independently of STEP orientation."""
import math
from .progress067 import output as terminal_output
import json
import os
import sys
from pathlib import Path
if __package__:
    from .ipt_history import compare, box, volume
else:
    from ipt_history import compare, box, volume


def directions(shape):
    from inventcraft.core import kernel
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    runs=[]
    for edge in kernel.edges(shape):
        c=BRepAdaptor_Curve(edge)
        if c.GetType()!=GeomAbs_Line:
            continue
        a,b=c.Value(c.FirstParameter()),c.Value(c.LastParameter())
        if abs(a.Z()-b.Z())<1e-6:
            runs.append((a.Distance(b), math.atan2(b.Y()-a.Y(),b.X()-a.X())))
    return sorted(runs,reverse=True)


def midpoint(bb):
    return [(x+y)/2 for x,y in zip(bb[:3],bb[3:])]


def bend_match(flat,truth,transform):
    from OCP.gp import gp_Pnt
    def xy(point):
        p=gp_Pnt(point[0],point[1],0).Transformed(transform)
        return p.X(),p.Y()
    targets=list(truth['bends'])
    # Inventor may return the same FlatBendResult twice on separated
    # collinear bends. Top-face edges are then the primary location source.
    actual=truth.get('edges',[])
    if len(actual)==len(targets) and len({tuple(sorted(map(tuple,t['line']))) for t in targets})<len(targets):
        revised=[]
        for a,b in actual:
            matches=[]
            for target in targets:
                u,v=target['line']
                if abs(math.dist(a,b)-math.dist(u,v))<1e-5:
                    ab=[p-q for p,q in zip(a,b)]
                    uv=[p-q for p,q in zip(u,v)]
                    if min(math.dist(ab,uv),math.dist(ab,[-x for x in uv]))<1e-5:
                        matches.append(target)
            if not matches or len({(round(x['angle'],5),round(x['radius'],5)) for x in matches})!=1:
                return False
            revised.append(dict(matches[0],line=[a,b]))
        targets=revised
    if len(flat.bends)!=len(targets):
        return False
    for i,(a,b,angle) in enumerate(flat.bends):
        p,q=xy(a),xy(b)
        for j,target in enumerate(targets):
            if abs(abs(angle)-abs(target['angle']))>1e-4 or abs(flat.bend_info[i]['radius']-target['radius'])>1e-4:
                continue
            u,v=[pt[:2] for pt in target['line']]
            if min(math.dist(p,u)+math.dist(q,v),math.dist(p,v)+math.dist(q,u))<.001:
                targets.pop(j)
                break
        else:
            return False
    return not targets


def verify(doc,source,record):
    from inventcraft.core import fileio,kernel,sheetmetal
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    flat=sheetmetal.flat_pattern(doc)
    row=dict(flat_verified=False, size=flat.extents(),bends=flat.bend_info,left_out=flat.left_out,
             lines=len(flat.bends), contour=False, bend_lines=False)
    if not (source/'flat.step').exists() or 'flat' not in record:
        return dict(row,flat_issue='No Inventor flat reference')
    truth=dict(record['flat'])
    if (source/'bends.json').exists():
        extra=json.loads((source/'bends.json').read_text(encoding='utf8'))
        if extra.get('sha256')==record['sha256']:
            truth['edges']=[x['line'] for x in extra['lines']]
            row['reference_edges']='Inventor.GetEdgesOfType'
    a,b=flat.solid,fileio.read_shape(str(source/'flat.step'))
    row.update(reference_size=truth['size'],reference_lines=len(truth['bends']))
    if a is None or not kernel.is_valid(a) or not kernel.is_valid(b):
        return dict(row,flat_issue='Invalid flat solid')
    row['volume_gap']=abs(volume(a)-volume(b))
    ref=box(b)
    centre=midpoint(ref)
    if row['volume_gap']>max(.002,volume(b)*1e-7):
        return row
    base=directions(a)
    other=directions(b)
    angles={0.,math.pi/2,math.pi,-math.pi/2}
    best=float('inf')
    signs=(-1,1) if box(a)[5]>.001 and ref[5]<.001 else (1,-1)
    for flip in (1,-1):
        candidates=set(angles)
        for length,alpha in base[:6]:
            for v,beta in other:
                if abs(length-v)<1e-4:
                    angle=beta-flip*alpha
                    candidates.update((angle,angle+math.pi))
        for phi in sorted(set(round(x%math.tau,12) for x in candidates)):
            c,s=math.cos(phi),math.sin(phi)
            if abs(c)<1e-10: c,s=0.,math.copysign(1.,s)
            if abs(s)<1e-10: c,s=math.copysign(1.,c),0.
            tr=gp_Trsf()
            vertical=signs[0]
            tr.SetValues(c,-s*flip,0,0,s,c*flip,0,0,0,0,vertical,0)
            rotated=BRepBuilderAPI_Transform(a,tr,True).Shape()
            cen=midpoint(box(rotated))
            x,y,z=[u-v for u,v in zip(centre,cen)]
            tr.SetValues(c,-s*flip,0,x,s,c*flip,0,y,0,0,vertical,z)
            aligned=BRepBuilderAPI_Transform(a,tr,True).Shape()
            db=math.dist(box(aligned),ref)
            if db>best+.0001:
                continue
            best=min(best,db)
            if db>.001 or row['volume_gap']>max(.002,volume(b)*1e-7):
                continue
            if not bend_match(flat,truth,tr):
                continue
            diff=compare(aligned,b)
            if (max(diff)>0.99*volume(b) and min(diff)<1e-5
                    and row['volume_gap']<1e-5 and db<1e-5):
                # An entire solid returned by one Boolean despite equal volumes
                # and containment in the other direction is inconsistent.
                # Repeat with both operands enlarged, retaining the same mm3 gate.
                from OCP.gp import gp_Pnt
                scale=gp_Trsf()
                scale.SetScale(gp_Pnt(*kernel.shape_centre(b)),2.)
                larger=[BRepBuilderAPI_Transform(v,scale,True).Shape() for v in (aligned,b)]
                diff=[d/8 for d in compare(*larger)]
                row['boolean_recheck_scale']=2
            if sum(diff)>1e-4:
                continue
            row.update(flat_delta=diff,contour=True,mirrored=flip==-1,
                       bend_lines=bend_match(flat,truth,tr))
            if row['bend_lines']:
                row['flat_verified']=not flat.left_out
                return row
    row['bounds_gap']=best
    return row


def check(source,folder,doc):
    record=json.loads((source/'history.json').read_text(encoding='utf8'))
    try:
        result=verify(doc,source,record)
    except Exception as exc:
        result=dict(flat_verified=False,flat_issue=str(exc))
    (folder/'flat.json').write_text(json.dumps(result,indent=2,default=str),encoding='utf8')
    terminal_output(folder.name,result.get('flat_verified'),result.get('flat_issue',''),result.get('volume_gap'),flush=True)


if __name__=='__main__':
    import tempfile
    sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['INVENTCRAFT_CONFIG_DIR']=tmp
        for path in sorted(Path(sys.argv[3]).glob('*/*.icpart')):
            check(Path(sys.argv[2])/path.stem,path.parent)

"""Regenerate the flat from live dimensions. Compare against a separate Inventor reference."""
import json
from pathlib import Path
from inventcraft.core import fileio,kernel,sheetmetal as sm
from inventcraft_plugin_ipt_bridge import ipt_flat
from inventcraft_plugin_ipt_bridge.ipt_history import box,compare,volume


def save(flat,out):
    if not kernel.is_valid(flat.solid) or len(kernel.solids(flat.solid))!=1:
        raise ValueError('Açınım katısı geçersiz')
    fileio.write_step(flat.solid,str(out.with_suffix('.step')))
    sm.flat_to_dxf(flat,str(out.with_suffix('.dxf')))


def publish(doc,source,history,out):
    try:
        if doc.properties.get('Inventor.Bends'):
            flat=develop(doc,source,history)
            result=verify(flat,source,history['flat'])
        else:
            result=ipt_flat.verify(doc,source,history)
            if result['flat_verified']: flat=sm.flat_pattern(doc)
        if result['flat_verified']: save(flat,out/'Acinim')
    except Exception as exc:
        result=dict(flat_verified=False,flat_issue=str(exc))
    (out/'flat.json').write_text(json.dumps(result,indent=2,default=str),encoding='utf8')
    return result

from OCP.gp import gp_Trsf,gp_Pnt,gp_Vec
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common,BRepAlgoAPI_Fuse,BRepAlgoAPI_Cut


def moved(s,x):
    tr=gp_Trsf()
    tr.SetTranslation(gp_Vec(x,0,0))
    return BRepBuilderAPI_Transform(s,tr,True).Shape()


def contact(doc,width):
    import math
    inset=max((doc.params.eval(f.bend_radius)+doc.params.eval(f.thickness))*
              math.tan(math.radians(doc.params.eval(f.angle))/2)
              for f in doc.features if f.type_name=='flange')
    if doc.properties.get('Inventor.Bends'):
        opts=json.loads(doc.properties['Inventor.Bends'])
        inset=max(inset,doc.params['IC_'+opts['keys'][1]].value+doc.params['Thickness'].value)
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    # Read the evaluated BREP. Document sketches may still carry the original
    # face origin while the rebuilt sketch in the solver is already translated.
    for face in kernel.faces(doc.shape):
        surface=BRepAdaptor_Surface(face)
        if surface.GetType()!=GeomAbs_Cylinder:continue
        cyl=surface.Cylinder()
        if abs(cyl.Axis().Direction().Z())>1e-6 or cyl.Radius()<=inset+1e-5: continue
        if abs(cyl.Location().Z())+cyl.Radius()>=width/2-inset-1e-6:
            return True
    return False


def exact(doc,history,source):
    """Fold-crossing punches need the source application's nonplanar cut walls."""
    import math,re,tempfile
    from corners import capture
    from ipt_engine import sha
    from ipt_com import shutdown
    data=json.loads(doc.properties['Inventor.Export'])['ilogic']
    path=Path(data['source'])
    changes={}
    for p in data['Parameters']:
        key=p['Name']
        name='IC_'+re.sub('[^a-zA-Z0-9_]','_',key)
        if name not in doc.params.names() or p['Units'] not in ('deg','mm'):continue
        old=float(p['Value'])
        old=math.degrees(old) if p['Units']=='deg' else old*10
        if abs(doc.params[name].value-old)>1e-6:
            changes[key]=doc.params[name].value
    if not changes:raise ValueError('Kaynak ölçü bağlantısı bulunamadı')
    # Accept only a measured case whose folded solid also matches the current model.
    for measure in sorted((source.parents[1]/'Bends').glob('*/measure.json')):
        record=json.loads(measure.read_text('utf8'))
        values=record['changes']
        if set(changes)!=set(values) or any(abs(changes[k]-values[k])>1e-6 for k in changes):
            continue
        folded=fileio.read_shape(str(measure.parent/'folded.step'))
        if (not kernel.is_valid(folded) or len(kernel.solids(folded))!=len(kernel.solids(doc.shape))
                or sum(compare(doc.shape,folded))>1e-4):
            raise ValueError('Paket referansı ile düzenlenen katı farklı')
        body=kernel.unify(fileio.read_shape(str(measure.parent/'flat.step')))
        result=measured_flat(body,history,record['flat'],False)
        result.package_reference=True
        return result
    if (not path.is_absolute() or path.suffix.lower()!='.ipt' or path.name!=history['source']
            or not path.is_file() or sha(path)!=history['sha256']):
        raise ValueError('Paket dışında kalan bu ölçü için özgün IPT gerekli')
    with tempfile.TemporaryDirectory() as tmp:
        out=Path(tmp)/'reference'
        try:
            truth=capture(path,out,None,changes)
        finally:
            shutdown()
        if sha(path)!=history['sha256']:raise ValueError('IPT değişti')
        folded=fileio.read_shape(str(out/'folded.step'))
        if (not kernel.is_valid(folded) or sum(compare(doc.shape,folded))>1e-4
                or len(kernel.solids(folded))!=len(kernel.solids(doc.shape))):
            raise ValueError('Bükümdeki delik kaynak modelle uyuşmadı')
        body=kernel.unify(fileio.read_shape(str(out/'flat.step')))
    return measured_flat(body,history,truth,True)


def measured_flat(body,history,truth,live):
    b=box(body)
    result=sm.FlatPattern(solid=body,thickness=history['thickness'])
    result.faces=[f for f in kernel.faces(body) if max(abs(box(f)[i]-b[5]) for i in (2,5))<1e-5]
    if not result.faces:raise ValueError('Üst yüzey okunamadı')
    result.live_reference=live
    for line in truth['bends']:
        p,q=line['line']
        result.bends.append((p[:2],q[:2],line['angle']))
        result.bend_info.append(dict(angle=line['angle'],radius=line['radius']))
    return result


def develop(doc,source,history):
    options=json.loads(doc.properties['Inventor.Bends'])
    a,r,t=[doc.params['IC_'+k].value for k in options['keys']]
    x,y,z=options['default']
    ref=source
    truth=history['flat']
    variant=abs(a-x)+abs(r-y)>1e-6
    if variant:
        j,=[j for j,c in enumerate(options['cases']) if
            abs(a-c['angle'])+abs(r-c['radius'])<1e-6]
        ref=source.parents[1]/'Bends'/str(j)
        truth=json.loads((ref/'measure.json').read_text('utf8'))['flat']
    original=fileio.read_shape(str(ref/'flat.step'))
    if variant and abs(t-z)>1e-6:
        from arms07 import resize_flat
        original=resize_flat(original,truth,a,r,t-z,history['thickness'])
    b=box(original)
    flat=sm.flat_pattern(doc)
    if len(flat.bends)!=len(truth['bends']):
        raise ValueError('Büküm sayısı değişti')
    width=2*abs(next(f for f in history['features'] if f['kind']=='flange')['edges'][0][0][2])
    stretch=(doc.params[doc.features[1].width].value-width)/2
    if contact(doc,width+2*stretch):
        return exact(doc,history,source)
    # Register the symmetric contour's axis with the long axis of Inventor's blank.
    mid=(b[3]+b[0])/2
    u=box(flat.solid)
    tr=gp_Trsf()
    tr.SetValues(0,1,0,mid-(u[1]+u[4])/2,-1,0,0,(u[0]+u[3]+b[1]+b[4])/2,0,0,1,(b[2]+b[5]-u[2]-u[5])/2)
    body=BRepBuilderAPI_Transform(flat.solid,tr,True).Shape()
    # Transfer just the bend zone. Keep the live free lips when their height is edited.
    for sign in (-1,1):
        station=mid+sign*width/2
        low,high=(-3, max(3,z+5,t+5) if variant else 3)
        ends=sorted([station+sign*p for p in (low,high)])
        # A full-width strip would fill holes approaching the bend when shortening.
        centers=[p[1] for p,q in (row['line'] for row in truth['bends'])
                 if abs(p[0]-q[0])>width*.95 and abs(p[1]-q[1])<1e-5
                 and abs(abs(p[0]-mid)-width/2)<.99]
        ranges=[(b[1]-1,b[4]+1)] if variant else [(cy-2,cy+2) for cy in centers]
        window=kernel.compound([BRepPrimAPI_MakeBox(gp_Pnt(ends[0],lo,b[2]-1),
                               gp_Pnt(ends[1],hi,b[5]+1)).Shape() for lo,hi in ranges])
        strip=BRepAlgoAPI_Common(original,window).Shape()
        body=BRepAlgoAPI_Cut(body,moved(window,sign*stretch)).Shape()
        body=BRepAlgoAPI_Fuse(body,moved(strip,sign*stretch)).Shape()
    body=kernel.unify(body)
    if not kernel.is_valid(body) or len(kernel.solids(body))!=1:
        raise ValueError('Köşe birleştirme başarısız')
    result=sm.FlatPattern(solid=body,thickness=flat.thickness)
    result.faces=[f for f in kernel.faces(body) if max(abs(box(f)[i]-b[5]) for i in (2,5))<1e-5]
    def point(p):
        return (p[0]+(stretch if p[0]>mid else -stretch),p[1])
    for line in truth['bends']:
        p,q=line['line']
        result.bends.append((point(p),point(q),line['angle']))
        result.bend_info.append(dict(angle=line['angle'],radius=line['radius']))
    return result


def verify(flat,source,truth):
    orig=fileio.read_shape(str(source/'flat.step'))
    # Edited lengths may change the reference origin.
    a,b=box(flat.solid),box(orig)
    tr=gp_Trsf()
    tr.SetTranslation(gp_Vec(*[(b[i]+b[i+3]-a[i]-a[i+3])/2 for i in range(3)]))
    aligned=BRepBuilderAPI_Transform(flat.solid,tr,True).Shape()
    delta=compare(aligned,orig)
    lines=ipt_flat.bend_match(flat,truth,tr)
    gap=abs(volume(aligned)-volume(orig))
    ok=sum(delta)<1e-4 and gap<max(.002,volume(orig)*1e-7)
    return dict(flat_verified=ok and lines and not flat.left_out,contour=ok,flat_delta=delta,
                size=flat.extents(),reference_size=truth['size'],volume_gap=gap,lines=len(flat.bends),
                reference_lines=len(truth['bends']),bend_lines=lines,
                method='ICExport measured flat' if getattr(flat,'package_reference',False) else
                'Inventor re-export' if getattr(flat,'live_reference',False) else 'Inventor bend strips')

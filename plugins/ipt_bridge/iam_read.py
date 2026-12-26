"""Read the actual Inventor occurrence graph in a private STA. Never save a source."""
from pathlib import Path
import hashlib,json,sys,traceback
from win32com.client import CastTo
from ipt_com import session, shutdown, STEP_ID, _translate


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def optional(obj,field,default=None):
    try:
        return getattr(obj,field)
    except Exception:
        return default


def describe(item):
    return dict(name=str(item.Name),suppressed=bool(optional(item,'Suppressed',False)),
                type=int(item.Type))


def relation(item):
    row=describe(item)
    family={100666368:'Flush',100665856:'Mate',100665088:'Angle',100665344:'Insert',
            100665600:'Tangent',100666112:'Transitional'}.get(row['type'])
    if family:
        row['kind']=family
        try:
            item=CastTo(item,family+'Constraint')
        except Exception:
            pass
    for k in ('OccurrenceOne','OccurrenceTwo','Offset','Angle','Distance'):
        obj=optional(item,k)
        if obj is not None:
            value=optional(obj,'Name') if k.startswith('Occurrence') else optional(obj,'Expression')
            if value:
                row[k]=str(value)
    return row


def pose(occ):
    t=occ.Transformation
    return [float(t.Cell(i,j))*(10 if j==4 else 1) for i in (1,2,3) for j in (1,2,3,4)]


def capture(app,owned,path,folder):
    folder.mkdir(parents=True)
    nodes={}
    known={}
    stack=set()
    parts=[]
    issues=[]
    original=digest(path)
    opened=app.Documents.Open(str(path),False)
    owned.append(opened)
    if opened.DocumentType!=12291:
        raise ValueError('IAM gerekli')
    def visit(raw):
        assembly=raw.DocumentType==12291
        doc=CastTo(raw,'AssemblyDocument' if assembly else 'PartDocument')
        loc=str(doc.FullDocumentName)
        key=loc.casefold()
        if key in stack:
            raise ValueError('Döngülü montaj '+loc)
        if key in known:
            return known[key]
        stack.add(key)
        uid=known[key]=str(len(nodes)+1)
        file=Path(doc.FullFileName)
        local='*localdocs*' in loc.lower()
        name=loc.split('*')[-1] if local else file.name
        n=nodes[uid]=dict(name=name,assembly=assembly,embedded=local,features=[],occ=[],constraints=[])
        if not local and file.is_file():
            n.update(sha=digest(file),path=str(file.resolve()))
        cd=doc.ComponentDefinition
        try:
            n['features']=[describe(f) for f in cd.Features]
        except Exception as exc:
            n['history_issue']=str(exc)
        if assembly:
            print('Montaj',name,cd.Occurrences.Count,flush=True)
            n['constraints']=[relation(c) for c in cd.Constraints]
            n['count']=cd.Occurrences.Count
            n['leaves']=cd.Occurrences.AllLeafOccurrences.Count
            for occ in cd.Occurrences:
                label=occ.Name
                try:
                    suppressed=bool(occ.Suppressed)
                    ref=occ.ReferencedDocumentDescriptor
                    if ref is None or (not suppressed and ref.ReferenceMissing):
                        raise ValueError('Çözülemeyen başvuru')
                    if ref.ReferenceInternalNameDifferent:
                        raise ValueError('Referansın belge kimliği değişmiş')
                    row=dict(name=label,visible=bool(occ.Visible),grounded=bool(occ.Grounded),
                             suppressed=suppressed,matrix=pose(occ),flexible=bool(optional(occ,'Flexible',False)))
                    child=ref.ReferencedDocument if suppressed else occ.Definition.Document
                    if child is None and suppressed:
                        target=Path(ref.FullDocumentName)
                        if target.is_file() and target.suffix.lower() in ('.iam','.ipt'):
                            child=app.Documents.Open(str(target),False)
                            owned.append(child)
                    if child is None:
                        raise ValueError('Bağlı belge yok')
                    row['id']=visit(child)
                    n['occ'].append(row)
                except Exception as exc:
                    print('UYARI',name,label,exc,flush=True)
                    issues.append([name,label,str(exc)])
            if uid=='1':
                n['world']=[]
                for leaf in cd.Occurrences.AllLeafOccurrences:
                    n['world'].append(dict(path=[o.Name for o in leaf.OccurrencePath],matrix=pose(leaf)))
        else:
            bodies=[s for s in cd.SurfaceBodies if s.IsSolid]
            n['solids']=len(bodies)
            n['shells']=sum(s.FaceShells.Count for s in bodies)
            n['volume']=sum(float(s.Volume(0.00001)) for s in bodies)*1000
            parts.append((uid,doc))
        stack.remove(key)
        return uid

    root=visit(opened)
    record=dict(root=root,nodes=nodes,issues=issues)
    def save():
        (folder/'graph.json').write_text(json.dumps(record,ensure_ascii=False,indent=1),encoding='utf8')
    save()
    if issues:
        raise RuntimeError(f'{len(issues)} bileşen sorunu. İlk sorun {issues[0]}')
    for i,(uid,doc) in enumerate(parts,1):
        n=nodes[uid]
        print(f"[{i}/{len(parts)}]",n['name'],n['solids'],flush=True)
        try:
            _translate(app,doc,folder/(uid+'.step'),STEP_ID)
        except Exception as exc:
            issues.append([n['name'],'STEP',str(exc)])
            print('UYARI',n['name'],exc,flush=True)
    if digest(path)!=original:
        issues.append([path.name,'IAM','Kaynak değişti'])
    save()
    if issues:
        raise RuntimeError(f'{len(issues)} bileşen sorunu. İlk sorun {issues[0]}')
    print('Tamam',len(nodes),len(parts),flush=True)


def split_part(app,owned,path,folder):
    """Bisect a transient B-rep, keeping the part and its feature history untouched."""
    from ipt_com import _typed
    folder.mkdir(parents=True)
    doc=_typed(app.Documents.Open(str(path),False))
    owned.append(doc)
    body,=[b for b in doc.ComponentDefinition.SurfaceBodies if b.IsSolid]
    r=body.RangeBox
    lo,hi=[[p.X,p.Y,p.Z] for p in (r.MinPoint,r.MaxPoint)]
    tg=app.TransientGeometry
    tr=app.TransientBRep
    for axis in range(3):
        try:
            for side in (0,1):
                box=tg.CreateBox()
                bounds=[[x-1 for x in lo],[x+1 for x in hi]]
                bounds[side][axis]=(lo[axis]+hi[axis])/2
                box.MinPoint=tg.CreatePoint(*bounds[0])
                box.MaxPoint=tg.CreatePoint(*bounds[1])
                obj=tr.Copy(body)
                tr.DoBoolean(obj,tr.CreateSolidBlock(box),74243)
                tmp=_typed(app.Documents.Add(12290,'',False))
                owned.append(tmp)
                try:
                    tmp.ComponentDefinition.Features.NonParametricBaseFeatures.Add(obj)
                    _translate(app,tmp,folder/f'{axis}_{side}.step',STEP_ID)
                finally:
                    tmp.Close(True)
                    owned.pop()
            return
        except Exception as exc:
            print('Kesit',axis,exc,flush=True)
    raise ValueError('İkinci geometri okuması başarısız')


def job(path,folder,split):
    with session() as (app,owned):
        (split_part if split else capture)(app,owned,path,folder)


if __name__=='__main__':
    try:
        with session() as (app,owned):
            capture(app,owned,Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
    finally:
        shutdown()

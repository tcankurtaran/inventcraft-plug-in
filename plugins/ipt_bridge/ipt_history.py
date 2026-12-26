"""Per-operation conversion with independent, explicitly marked solid operands."""
import base64
import io
import json
import math
from .progress067 import output as terminal_output
import os
import sys
import zlib
from pathlib import Path
if __package__:
    from .ipt_table import read_table
else:
    from ipt_table import read_table


def box(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    result=Bnd_Box()
    BRepBndLib.AddOptimal_s(shape,result,False,False)
    return result.Get()


def minus(a,b,tool=False):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    op=BRepAlgoAPI_Cut()
    from OCP.TopTools import TopTools_ListOfShape
    left,right=TopTools_ListOfShape(),TopTools_ListOfShape()
    left.Append(a)
    right.Append(b)
    op.SetArguments(left)
    op.SetTools(right)
    if tool:
        op.SetFuzzyValue(2e-6)
    op.SetNonDestructive(True)
    op.Build()
    if not op.IsDone() or op.Shape().IsNull():
        raise ValueError('Boolean comparison failed')
    return op.Shape()


def volume(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    props=GProp_GProps()
    BRepGProp.VolumeProperties_s(shape,props,1e-10)
    return abs(props.Mass())


def compare(a,b):
    from inventcraft.core import kernel
    return [abs(kernel.volume(minus(a,b))),abs(kernel.volume(minus(b,a)))]


def pack(shape):
    from OCP.BRepTools import BRepTools
    stream=io.BytesIO()
    BRepTools.Write_s(shape,stream)
    return base64.b64encode(zlib.compress(stream.getvalue())).decode('ascii')


class History:
    precise_box = staticmethod(box)

    def __init__(self,folder,record,prefix=-1):
        self.prefix=prefix
        self.folder=folder
        self.record=record
        self.steps=[]
        self.previous=None

    def configure(self,doc):
        if getattr(self, 'plan', None):
            doc.sheet_metal.bend_table = self.plan['bend_table']
            return
        method=self.record['unfold']
        if method['type']==28674:
            doc.sheet_metal.bend_table=dict(name=method['name'],sheets=read_table(self.folder/'table.txt'))
        elif method['type']!=28673:
            raise ValueError('Unsupported unfold equation')

    def apply(self,index,row,doc,operation):
        from inventcraft.core import kernel,fileio
        from inventcraft.core.features import FEATURE_TYPES
        IptSolidTool = FEATURE_TYPES['ipt_solid_tool']
        label=row['name']
        kind=row['kind']
        summary=dict(name=label,kind=kind,mode='pending')
        self.steps.append(summary)
        if index<self.prefix:
            summary['mode']='frozen_base'
            return
        if kind=='suppressed':
            summary['mode']='suppressed'
            return
        ref=fileio.read_shape(str(self.folder/(str(index)+'.step')))
        if index==self.prefix:
            feature=IptSolidTool(name=f'Base through {label}',source_kind='frozen_base',
                                  operation='join',payload=pack(ref))
            doc.add_feature(feature)
            report=doc.rebuild()
            if not report.ok:
                raise ValueError(report.errors)
            summary['mode']='frozen_base'
            self.previous=ref
            return
        count=len(doc.features)
        def rollback():
            while len(doc.features)>count:
                doc.remove_feature(doc.features[-1].id)
            doc.rebuild()
        def check():
            if doc.shape is None or not kernel.is_valid(doc.shape):
                raise ValueError('Invalid feature shape')
            delta=abs(kernel.volume(doc.shape)-kernel.volume(ref))
            if delta>max(.002,abs(kernel.volume(ref))*2e-8) and sum(compare(doc.shape,ref))>1e-4:
                raise ValueError('Volume delta %.8g' % delta)
            if math.dist(box(ref),box(doc.shape))>.001:
                raise ValueError('Bounds mismatch')
        try:
            operation(row)
            check()
            summary['mode']='native'
        except Exception as err:
            summary['issue']=str(err)[:240]
            rollback()
            if kind=='contour' and 'points' in row:
                try:
                    operation(dict(row,side=20993 if row['side']==20994 else 20994))
                    check()
                    summary['mode']='native'
                    summary['side_resolved']=True
                except Exception:
                    rollback()
            if summary['mode']=='pending':
                operands=[]
                marker=self.folder/(str(index)+'.operands')
                if marker.is_file() and marker.read_text(encoding='ascii')==self.record['sha256']:
                    for action in ('cut','join'):
                        path=self.folder/(str(index)+'-'+action+'.step')
                        if path.exists():
                            operands.append((action,fileio.read_shape(str(path))))
                    summary['operand_source']='Inventor'
                elif self.previous is None:
                    operands.append(('join',ref))
                else:
                    for action,a,b in [('cut',self.previous,ref),('join',ref,self.previous)]:
                        shape=minus(a,b,tool=True)
                        if abs(kernel.volume(shape))>1e-5:
                            operands.append((action,shape))
                if [op for op,_ in operands]==['cut','join']:
                    operands=[('pair',':'.join(pack(s) for op,s in operands))]
                for j,(action,operand) in enumerate(operands):
                    feature=IptSolidTool(name=label if not j else label+' +',source_kind=kind,
                                         operation=action,payload=operand if action=="pair" else pack(operand))
                    doc.add_feature(feature)
                    report=doc.rebuild()
                    if not report.ok or report.warnings:
                        raise ValueError((report.errors, report.warnings))
                check()
                summary['mode']='operand' if operands else 'no_change'
        self.previous=ref
        terminal_output('    ↳',summary['mode'],summary.get('issue','')[:70],flush=True)


def run(source,output,prefix=-1, *, plan=None, opened=None):
    import tempfile
    if __package__:
        from .ipt_build import build
    else:
        from ipt_build import build
    from inventcraft.core import kernel,fileio,sheetmetal
    from inventcraft.core.document import Document
    record=plan['history'] if plan else json.loads((source/'history.json').read_text(encoding='utf8'))
    output.mkdir(exist_ok=prefix>=0,parents=True)
    history=History(source,record,prefix)
    history.plan=plan
    report=dict(status='rejected',source=record['source'],sha256=record['sha256'],steps=history.steps,
                unfold=record['unfold'],flat_verified=False)
    try:
        doc=build(record,history)
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            path=Path(tmp)/(source.name+'.icpart')
            terminal_output('> Model yeniden açılıp kaynak katıyla karşılaştırılıyor')
            doc.save(str(path))
            loaded=Document.load(str(path))
            check=loaded.rebuild()
            if not check.ok or check.warnings or not kernel.is_valid(loaded.shape):
                raise ValueError('Reload failed')
            expected=fileio.read_shape(str(source/'folded.step'))
            diff=compare(loaded.shape,expected)
            report.update(delta=diff,features=len(loaded.features))
            report['volume_gap']=abs(volume(loaded.shape)-volume(expected))
            if sum(diff)>1e-4 or report['volume_gap']>max(.002,volume(expected)*1e-7):
                raise ValueError('Final geometry mismatch')
            mode='hybrid' if any(s['mode']!='native' for s in history.steps) else 'native'
            if prefix>=0:
                mode='frozen_base'
                report['frozen_count']=prefix+1
            path.rename(output/path.name)
            report['status']=mode
            if opened is not None:
                opened.append(loaded)
    except Exception as exc:
        candidates=[i for i,s in enumerate(history.steps) if s['mode'] in ('operand','pending')]
        if prefix<0 and candidates and candidates[-1]<len(record['features'])-1:
            (output/'first_attempt.json').write_text(json.dumps(dict(reason=str(exc),steps=history.steps),
                indent=2,ensure_ascii=False),encoding='utf8')
            return run(source,output,candidates[-1],plan=plan,opened=opened)
        import traceback
        traceback.print_exc()
        report['reason']=str(exc)[:400]
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf8')
    terminal_output(output.name,report['status'],flush=True)
    return report


if __name__=='__main__':
    import tempfile
    sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['INVENTCRAFT_CONFIG_DIR']=tmp
        for folder in map(Path,sys.argv[3:]):
            run(folder,Path(sys.argv[2])/folder.name)

"""Read only user-selected drawings, on a private copy, outside the CAD UI."""
from pathlib import Path
from hashlib import sha256
from collections import Counter
import tempfile,subprocess,json,sys,math,shutil
import ezdxf
from ezdxf import units

CORE=Path(r'C:\Program Files\Autodesk\AutoCAD 2017\accoreconsole.exe')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(source):
    source=source.resolve(strict=True)
    sig=digest(source)
    if source.suffix.lower()=='.dwg':
        with tempfile.TemporaryDirectory(prefix='DWG-') as folder:
            local=Path(folder)/'source.dwg'
            script=local.with_suffix('.scr')
            dest=local.with_suffix('.dxf')
            shutil.copyfile(source,local)
            script.write_text('_.DXFOUT\n"'+str(dest)+'"\n16\n_.QUIT\n_Y\n',encoding='mbcs')
            process=subprocess.run([str(CORE),'/i',str(local),'/s',str(script),'/l','en-US'],
                cwd=folder,stdin=subprocess.DEVNULL,capture_output=True,timeout=90,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if process.returncode or not dest.exists():
                raise ValueError('AutoCAD DXF çıktısı oluşturamadı.')
            doc=ezdxf.readfile(dest)
    elif source.suffix.lower()=='.dxf':
        doc=ezdxf.readfile(source)
    else:
        raise ValueError('DWG veya DXF seçin')
    if not doc.units:
        raise ValueError('Çizim birimi tanımsız. Kaynakta birimi ayarlayın.')
    scale=units.conversion_factor(doc.units,units.MM)
    items={}
    skipped=Counter()

    def xy(p):
        if abs(p.z*scale)>1e-6:
            raise ValueError('2B düzlem dışında')
        return [p.x*scale,p.y*scale]

    def visit(e,key,parent_layer='',depth=0):
        kind=e.dxftype()
        layer=e.dxf.layer
        if layer=='0' and parent_layer:
            layer=parent_layer
        if depth>24 or len(items)>50000:
            raise ValueError('Çizim boyutu veya blok derinliği sınırı aşıldı.')
        if kind=='INSERT':
            if e.mcount>1:
                skipped['MINSERT']+=1
                return
            def skipped_entity(item,why):
                skipped[item.dxftype()]+=1
            for child in e.virtual_entities(skipped_entity_callback=skipped_entity):
                origin=child.source_of_copy
                if not origin or not origin.dxf.handle:
                    skipped['no handle']+=1
                    continue
                visit(child,key+'/'+origin.dxf.handle,layer,depth+1)
            return
        if kind not in ('LINE','ARC','CIRCLE','LWPOLYLINE'):
            skipped[kind]+=1
            return
        try:
            if kind=='LINE':
                data=[xy(e.dxf.start),xy(e.dxf.end)]
            else:
                if not e.dxf.extrusion.isclose((0,0,1)):
                    raise ValueError('OCS')
                if kind=='LWPOLYLINE':
                    if abs(e.dxf.elevation*scale)>1e-6:
                        raise ValueError('3D')
                    data=[[[float(x)*scale,float(y)*scale,float(b)] for x,y,b in e.get_points('xyb')],bool(e.closed)]
                else:
                    data=[xy(e.dxf.center),float(e.dxf.radius)*scale]
                    if kind=='ARC':
                        data.extend([e.dxf.start_angle,e.dxf.end_angle])
        except ValueError:
            skipped[kind+' (3B)']+=1
            return
        if key in items:
            raise ValueError('Yinelenen nesne kimliği '+key)
        items[key]=dict(layer=layer,kind=kind,data=data)

    for e in doc.modelspace():
        visit(e,e.dxf.handle)
    if digest(source)!=sig:
        raise ValueError('Okuma sırasında çizim değişti.')
    return dict(file=source.name,sha256=sig,units=int(doc.units),scale=scale,items=items,skipped=dict(skipped))


if __name__=='__main__':
    print(json.dumps(read(Path(sys.argv[1])),allow_nan=False))

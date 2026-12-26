"""Add a measured angle and radius to a new copy of an ICExport package."""
import math,sys,tempfile
from pathlib import Path
from ic_archive import digest,load,extract,folder,package
from inventor_data import corner_capture,write,shutdown


def add(source,ipt,angle,radius,target):
    if not (45<angle<135 and 0<radius<1000):raise ValueError('Açı 45° ile 135° arasında, iç R pozitif olmalı.')
    if ipt.suffix.lower()!='.ipt' or source.suffix.lower()!='.icexport':raise ValueError('IPT ve ICExport seçin.')
    if target.exists() or target.suffix.lower()!='.icexport':raise FileExistsError(target)
    before=digest(ipt)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        job=Path(tmp)/'capture'
        rows=extract(source,job)['documents']
        entries=[r for r in rows if r['kind']=='sheet' and r['sourceSha']==before]
        if len(entries)!=1:raise ValueError('IPT paketin kaynak sürümüyle eşleşmedi.')
        entry,=entries
        base=job/folder(entry)
        bends=base/'Bends'
        plan=base/'Plan'/Path(entry['file']).stem
        h=load(plan/'history.json')
        if h['sha256']!=before or not (bends/'3/measure.json').is_file():raise ValueError('Ölçülmüş çok kenarlı flanş gerekli.')
        name=load(bends/'0/measure.json')['feature']
        meta=load(base/'Record.json')
        spec,=[f for f in meta['Features'] if f['Name']==name]
        a,r=spec['angleParameter'],spec['bendParameter']
        values={p['Name']:float(p['Value']) for p in meta['Parameters'] if p['Name'] in (a,r)}
        x,y=round(math.degrees(values[a]),8),round(values[r]*10,8)
        extra=bends/'extra.json'
        pairs=load(extra) if extra.exists() else []
        existing=[[x,y],[x-5,y],[x+5,y],[x,y*1.5],[x,y*2]]+pairs
        if len(pairs)>=20 or any(math.hypot(angle-i,radius-j)<2e-6 for i,j in existing):
            raise ValueError('Ayar zaten mevcut veya seçenek sınırı dolu.')
        changes={k:v for k,v,u in ((a,angle,x),(r,radius,y)) if abs(v-u)>1e-7}
        out=bends/str(len(pairs)+4)
        try:
            flat=corner_capture(ipt.resolve(),out,name,changes)
        finally:
            shutdown()
        if digest(ipt)!=before or len(flat['bends'])!=len(h['flat']['bends']):
            raise ValueError('Kaynak veya büküm sayısı değişti.')
        write(out/'measure.json',dict(changes=changes,feature=name,flat=flat))
        write(extra,pairs+[[angle,radius]])
        package(job,rows,target)


def choose():
    import tkinter as tk
    from tkinter import filedialog as fd,simpledialog as sd,messagebox as mb
    ui=tk.Tk()
    ui.withdraw()
    src=fd.askopenfilename(title='ICExport paketini seçin',filetypes=[('Paket','*.icexport')])
    if not src:return
    part=fd.askopenfilename(title='Aynı sürümdeki kaynak parçayı seçin',filetypes=[('Parça','*.ipt')])
    if not part:return
    angle=sd.askstring('Flanş','Açı (derece)')
    if not angle:return
    radius=sd.askstring('Flanş','İç yarıçap (mm)')
    if not radius:return
    target=fd.asksaveasfilename(title='Yeni paket adı',defaultextension='.icexport',filetypes=[('Paket','*.icexport')])
    if not target:return
    try:
        add(Path(src),Path(part),float(angle.replace(',','.')),float(radius.replace(',','.')),Path(target))
        mb.showinfo('ICExport','Yeni paketi InventCraft’ta açın. Parameters altında açı ve yarıçapı birlikte girin.\n'+target)
    except Exception as exc:mb.showerror('Paket oluşturulamadı',str(exc))


if __name__=='__main__':
    if len(sys.argv)==1:choose()
    else:add(Path(sys.argv[1]),Path(sys.argv[2]),float(sys.argv[3]),float(sys.argv[4]),Path(sys.argv[5]))

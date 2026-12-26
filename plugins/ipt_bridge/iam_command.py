"""IAM entry point. Publish only an entire checked directory."""
from pathlib import Path
import tempfile, json
from datetime import datetime
from .progress067 import progress, report
from .runtime067 import reader
from .session06 import read
from .ipt_engine import sha
from .iam_build import build


def convert(ctx,path,parent):
    from .iam_tree import install
    install()
    if path.suffix.lower()!='.iam':
        raise ValueError('Bir Inventor montajı (.iam) seçin')
    parent.mkdir(exist_ok=True,parents=True)
    dest=parent/path.stem
    if dest.exists():
        dest=parent/(path.stem+'-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    with progress(ctx,path), tempfile.TemporaryDirectory(dir=parent,prefix='iam-') as tmp:
        work=Path(tmp)
        source=work/'source'
        output=work/'result'
        logpath=parent/('IAM-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.log')
        with logpath.open('x',encoding='utf8') as log:
            def invoke(src,target,action):
                code=read(reader(),src,target,{'iam_job':action},log)
                if code:
                    lines=logpath.read_text(encoding='utf8').strip().splitlines()
                    raise RuntimeError((lines[-1] if lines else 'Montaj okunamadı')+'\n'+str(logpath))
            def retry(part,folder,expected):
                report('İkinci katı okuması · '+part.name)
                if sha(part)!=expected:
                    raise ValueError('Kaynak değişti '+part.name)
                invoke(part,folder,'split')
            report('Alt montajlar ve parça ilişkileri okunuyor')
            invoke(path,source,'graph')
            graph=json.loads((source/'graph.json').read_text(encoding='utf8'))
            model,summary=build(source,output,retry)
            for n in graph['nodes'].values():
                if n.get('path') and sha(Path(n['path']))!=n['sha']:
                    raise ValueError('Kaynak değişti '+n['name'])
            report('Bağlantılar doğrulandı · montaj kaydediliyor')
            output.rename(dest)
        final=dest/model.name
        msg=(str(final)+f"\n{summary['leaves']} parça yerleşimi · {summary['assemblies']-1} farklı alt montaj"
             +f"\n{summary['constraints']} ilişki referans olarak saklandı. Kısıtlar hareketi yönetmez."
             +f"\n{summary['history_parts']} parçada işlem ağacı var. Diğerleri kayıtlı katı.")
        if summary['review']:
            msg+='\nGeometri kontrolü gerekli · '+', '.join(summary['review'])
        if summary['assembly_features']:
            msg+='\nMontaj işlemleri yalnızca referanstır.'
        ctx.say(msg)
        if ctx.interactive:
            report('Montaj InventCraft’ta açılıyor')
            if not ctx.window.open_path(str(final)):
                raise RuntimeError('Montaj kaydedildi ancak açılamadı '+str(final))
        return str(final)

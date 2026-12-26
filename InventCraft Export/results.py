"""Surface single-part results without moving any model dependencies."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def _shortcut(path, model):
    import pythoncom
    from win32com.shell import shell
    link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None,
                                      pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
    link.SetPath(str(model))
    link.SetWorkingDirectory(str(model.parent))
    link.SetDescription('InventCraft · ' + model.name)
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(path), True)


def publish(job, reveal=True):
    """Windows only. Use a matching pair of names and never replace an older result."""
    job = Path(job).resolve(strict=True)
    rows = json.loads((job / 'index.json').read_text('utf8'))
    if len(rows) != 1 or Path(rows[0]['file']).suffix.lower() != '.ipt':
        return
    row = rows[0]
    report = job / 'Sonuc.txt'
    stem = Path(row['file']).stem
    model = None
    text = ['İş klasörü   ' + str(job)]
    if row['status'] == 'ready':
        model = (job / row['model']).resolve(strict=True)
        if (not model.is_relative_to(job) or model.suffix.lower() != '.icpart'
                or hashlib.sha256(model.read_bytes()).hexdigest() != row['modelSha']):
            raise ValueError('Model yolu veya dosya özeti doğrulanamadı.')
        text.append('InventCraft modeli   ' + str(model))
        if row.get('bindingError'):
            text.append('Uyarı   Model oluşturuldu. Otomatik ölçü bağlantıları doğrulanamadı.')
    else:
        text.append('Aktarım başarısız. Günlük   ' + str(job / 'export.log'))
    text.extend(['', report.read_text('utf-8-sig')])
    for n in range(1, 10001):
        name = stem if n == 1 else f'{stem} ({n})'
        note = job.parent / (name + ' - Sonuc.txt')
        link = job.parent / (name + ' - InventCraft.lnk')
        if os.path.lexists(link):
            continue
        try:
            f = note.open('x', encoding='utf-8-sig')
        except FileExistsError:
            continue
        with f:
            f.write('\n'.join(text))
        break
    else:
        raise FileExistsError('Boş sonuç adı bulunamadı.')
    print('Sonuç raporu', note, flush=True)
    if model:
        with tempfile.TemporaryDirectory(dir=job) as temp:
            draft = Path(temp) / 'model.lnk'
            _shortcut(draft, model)
            draft.rename(link)  # Windows rename refuses to replace an existing link.
        print('Model kısayolu', link, flush=True)
    if reveal:
        explorer = str(Path(os.environ['SystemRoot']) / 'explorer.exe')
        subprocess.Popen([explorer, '/select,', str(model or note)])
    return note, link if model else None

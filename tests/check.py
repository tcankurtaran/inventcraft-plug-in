"""Check the published tree and generate an isolated bundle without opening CAD."""
import ast
import json
import os
from pathlib import Path
import sys
import tempfile
import xml.etree.ElementTree as ET

root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from prepare import NAMES, build

for folder in ('plugins','InventCraft Export','tests'):
    for path in (root/folder).rglob('*.py'):
        ast.parse(path.read_text('utf8'), filename=str(path))
icons = 0
for name in NAMES:
    folder = root/'plugins'/name
    manifest = json.loads((folder/'plugin.json').read_text('utf8'))
    assert manifest['id'] == name and (folder/manifest['entry']).is_file()
    assert not any((folder/f).exists() for f in ('reader.json','engine.txt','preferences.json'))
    for file in folder.glob('*.svg'):
        assert ET.parse(file).getroot().tag.endswith('svg')
        icons += 1
assert icons == 41
with tempfile.TemporaryDirectory() as tmp:
    bare = Path(tmp)/'minimal'
    build(bare,None)
    assert len(list((bare/'plugins').iterdir())) == 4
    source = Path(tmp)/'source'
    (source/'inventcraft').mkdir(parents=True)
    (source/'inventcraft/__init__.py').write_text('__version__ = "0.6.7"', 'utf8')
    out = Path(tmp)/'full bundle'
    build(out,source)
    assert set(d.name for d in (out/'plugins').iterdir())==set(NAMES)
    assert Path((out/'plugins/icexport/engine.txt').read_text('utf8')).is_file()
    for f in (out/'InventCraft Export').glob('*.iLogicVb'):
        text = f.read_text('utf-8-sig')
        assert '@@' not in text and str(out) in text and sys.executable in text
    for name in ('dwg_bridge','ipt_bridge','clipboard_bridge'):
        data=json.loads((out/'plugins'/name/'reader.json').read_text('utf8'))
        assert data['python']==sys.executable
print('OK: Python syntax, 5 manifests, 41 icons, minimal and full bundles')

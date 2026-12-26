"""Assemble a local, reviewable Windows bundle. Does not change an installed profile."""
import argparse
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
NAMES = ('sheet_metal_plus', 'ipt_bridge', 'icexport', 'dwg_bridge', 'clipboard_bridge')


def copy_plugin(name, out):
    target = out / 'plugins' / name
    target.mkdir(parents=True)
    for src in (HERE / 'plugins' / name).iterdir():
        if src.is_file() and (src.suffix in {'.py', '.svg'} or
                              src.name in {'plugin.json','LICENSE-InventCraft.txt'}):
            shutil.copyfile(src, target / src.name)
    if name in {'ipt_bridge','clipboard_bridge','dwg_bridge'}:
        (target / 'reader.json').write_text(json.dumps({'python': sys.executable}), 'utf8')
    return target


def build(out, source):
    if out.exists():
        raise SystemExit('Use a new output directory. Existing bundles are never overwritten.')
    if source:
        init = source / 'inventcraft' / '__init__.py'
        if not init.is_file() or '0.6.7' not in init.read_text('utf8'):
            raise SystemExit('Point --source at the InventCraft 0.6.7 source root.')
    for name in NAMES:
        if name != 'icexport' or source:
            copy_plugin(name, out)
    if not source:
        return
    (out / 'source.txt').write_text(str(source), 'utf8')
    # Keep headless conversion separate from the interactive user profile.
    # This dedicated profile trusts only its own staged copy of IPT Bridge.
    profile = out / 'engine-profile'
    bridge = copy_plugin('ipt_bridge', profile)
    prefs = {'trusted_folders':[str(bridge)], 'old_versions':0}
    (profile / 'preferences.json').write_text(json.dumps(prefs), 'utf8')
    engine = out / 'InventCraft Export'
    engine.mkdir()
    for f in (HERE / engine.name).iterdir():
        if f.suffix == '.py':
            shutil.copyfile(f, engine / f.name)
        elif f.suffix == '.iLogicVb':
            code = f.read_text('utf8').replace('@@BUNDLE@@', str(out))
            code = code.replace('@@PYTHON@@', sys.executable)
            (engine / f.name).write_text(code, 'utf-8-sig')
    (out / 'plugins/icexport/engine.txt').write_text(str(engine / 'import05.py'), 'utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=HERE/'bundle')
    parser.add_argument('--source',type=Path,help='Enable ICExport with a trusted local source checkout')
    args = parser.parse_args()
    out = args.out.resolve()
    build(out, args.source.resolve() if args.source else None)
    print('Ready for review:',out/'plugins')

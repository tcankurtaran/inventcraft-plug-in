"""Windows integration test. Runs the five plug-ins only in a disposable profile."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from prepare import NAMES, build

def framed(icon, size):
    """Measure the four sides in the final Qt raster, ignoring the artwork inside."""
    image = icon.pixmap(size, size).toImage()
    assert not image.isNull()
    w, h = image.width(), image.height()
    def red(x, y):
        c = image.pixelColor(x, y)
        return c.alpha() > 100 and c.red() > 170 and c.green() < 90 and c.blue() < 100
    return all(any(red(x, y) for x, y in edge) for edge in (
        [(x, h//2) for x in (0, 1)], [(x, h//2) for x in (w-1, w-2)],
        [(w//2, y) for y in (0, 1)], [(w//2, y) for y in (h-1, h-2)]))


def check_origins(rows, commands, registry):
    for row in rows:
        b = row.button
        native = row.option.startswith('@')
        if row.option == b.current:
            assert framed(b.icon(), b.iconSize().width()) != native, row.name
        if b.menu():
            item = next(a for a in b.menu().actions() if a.data() == row.option)
            assert framed(item.icon(), 16) != native, row.name
    extras = [item for item in registry.commands.values()
              if item.plugin in NAMES and item.plugin != 'sheet_metal_plus']
    assert len(extras) == 8
    for item in extras:
        matches = [c for c in commands if c.tab == 'Plugins' and c.name == item.title]
        assert len(matches) == 1 and framed(matches[0].button.icon(), 26), item.id


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source', required=True, type=Path)
source = parser.parse_args().source.resolve()
sys.path.insert(0, str(source))
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp)
    bundle = cfg / 'test-bundle'
    build(bundle, source)
    shutil.copytree(bundle/'plugins', cfg/'plugins')
    trusted = [str(cfg/'plugins'/name) for name in NAMES]
    (cfg/'preferences.json').write_text(json.dumps({'trusted_folders':trusted,'old_versions':0}),'utf8')
    os.environ.update(INVENTCRAFT_CONFIG_DIR=str(cfg), INVENTCRAFT_NO_WORKERS='1',
                      INVENTCRAFT_SETTINGS_ORG='ICPluginTest_'+cfg.name)
    from PySide6 import QtCore as C, QtWidgets as W
    app = W.QApplication([])
    app.setStyle('Fusion')
    from inventcraft.ui import theme, plugins_ui as ui
    from inventcraft.core import plugins
    from inventcraft.ui.main_window import MainWindow
    from inventcraft.ui.command_search import ribbon_commands
    app.setStyleSheet(theme.stylesheet())
    win = MainWindow()
    win.setAttribute(C.Qt.WA_DontShowOnScreen)
    win.resize(1920,850)
    win.new_document(prompt=False)
    win.show()

    def settle():
        for _ in range(3):
            C.QCoreApplication.sendPostedEvents(None,C.QEvent.DeferredDelete)
            app.processEvents()

    settle()
    for name in NAMES:
        plugin = plugins.registry().plugins[name]
        assert plugin.loaded, (name,plugin.error)
    win.convert_to_sheet_metal()
    settle()
    tab = win.ribbon._tabs['Sheet Metal']
    expected = ['Sketch','Create','Modify','Work Features','Pattern',
                'Setup','Flat Pattern','Manufacture','Convert']
    for action in ('start','reload','off','on'):
        if action=='reload':
            ui.reload_plugins(win)
        elif action in ('on','off'):
            plugins.switch('sheet_metal_plus', action=='on')
            ui.build_tabs(win)
            win._sync_plugin_tabs()
        settle()
        rows = [c for c in ribbon_commands(win.ribbon)
                if c.tab=='Sheet Metal' and hasattr(c.button,'routes')]
        if action=='off':
            assert not rows and not getattr(win,'_smp_state',None)
        else:
            assert tab.isVisible() and [p.title for p in tab.panels]==expected
            assert tab._needed() <= tab.width()
            assert len(rows)==len(set(c.option for c in rows))==46
            assert sum(c.option.startswith('@') for c in rows)==13
            assert sum(c.name=='Flange' for c in rows)==1
            assert all(c.button.isVisible() and not c.button.icon().isNull() for c in rows)
            check_origins(rows, ribbon_commands(win.ribbon), plugins.registry())
        print(action,len(rows))
    from contour import check_contour
    check_contour(win,rows,settle)
    win.hide()
print('OK: five plug-ins, one Sheet Metal tab, reload, disable, restore')

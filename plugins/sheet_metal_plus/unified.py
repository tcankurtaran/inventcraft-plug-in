"""Reversible 0.6.7 ribbon adapter. Do not modify InventCraft files or settings."""
from inventcraft import __version__

PREFIX = 'sheet_metal_plus.'
GROUP = 'Sheet Metal Plus'
ORDER = ('Sketch', 'Create', 'Modify', 'Work Features', 'Pattern',
         'Setup', 'Flat Pattern', 'Manufacture', 'Convert')
# A string is a large button. A tuple stacks up to three small buttons.
# Each arrow keeps the first available action as its fixed default.
LAYOUT = {
    'Create': ['@Face|join_face|new_sheet', '@Flange|flange_span|pair|triple',
               'contour_edge|@Contour Flange', ('transition', 'roll', 'bend'),
               ('@Fold|located_fold', '@Hem|hem_span')],
    'Modify': ['@Cut|cut|normal_cut|across', '@Corner Seam|overlap|rip_corner',
               ('ide|@Punch', 'rip|rip_point|rip_face|roll_rip', '@Tab and Slot'),
               ('unfold|roll_flat', 'refold'),
               ('@Hole', '@Corner Round|round', 'chamfer')],
    'Setup': ['rule|@Sheet Metal Defaults|skin|edit|providers|migrate'],
    'Flat Pattern': ['aside', '@Flat Pattern|flat_dxf'],
}
LABELS = {
    'join_face': 'Face with Bend', 'flange_span': 'Flange by Width',
    '@Contour Flange': 'InventCraft Contour Flange', 'hem_span': 'Partial Hem',
    'located_fold': 'Fold at Position', 'cut': 'Cut with Extents',
    'overlap': 'Seam Overlap', 'round': 'Round Multiple Corners',
    '@Flat Pattern': 'Create Flat Pattern', '@Punch': 'InventCraft Punch',
    '@Sheet Metal Defaults': 'Basic Defaults',
}
CAPTIONS = {'Sheet Metal Defaults': 'Sheet Metal\nDefaults',
            'Contour Flange': 'Contour\nFlange', 'Corner Seam': 'Corner\nSeam',
            'Define A-Side': 'Define\nA-Side', 'Create Flat Pattern': 'Create Flat\nPattern'}


def install():
    if __version__ != '0.6.7':
        return False
    try:
        from PySide6 import QtCore as C, QtWidgets as W
        from inventcraft.ui import plugins_ui as ui, ribbon as rb
        from inventcraft.core import plugins
    except ImportError:
        return False
    if not all(hasattr(rb.RibbonTab, k) for k in ('arrange', 'fit', 'panel')):
        return False
    original = getattr(ui.build_tabs, '_smp_original', ui.build_tabs)

    def stack_work(tab):
        # Keep InventCraft's own flyouts, connections and command identities.
        panel = tab.panel('Work Features')
        if not panel or panel.body.count() != 4:
            return None
        buttons = [panel.body.itemAt(i).widget() for i in range(4)]
        if [getattr(b, 'command', '') for b in buttons] != ['Plane','Axis','Point','UCS']:
            return None
        holder = W.QWidget(panel)
        holder.setFixedHeight(68)
        stack = W.QVBoxLayout(holder)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(1)
        stack.setAlignment(C.Qt.AlignTop)
        saved = []
        for b in buttons[1:]:
            saved.append((b, b.minimumSize(), b.maximumSize(), b.iconSize(),
                          b.toolButtonStyle(), b.objectName()))
            b.setMinimumWidth(0)
            b.setMaximumWidth(100)
            b.setFixedHeight(21)
            b.setIconSize(C.QSize(16, 16))
            b.setToolButtonStyle(C.Qt.ToolButtonTextBesideIcon)
            b.setObjectName('RibbonSmallButton')
            stack.addWidget(b)
            b.show()
        panel.body.addWidget(holder, 0, C.Qt.AlignTop)
        holder.show()
        return panel, holder, saved

    def refresh(host):
        host._command_list = None
        if hasattr(host, 'status_trade'):
            host._show_trade()
        for name in ('Sheet Metal', 'Plugins'):
            host.ribbon._tabs[name].fit()

    def restore(host):
        state = getattr(host, '_smp_state', None)
        if not state:
            return
        tab, before, parking, added, work = state
        if work:
            panel, holder, saved = work
            panel.body.removeWidget(holder)
            for b, low, high, size, style, name in saved:
                b.setMinimumSize(low)
                b.setMaximumSize(high)
                b.setIconSize(size)
                b.setToolButtonStyle(style)
                b.setObjectName(name)
                panel.body.addWidget(b, 0, C.Qt.AlignTop)
                b.show()
            holder.hide()
            holder.deleteLater()
        host._smp_state = None
        for panel in added:
            if panel in tab.panels:
                tab.panels.remove(panel)
            tab._layout.removeWidget(panel)
            panel.hide()
            panel.setParent(None)
            panel.deleteLater()
        extra = [p for p in tab.panels if p not in before]
        tab.panels = before + extra
        for i, panel in enumerate(before):
            if panel.parentWidget() is parking:
                panel.setParent(tab)
                panel.show()
            tab._layout.insertWidget(i, panel)
        parking.deleteLater()
        refresh(host)

    def mount(host):
        # Only replace our own generated panel, and only on a known layout.
        tabs = host.ribbon._tabs
        tab = tabs.get('Sheet Metal')
        other = tabs.get('Plugins')
        if not tab or not other or getattr(host, '_smp_state', None):
            return
        generated = other.panel(GROUP)
        if not generated:
            return
        items = {k[len(PREFIX):]: v for k, v in plugins.registry().commands.items()
                 if k.startswith(PREFIX)}
        if not items or len(generated.findChildren(W.QToolButton)) != len(items):
            return
        old = [tab.panel(title) for title in LAYOUT]
        if not all(old):
            return
        buttons = [b for p in old for b in p.findChildren(W.QToolButton)]
        native = {'@'+b.english(): b for b in buttons}
        if len(native) != len(buttons):
            return
        used = set()

        class Action(rb.RibbonSplitButton):
            def __init__(self, keys, small, panel):
                rows = []
                self.routes = {}
                for k in keys.split('|'):
                    if k in native:
                        b = native[k]
                        rows.append((k, LABELS.get(k, k[1:]), b.toolTip(), b.icon()))
                        self.routes[k] = b.click
                    elif k in items:
                        cmd = items[k]
                        rows.append((k, LABELS.get(k, cmd.title), cmd.description,
                                     ui._item_icon(cmd)))
                        # A menu choice must also become the next Repeat command.
                        repeat = W.QToolButton(parking)
                        repeat.setText(LABELS.get(k, cmd.title))
                        repeat.hide()
                        repeat.clicked.connect(lambda checked=False, ident=cmd.id:
                                               ui.run_command(host, ident))
                        def trigger(button=repeat):
                            rb._LastCommand.remember(button)
                            button.click()
                        self.routes[k] = trigger
                    else:
                        continue
                    if k in used:
                        raise ValueError('Duplicate ribbon action '+k)
                    used.add(k)
                key, title, tip, icon = rows[0]
                if len(rows) == 1 and key in ('@Sheet Metal Defaults', '@Punch', '@Contour Flange'):
                    title = key[1:]
                    rows[0] = key, title, tip, icon
                caption = title if small else CAPTIONS.get(title, title)
                rb.RibbonButton.__init__(self, 'box', caption, tip, False, panel)
                self.options = [(k, 'box', label, '') for k, label, _, _ in rows]
                self.current = key
                self.toggles = False
                self.small = small
                self.setIcon(icon)
                self.setAccessibleName(title)
                self.clicked.connect(lambda checked=False: self._pick(key))
                if len(rows) > 1:
                    menu = W.QMenu(self)
                    for k, label, desc, pic in rows:
                        act = menu.addAction(pic, label)
                        act.setToolTip(desc)
                        act.setData(k)
                        act.triggered.connect(lambda checked=False, pick=k: self._pick(pick))
                    menu.setToolTipsVisible(True)
                    self.setMenu(menu)
                    self.setPopupMode(W.QToolButton.MenuButtonPopup)
                if small:
                    self.setObjectName('RibbonSmallButton')
                    self.setIconSize(C.QSize(16, 16))
                    self.setFixedHeight(21)
                    self.setMinimumWidth(0)
                    self.set_compact(False)
                else:
                    self.setMaximumWidth(140)

            def set_compact(self, on):
                self.setToolButtonStyle(C.Qt.ToolButtonIconOnly if on else
                                        C.Qt.ToolButtonTextBesideIcon)
                self.setMaximumWidth((35 if self.menu() else 24) if on else 16777215)

            def _pick(self, key):
                self.routes[key]()

        class Panel(rb.RibbonPanel):
            def small_buttons(self):
                return [b for b in self.findChildren(Action) if b.small]

        parking = W.QWidget(host)
        parking.hide()
        added = []
        try:
            for title, columns in LAYOUT.items():
                panel = Panel(title, parking)
                panel.layout().setContentsMargins(3, 4, 3, 1)
                panel.body.setSpacing(1)
                added.append(panel)
                for col in columns:
                    small = isinstance(col, tuple)
                    group = col if small else (col,)
                    controls = [Action(keys, small, panel) for keys in group
                                if any(k in native or k in items for k in keys.split('|'))]
                    if not controls:
                        continue
                    if small:
                        holder = W.QWidget(panel)
                        holder.setFixedHeight(68)
                        stack = W.QVBoxLayout(holder)
                        stack.setContentsMargins(0, 0, 0, 0)
                        stack.setSpacing(1)
                        stack.setAlignment(C.Qt.AlignTop)
                        for control in controls:
                            stack.addWidget(control)
                    else:
                        holder = controls[0]
                    panel.body.addWidget(holder, 0, C.Qt.AlignTop)
            if used != set(native) | set(items):
                parking.deleteLater()
                return
            host._smp_state = (tab, tab.panels[:], parking, added, stack_work(tab))
            for panel in old:
                tab.panels.remove(panel)
                tab._layout.removeWidget(panel)
                panel.setParent(parking)
            for panel in added:
                panel.setParent(tab)
                tab.panels.append(panel)
                panel.show()
            tab.arrange(*ORDER)
            refresh(host)
            other.panels.remove(generated)
            other._layout.removeWidget(generated)
            generated.hide()
            generated.setParent(None)
            generated.deleteLater()
            other.fit()
        except Exception:
            if getattr(host, '_smp_state', None):
                restore(host)
            else:
                parking.deleteLater()
            import traceback
            traceback.print_exc()

    def rebuild(host):
        restore(host)
        original(host)
        if PREFIX+'providers' in plugins.registry().commands:
            mount(host)
        elif ui.build_tabs is rebuild:
            ui.build_tabs = original

    rebuild._smp_original = original
    ui.build_tabs = rebuild

    def first_build():
        # setup can run inside the initial call to the original build_tabs.
        if ui.build_tabs is rebuild:
            for host in W.QApplication.topLevelWidgets():
                if hasattr(host, 'ribbon') and hasattr(host.ribbon, '_tabs'):
                    mount(host)

    if isinstance(W.QApplication.instance(), W.QApplication):
        C.QTimer.singleShot(0, first_build)
    return True

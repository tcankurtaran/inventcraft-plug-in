"""Compatibility hooks scoped to imported IPT data, only in InventCraft 0.6.7."""
import json
from pathlib import Path
import inventcraft
from inventcraft.core import sheetmetal as sm
from inventcraft.core.features import FlangeFeature, FEATURE_TYPES


def reader():
    value = json.loads(Path(__file__).with_name('reader.json').read_text(encoding='utf8'))
    exe = Path(value['python'])
    if not exe.is_absolute() or not exe.is_file() or exe.name.lower()!='python.exe':
        raise RuntimeError('IPT okuyucusunun Python yolu bulunamadı. reader.json dosyasını kontrol edin.')
    return str(exe)


def install():
    if inventcraft.__version__ != '0.6.7':
        raise RuntimeError('IPT Bridge 0.7.0 için InventCraft 0.6.7 gerekli.')
    from . import sheet067, wall067
    defaults = sm.SheetMetalDefaults
    original = getattr(sm,'_ipt067_original',None)
    if original is None:
        if hasattr(defaults(), 'bend_table'):
            raise RuntimeError('Sac desteği çakışıyor.')
        original = (defaults.to_dict, defaults.from_dict, sm.flat_pattern,
                    FlangeFeature.field_dict, FlangeFeature.load_fields, FlangeFeature.build)
        sm._ipt067_original = original
    save, load, flat, fields, restore, build = original

    def save_sheet(self):
        result = save(self)
        if self.bend_table or getattr(self,'_ipt_model',False):
            result.update(bend_table=self.bend_table, ipt_model=True,
                          ipt_faces=getattr(self,'_ipt_faces',[]))
        return result

    def load_sheet(cls,data):
        obj = load(data)
        if obj is not None and data and ('bend_table' in data or data.get('ipt_model')):
            obj.bend_table = dict(data.get('bend_table') or {})
            obj._ipt_model = True
            obj._ipt_faces = data.get('ipt_faces') or []
        return obj

    def make_flat(doc):
        d = doc.sheet_metal
        if not d or not (getattr(d,'_ipt_model',False) or d.bend_table):
            return flat(doc)
        if 'ipt_solid_tool' not in FEATURE_TYPES:
            raise RuntimeError('IPT Bridge devre dışı. Açınım için eklentiyi etkinleştirin.')
        return sheet067.flat_pattern(doc)

    def wall_fields(self):
        result = fields(self)
        if getattr(self,'_ipt_roles',False):
            result['ipt_roles'] = True
        return result

    def wall_load(self,data):
        restore(self,data)
        self._ipt_roles = bool(data.get('ipt_roles'))

    def wall_build(self,ctx):
        if getattr(self,'_ipt_roles',False):
            return wall067.build(self,ctx)
        return build(self,ctx)

    defaults.bend_table = property(lambda self: self.__dict__.setdefault('_ipt_bends',{}),
                                   lambda self,v: setattr(self,'_ipt_bends',v))
    defaults.to_dict = save_sheet
    defaults.from_dict = classmethod(load_sheet)
    sm.flat_pattern = make_flat
    FlangeFeature.field_dict = wall_fields
    FlangeFeature.load_fields = wall_load
    FlangeFeature.build = wall_build
    from . import owners06
    owners06.install()

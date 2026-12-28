from inventcraft.plugin_api import Command
from inventcraft.core.features import FEATURE_TYPES
from .catalog import TASKS, providers
from .engine import PlusFeature


# Compatibility layout for other host versions.
TABS={
    'Sheet Metal +':(
        ('Create','new_sheet join_face bend located_fold'),
        ('Flange','flange_span contour_edge hem_span pair triple'),
        ('Form','roll transition roll_rip roll_flat'),
        ('Manage','edit migrate providers')),
    'Sheet Metal Tools':(
        ('Modify','cut normal_cut across ide'),
        ('Rip','rip rip_point rip_face'),
        ('Corner','round chamfer overlap rip_corner'),
        ('Flat Pattern','rule skin aside unfold refold flat_dxf'))
}


def setup(api):
    api.register_feature(PlusFeature)
    from .tables import install_contour_flat
    install_contour_flat()
    from . import contour_views
    contour_views.install()
    from .unified import install
    unified = install()
    try:
        mode=providers(api.data_folder,FEATURE_TYPES)
    except (ValueError,OSError):
        # A damaged preference file must not disable legacy model readers.
        mode={key:'plugin' for key in TASKS}
    def launch(ctx,key):
        if not ctx.interactive:
            raise ValueError('Sheet Metal Plus komutları parça penceresinde çalışır.')
        from .ui import run
        run(ctx,key,mode,api.data_folder)
    for tab,panels in TABS.items():
        for panel,group in panels:
            for key in group.split():
                if key=='edit':
                    title,note='Edit Feature','Model ağacındaki seçili unsuru düzenleyin.'
                elif key=='migrate':
                    title,note='Native Copy','Uygun delik, kesim, tam kenar flanşı, kıvırma ve merkezden katlama unsurlarını yeni dosyada yerleşik biçime çevirin.'
                elif key=='providers':
                    title,note='Command Sources','Güncelleme sonrası komutları InventCraft’a devredin.'
                elif mode[key]=='plugin':
                    task=TASKS[key]
                    title,note=task.title,task.help
                else:
                    continue
                api.add_command(Command(key,title,lambda ctx,key=key:launch(ctx,key),
                                        note,icon=key+'.svg',tab='Plugins' if unified else tab,
                                        panel='Sheet Metal Plus' if unified else panel))

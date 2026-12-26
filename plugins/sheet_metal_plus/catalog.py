"""Command definitions. Retiring a command never unregisters an old file reader."""
from dataclasses import dataclass
from pathlib import Path
import json


@dataclass(frozen=True)
class Task:
    title: str
    panel: str
    help: str
    native: tuple
    fields: tuple = ()
    pick: str = ''
    icon: str = 'sm_face'


CUT = (('mode', 'Kesim', ('Kalınlık', 'Tümünden', 'Mesafe', 'Sonrakine', 'Yüze kadar', 'İki yüz arası', 'Simetrik', 'İki yön')),
       ('reverse', 'Eskiz normalini ters çevir', True),
       ('distance', 'Derinlik veya toplam simetrik boy (mm)', '5'),
       ('second','İkinci yön (mm)','5'),('extend','Sınır yüzlerini uzat',False))
SPAN=(('span','Genişlik yöntemi',('İki uçtan','Ortala','Başlangıç ve genişlik','Tam kenar','Yüzler arasında','Yüzden genişlik')),
      ('first','Başlangıç payı (mm)','10'),('last','Bitiş payı (mm)','10'),
      ('width','Genişlik (mm)','40'),('swap','Uçları değiştir',False),
      ('end_style','Büküm rahatlatması',('Düz','Yuvarlak','Yırtma')),
      ('remnant','En küçük artık (mm, 0 kapalı)','Thickness / 2'),('relief','Yan rahatlatma (mm)','Thickness'),('relief_depth','Rahatlatma derinliği (mm)','Thickness / 2'),('flip','Ters yüz',False))
RADIUS=(('radius','İç yarıçap (mm)','BendRadius'),)
ANGLE=(('angle','Açı (°)','90'),)
SIDE=(('side','Profil hangi yüz?',('İç','Orta','Dış')),('new_body','Ayrı gövde',True))
BEND=RADIUS+(('trim','Gerektiğinde kısalt',True),
             ('choice','Çift büküm',('Otomatik','İki kenar sabit','45°','90°','Tam yarıçap','Açı')),
             ('angle','Kademe açısı (°)','90'),('anchor','Sabit kenar',('Orta','Birinci','İkinci')))
TASKS = {
    'skin': Task('Face Link','Açınım','Yüz eskizini gövdeye ve yüzün yönüne bağlayın veya bağı kaldırın.',
                 ('oriented_sheet_support',),(),'', 'plane'),
    'rule': Task('Sheet Metal Defaults','Açınım','Inventor 2017 sac kalınlığı, yarıçapı, rahatlatma değerleri ve açınım yöntemi.',
                 ('inventor_sheet_rule',),(),'', 'sm_face'),
    'join_face': Task('Face','Şekillendir','Levha kenarıyla çakışan bir çizgi içeren kapalı eskiz seçin. Boşluk varsa ana levhanın bağlantı kenarını da işaretleyin.',
                  ('bent_sheet_face','sheet_face_bend'),(('reverse','Yeni yüzün yönünü ters çevir',False),)+BEND+
                  (('relief_rule','Yan rahatlatma',('Sac kalınlığı','Özel')),('relief','Genişlik (mm)','Thickness'),
                   ('relief_depth','Ek derinlik (mm)','Thickness / 2'),
                   ('transition','Büküm geçişi',('Standart','Yok (eğri)','Kesişim','Düz çizgi','Yay','Büküme kadar')),
                   ('arc_radius','Geçiş yayı R (mm)','Thickness')),'face_profile','sm_face'),
    'triple': Task('Three-Bend Corner','Kenar','Tek bükümlü L sacın aynı ucunda, içte veya dışta kalan iki dik kenarı seçin. İlk bükümün iç yarıçapını kullanın. Rahatlatma Export Flat DXF üzerinde görünür.',
                   ('three_bend_corner',),(('mode','Açınım köşesi',('Olduğu gibi','Kesişim','Tam yuvarlak','Yarıçap')),
                   ('round','Köşe yarıçapı (mm)','Thickness'),('height','Dönüş yüksekliği (mm)','20'),
                   ('gap','Gönye boşluğu (mm)','Thickness'),('flip','İki kenarı ters çevir',False))+RADIUS,'edges','sm_corner'),
    'pair': Task('Corner Flange','Kenar','Düz levhada ortak köşeli iki dik kenar seçin. İki duvar da 90° bükülür. Bir kanat için bükümün iç veya dış silindirini seçin. Üretim konturu için Export Flat DXF kullanın.',
                 ('paired_corner_flange',),(('style','Rahatlatma',('Kare','Yuvarlak','Teğet yuvarlak','Yırtma','Doğrusal kaynak','Büküme kadar','Yay kaynağı','Kesişim ucu')),
                 ('size','Kenar veya çap (mm)','Thickness * 3'),('location','Merkez',('Kesişim','Köşe noktası','Özel')),
                 ('offset','Dış köşeden iki yönde (mm)','Thickness'),('gap','Aralık (mm)','Thickness'),
                 ('height','Dış yükseklik (mm)','30'),('flip','Ters yön',False))+RADIUS,'edges','sm_corner'),
    'rip_point': Task('Point Rip','Kesim','Düz yüzü seçin. Eskize bir sınır noktası veya karşılıklı kenarlarda iki nokta yerleştirin. Tek noktada yarık kenara dik açılır.',
                      ('point_rip',),(('gap','Aralık (mm)','Thickness'),('side','Konum',('Orta','Sol','Sağ'))),'face_sketch','split'),
    'rip_face': Task('Face Extents Rip','Kesim','Seçilen yüzün tamamını sac kalınlığınca kaldırır. Düz yüz veya bükümün iç veya dış yüzünü seçin.',
                     ('face_rip',),(),'face','split'),
    'normal_cut': Task('Cut Normal','Kesim','Kapalı eskiz ve izdüşümün değeceği yüzleri seçin. Kesim her yüzün kendi normalini izler.',
                       ('sheet_normal_cut',),(('mode','Kesim',('Kalınlık','Mesafe')),('depth','Derinlik (mm)','Thickness / 2')),
                       'faces_sketch','extrude'),
    'flat_dxf': Task('Export Flat DXF','Açınım','Inventor 2017 düzeni iç delik, büküm yönü, form ve takım katmanlarını ayırır. Standart düzen formlarda yalnız merkez işareti verir. Birim mm.',
                     ('flat_punch_representation',),(('layout','Katman düzeni',('Standart','Inventor 2017')),
                     ('tangents','Inventor · Büküm teğetleri',True),('centres','Inventor · Yay merkezleri',True),
                     ('ipt_radius','Inventor · IPT gönye R (0 = kapalı)','0'),('backside','Inventor · Arka yüzden çiz',False),
                     ('mark','Standart · Merkez işareti kolu (mm)','1'),
                     ('bends','Büküm çizgileri',True),('review','Kaydetmeden önce incele',True)),'','sm_flat'),
    'ide': Task('Punch Tool','Kesim','Yüzey eskizindeki nokta veya daire merkezlerine uygulanır. Ok sacın dışına bakmalı. Ölçülerin kaynağı Inventor 2017 kataloğudur.',
                ('ide_punch',),(('angle','Dönüş (°)','0'),('flip','Normal yönünü çevir',False),
                ('display','DXF önizlemesinde',('Varsayılan','Kontur','Merkez','Kontur ve merkez')),('across_bends','Büküm üzerinden zımbala',False),('adapt','Kesiciyi kalınlığa uyarla',False),('custom','Kesici ölçülerini değiştir',False),
                ('wide','Genişlik (mm)','10'),('long','Boy (mm)','20')),'sketch','punch'),
    'roll_rip': Task('Rip Roll','Geçiş','Son kapalı rulo veya düzgün geçişte, küçük nötr çap üzerinde belirtilen kiriş aralığını açar.',
                     ('roll_rip',),(('gap','Aralık (mm)','Thickness'),('azimuth','Yön açısı (°)','0')),'','split'),
    'roll_flat': Task('Unroll','Geçiş','Açık silindiri dikdörtgene, koniyi daire dilimine açar. Dik kesim sonrası Refold kullanın. Konide tam derinlikte tek çevrimli kesimler kullanın.',
                      ('unroll',),(),'', 'sm_flat'),
    'roll': Task('Contour Roll','Geçiş','Açık profil ve yardımcı dönme eksenini aynı eskize çizin. Özel silindir için ikinci bir paralel yardımcı doğru çizin. İlk çizgi dönme eksenidir.',
                 ('contour_roll',),(('angle','Rulo açısı (°)','270'),
                 ('way','Dönüş',('İleri','Geri','Simetrik')),
                 ('method','Açma hesabı',('Merkez','K faktörü','Nötr yarıçap','Açılmış boy','Özel silindir')),
                 ('custom','Nötr R veya boy (mm)','50'),('swap_axis','İkinci çizgiyi eksen yap',False),
                 ('middle_bends','Orta profili bük',True))+RADIUS+SIDE,'sketch','revolve'),
    'transition': Task('Lofted Flange','Geçiş','İki bitmiş eskiz seçin. Abkant için iki paralel düzlemde daire, yay, karşılıklı kenarları paralel açık çizgi profilleri veya dikdörtgen kullanın. Açık kesitlerin uçları yarığı belirler. Merkezler farklı olabilir.',
                       ('lofted_flange',),(('output','Yöntem',('Düzgün','Abkant')),
                       ('control','Dilim hesabı',('Sayı','Kiriş sapması','Yüz açısı','Kiriş uzunluğu')),
                       ('limit','Sınır (mm veya °)','2'),('count','Dilim sayısı','12'),('converge','Açık dikdörtgen–yay bükümlerini köşeye yönelt',True),('corner','Dikdörtgen–daire köşe payı (mm)','10'),('gap','Yarık (mm)','1'))+RADIUS+SIDE,'sketch_pair','loft'),
    'new_sheet': Task('Face (New Body)','Şekillendir','Kapalı eskizden ayrı bir sac gövde üretin. Kalınlığı parça ayarı belirler.',
                      ('multi_sheet_face',),(('reverse','Yönü ters çevir',False),),'sketch','sm_face'),
    'bend': Task('Bend','Şekillendir','İki paralel serbest kenar seçin. Kademede iki kenarı birden sabitleyebilirsiniz. Tam yarıçap, aynı yöne bakan sac uçlarını 180° döndürür.',
                 ('sheet_bend','join_bend'),BEND,'edges','sm_fold'),
    'rip_corner': Task('Rip Corner','Köşe','Birbirine dik, birleşik iki sac duvarın keskin dış köşe kenarını seçin. Tek taraflı seçim bir duvarı tam boyda bırakır.',
                     ('corner_rip',),(('mode','Açılacak taraf',('İki taraf','Birinci','İkinci')),('gap','Boşluk (mm)','Thickness / 2')),'edges','sm_corner'),
    'overlap': Task('Corner Seam','Köşe','Dik duvarların köşede birbirine bakan iki kalınlık dışı kenarını seçin.',
                    ('overlap_seam',),(('mode','Dikiş',('Bindirme','Açık')),('basis','Açık dikiş ölçümü',('Mastar','Yüz ve kenar')),('percent','Bindirme (%)','100'),('gap','Aralık (mm)','Thickness / 2'),
                    ('flip','İkinci kenarı uzat',False)),'edges','sm_corner'),
    'flange_span': Task('Flange','Kenar','Düz kenar seçin. Genişlik sınırı için kenara dik yüzleri, yükseklik sınırı için bitiş düzlemine paralel yüzü Ctrl ile ekleyin.',
                        ('partial_flange',), (('height','Yükseklik (mm)','30'),)+ANGLE+RADIUS+
                        (('place','Büküm konumu',('İçeride','Bitişik','İç yüze göre','Teğet','İç kenar','Dış kenar')),
                         ('datum','Yükseklik referansı',('Dış','İç','Teğet','Dış dik','İç dik','Yüze kadar')),('clearance','Yüzden geri çekme (mm)','0'))+SPAN,'edges','sm_flange'),
    'hem_span': Task('Hem','Kenar','Tek ve çift tipte boşluk ve boy, damla ve ruloda iç yarıçap ve açı girin.',
                     ('partial_hem',),(('style','Tip',('Tek','Çift','Damla','Rulo')),
                     ('value1','Boşluk veya R (mm)','Thickness / 2'),('value2','Boy veya açı','Thickness * 5'))+SPAN,'edges','sm_hem'),
    'contour_edge': Task('Contour Flange','Kenar','İlk kenara dik açık bir çizgi ve teğet yay zinciri seçin. Aynı yüzde birden çok kenar seçebilirsiniz. Bitişik tam kenarlarda gönye kullanın.',
                         ('attached_contour_flange',),RADIUS+(('skin','Eskizin gösterdiği yüz',('Dış','Orta','İç','Önceki sürüm')),('reverse','Profili diğer uçtan başlat',False),
                         ('mitre','Otomatik gönye',True),('seam','Gönye aralığı (mm)','Thickness / 2'))+SPAN,
                         'edge_sketch','sm_contour'),
    'located_fold': Task('Fold','Şekillendir','Tek çizgili yüz eskizi seçin. Büküm bandının başlangıcını çizgiye göre ayarlayın.',
                         ('located_fold',),ANGLE+RADIUS+(('location','Çizgi konumu',('Orta','Başlangıç','Bitiş','Dış kesişim','İç kesişim')),
                         ('fixed','Sabit tarafı değiştir',False),('flip','Büküm yönünü değiştir',False)),'sketch','sm_fold'),
    'across': Task('Cut Across Bend','Kesim','Kapalı eskizi sabit düz yüze çizin. Kontur açılmış malzeme boyunca kesilir, sonra sac yeniden katlanır.',
                   ('cut_across_bends',), (('extent','Derinlik',('Tam kat','Eskiz tarafından','Karşı taraftan')),
                   ('depth','Cep derinliği (mm)','Thickness / 2')), 'sketch','extrude'),
    'unfold': Task('Unfold', 'Şekillendir', 'Bir düz yüz sabit kalır. Yüz seçmezseniz A yüzü veya ana yüz kullanılır. Yalnız bazı bükümleri açmak için silindirik yüzlerini de seçin.',
                   ('unfold','sheet_unfold'), (), 'optional_faces','sm_flat'),
    'refold': Task('Refold', 'Şekillendir', 'Son açmadaki bükümleri geri katlar. Rulo ve bükümler için sırayla iki kez kullanın. Tümü için boş bırakın. Kısmi katlamada numaraları boşlukla ayırın.',
                   ('refold','sheet_refold'), (('ids','Büküm numaraları',''),), '', 'sm_fold'),
    'cut': Task('Cut', 'Kesim', 'Bitmiş kapalı eskiz kullanın. Yüze kadar için hedefi, iki yüz arası için önce başlangıcı sonra bitişi Ctrl ile seçin.',
                ('sheet_cut',), CUT, 'sketch', 'extrude'),
    'round': Task('Corner Round', 'Köşe', 'Sac kalınlığı yönündeki bir veya birkaç düz köşe kenarını seçin.',
                  ('corner_round',), (('radius', 'Yarıçap (mm)', '3'),), 'edges', 'fillet'),
    'chamfer': Task('Corner Chamfer', 'Köşe', 'Kalınlık kenarlarını seçin. İlk uzaklık komşu yüzün referansıdır.',
                    ('corner_chamfer',), (('mode', 'Yöntem', ('Eşit', 'İki uzaklık', 'Uzaklık ve açı')),
                    ('distance', 'İlk uzaklık (mm)', '3'), ('second', 'İkinci uzaklık (mm)', '2'),
                    ('angle', 'Açı (°)', '45'), ('flip', 'Referans tarafını değiştir', False)), 'edges', 'chamfer'),
    'aside': Task('Define A-Side', 'Açınım', 'Açınım için sabit kalacak tek düz yüzü seçin.',
                  ('a_side', 'define_a_side'), (), 'face', 'sm_flat'),
    'rip': Task('Rip', 'Kesim', 'Düz yüz üzerinde başlangıç ve bitişi belirleyen tek bir çizgi eskizi seçin.',
                ('rip','sheet_rip'), (('gap', 'Aralık (mm)', 'Thickness'),
                  ('side', 'Konum', ('Orta', 'Sol', 'Sağ')),
                  ('extent', 'Boy', ('İki nokta', 'Yüz boyunca'))), 'sketch', 'split'),
}


def match_native(task,registry):
    return next((n for n in task.native if n in registry and
                 getattr(registry[n],'__module__','').startswith('inventcraft.core.')), '')


def providers(folder, registry):
    """Missing API signatures never silently replace a feature. Opt-out survives updates."""
    file = Path(folder) / 'providers.json'
    prefs = json.loads(file.read_text(encoding='utf-8-sig')) if file.is_file() else {}
    if not isinstance(prefs, dict) or any(v not in ('auto','plugin','native','off') for v in prefs.values()):
        raise ValueError('providers.json içinde auto, plugin, native veya off kullanın.')
    answer = {}
    for key, task in TASKS.items():
        match = match_native(task,registry)
        policy = prefs.get(key, 'auto')
        if policy == 'native' and not match:
            answer[key] = 'plugin'
        elif policy == 'off':
            answer[key] = 'off'
        elif match and policy != 'plugin':
            answer[key] = 'native/' + match
        else:
            answer[key] = 'plugin'
    return answer

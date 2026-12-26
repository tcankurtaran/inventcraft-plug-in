import math
from inventor_data import corner_capture as capture

def install(d,h,m,source,getcase):
    from inventcraft.core import fileio
    from inventcraft_plugin_ipt_bridge.ipt_history import minus,pack
    from dataclasses import replace
    attrs={r['Name']:r for r in m['Features']}
    for i,row in enumerate(h['features']):
        if row['kind']!='flange' or len(row['edges'])<2: continue
        name=row['name']
        chain=list(d.features)
        features={f.name:f for f in chain}
        if name+' profil' not in features: continue
        spec=attrs[name]
        a,r,t=[spec[b+'Parameter'] for b in ('angle','bend','height')]
        params={p['Name']:p for p in m['Parameters']}
        angle=round(math.degrees(float(params[a]['Value'])),8)
        radius=round(10*float(params[r]['Value']),8)
        height=round(10*float(params[t]['Value']),8)
        d.params.add('IC_'+a,str(angle),unit='deg',comment=name+' açı')
        d.params.add('IC_'+r,str(radius),comment=name+' iç R')
        def different(x,y):
            return f'abs(IC_{a} - {x}) > 0.000001 or abs(IC_{r} - {y}) > 0.000001'
        cut=features[name+' kesim']
        join=features[name+' büküm']
        mirror,=[f for f in chain if f.type_name=='mirror' and cut.id in f.parents]
        if set(mirror.parents)!={cut.id,join.id,features[name].id}:
            raise ValueError('Büküm aynası ayrılamadı')
        default=different(angle,radius)
        for f in (cut,join,features[name+' profil'],features[name],mirror):
            f.suppress_if=default
        before=fileio.read_shape(str(source/(str(i-1)+'.step')))
        cases=[]
        import json
        from inventcraft.core.features import SketchFeature,ExtrudeFeature
        from arms07 import arms
        from editable import lip
        start=d.features.index(cut)
        pairs=[(angle-5,radius),(angle+5,radius),(angle,radius*1.5),(angle,radius*2)]
        more=source.parents[1]/'Bends'/'extra.json'
        if more.is_file():
            for mm in json.loads(more.read_text('utf8')):
                x,y=map(float,mm)
                if not (45<x<135 and 0<y<1000) or (x,y) in pairs+[(angle,radius)]:raise ValueError('Büküm sınırı')
                pairs.append((x,y))
            if len(pairs)>24:raise ValueError('Çok fazla büküm seçeneği')
        for j,(x,y) in enumerate(pairs):
            label=f'{name} {x:g}° R{y:g}'
            changes={k:v for k,v,u in ((a,x,angle),(r,y,radius)) if abs(v-u)>1e-7}
            out=getcase(j,name,changes)
            after=fileio.read_shape(str(out/'after.step'))
            cond=different(x,y)
            ids=[]
            joined=minus(after,before,tool=True)
            if abs(x-90)<1e-7:
                sk,roots,rev=lip(row,joined,h['thickness'],height,'IC_'+t)
                sk.name=label+' profil'
                profiles=[sk]
            else:
                roots,profiles=arms(joined,h['thickness'],height,'IC_'+t,label)
                rev=True
            def add(f):
                f.suppress_if=cond
                d.add_feature(f,d.features.index(cut))
                if f.type_name!='sketch':ids.append(f.id)
                return f
            for op,seed,shape in [('cut',cut,minus(before,after,tool=True)),('join',join,roots)]:
                add(replace(seed,id=0,name=label+(' kesim' if op=='cut' else ' kök'),operation=op,payload=pack(shape)))
            for k,sk in enumerate(profiles,1):
                sf=add(SketchFeature(name=sk.name,sketch=sk))
                add(ExtrudeFeature(name=label+' uç '+str(k),sketch_id=sf.id,operation='join',
                                   distance='Thickness',reversed=rev))
            d.add_feature(replace(mirror,id=0,parents=ids,name=label+' ayna',suppress_if=cond),
                          d.features.index(mirror))
            cases.append(dict(angle=x,radius=y,height=height,skip=cond,changes=changes))
        # Hole positions may follow either the fixed edge or its setback.
        # The measured spans give the pitch fractions. Retain separate
        # expressions on walls whose single-edge setback is already bound.
        from span import translate
        inset=f'((IC_{r}+Thickness)*tan(IC_{a}/2) - {radius+h["thickness"]})'
        for feat in h['features']:
            if feat['kind'] not in ('tool','punch') or feat.get('sketch') not in features:
                continue
            f=features[feat['sketch']]
            for pid,(slope,reverse) in getattr(f,'pitch',{}).items():
                pt=f.sketch.points[pid]
                if abs(reverse-slope)>1e-7:
                    translate(f.sketch,pt,f'max(0,-{inset})',2*slope)
                    translate(f.sketch,pt,f'min(0,-{inset})',2*reverse)
                else:
                    translate(f.sketch,pt,inset,-2*slope)
        # Fail before any machining if the requested combination has no exact tool.
        invalid=' and '.join('('+c+')' for c in [default]+[v['skip'] for v in cases])
        from inventcraft.core.features import MoveFeature
        valid='not ('+invalid+')'
        # Parameters also evaluates dimensions on suppressed features.
        d.add_feature(MoveFeature(name=name+' · ölçü aralık dışı, InventCraft Bend kullanın',
                                  suppress_if=valid,dz='0 if '+valid+' else Desteklenmeyen_bukum_olculeri'),
                      start)
        return dict(cases=cases,keys=[a,r,t],default=[angle,radius,height])
    return {}

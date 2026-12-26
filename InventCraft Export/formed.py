"""Parametric extensions on the end sections of paired sheet-metal returns."""
import json, math
from pathlib import Path
from inventcraft.core import kernel,fileio
from inventcraft.core.features import SketchFeature,ExtrudeFeature,FlangeFeature,plane_from_face
from inventcraft.core.sketch import SketchPlane,Sketch
from inventcraft.core.naming import RefSet
from inventcraft_plugin_ipt_bridge import ipt_history as geo, ipt_build
from editable import bind,drive


def near(a,b):
    return abs(a-b)<1e-5


def add(d,f):
    d.add_feature(f)
    r=d.rebuild()
    if not r.ok or r.warnings:raise ValueError(f.name,r.errors,r.warnings)
    return f


def require(ok,msg):
    if not ok:raise ValueError(msg)


def arc(sk,c,r,a,b):
    sk.add_arc(c,r,math.radians(a),math.radians(b))


def outline(sk,side,root,tip,z,top,t,r):
    """L section at the end of a straight return, tangent to both planar flanks."""
    outer=r+t
    cx=root+side*outer
    cy=z+outer
    sk.add_line((root,top),(root,cy))
    sk.add_line((root,top),(root+side*t,top))
    sk.add_line((root+side*t,top),(root+side*t,cy))
    for radius in (r,outer):
        arc(sk,(cx,cy),radius,*((180,270) if side>0 else (270,360)))
        sk.add_line((cx,cy-radius),(tip,cy-radius))
    sk.add_line((tip,z),(tip,z+t))


def expr(value,delta):
    return f'{value:.12g} + ({delta})' if delta else f'{value:.12g}'


class Returns(geo.History):
    def __init__(self,source,plan,meta):
        super().__init__(source,plan['history'])
        self.plan=plan
        self.plan_probes=json.loads((source.parent.parent/'Probes.json').read_text('utf8'))
        self.attrs={f['Name']:f for f in meta['Features']}
        self.params={p['Name']:(p['Expression'],10*float(p['Value'])) for p in meta['Parameters'] if p['Units']=='mm'}
        self.t=self.record['thickness']
        self.rad=self.record['radius']
        self.rows=self.record['features']
        pos,=[i for i,row in enumerate(self.rows) if row['kind']=='unmapped' and row['type']==83910656]
        require(pos>=5 and self.rows[pos+1]['kind']=='flange','Uç profili yok')
        self.pos=pos
        self.walls,self.returns=self.rows[pos-4:pos-2],self.rows[pos-2:pos]
        require(all(f['kind']=='flange' and len(f['edges'])==1 and f['position']=='inside'
                    for f in self.walls+self.returns),'Paralel duvarlar bekleniyor')
        require(len(self.rows[pos+1]['edges'])==2,'İki uç kenarı bekleniyor')

    def height(self,row):
        return self.attrs[row['name']]['heightParameter']

    def configure(self,d):
        super().configure(d)
        k,l=map(self.height,self.walls)
        require(near(self.params[k][1],self.params[l][1]),'Duvar yükseklikleri farklı')
        self.wall=bind(d,self.params,k)
        self.wall_delta=self.wall+' - '+str(self.params[k][1])
        self.sides={}
        for f in self.returns:
            a,b=f['edges'][0]
            require(near(a[0],b[0]) and near(a[2],b[2]) and near(-a[2],self.params[k][1]),'Dönüş ekseni')
            key=self.height(f)
            self.sides[f['name']]=(a[0],a[2],bind(d,self.params,key),self.params[key][1])
        self.length=self.attrs[self.rows[self.pos]['name']]['distanceParameter']
        self.extension=bind(d,self.params,self.length)
        self.delta_y=self.extension+' - '+str(self.params[self.length][1])

        self.probes(d)

    def extend(self,d,row):
        t,r=self.t,self.rad
        nextrow=self.rows[self.pos+1]
        roots=nextrow['edges']
        self.station=y=min(pt[1] for e in roots for pt in e)
        require(near(max(pt[1] for e in roots for pt in e)-y,self.params[self.length][1]),'Uç boyu')
        sk=Sketch(SketchPlane((0,y,0),(0,-1,0),(1,0,0),'XZ'),row['name']+' profil')
        self.top_delta={}
        # Older plans store the sketch's two height/thickness pairs in
        # parameter order just before the extrusion distance.
        order=list(self.params)
        heights=order[order.index(self.length)-4:order.index(self.length):2]
        require(len(heights)==2,'Uç ölçüleri')
        for name,(root,z,key,nominal) in self.sides.items():
            side=1 if root>0 else -1
            (a,b),=[e for e in roots if near(e[0][0],root+side*t)]
            top=a[2]
            name=heights[int(side>0)]
            require(near(self.params[name][1],top-z),'Uç yüksekliği')
            self.top_delta[side]=f'{bind(d,self.params,name)}-{top-z}-({self.wall_delta})'
            tip=root+side*nominal
            begin=set(sk.points)
            outline(sk,side,root,tip,z,top,t,r)
            for i in sorted(set(sk.points)-begin):
                p=sk.points[i]
                delta=f'{side}*({key}-{nominal})' if near(p.x,tip) else ''
                drive(sk,i,[expr(p.x,delta),expr(p.y,self.top_delta[side] if near(p.y,top) else '-('+self.wall_delta+')')])
        sf=add(d,SketchFeature(name=sk.name,sketch=sk))
        add(d,ExtrudeFeature(name=row['name'],operation='join',sketch_id=sf.id,distance=self.extension,reversed=True))

    def lips(self,d,row):
        # Derive the end clearance from the cut side faces of the reference.
        t=self.t
        y=self.station
        expected=fileio.read_shape(str(self.folder/(str(self.pos+1)+'.step')))
        verts=[kernel.vertex_point(v) for v in kernel.vertices(expected)]
        sk=Sketch(SketchPlane((0,y,0),(0,-1,0),(1,0,0),'XZ'),row['name']+' rahatlatma')
        start=[]
        for a,b in row['edges']:
            x,_,top=a
            side=1 if x>0 else -1
            values=[pt for pt in verts if near(pt[0],x) and pt[1]>y+1e-4 and pt[2]<top-1e-5]
            yy=min(pt[1] for pt in values)
            end=min(pt[2] for pt in values if near(pt[1],yy))
            start.append(yy)
            ids=set(sk.points)
            sk.add_rectangle((x,end),(x-side*t,top))
            for i in sorted(set(sk.points)-ids):
                p=sk.points[i]
                drive(sk,i,[str(p.x),expr(p.y,self.top_delta[side])])
        require(near(*start),'Asimetrik rahatlatma')
        sf=add(d,SketchFeature(name=sk.name,sketch=sk))
        add(d,ExtrudeFeature(name=row['name']+' kesim',operation='cut',sketch_id=sf.id,distance=str(start[0]-y),reversed=True))
        edges=[]
        for a,b in row['edges']:
            target=[a[0],start[0],a[2],a[0],max(a[1],b[1]),a[2]]
            hit,=[edge for edge in kernel.edges(d.shape) if math.dist(geo.box(edge),target)<1e-4]
            edges.append(hit)
        refs=RefSet()
        refs.capture_from(d.shape,'edge',edges)
        key=bind(d,self.params,self.height(row))
        # At contact the two lips close a loop. Even a valid folded solid
        # can then produce an incomplete development (two of six bend lines).
        span=abs(row['edges'][0][0][0]-row['edges'][1][0][0])
        height=f'{key} if (2*{key} < {span:.12g} and {key} > 0) else Flans_uclari_arasinda_bosluk_birakin'
        f=FlangeFeature(name=row['name'],edges=refs,height=height,
                        flipped=row['flipped'],position=row['position'],bend_radius=row['radius'])
        f._ipt_roles=True
        add(d,f)

    def probes(self,d):
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.GeomAbs import GeomAbs_Cylinder
        self.samples=[]
        for f in self.returns:
            key=self.height(f)
            p=self.plan_probes['refs'][key]
            require(Path(p['file']).name==p['file'] and p['file'].endswith('.step'),'Referans yolu')
            shape=fileio.read_step(str(self.folder.parent.parent/p['file']))
            points=[kernel.vertex_point(v) for v in kernel.vertices(shape)]
            for face in kernel.faces(shape):
                s=BRepAdaptor_Surface(face)
                if s.GetType()==GeomAbs_Cylinder:
                    c=s.Cylinder()
                    if abs(c.Axis().Direction().Z())>.999:
                        x,y,_=c.Location().Coord()
                        points.append((x,y,None))
            nominal=self.params[key][1]
            self.samples.append((points,bind(d,self.params,key),nominal,p['target']-nominal))

    def motion(self,row,point):
        # Probe the final STEP, including holes intersected by later punches.
        x,y,z=point
        dx=[]
        if near(z,self.t-self.params[self.height(self.walls[0])][1]):
            for points,key,nominal,delta in self.samples:
                if row['kind']=='tool':
                    width=self.params[next(iter(row['inputs']))][1]
                    candidates=[u-width/math.sqrt(3) for u,v,w in points if w is not None and near(v,y) and near(w,z)]
                else:
                    candidates=[u for u,v,w in points if w is None and near(y,v)]
                factors=[k for k in (-1,-.5,0,.5,1) if any(near(x+delta*k,u) for u in candidates)]
                require(len(factors)==1,('Belirsiz zımba konumu',row['name'],point,factors))
                if factors[0]:dx.append(f'{factors[0]}*({key}-{nominal})')
        dy=self.delta_y if any(c[1]>self.station for c in row['centres']) else ''
        return (' + '.join(dx),dy)

    def punch(self,d,row):
        from OCP.TopAbs import TopAbs_REVERSED
        face,=[f for f in kernel.faces(d.shape) if math.dist(geo.box(f),row['support'])<1e-4]
        refs=RefSet()
        refs.capture_from(d.shape,'face',[face])
        plane=plane_from_face(face)
        sk=Sketch(plane,row['sketch'])
        sf=SketchFeature(name=sk.name,sketch=sk)
        sf.face_ref,=refs
        key,=row['inputs']
        size=bind(d,self.params,key)
        nominal=self.params[key][1]
        hexagon=row['kind']=='tool'
        if hexagon:require(key.endswith(':d3') and row.get('curves'),'Altıgen zımba tanınmadı')
        for centre in row['centres']:
            delta=self.motion(row,centre)
            xy=plane.to_2d(centre)
            ids=[]
            for j in range(6 if hexagon else 1):
                angle=math.pi*j/3
                xy1,expressions=[],[]
                for value,axis in zip(xy,[plane.xdir,plane.ydir]):
                    terms=[f'{k:.12g}*({s})' for k,s in zip(axis,delta) if s and abs(k)>1e-8]
                    a=(axis[0]*math.cos(angle)+axis[1]*math.sin(angle))/math.sqrt(3) if hexagon else 0.
                    xy1.append(value+a*nominal)
                    if abs(a)>1e-8:terms.append(f'{a:.15g}*{size}')
                    expressions.append(expr(value,' + '.join(terms)))
                if hexagon:
                    pid=sk.add_point(*xy1)
                    ids.append(pid)
                else:
                    cid=sk.add_circle(xy1,nominal/2)
                    sk.add_constraint('diameter',entities=[cid],expression=size)
                    pid=sk.entities[cid].points[0]
                if hexagon or any(delta):drive(sk,pid,expressions)
            for a,b in zip(ids,ids[1:]+ids[:1]):sk.add_line_ids(a,b)
        add(d,sf)
        add(d,ExtrudeFeature(name=row['name'],operation='cut',sketch_id=sf.id,distance='Thickness',
                             reversed=face.Orientation()!=TopAbs_REVERSED))

    def apply(self,index,row,doc,operation):
        name=row['name']
        if index==self.pos:self.extend(doc,row)
        elif index==self.pos+1:self.lips(doc,row)
        elif row['kind'] in ('tool','punch'):self.punch(doc,row)
        else:
            if row['kind']=='hole':
                names=list(self.params)
                preceding=[next(iter(r['inputs'])) for r in self.rows[:index] if r.get('inputs')]
                prev=preceding[-1] if preceding else self.height(self.rows[self.pos+1])
                key=next(k for k in names[names.index(prev)+1:] if near(self.params[k][1],row['diameter']))
                row=dict(row,hole_diameter=bind(doc,self.params,key))
            if row in self.walls:row=dict(row,height=self.wall)
            if row in self.returns:row=dict(row,height=self.sides[name][2])
            operation(row)
        self.steps.append(dict(name=name,kind=row['kind'],mode='native'))
        if abs(geo.volume(doc.shape)-row['volume'])>.002:raise ValueError('Hacim',name,geo.volume(doc.shape)-row['volume'])

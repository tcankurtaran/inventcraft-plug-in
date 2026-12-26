"""Ordered correspondence of straight panels in an open sheet contour (mm)."""
from math import dist, isfinite, atan2, sin, cos

EPS = 1e-5


def station(p, a, b):
    return sum((p[j]-a[j])*(b[j]-a[j]) for j in (0,1))/dist(a,b)**2


def lerp(a,b,t):
    return tuple(x+(y-x)*t for x,y in zip(a,b))


def turn(a,b,c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def clean(points):
    if len(points)>1000 or len(points)<3:
        raise ValueError('Geçersiz köşe sayısı')
    result=[]
    for p in points:
        if not all(map(isfinite,p)) or any(dist(p,q)<EPS for q in result):
            raise ValueError('Geçersiz veya yinelenen köşe')
        if len(result)>1:
            a,b=result[-2:]
            if abs(turn(a,b,p))<=1e-8*dist(a,p):
                if not 0<station(b,a,p)<1:
                    raise ValueError('Kendi üzerine dönen kenar')
                result.pop()  # a redundant straight grip is not a physical bend
        result.append(p)
    if len(result)<3:raise ValueError('Bükümlü profil kalmadı')
    for i,(a,b) in enumerate(zip(result,result[1:])):
        for c,d in zip(result[i+2:],result[i+3:]):
            if (max(min(a[0],b[0]),min(c[0],d[0]))<=min(max(a[0],b[0]),max(c[0],d[0]))
                and max(min(a[1],b[1]),min(c[1],d[1]))<=min(max(a[1],b[1]),max(c[1],d[1]))
                and turn(a,b,c)*turn(a,b,d)<=0 and turn(c,d,a)*turn(c,d,b)<=0):
                raise ValueError('Kesişen profil')
    return result


class Panels:
    """Map each original panel to one or several intervals on the new chain."""
    def __init__(self, old, incoming):
        self.old=old
        new=self.new=clean(incoming)
        self.spans=[[] for _ in old[:-1]]
        self.links=[]
        self.nodes={}
        anchors=[]
        for i,p in enumerate(old):
            hits=[j for j,q in enumerate(new) if dist(p,q)<EPS]
            if len(hits)>1:raise ValueError('Belirsiz köşe')
            if hits:anchors.append((i,hits[0]))
        ends=[(0,0),(len(old)-1,len(new)-1)]
        if len(old)!=len(new) and not all(pair in anchors for pair in ends):
            raise ValueError('Uç köşe değişti, profil doğrulanamadı')
        anchors=sorted(set(anchors+ends))
        for (i,j),(k,l) in zip(anchors,anchors[1:]):
            if k<=i or l<=j:raise ValueError('Köşe sırası veya yönü değişti')
            self.nodes[j]=i
            self.nodes[l]=k
            if k-i==l-j:
                for n in range(k-i):
                    self.nodes[j+n]=i+n
                    self.spans[i+n].append((0.,1.,j+n,0.,1.))
            elif k-i==1:
                t=self.breaks(new[j:l+1],old[i],old[k])
                for n in range(l-j):
                    self.spans[i].append((t[n],t[n+1],j+n,0.,1.))
            elif l-j==1:
                t=self.breaks(old[i:k+1],new[j],new[l])
                for n in range(k-i):
                    self.spans[i+n].append((0.,1.,j,t[n],t[n+1]))
            else:
                raise ValueError('Aynı bölgede birden çok belirsiz köşe değişti')
        self.topology=any(len(s)!=1 or s[0][3:]!=(0.,1.) for s in self.spans)
        self.delta=len(new)-len(old)

    @staticmethod
    def breaks(path,a,b):
        t=[0.]+[station(p,a,b) for p in path[1:-1]]+[1.]
        if any(y-x<=1e-7 for x,y in zip(t,t[1:])):
            raise ValueError('Panel sınırları tekil değil')
        return t

    def apply(self,sketch,points):
        lines=[e for e in sketch.entities.values() if not e.construction]
        if self.topology and (len(lines)!=len(sketch.entities) or sketch.projections
                or sketch.patterns or sketch.constraints or len(sketch.points)!=len(points)):
            raise ValueError('Ek bağımlılığı olan kontur otomatik bölünemiyor')
        ids=[]
        for j,v in enumerate(self.new):
            xy=sketch.plane.to_2d((*v,sketch.plane.origin[2]))
            if j in self.nodes:
                i=self.nodes[j]
                p=points[i]
                if dist(v,self.old[i])>1e-7:p.x,p.y=xy
                ids.append(p.id)
            else:ids.append(sketch.add_point(*xy))
        if not self.topology:return
        for p in points:
            if p.id not in ids:del sketch.points[p.id]
        sketch.entities.clear()
        # Keep original IDs for untouched spans and the first child of a split.
        keep={}
        for i,spans in enumerate(self.spans):keep.setdefault(spans[0][2],lines[i])
        for j,(a,b) in enumerate(zip(ids,ids[1:])):
            if j in keep:
                line=keep[j]
                line.points=[a,b]
                sketch.entities[line.id]=line
            else:sketch.add_line_ids(a,b)

    def motion(self,center,name,normal=None,footprint=()):
        candidates=[]
        for i,(a,b) in enumerate(zip(self.old,self.old[1:])):
            if normal and abs(sum(normal[k]*(b[k]-a[k]) for k in (0,1)))>.001*dist(a,b):
                continue
            t=max(0.,min(1.,station(center,a,b)))
            candidates.append((dist(lerp(a,b,t),center[:2]),i,t))
        if not candidates or min(candidates)[0]>15:return None
        gap,i,t=min(candidates)
        a,b=self.old[i:i+2]
        spans=self.spans[i]
        if footprint and (len(spans)>1 or spans[0][3:]!=(0.,1.)):
            vals=[station(p,a,b) for p in footprint]
            t=max(0.,min(1.,sum(vals)/len(vals)))
            for _,end,*_ in spans[:-1]:
                if min(vals)-EPS<=end<=max(vals)+EPS:
                    raise ValueError('Yeni büküm unsurun içinden geçiyor · '+name)
        lo,hi,j,start,end=next(s for s in spans if s[0]<=t<=s[1])
        u,v=self.new[j:j+2]
        # A split or merge is rigid about the surviving common end. In
        # particular the cut and fill of one emboss must share one transform.
        if len(spans)>1 or start!=0. or end!=1.:
            anchor=0. if lo==start==0. else 1. if hi==end==1. else .5
            old_at=lo+(hi-lo)*anchor
            new_at=start+(end-start)*anchor
            rel=new_at+(t-old_at)*dist(a,b)/dist(u,v)
            if not -EPS<=rel<=1+EPS:
                raise ValueError('Unsur panel sınırını aşıyor · '+name)
        else:
            old_at=new_at=rel=t
        x,y=lerp(a,b,old_at)
        X,Y=lerp(u,v,new_at)
        angle=atan2(v[1]-u[1],v[0]-u[0])-atan2(b[1]-a[1],b[0]-a[0])
        c,s=cos(angle),sin(angle)
        self.links.append(dict(name=name,source=i+1,target=j+1,at=round(t,7),to=round(rel,7)))
        if dist((x,y),(X,Y))<1e-7 and abs(s)<1e-9 and c>0:return None
        from OCP.gp import gp_Trsf
        tr=gp_Trsf()
        tr.SetValues(c,-s,0,X-c*x+s*y,s,c,0,Y-s*x-c*y,0,0,1,0)
        return tr

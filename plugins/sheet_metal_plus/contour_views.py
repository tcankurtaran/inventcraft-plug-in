"""0.6.7 flat view adapter for contour parts. Native files are never patched."""
from inventcraft.core import features as F
from .engine import PlusFeature


def active():
    return F.FEATURE_TYPES.get(PlusFeature.type_name) is PlusFeature


def contour(doc):
    return (getattr(doc,'sheet_metal',None) is not None
            and not getattr(doc.sheet_metal,'_ipt_model',False)
            and not getattr(doc.sheet_metal,'bend_table',None)
            and any(not f.suppressed and (f.type_name=='contour_flange' or
                    getattr(f,'kind',None)=='contour_edge') for f in doc.features))


def follow_outline(sheet,view,box):
    """Recognize only full spans between two old, exact outline corners."""
    if not box or view.crop or view.breakout:
        return
    from inventcraft.core import drawing
    for note in sheet.annotations:
        if (note.view!=view.id or note.kind!=drawing.LINEAR or note.anchored
                or any(note.follow) or note.sick or len(note.points)!=2 or note.axis not in ('x','y')):
            continue
        codes=[]
        for point in note.points:
            codes.append(tuple(next((i for i in (0,1) if abs(point[j]-box[j+2*i])<1e-5),None)
                               for j in range(2)))
        a,b=codes
        axis=int(note.axis=='y')
        if None in a+b or a[axis]==b[axis] or a[1-axis]!=b[1-axis]:
            continue
        note.follow=[f'x{x},y{y}' for x,y in codes]


def install():
    from inventcraft import __version__
    if __version__!='0.6.7':
        return
    from inventcraft.core.views import Generator
    original=getattr(Generator._flat,'_smp_previous',Generator._flat)

    def flat(self,doc,sheet,view,document):
        if not active():
            return original(self,doc,sheet,view,document)
        # The host uses the open tab for folded views but reads a second
        # document from disk for the flat view. Match the same tab by path.
        controller=getattr(getattr(self.library,'provider',None),'__self__',None)
        session=getattr(getattr(controller,'host',None),'session',None)
        path=getattr(document,'path',None)
        if session and path:
            entry=session.by_path(path)
            if getattr(entry,'is_part',False) and contour(entry.document):
                document=entry.document
        result=original(self,doc,sheet,view,document)
        if result.ok and contour(document) and view.projection is not None:
            follow_outline(sheet,view,view.projection.box)
        return result

    flat._smp_previous=original
    Generator._flat=flat

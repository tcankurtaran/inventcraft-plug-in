"""Run both Boolean differences on one non-destructive intersection graph."""
from OCP.BOPAlgo import BOPAlgo_PaveFiller
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.TopTools import TopTools_ListOfShape
from inventcraft.core import kernel


def compare(a,b):
    both=TopTools_ListOfShape()
    left,right=TopTools_ListOfShape(),TopTools_ListOfShape()
    left.Append(a)
    right.Append(b)
    both.Append(a)
    both.Append(b)
    graph=BOPAlgo_PaveFiller()
    graph.SetArguments(both)
    graph.SetNonDestructive(True)
    graph.Perform()
    if graph.HasErrors():raise ValueError('Kesişim denetimi başarısız')
    deltas=[]
    for stock,tool in ((left,right),(right,left)):
        diff=BRepAlgoAPI_Cut(graph)
        diff.SetArguments(stock)
        diff.SetTools(tool)
        diff.SetNonDestructive(True)
        diff.Build()
        if not diff.IsDone() or diff.Shape().IsNull():raise ValueError('Fark alınamadı')
        deltas.append(abs(kernel.volume(diff.Shape())))
    return deltas

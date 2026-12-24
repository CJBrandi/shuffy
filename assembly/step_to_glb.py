import sys
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString,TCollection_AsciiString
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.TDF import TDF_LabelSequence
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.RWGltf import RWGltf_CafWriter
from OCP.TColStd import TColStd_IndexedDataMapOfStringString
from OCP.Message import Message_ProgressRange
from OCP.RWMesh import RWMesh_CoordinateSystem
f,o=sys.argv[1:3]
d=TDocStd_Document(TCollection_ExtendedString('x')); r=STEPCAFControl_Reader(); r.SetColorMode(True); r.SetNameMode(True); r.ReadFile(f); r.Transfer(d)
t=XCAFDoc_DocumentTool.ShapeTool_s(d.Main()); q=TDF_LabelSequence(); t.GetFreeShapes(q)
for i in range(1,q.Length()+1): BRepMesh_IncrementalMesh(t.GetShape_s(q.Value(i)),.05,False,.35,True)
w=RWGltf_CafWriter(TCollection_AsciiString(o),True); w.ChangeCoordinateSystemConverter().SetInputLengthUnit(1); w.ChangeCoordinateSystemConverter().SetInputCoordinateSystem(RWMesh_CoordinateSystem.RWMesh_CoordinateSystem_Zup)
print(o,w.Perform(d,TColStd_IndexedDataMapOfStringString(),Message_ProgressRange()))

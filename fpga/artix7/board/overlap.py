import sys, pcbnew
b=pcbnew.LoadBoard(sys.argv[1])
fps=list(b.GetFootprints())
def box(f):
    bb=f.GetBoundingBox(False,False); return [pcbnew.ToMM(v) for v in (bb.GetLeft(),bb.GetTop(),bb.GetRight(),bb.GetBottom())]
bad=[]
for i,a in enumerate(fps):
    for c in fps[i+1:]:
        if a.IsFlipped()!=c.IsFlipped(): continue
        A,B=box(a),box(c)
        ox=min(A[2],B[2])-max(A[0],B[0]); oy=min(A[3],B[3])-max(A[1],B[1])
        if ox>0.05 and oy>0.05: bad.append((a.GetReference(),c.GetReference(),round(ox,2),round(oy,2)))
import design as D; W,H=D.BOARD_W,D.BOARD_H
for f in fps:
    A=box(f)
    if (A[0]<-0.01 or A[1]<-0.01 or A[2]>W+0.01 or A[3]>H+0.01) and not f.GetReference().startswith('J'): bad.append((f.GetReference(),'OUT',A))
print(len(bad)); [print(x) for x in bad]

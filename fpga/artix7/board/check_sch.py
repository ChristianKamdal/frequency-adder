import sexpdata, design as D
from sexpdata import Symbol as S
t=sexpdata.loads(open('sch.net').read())
def find(t,name): return [e for e in t if isinstance(e,list) and e and e[0]==S(name)]
sch={}
for n in find(find(t,'nets')[0],'net'):
    name=[e for e in n if isinstance(e,list) and e[0]==S('name')][0][1]
    nodes={(str(e[1][1]),str(e[2][1])) for e in n if isinstance(e,list) and e[0]==S('node')}
    nodes={x for x in nodes if not x[0].startswith('#')}
    if nodes: sch[name.lstrip('/')]=frozenset(nodes)
nc={(p['ref'],pin) for p in D.PARTS for pin,n in p['conns'].items() if not n}
a={v for v in sch.values() if not (len(v)==1 and next(iter(v)) in nc)}
b={frozenset(v) for v in D.nets().values()}
print('schematic nets',len(a),'design nets',len(b),'identical:',a==b)
for d in list(a^b)[:5]: print(sorted(d)[:5])

"""Read KiCad 7 symbol libraries: symbol text and pins per unit."""
import sexpdata, re
from sexpdata import Symbol as S
import os
LIBDIR=os.environ.get('KICAD7_SYMBOL_DIR', '/usr/share/kicad/symbols').rstrip('/') + '/'
_cache={}
def _lib(name):
    if name not in _cache:
        txt=open(LIBDIR+name+'.kicad_sym').read()
        _cache[name]=(txt, sexpdata.loads(txt))
    return _cache[name]
def _find(tree, sym):
    for e in tree[1:]:
        if isinstance(e,list) and e and e[0]==S('symbol') and e[1]==sym: return e
    raise KeyError(sym)
def sym_tree(lib, sym):
    txt,tree=_lib(lib); return _find(tree,sym)
def resolve(lib, sym):
    """Return (tree, base_name) following extends."""
    t=sym_tree(lib,sym)
    for e in t:
        if isinstance(e,list) and e and e[0]==S('extends'):
            base=e[1]; bt=sym_tree(lib,base)
            return bt, base, t
    return t, sym, None
def pins(lib, sym):
    """list of dict(unit,num,name,x,y,ang,len,type)"""
    t,base,_=resolve(lib,sym)
    out=[]
    for u in t:
        if isinstance(u,list) and u and u[0]==S('symbol'):
            m=re.match(r'.*_(\d+)_(\d+)$',u[1]); unit=int(m.group(1))
            for p in u:
                if isinstance(p,list) and p and p[0]==S('pin'):
                    d={'unit':unit,'type':str(p[1])}
                    for q in p:
                        if isinstance(q,list):
                            if q[0]==S('at'): d['x'],d['y'],d['ang']=q[1],q[2],q[3]
                            if q[0]==S('length'): d['len']=q[1]
                            if q[0]==S('name'): d['name']=q[1]
                            if q[0]==S('number'): d['num']=q[1]
                    out.append(d)
    return out
def units(lib,sym):
    return sorted({p['unit'] for p in pins(lib,sym)})

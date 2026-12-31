"""Finite-domain optimizer checks and process-level output reproducibility.
This is exhaustive only over the explicitly enumerated expression domain.
"""
import itertools,operator,os,subprocess,sys,tempfile,hashlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import unittest
from universal_migrator.legacy.optimizer import fold,fold_typed
from migrator import LANGS
from test_scalar import fixture
from pools import pool_size
TEST_LANGS=tuple(lang for lang in LANGS if lang!='csharp')
BASE=Path(__file__).resolve().parents[1]
LO,HI=-(1<<63),(1<<63)-1
DOMAIN=tuple(range(-8,9))+(LO,LO+1,HI-1,HI,-(1<<32),1<<32)
OPS=('add','sub','mul','div','mod','tdiv','tmod')

def eval_expr(n):
    k=n[0]
    if k=='lit':return n[1]
    if k=='bool':return n[1]
    if k=='logic':
        a,b=n[2];x=eval_expr(a);return (x and eval_expr(b)) if n[1]=='&&' else (x or eval_expr(b))
    if k=='cmp':return {'==':operator.eq,'!=':operator.ne,'<':operator.lt,'>':operator.gt,'<=':operator.le,'>=':operator.ge}[n[1]](eval_expr(n[2]),eval_expr(n[3]))
    if k=='not':return not eval_expr(n[1])
    a=eval_expr(n[1])
    if k=='neg':v=-a
    else:
        b=eval_expr(n[2])
        if k=='add':v=a+b
        elif k=='sub':v=a-b
        elif k=='mul':v=a*b
        elif k=='div':v=a//b
        elif k=='mod':v=a%b
        elif k=='tdiv':v=abs(a)//abs(b);v=-v if (a<0) != (b<0) else v
        elif k=='tmod':
            v=abs(a)%abs(b);v=-v if a<0 else v
        else:raise ValueError(k)
    if not LO<=v<=HI:raise OverflowError()
    return v

def result(e):
    try:return ('value',eval_expr(e))
    except ArithmeticError:return ('trap',)

def from_typed(e):
    if e[0]=='literal':return ('bool' if e[1]=='bool' else 'lit',e[2])
    if e[0]=='unary':return ('neg' if e[1]=='-' else 'not',from_typed(e[3]))
    if e[0]=='binary':
        op=e[1];a,b=map(from_typed,e[3:]);k={'+':'add','-':'sub','*':'mul','//':'div','%':'mod','tdiv':'tdiv','tmod':'tmod'}.get(op)
        if k:return (k,a,b)
        if op in ('and','or'):return ('logic','&&' if op=='and' else '||',(a,b))
        return ('cmp',op,a,b)
    raise ValueError(e)

def to_typed(e):
    if e[0]=='lit':return ('literal','int',e[1])
    if e[0]=='bool':return ('literal','bool',e[1])
    if e[0] in ('neg','not'):return ('unary','-' if e[0]=='neg' else 'not','int' if e[0]=='neg' else 'bool',to_typed(e[1]))
    if e[0]=='logic':return ('binary','and' if e[1]=='&&' else 'or','bool',*map(to_typed,e[2]))
    if e[0]=='cmp':return ('binary',e[1],'int',to_typed(e[2]),to_typed(e[3]))
    return ('binary',{'add':'+','sub':'-','mul':'*','div':'//','mod':'%','tdiv':'tdiv','tmod':'tmod'}[e[0]],'int',to_typed(e[1]),to_typed(e[2]))

def optimizer_checks():
    lit=lambda x:('lit',x)
    cases=[(k,lit(a),lit(b)) for k,a,b in itertools.product(OPS,DOMAIN,DOMAIN)]+[('neg',lit(a)) for a in DOMAIN]
    cases += [('logic',op,(('bool',a),('cmp','==',('div',lit(1),lit(0)),lit(0)))) for op,a in itertools.product(('&&','||'),(True,False))]
    bad=[]
    for e in cases:
        expected=result(e)
        for mode,actual in [('legacy',result(fold(e))),('typed',result(from_typed(fold_typed(to_typed(e)))) )]:
            if expected!=actual:bad.append({'mode':mode,'expr':repr(e),'expected':expected,'actual':actual})
    return len(cases), bad


class OptimizerProperties(unittest.TestCase):
    def test_constant_folding_preserves_values_and_traps(self):
        count, failures = optimizer_checks()
        self.assertGreater(count, 0)
        self.assertEqual(failures, [])


from test_migrator import report_path, save_test_report

def main(argv=None):
    report_destination = report_path(argv)
    count, bad = optimizer_checks()
    repro=[]
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        def check(pair):
            s,t=pair;local=d/(s+'-'+t);local.mkdir();src=local/'source';src.write_text(fixture(s),encoding='utf8');hashes=[]
            for seed in ('1','8191'):
                dst=local/('out'+seed);subprocess.run([sys.executable,str(BASE/'migrator.py'),str(src),str(dst),'--legacy-portable', '--from',s,'--to',t,'--rich'],env={**os.environ,'PYTHONHASHSEED':seed},check=True,capture_output=True,timeout=20);hashes.append(hashlib.sha256(dst.read_bytes()).hexdigest());dst.unlink()
            return {'source':s,'target':t,'status':'pass' if hashes[0]==hashes[1] else 'fail','hashes':hashes}
        with ThreadPoolExecutor(max_workers=pool_size(8)) as pool:repro=list(pool.map(check,itertools.product(TEST_LANGS,TEST_LANGS)))
    report={'domain':list(DOMAIN),'expressions':count,'optimizer_checks':count*2,'optimizer_failures':bad,'process_reproducibility':repro}
    save_test_report(report_destination, report);print('bounded checks:',count*2,'failures:',len(bad));print('process reproducibility:',sum(x['status']=='pass' for x in repro),'/',len(repro));return int(bool(bad or any(x['status']=='fail' for x in repro)))


class ProcessReproducibilityTests(unittest.TestCase):
    def test_hashseed_reproducibility_and_bounded_properties(self):
        self.assertEqual(main([]), 0)


if __name__=='__main__':sys.exit(main())

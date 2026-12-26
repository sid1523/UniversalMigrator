"""Independent interpreter certificates: loops, recursion, cross-language and traps."""
import copy,sys
from compiler_pipeline.native.verify_program import certify,verify,Unsupported,HI
P='''def sum_to(n: int) -> int:
    s = 0
    i = 0
    while i <= n:
        s = s + i
        i = i + 1
    return s
'''
Q='''def sum_to(n: int) -> int:
    if n < 0:
        return 0
    return n * (n + 1) // 2
'''
C='''#include <stdint.h>
int64_t sum_to(int64_t n) { if (n < 0LL) { return 0LL; } return n * (n + 1LL) / 2LL; }
int main(void) { return 0; }
'''
REC='''def sum_to(n: int) -> int:
    if n <= 0:
        return 0
    return n + sum_to(n - 1)
'''
PAIR='''def f(x: int, y: int) -> int:
    if x < y:
        return 2 * x + y
    else:
        return x + 2 * y
'''
D='''def f(x: int, y: int) -> int:
    if x < y:
        return x + x + y
    else:
        return x + y + y
'''
DIV='''def f(x: int) -> int:
    return x // 2
'''
CDIV='''#include <stdint.h>
int64_t f(int64_t x) { return x / 2LL; }
int main(void) { return 0; }
'''
S=lambda s,fn='sum_to',lang='python',opt=False:{'source':s,'language':lang,'function':fn,'optimized':opt}

from test_migrator import report_path, save_test_report

def main(argv=None):
    report_destination = report_path(argv)
    out=[]
    cases=[('loop_closed_form',S(P),S(Q),{'n':[-10,100]}),('cross_language',S(P),S(C,lang='c'),{'n':[-10,100]}),('recursive_equivalent',S(P),S(REC),{'n':[0,50]}),('optimized',S(P),S(P,opt=True),{'n':[-10,100]}),('two_dimensional',S(PAIR,'f'),S(D,'f'),{'x':[-10,10],'y':[-10,10]}),('nonnegative_division',S(DIV,'f'),S(CDIV,'f','c'),{'x':[0,50]})]
    for n,l,r,d in cases:
        try:
            c=certify(l,r,d);bad=copy.deepcopy(c);bad['outcome_sha256']='0'*64;ok=verify(c) and not verify(bad);out.append({'case':n,'status':'pass' if ok else 'fail','tuples':c['cases'],'steps':c['total_steps']})
        except Exception as e:out.append({'case':n,'status':'fail','error':repr(e)})
    overflow='def f(x: int) -> int:\n    return x + 1\n';trap='def f(x: int) -> int:\n    return 1 // x\n';forever='def f(x: int) -> int:\n    while True:\n        x = x\n    return x\n'
    for n,l,r,d,opts in [('negative_division',S(DIV,'f'),S(CDIV,'f','c'),{'x':[-5,5]},{}),('overflow',S(overflow,'f'),S(overflow,'f'),{'x':[HI,HI]},{}),('zero_divisor',S(trap,'f'),S(trap,'f'),{'x':[0,0]},{}),('nontermination',S(forever,'f'),S(forever,'f'),{'x':[0,0]},{'budget':100}),('domain_limit',S(P),S(P),{'n':[0,1000000]},{}),('wrong_domain',S(P),S(P),{'x':[0,0]}, {})]:
        try:certify(l,r,d,**opts);out.append({'case':n,'status':'fail'})
        except Unsupported as e:out.append({'case':n,'status':'pass','diagnostic':str(e)})
    save_test_report(report_destination, out);print({s:sum(r['status']==s for r in out) for s in ('pass','fail')});[print(r) for r in out if r['status']=='fail'];return int(any(r['status']=='fail' for r in out))


import unittest as _unittest


class FiniteDomainProofTests(_unittest.TestCase):
    def test_finite_domain_proofs(self):
        self.assertEqual(main([]), 0)


if __name__=='__main__':sys.exit(main())

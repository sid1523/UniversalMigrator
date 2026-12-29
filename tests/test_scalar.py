"""Cross-product of independent scalar-language fixtures with native execution."""
import sys
from concurrent.futures import ThreadPoolExecutor
from migrator import translate_legacy as translate,LANGS,Unsupported
from test_migrator import execute,available, report_path, save_test_report
from pools import pool_size
TEST_LANGS=LANGS

def fixture(lang):
    if lang=='python':return '''def calc(x: float, y: float) -> float:
    return (x * y + 0.5) / 2.0
def good(x: float) -> bool:
    return x >= 4.0
if good(calc(3.0, 2.5)):
    print(7)
else:
    print(9)
'''
    r=lang=='rust';j=lang=='java';cs=lang=='csharp';t='f64' if r else 'double';bt='boolean' if j else 'bool';s='i64' if r else 'L' if j or cs else 'LL'
    f='fn calc(x: f64, y: f64) -> f64' if r else ('static ' if j else 'static ')+t+' calc('+t+' x, '+t+' y)'
    g='fn good(x: f64) -> bool' if r else 'static '+bt+' good('+t+' x)'
    funcs=f+' { return (x * y + 0.5) / 2.0; }\n'+g+' { return x >= 4.0; }\n'
    def pr(n):return f'println!("{{}}", {n}{s});' if r else f'System.out.println({n}{s});' if j else f'Console.WriteLine({n}{s});' if cs else f'printf("%" PRId64 "\\n", (int64_t)({n}{s}));'
    cond='good(calc(3.0, 2.5))';body='if '+(cond if r else '('+cond+')')+' { '+pr(7)+' } else { '+pr(9)+' }'
    if r:return funcs+'fn main() { '+body+' }\n'
    if j:return 'public class Main {\n'+funcs+'public static void main(String[] args) { '+body+' }\n}\n'
    if cs:return 'using System;\npublic static class Program {\n'+funcs+'public static void Main(string[] args) { '+body+' }\n}\n'
    return '#include <stdint.h>\n#include <inttypes.h>\n#include <stdio.h>\n#include <stdbool.h>\n'+funcs+'int main(void) { '+body+' return 0; }\n'
def main(argv=None):
    report_destination = report_path(argv)
    refs={s:execute(s,fixture(s)) for s in TEST_LANGS if available(s)}
    def one(pair):
        s,t=pair;r={'source':s,'target':t}
        try:
            src=fixture(s);o=translate(src,s,t,rich=s!='csharp');r['deterministic']=o==translate(src,s,t,rich=s!='csharp')
            if not r['deterministic']:raise ValueError('nondeterministic output')
            if s not in refs or not available(t):r['status']='skip'
            else:
                got=execute(t,o);r.update(status='pass' if got==refs[s] else 'fail',expected=refs[s],actual=got)
        except Exception as e:r.update(status='fail',error=str(e))
        return r
    with ThreadPoolExecutor(max_workers=pool_size(4)) as p:rows=list(p.map(one,[(s,t) for s in TEST_LANGS for t in TEST_LANGS if s!=t]))
    rejects=[('rust','fn main() { let x: i64 = 1i64; x = 2i64; }'),('c','int main(void) { int64_t x = 1LL; if (x == 1LL) { int64_t y = 2LL; } x = y; return 0; }'),('java','public class Main { static double f(double x) { return 1L; } public static void main(String[] args) {} }'),('cpp','int main(void) { double x = 1.0; x = 2LL; return 0; }')]
    rr=[]
    for s,src in rejects:
        try:translate(src,s,'python',rich=True);ok=False
        except Unsupported:ok=True
        rr.append({'source':s,'status':'pass' if ok else 'fail','input':src})
    report={'migrations':rows,'rejections':rr};save_test_report(report_destination, report)
    for k,rs in report.items():print(k,{s:sum(r['status']==s for r in rs) for s in ('pass','fail','skip')});[print(r) for r in rs if r['status']=='fail']
    return int(any(r['status']=='fail' for r in rows+rr))


import unittest as _unittest


class ScalarMatrixTests(_unittest.TestCase):
    def test_rich_scalar_matrix(self):
        self.assertEqual(main([]), 0)


if __name__=='__main__':sys.exit(main())

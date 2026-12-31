"""Native generic and automatic workspace discovery differential tests."""
import json,sys,tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from migrator import translate_legacy as translate,LANGS,Unsupported
from test_migrator import execute,available, report_path, save_test_report
TEST_LANGS=LANGS
from universal_migrator.legacy.discover import discover,migrate_discovered
from universal_migrator.legacy.project import EXT
HEAD='#include <stdint.h>\n#include <inttypes.h>\n#include <stdio.h>\n'
CPP=HEAD+'''template<typename T> T choose(bool b,T x,T y) {if(b){return x;}else{return y;}}
template<class T> T identity(T x) {return x;}
int main(void){int64_t a=identity(choose(true,7LL,9LL));double b=choose(false,1.5,2.5);if(b==2.5){printf("%" PRId64 "\\n",(int64_t)(a));}if(identity(true)){printf("%" PRId64 "\\n",(int64_t)(11LL));}return 0;}
'''
JAVA='''public class Main {static <T> T choose(boolean b,T x,T y){if(b){return x;}else{return y;}} static <T> T identity(T x){return x;} public static void main(String[] args){long a=identity(choose(true,7L,9L));double b=choose(false,1.5,2.5);if(b==2.5){System.out.println(a);}if(identity(true)){System.out.println(11L);}}}'''
RUST='''fn choose<T>(b:bool,x:T,y:T)->T {if b {return x;}else{return y;}} fn identity<T>(x:T)->T {return x;} fn main(){let a:i64=identity(choose(true,7i64,9i64));let b:f64=choose(false,1.5,2.5);if b==2.5 {println!("{}",a);}if identity(true){println!("{}",11i64);}}'''
SOURCES={'cpp':CPP,'java':JAVA,'rust':RUST}
def generic(job):
    l,t=job;r={'source':l,'target':t,'case':'generic_specialization'}
    try:
        s=SOURCES[l];g=translate(s,l,t,advanced=True);r['deterministic']=g==translate(s,l,t,advanced=True);assert r['deterministic'];assert '__mig_gen_identity_int' in g and '__mig_gen_identity_bool' in g and '__mig_gen_choose_float' in g
        if not available(l) or not available(t):r.update(status='skip',reason='source or target compiler missing');return r
        ref=execute(l,s);got=execute(t,g);r.update(status='pass' if ref==got else 'fail',expected=ref,actual=got)
    except Exception as e:r.update(status='fail',error=repr(e))
    return r

def workspace(job):
    l,t=job;r={'source':l,'target':t,'case':'auto_discovery'}
    try:
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);src=p/'src';src.mkdir()
            if l=='python':
                (src/'helper.py').write_text('def twice(x: int) -> int:\n    return x * 2\n');(src/'main.py').write_text('from helper import twice\nprint(twice(21))\n');ref='42\n'
            else:
                ext='.c' if l=='c' else '.cpp';(src/('helper'+ext)).write_text(HEAD+'int64_t twice(int64_t x){return x*2LL;}');(src/('main'+ext)).write_text(HEAD+'int64_t twice(int64_t x);int main(void){printf("%" PRId64 "\\n",(int64_t)(twice(21LL)));return 0;}');ref=execute(l,HEAD+'int64_t twice(int64_t x){return x*2LL;}int main(void){printf("%" PRId64 "\\n",(int64_t)(twice(21LL)));return 0;}')
            m=migrate_discovered(src,p/'a',t,l);n=migrate_discovered(src,p/'b',t,l);g=(p/'a'/EXT[t]).read_text();r['deterministic']=m==n and g==(p/'b'/EXT[t]).read_text() and (p/'a'/'discovered-workspace.json').read_bytes()==(p/'b'/'discovered-workspace.json').read_bytes();assert r['deterministic'];assert len(json.loads((p/'a'/'discovered-workspace.json').read_text())['modules'])==2
            if not available(t):r.update(status='skip',reason='target compiler missing');return r
            got=execute(t,g);r.update(status='pass' if got==ref else 'fail',expected=ref,actual=got)
    except Exception as e:r.update(status='fail',error=repr(e))
    return r

def rejects():
    out=[]
    bad=[('cpp','generic_operation',CPP.replace('return x;}','return x+x;}',1)),('java','generic_bound',JAVA.replace('<T>','<T extends Number>',1)),('rust','trait_bound',RUST.replace('<T>','<T: Copy>',1))]
    for l,n,s in bad:
        try:translate(s,l,'python',advanced=True);out.append({'case':n,'status':'fail'})
        except Unsupported as e:out.append({'case':n,'status':'pass','diagnostic':str(e)})
    for n,files,l in [('ambiguous_entry',{'a.py':'print(1)\n','b.py':'print(2)\n'},'python'),('duplicate_package_module',{'pkg.py':'print(1)\n','pkg/__init__.py':'print(2)\n'},'python'),('mixed_languages',{'a.py':'print(1)\n','b.c':'int main(void){return 0;}'},'python'),('missing_proto',{'main.c':HEAD+'int64_t f(int64_t x);int main(void){return 0;}'},'c')]:
        try:
            with tempfile.TemporaryDirectory() as td:
                p=Path(td)
                for f,s in files.items():(p/f).parent.mkdir(parents=True,exist_ok=True);(p/f).write_text(s)
                discover(p,l)
            out.append({'case':n,'status':'fail'})
        except Unsupported as e:out.append({'case':n,'status':'pass','diagnostic':str(e)})
    return out

def main(argv=None):
    report_destination = report_path(argv)
    from test_migrator import _DEFAULT_WORKERS
    with ThreadPoolExecutor(max_workers=_DEFAULT_WORKERS) as pool:
        a_fut = pool.map(generic, [(s, t) for s in SOURCES for t in TEST_LANGS])
        b_fut = pool.map(workspace, [(s, t) for s in ('python', 'c', 'cpp') for t in TEST_LANGS])
        a = list(a_fut); b = list(b_fut)
    report={'generics':a,'discovery':b,'rejections':rejects()};save_test_report(report_destination, report)
    for k,rows in report.items():
        print(k,{s:sum(r['status']==s for r in rows) for s in ('pass','fail','skip')},flush=True);[print(r) for r in rows if r['status']=='fail']
    return int(any(r['status']=='fail' for rows in report.values() for r in rows))


import unittest as _unittest


class NativeGenericsReferencesTests(_unittest.TestCase):
    def test_native_generics_and_workspace_discovery(self):
        self.assertEqual(main([]), 0)


if __name__=='__main__':sys.exit(main())

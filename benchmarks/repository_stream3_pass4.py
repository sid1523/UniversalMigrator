"""Compare Pass 3 and Pass 4 on unchanged, authored development fixtures.

Java/Ninja evidence is captured with actual installed tools. Maven and Meson
observations are authored format fixtures, not live build-system captures.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parent.parent; sys.path.insert(0,str(ROOT))
from repository_engine.engine import analyze, report
from repository_engine.java_evidence import collect as java_collect, attach as java_attach
from repository_engine.ninja_evidence import collect as ninja_collect, attach as ninja_attach
from repository_engine.jvm_meson import maven_tree, meson_targets
from universal_migrator.io import write_new_directory, json_bytes


def put(root,rel,text):
    p=root/rel; p.parent.mkdir(parents=True,exist_ok=True); p.write_text(text); return p


def baseline(checkout,root,out):
    subprocess.run([sys.executable,str(checkout/'migrator.py'),'repository',str(root),str(out)],cwd=checkout,check=True,capture_output=True,timeout=30)
    return json.loads((out/'repository-report.json').read_text())


def members(r,required,excluded,select):
    return any(set(required)<=set(p['candidate_files']) and not set(excluded)&set(p['candidate_files']) for p in r['plans'] if select(p,r['nodes'][p['target']]))


def evaluate(tmp,checkout):
    cases=[]
    def row(name,criterion,old,new,evidence): cases.append(dict(fixture=name,criterion=criterion,pass3=old,pass4=new,evidence=evidence))
    r=tmp/'java'; r.mkdir(); put(r,'App.java','class App { public static void main(String[] a){System.out.println(Lib.f(2));} }'); put(r,'Lib.java','class Lib { static int f(int x){return x+1;} static String f(String s){return s;} }'); put(r,'Other.java','class Other {}')
    old=baseline(checkout,r,tmp/'old-java'); g=analyze(r); java_attach(g,r,java_collect(r,['App.java','Lib.java','Other.java'],trusted=True)); new=report(g)
    def java_criterion(x): return members(x,['file:App.java','file:Lib.java'],['file:Other.java'],lambda p,n:p['target']=='entry:App.java') and any(n.get('use_kind')=='call' and n.get('symbol')=='Lib#f(int)' for n in x['nodes'].values())
    row('java-overloaded-cross-file-call','include resolved overload owner; exclude unrelated source',java_criterion(old),java_criterion(new),'live javac')
    r=tmp/'ninja'; r.mkdir(); put(r,'build.ninja','include rules.ninja\nsrc = a$ b.c\nbuild core.o: cc $src\nbuild app: ld core.o\nbuild unused: cc unused.c\n'); put(r,'rules.ninja','rule cc\n command = touch COMMAND_RAN\nrule ld\n command = touch COMMAND_RAN\n'); put(r,'a b.c','int f(void){return 2;}'); put(r,'unused.c','int u(void){return 1;}')
    old=baseline(checkout,r,tmp/'old-ninja'); g=analyze(r); ninja_attach(g,r,ninja_collect(r,r,['app','core.o'],trusted=True)); new=report(g)
    if (r/'COMMAND_RAN').exists(): raise RuntimeError('unexpected build command execution')
    def ninja_criterion(x): return members(x,['file:a b.c'],['file:unused.c'],lambda p,n:n['name']=='app')
    row('ninja-variable-input','include variable-expanded escaped file; exclude unrelated target',ninja_criterion(old),ninja_criterion(new),'live Ninja inputs tool')
    r=tmp/'maven'; r.mkdir(); put(r,'pom.xml','<project><modelVersion>4.0.0</modelVersion><groupId>org.example</groupId><artifactId>app</artifactId><version>1</version><dependencies><dependency><groupId>org.example</groupId><artifactId>lib</artifactId><version>2</version></dependency></dependencies></project>')
    def dep(name,version,scope='compile',children=()): return dict(groupId='org.example',artifactId=name,version=version,type='jar',scope=scope,classifier='',optional='false',children=list(children))
    old=baseline(checkout,r,tmp/'old-maven'); g=analyze(r); maven_tree(g,r,'pom.xml',dep('app','1',children=[dep('lib','2',children=[dep('transitive','3','runtime')])])); new=report(g)
    def maven_criterion(x): return any(n.get('name')=='org.example:transitive' and n.get('constraint')=='3' and n.get('scope')=='runtime' for n in x['nodes'].values())
    row('maven-transitive-resolution','retain exact transitive artifact version and effective scope',maven_criterion(old),maven_criterion(new),'authored Maven tree fixture')
    r=tmp/'meson'; r.mkdir(); mf=put(r,'meson.build',"project('x','c')\nn = 'app'\nexecutable(n, 'main.c')\n"); put(r,'main.c','int main(void){return 0;}'); put(r,'lib.c','int f(void){return 2;}'); put(r,'unused.c','int u(void){return 1;}'); build=tmp/'meson-build'
    def meson(name,kind,src,depends=()): return dict(name=name,id=name+'@id',type=kind,defined_in=str(mf),filename=[str(build/name)],target_sources=[dict(language='c',sources=[str(r/src)],generated_sources=[])],depends=list(depends),dependencies=[],extra_files=[])
    old=baseline(checkout,r,tmp/'old-meson'); g=analyze(r); meson_targets(g,r,build,[meson('app','executable','main.c',['lib@id']),meson('lib','static library','lib.c'),meson('unused','static library','unused.c')]); new=report(g)
    def meson_criterion(x): return members(x,['file:main.c','file:lib.c'],['file:unused.c'],lambda p,n:n['name']=='app')
    row('meson-effective-target','recover dynamic target membership and declared target dependency',meson_criterion(old),meson_criterion(new),'authored Meson model fixture')
    return dict(scope='Four selected discovery criteria on unchanged synthetic repositories; Pass 4 consumes additional tool observations unavailable to Pass 3; not migration coverage',cases=cases,pass3_correct=sum(c['pass3'] for c in cases),pass4_correct=sum(c['pass4'] for c in cases),upstream_repositories_verified=0)


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('output',type=Path); p.add_argument('--baseline',type=Path,required=True); a=p.parse_args()
    with TemporaryDirectory() as tmp: result=evaluate(Path(tmp),a.baseline.resolve())
    write_new_directory(a.output,{'unchanged-fixture-comparison.json':json_bytes(result)}); print(json.dumps(result,sort_keys=True))

if __name__=='__main__': main()

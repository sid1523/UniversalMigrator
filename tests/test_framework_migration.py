"""Framework routes: native differential tests when real libraries are present."""
import ctypes
import importlib.util
import json
from pathlib import Path
import random
import shlex
import shutil
import subprocess
import tempfile
import unittest
import zlib
from universal_migrator.frameworks.catalog import LIBRARIES, inventory
from universal_migrator.frameworks.migration import OPERATIONS, TYPES, lower
from universal_migrator.frameworks.web import WEB, SOURCE_WEB, lower_web, recognize_web
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.io import write_new_directory


def available(*modules):
    return all(importlib.util.find_spec(m) is not None for m in modules)


def pkg(name):
    tool=shutil.which('pkg-config')   # a .bat on Windows, which only its full path starts
    if not tool or not shutil.which('gcc'): return False
    flags=subprocess.run([tool,'--cflags','--libs',name],capture_output=True,text=True)
    if flags.returncode: return False
    # pkg-config may describe a library built for another compiler
    with tempfile.TemporaryDirectory() as td:
        source=Path(td)/'probe.c'; source.write_text('int probe(void){return 0;}\n')
        return subprocess.run(['gcc','-shared','-fPIC',str(source),'-o',str(Path(td)/'probe.bin'),*shlex.split(flags.stdout)],capture_output=True).returncode==0


def pyfunction(files):
    scope={}; exec(compile(files['migration.py'],'generated migration.py','exec'),scope)
    return scope['migrate']


SOURCE='''from fastapi import FastAPI
app = FastAPI()
@app.get("/hello")
def hello():
    return {"message": "hello\\\"/", "values": [0, -2147483648, True, None]}
@app.get("/")
def root():
    return False
'''


class FrameworkMigrationTests(unittest.TestCase):
    def test_catalog_and_manifest_evidence(self):
        self.assertEqual({lang:sum(lib.language==lang for lib in LIBRARIES.values()) for lang in {lib.language for lib in LIBRARIES.values()}},{lang:5 for lang in ('python','c','cpp','java','rust','csharp')})
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'requirements.txt').write_text('fastapi==0.128.2\nFlask>=3\nDjango\nnumpy[extra]\npandas; python_version>"3.10"\n# requests\n')
            (root/'Cargo.toml').write_text('[dependencies]\nserial={package="serde_json",version="1"}\ntokio="1"\naxum="0.8"\nreqwest="0.12"\nclap="4"\n')
            (root/'CMakeLists.txt').write_text('find_package(SQLite3 REQUIRED)\nfind_package(CURL REQUIRED)\nfind_package(OpenSSL REQUIRED)\nfind_package(ZLIB REQUIRED)\npkg_check_modules(JSONC REQUIRED IMPORTED_TARGET json-c)\nfind_package(nlohmann_json REQUIRED)\nfind_package(Boost REQUIRED)\nfind_package(Qt6 REQUIRED)\nfind_package(OpenCV REQUIRED)\nfind_package(Eigen3 REQUIRED)\n')
            java=[lib.package.split(':') for lib in LIBRARIES.values() if lib.language=='java']
            (root/'pom.xml').write_text('<project><dependencies>'+''.join(f'<dependency><groupId>{g}</groupId><artifactId>{a}</artifactId></dependency>' for g,a in java)+'</dependencies></project>')
            (root/'App.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk.Web"><ItemGroup>'+''.join(f'<PackageReference Include="{lib.package}" />' for key,lib in LIBRARIES.items() if lib.language=='csharp' and key!='aspnet')+'</ItemGroup></Project>')
            out=inventory(root)
            self.assertFalse(out['parse_errors']); self.assertEqual({x['framework'] for x in out['evidence']},set(LIBRARIES))
    def test_all_typed_routes_deterministic(self):
        count=0
        for op,apis in OPERATIONS.items():
            for source,fragment in apis.items():
                for target in apis:
                    for typ in TYPES[op]:
                        a=lower(source,target,fragment,typ); self.assertEqual(a,lower(source,target,fragment,typ))
                        self.assertGreater(len(a),1); self.assertEqual(json.loads(a['migration-report.json'])['operation'],op); count+=1
        self.assertEqual(count,609)
        self.assertEqual(sum(len(OPERATIONS[op])**2*len(TYPES[op]) for op in ("json_scalar","sum_i32","crc32")),210)
    def test_reject_unbound_or_wrong_operations(self):
        for s,t,expr,typ in [('numpy','pandas','numpy.sum(values)','i32_vector'),('eigen','numpy','values.sum()','i32_vector'),('fastapi','sqlite',OPERATIONS['json_scalar']['fastapi'],'bool'),('flask','fastapi','flask.json.dumps(value, default=custom)','ascii'),('jackson','serde','new ObjectMapper().writeValueAsString(other)','i32'),('numpy','numpy',OPERATIONS['sum_i32']['numpy'],'bool')]:
            with self.subTest(source=s,target=t),self.assertRaises(Unsupported): lower(s,t,expr,typ)
    @unittest.skipUnless(available('numpy','pandas'),'NumPy and pandas required')
    def test_numpy_pandas_differential(self):
        import numpy as np
        import pandas as pd
        f=pyfunction(lower('numpy','pandas',OPERATIONS['sum_i32']['numpy'],'i32_vector'))
        g=pyfunction(lower('pandas','numpy',OPERATIONS['sum_i32']['pandas'],'i32_vector'))
        rng=random.Random(42)
        for xs in [[],[0],[-2**31,2**31-1], [2**31-1]*100, [rng.randint(-2**31,2**31-1) for _ in range(1024)]]:
            a=np.array(xs,dtype=np.int32); b=pd.Series(xs,dtype='int32')
            self.assertEqual(int(np.sum(a,dtype=np.int64)),f(b)); self.assertEqual(int(b.astype('int64').sum(skipna=False)),g(a)); self.assertEqual(g(a),sum(xs))
        with self.assertRaises(ValueError): f(pd.Series([1,None]))
        with self.assertRaises(ValueError): g(np.array([[1]],dtype=np.int32))
    @unittest.skipUnless(available('fastapi') and shutil.which('gcc'),'FastAPI and gcc required')
    @unittest.skipUnless(pkg('json-c'),'json-c required')
    def test_fastapi_json_c_differential(self):
        from fastapi.responses import JSONResponse
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            libc=ctypes.CDLL(None); libc.free.argtypes=[ctypes.c_void_p]; libc.free.restype=None
            for typ,ctype,values in [('i32',ctypes.c_int32,[-2**31,-1,0,1,2**31-1]),('bool',ctypes.c_bool,[True,False]),('ascii',ctypes.c_char_p,['','hello','"\\/',' '.join(chr(c) for c in range(32,127))])]:
                files=lower('fastapi','json-c',OPERATIONS['json_scalar']['fastapi'],typ); path=root/typ;write_new_directory(path,files)
                so=path/'migration.so'; flags=subprocess.check_output([shutil.which('pkg-config') or 'pkg-config','--cflags','--libs','json-c'],text=True).split()
                subprocess.run(['gcc','-shared','-fPIC','-Wall','-Wextra','-Werror',str(path/'migration.c'),'-o',str(so),*flags],check=True,capture_output=True)
                c=ctypes.CDLL(str(so)); c.migrate.argtypes=[ctype];c.migrate.restype=ctypes.c_void_p
                # Reverse-direction generated helper compared to native source output.
                reverse=pyfunction(lower('json-c','fastapi',OPERATIONS['json_scalar']['json-c'],typ))
                for v in values:
                    p=c.migrate(v.encode() if typ=='ascii' else v); self.assertTrue(p)
                    try: data=ctypes.string_at(p);self.assertEqual(json.loads(data),json.loads(JSONResponse(content=v).body));self.assertEqual(json.loads(reverse(v)),json.loads(data))
                    finally: libc.free(p)
                if typ=='ascii': self.assertFalse(c.migrate(b'\x01'))
    @unittest.skipUnless(shutil.which('gcc') and shutil.which('g++') and pkg('zlib') and Path('/usr/include/boost/crc.hpp').exists(),'zlib and Boost compilers required')
    def test_zlib_boost_differential(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            a=root/'c';b=root/'cpp';write_new_directory(a,lower('boost','zlib',OPERATIONS['crc32']['boost'],'bytes'));write_new_directory(b,lower('zlib','boost',OPERATIONS['crc32']['zlib'],'bytes'))
            (b/'wrapper.cpp').write_text('#include "migration.cpp"\nextern "C" uint32_t run(const unsigned char *p,size_t n){return migrate(std::vector<unsigned char>(p,p+n));}\n')
            subprocess.run(['gcc','-shared','-fPIC','-Wall','-Wextra','-Werror',str(a/'migration.c'),'-lz','-o',str(a/'lib.so')],check=True,capture_output=True)
            subprocess.run(['g++','-std=c++17','-shared','-fPIC','-Wall','-Wextra','-Werror',str(b/'wrapper.cpp'),'-o',str(b/'lib.so')],check=True,capture_output=True)
            c=ctypes.CDLL(str(a/'lib.so'));cpp=ctypes.CDLL(str(b/'lib.so'));c.migrate.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint32)];c.migrate.restype=ctypes.c_int;cpp.run.argtypes=[ctypes.c_char_p,ctypes.c_size_t];cpp.run.restype=ctypes.c_uint32
            rng=random.Random(42)
            for data in [b'',b'123456789',bytes(range(256)),b'\0\xff'*4096,*[rng.randbytes(n) for n in range(100)]]:
                out=ctypes.c_uint32();self.assertEqual(c.migrate(data,len(data),ctypes.byref(out)),0);self.assertEqual(out.value,zlib.crc32(data));self.assertEqual(cpp.run(data,len(data)),out.value)
    def test_web_routes_and_fail_closed(self):
        routes=recognize_web('fastapi',SOURCE)
        for source in SOURCE_WEB:
            emitted=lower_web('fastapi',source,SOURCE); text=emitted['urls.py' if source=='django' else 'app.py'].decode(); self.assertEqual(recognize_web(source,text),routes)
            for target in WEB:
                out=lower_web(source,target,text); self.assertEqual(json.loads(out['migration-report.json'])['routes'],routes)
                self.assertEqual(out,lower_web(source,target,text))
        for bad in [SOURCE+'\nprint("effect")\n',SOURCE.replace('def hello():','def hello(request):'),SOURCE.replace('/hello','/{name}'),SOURCE.replace('return False','return other()'),SOURCE.replace('/hello','/docs/oauth2-redirect'),SOURCE.replace('@app.get("/")','@app.get("/HELLO")')]:
            with self.assertRaises(Unsupported): lower_web('fastapi','aspnet',bad)
    @unittest.skipUnless(available('fastapi','httpx'),'FastAPI test client required')
    def test_web_real_http_response(self):
        from fastapi.testclient import TestClient
        original={};exec(SOURCE,original);expected=TestClient(original['app'])
        for source in SOURCE_WEB:
            files=lower_web('fastapi',source,SOURCE); code=files['urls.py' if source=='django' else 'app.py'].decode()
            migrated=lower_web(source,'fastapi',code); scope={};exec(migrated['app.py'],scope);actual=TestClient(scope['app'])
            for path in ('/','/hello'):
                a=actual.get(path); e=expected.get(path);self.assertEqual(a.status_code,e.status_code);self.assertEqual(a.json(),e.json());self.assertEqual(a.headers['content-type'].split(';')[0],'application/json')
    def test_cli_reject_no_output_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);fragment=root/'fragment.txt';output=root/'out';fragment.write_text('bad()')
            args=['python','migrator.py','framework','lower',str(fragment),str(output),'--source-framework','fastapi','--target-framework','json-c','--type','i32','--accept-contract']
            self.assertEqual(subprocess.run(args,capture_output=True).returncode,2);self.assertFalse(output.exists())
            fragment.write_text(OPERATIONS['json_scalar']['fastapi']);self.assertEqual(subprocess.run(args,capture_output=True).returncode,0)
            before=(output/'migration.c').read_bytes();self.assertEqual(subprocess.run(args,capture_output=True).returncode,2);self.assertEqual(before,(output/'migration.c').read_bytes())

if __name__=='__main__': unittest.main()

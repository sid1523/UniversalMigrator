"""Round 5: real native library tests and explicit generation boundaries."""
import ctypes as C
import ctypes.util
from contextlib import ExitStack
import hashlib
import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from universal_migrator.frameworks.catalog import inventory
from universal_migrator.frameworks.migration import lower, OPERATIONS, TYPES, capabilities, batch, operation_catalog
from universal_migrator.frameworks.dynamic_web import lower_dynamic, recognize_dynamic
from universal_migrator.frameworks.web import WEB, SOURCE_WEB, NATIVE_WEB, lower_web, recognize_web, _NATIVE_FILES
from universal_migrator.legacy.frontend import Unsupported
from test_framework_migration import available, pkg, pyfunction, SOURCE
from universal_migrator.io import write_new_directory

DYNAMIC='''from fastapi import FastAPI
app = FastAPI()
@app.get("/hello/{value}")
def hello(value: str):
    return {"message": value}
@app.get("/id/{value}")
def ident(value: str):
    return {"id": value}
'''

def gen(op,src,dst):
    return lower(src,dst,OPERATIONS[op][src],TYPES[op][0])

def load_native(path, stack):
    if os.name == 'nt':
        import _ctypes
        stack.enter_context(os.add_dll_directory(str(Path(shutil.which('gcc')).parent)))
        library = C.CDLL(str(path))
        stack.callback(_ctypes.FreeLibrary, library._handle)
        return library
    return C.CDLL(str(path))


def sqlite_api(stack):
    library = ctypes.util.find_library('sqlite3')
    if os.name == 'nt':
        library = Path(shutil.which('gcc')).with_name('libsqlite3-0.dll')
    return load_native(library, stack)


def native(root,files,package,stack):
    # Free results in the same C runtime that allocated them.
    write_new_directory(root,{**files,'test_free.c':b'#include <stdlib.h>\nvoid release_result(void *p) { free(p); }\n'})
    flags=subprocess.check_output([shutil.which('pkg-config') or 'pkg-config','--cflags','--libs',package],text=True).split()
    binary = root / ('migration.dll' if os.name == 'nt' else 'lib.so')
    subprocess.run(['gcc','-shared','-fPIC','-std=c99','-Wall','-Wextra','-Werror',str(root/'migration.c'),str(root/'test_free.c'),'-o',str(binary),*flags],check=True,capture_output=True)
    library = load_native(binary, stack)
    library.release_result.argtypes = [C.c_void_p]
    library.release_result.restype = None
    return library

class FrameworkRound5Tests(unittest.TestCase):
    def test_all_thirty_have_emission(self):
        self.assertEqual(len(capabilities()),30)
        self.assertTrue(all(c['operations'] or c['web_target'] for c in capabilities()))
        self.assertEqual(sum(bool(c['operations']) or c['web_source'] for c in capabilities()),30)
        self.assertEqual(sum(len(a)**2*len(TYPES[o]) for o,a in OPERATIONS.items()),609)
        for o in ('json_i32_vector','count_nonzero_i32','sha256_hex','sql_count_key','http_status','assert_i32_equal','cli_verbose_flag','task_i32_result'):
            for f in OPERATIONS[o]:
                report=json.loads(gen(o,f,f)['migration-report.json']); self.assertEqual(report['operation'],o); self.assertTrue(report['preconditions'])
                with self.assertRaises(Unsupported): lower(f,f,OPERATIONS[o][f], 'unknown')
    @unittest.skipUnless(available('fastapi') and shutil.which('gcc'),'FastAPI and gcc required')
    @unittest.skipUnless(pkg('json-c'),'json-c required')
    def test_json_vector_native(self):
        from fastapi.responses import JSONResponse
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            c=native(Path(td)/'c',gen('json_i32_vector','fastapi','json-c'),'json-c',libraries); c.migrate.argtypes=[C.POINTER(C.c_int32),C.c_size_t]; c.migrate.restype=C.c_void_p
            reverse=pyfunction(gen('json_i32_vector','json-c','fastapi'))
            rng=random.Random(42)
            for xs in [[],[0],[-2**31,2**31-1],list(range(-100,100)),[rng.randint(-2**31,2**31-1) for _ in range(4096)]]:
                p=c.migrate((C.c_int32*len(xs))(*xs),len(xs));self.assertTrue(p)
                try:self.assertEqual(json.loads(C.string_at(p)),json.loads(JSONResponse(content=xs).body));self.assertEqual(json.loads(reverse(xs)),xs)
                finally:c.release_result(p)
            self.assertFalse(c.migrate(None,1)); self.assertFalse(c.migrate(None,1000001))
            for bad in [[True],[2**31],[-2**31-1],None,(1,)]:
                with self.assertRaises(ValueError): reverse(bad)
    @unittest.skipUnless(available('numpy','pandas'),'NumPy and pandas required')
    def test_count_native(self):
        import numpy as np
        import pandas as pd
        a=pyfunction(gen('count_nonzero_i32','pandas','numpy'));b=pyfunction(gen('count_nonzero_i32','numpy','pandas'))
        rng=random.Random(13)
        for xs in [[],[0],[-2**31,0,2**31-1],*[ [rng.choice([-1,0,1]) for _ in range(n)] for n in range(128)]]:
            x=np.array(xs,dtype=np.int32); y=pd.Series(xs,dtype='int32'); expected=sum(v!=0 for v in xs)
            self.assertEqual(a(x),expected);self.assertEqual(b(y),expected)
        for bad in [np.array([1],dtype=np.int64),np.array([[1]],dtype=np.int32)]:
            with self.assertRaises(ValueError):a(bad)
        with self.assertRaises(ValueError):b(pd.Series([1,None]))
    @unittest.skipUnless(shutil.which('gcc') and pkg('openssl'),'OpenSSL required')
    def test_openssl_native(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            c=native(Path(td)/'c',gen('sha256_hex','guava','openssl'),'openssl',libraries);c.migrate.argtypes=[C.c_char_p,C.c_size_t,C.c_void_p];c.migrate.restype=C.c_int
            rng=random.Random(55)
            for data in [b'',b'abc',bytes(range(256)),b'\x00\xff'*65536,*[rng.randbytes(n) for n in range(130)]]:
                out=C.create_string_buffer(65);self.assertEqual(c.migrate(data,len(data),out),0);self.assertEqual(out.value.decode(),hashlib.sha256(data).hexdigest())
            self.assertEqual(c.migrate(None,1,C.create_string_buffer(65)),-1)
    @unittest.skipUnless(shutil.which('gcc') and pkg('sqlite3'),'SQLite required')
    def test_sqlite_native(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            c=native(Path(td)/'c',gen('sql_count_key','dapper','sqlite'),'sqlite3',libraries);c.migrate.argtypes=[C.c_void_p,C.c_int32,C.POINTER(C.c_int64)];c.migrate.restype=C.c_int
            dbapi=sqlite_api(libraries);dbapi.sqlite3_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)];dbapi.sqlite3_exec.argtypes=[C.c_void_p,C.c_char_p,C.c_void_p,C.c_void_p,C.c_void_p];dbapi.sqlite3_close.argtypes=[C.c_void_p]
            db=C.c_void_p(); self.assertEqual(dbapi.sqlite3_open(b':memory:',C.byref(db)),0)
            try:
                out=C.c_int64(-123);self.assertNotEqual(c.migrate(db,0,C.byref(out)),0);self.assertEqual(out.value,-123)
                rng=random.Random(14);xs=[-2**31,2**31-1,0,*[rng.randint(-10,10) for _ in range(1000)]]
                sql='CREATE TABLE items(id INTEGER PRIMARY KEY,item_key INTEGER NOT NULL);INSERT INTO items(item_key) VALUES '+','.join(f'({v})' for v in xs)
                self.assertEqual(dbapi.sqlite3_exec(db,sql.encode(),None,None,None),0)
                for key in [-2**31,2**31-1,*range(-12,13)]:
                    self.assertEqual(c.migrate(db,key,C.byref(out)),0);self.assertEqual(out.value,xs.count(key))
            finally:self.assertEqual(dbapi.sqlite3_close(db),0)
    @unittest.skipUnless(shutil.which('gcc') and pkg('libcurl'),'libcurl required')
    def test_http_status_native(self):
        # Loopback only, no external calls. Native curl performs the transfer;
        # the generated adapter reads the already completed response status.
        import http.server, threading
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(int(self.path[1:])); self.end_headers()
            def log_message(self,*args):pass
        server=http.server.HTTPServer(('127.0.0.1',0),Handler); t=threading.Thread(target=server.serve_forever,daemon=True); t.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                root=Path(td); files=gen('http_status','reqwest','curl');write_new_directory(root/'c',files)
                wrapper=root/'c'/'wrapper.c';wrapper.write_text('''#include "migration.c"
int run(const char *url,long *out){
 CURL *h=curl_easy_init(); if(!h)return -1;
 curl_easy_setopt(h,CURLOPT_URL,url); curl_easy_setopt(h,CURLOPT_PROXY,"");
 curl_easy_setopt(h,CURLOPT_TIMEOUT,5L); int rc=-1;
 if(curl_easy_perform(h)==CURLE_OK)rc=migrate(h,out);
 curl_easy_cleanup(h);return rc;
}
''')
                flags=subprocess.check_output([shutil.which('pkg-config') or 'pkg-config','--cflags','--libs','libcurl'],text=True).split()
                subprocess.run(['gcc','-shared','-fPIC','-Wall','-Wextra','-Werror',str(wrapper),'-o',str(root/'lib.so'),*flags],check=True,capture_output=True)
                c=C.CDLL(str(root/'lib.so'));c.run.argtypes=[C.c_char_p,C.POINTER(C.c_long)];c.run.restype=C.c_int
                for status in (200,204,301,404,500,599):
                    out=C.c_long();self.assertEqual(c.run(f'http://127.0.0.1:{server.server_port}/{status}'.encode(),C.byref(out)),0);self.assertEqual(out.value,status)
        finally:server.shutdown();server.server_close();t.join()
    def test_dynamic_routes_and_rejection(self):
        expected={'/hello':'message','/id':'id'}
        for source in SOURCE_WEB:
            first=lower_dynamic('fastapi',source,DYNAMIC);code=first['urls.py' if source=='django' else 'app.py'].decode()
            self.assertEqual(recognize_dynamic(source,code),expected)
            for target in WEB:
                files=lower_dynamic(source,target,code);self.assertEqual(json.loads(files['migration-report.json'])['routes'],expected);self.assertEqual(files,lower_dynamic(source,target,code))
        for bad in [DYNAMIC+'\nprint(1)',DYNAMIC.replace('value: str','value: int'),DYNAMIC.replace('"message": value','"message": value.upper()'),DYNAMIC.replace('/hello/{value}','/docs/{value}'),DYNAMIC.replace('/id/{value}','/HELLO/{value}'),DYNAMIC.replace('"message": value','"message": value, "other": 1')]:
            with self.assertRaises(Unsupported):lower_dynamic('fastapi','spring',bad)
    @unittest.skipUnless(available('fastapi','httpx'),'FastAPI and HTTPX required')
    def test_dynamic_http(self):
        from fastapi.testclient import TestClient
        original={};exec(DYNAMIC,original);client=TestClient(original['app'])
        for source in SOURCE_WEB:
            first=lower_dynamic('fastapi',source,DYNAMIC);code=first['urls.py' if source=='django' else 'app.py'].decode(); second=lower_dynamic(source,'fastapi',code);scope={};exec(second['app.py'],scope);target=TestClient(scope['app'])
            for prefix in ('hello','id'):
                for value in ('x','ABC','001','x-y_z','0'*512):
                    path=f'/{prefix}/{value}';a=client.get(path);b=target.get(path);self.assertEqual(a.status_code,b.status_code);self.assertEqual(a.json(),b.json())
    def test_native_web_roundtrip(self):
        for emit,recognize,src in [(lower_web,recognize_web,SOURCE),(lower_dynamic,recognize_dynamic,DYNAMIC)]:
            expected=recognize('fastapi',src)
            for source in NATIVE_WEB:
                original=emit('fastapi',source,src)[_NATIVE_FILES[source]].decode()
                self.assertEqual(recognize(source,original),expected)
                for target in WEB:
                    out=emit(source,target,original)
                    self.assertEqual(json.loads(out['migration-report.json'])['routes'],expected)
                    self.assertEqual(out,emit(source,target,original))
                for bad in [original+'\n// unexpected change',original.replace('migration','other',1) if source=='spring' else original.replace('application/json','text/plain',1) if emit==lower_web and source!='axum' else original.replace('127.0.0.1','0.0.0.0',1) if source=='axum' else original.replace('app.Run();','app.Run(); // change')]:
                    with self.assertRaises(Unsupported):emit(source,'fastapi',bad)
    def test_atomic_batch_and_catalog(self):
        self.assertEqual({x['operation'] for x in operation_catalog()},set(OPERATIONS))
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); (root/'fragment.txt').write_text(OPERATIONS['sha256_hex']['guava']); (root/'app.py').write_text(DYNAMIC)
            jobs=[{'id':'digest','mode':'lower','source':'fragment.txt','source_framework':'guava','target_framework':'openssl','type':'bytes'}, {'id':'api','mode':'web-dynamic','source':'app.py','source_framework':'fastapi','target_framework':'spring'}]
            m=root/'batch.json'; m.write_text(json.dumps({'jobs':jobs})); out=batch(m)
            self.assertEqual(out,batch(m));self.assertIn('digest/migration.c',out);self.assertIn('api/pom.xml',out);self.assertEqual(len(json.loads(out['batch-report.json'])['jobs']),2)
            dest=root/'out'; args=['python','migrator.py','framework','batch',str(m),str(dest),'--accept-contract']; self.assertEqual(subprocess.run(args,capture_output=True).returncode,0)
            self.assertEqual(subprocess.run(args,capture_output=True).returncode,2)
            jobs[1]['source']='../app.py';m.write_text(json.dumps({'jobs':jobs})); bad=root/'bad';args[5]=str(bad);self.assertEqual(subprocess.run(args,capture_output=True).returncode,2);self.assertFalse(bad.exists())
            jobs[1]['source']='app.py';jobs[1]['id']='DIGEST';m.write_text(json.dumps({'jobs':jobs}));self.assertRaises(Unsupported,batch,m)
    def test_inventory_extended(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/'build.gradle.kts').write_text('dependencies {\n implementation("org.hibernate.orm:hibernate-core:6.6.13.Final")\n // implementation("com.google.guava:guava:1")\n}\n')
            (root/'vcpkg.json').write_text('{"dependencies":["curl",{"name":"nlohmann-json"},"qtbase","eigen3"]}')
            (root/'Directory.Packages.props').write_text('<Project><ItemGroup><PackageVersion Include="xunit.assert" Version="2.9.3" /></ItemGroup></Project>')
            (root/'pyproject.toml').write_text('[project.optional-dependencies]\nweb=["fastapi>=0.1"]\n[tool.poetry.dependencies]\npython="^3.11"\npandas="*"\n')
            (root/'Cargo.toml').write_text('[workspace.dependencies]\ntokio="1"\n[target.\'cfg(unix)\'.dependencies]\nrenamed={package="reqwest",version="0.12"}\n')
            (root/'build').mkdir();(root/'build'/'requirements.txt').write_text('django')
            out=inventory(root);self.assertFalse(out['parse_errors']); self.assertEqual({e['framework'] for e in out['evidence']},{'hibernate','curl','nlohmann','qt','eigen','xunit','fastapi','pandas','tokio','reqwest'})

if __name__=='__main__':unittest.main()

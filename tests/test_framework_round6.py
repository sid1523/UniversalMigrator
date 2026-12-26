"""Native differential and adversarial tests for Round 6 operations."""
import base64
from contextlib import ExitStack, closing
import ctypes as C
import json
import random
import shutil
import sqlite3
import tempfile
import unittest
import zlib
from pathlib import Path
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.frameworks.registry import EXTRA6, EMITTERS6
from universal_migrator.frameworks.migration import OPERATIONS, lower
from test_framework_migration import available, pkg, pyfunction
from test_framework_round5 import gen, native, sqlite_api

class FrameworkRound6Tests(unittest.TestCase):
    def test_registry_contracts(self):
        self.assertEqual(set(EXTRA6),set(EMITTERS6))
        self.assertEqual(sum(len(o.apis)**2*len(o.types) for o in EXTRA6.values()),83)
        for op,spec in EXTRA6.items():
            for source,api in spec.apis.items():
                for target in spec.apis:
                    files=gen(op,source,target)
                    self.assertEqual(files,gen(op,source,target))
                    self.assertEqual(json.loads(files['migration-report.json'])['contract'],spec.contract)
                with self.assertRaises(Unsupported): lower(source,source,api,'unsupported-type')
                with self.assertRaises(Unsupported): lower(source,source,api+' + 1',spec.types[0])

    @unittest.skipUnless(shutil.which('gcc') and pkg('json-c'),'json-c required')
    def test_json_native(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            c=native(Path(td)/'decode',gen('json_decode_i32_vector','serde','json-c'),'json-c',libraries)
            c.migrate.argtypes=[C.c_char_p,C.POINTER(C.POINTER(C.c_int32)),C.POINTER(C.c_size_t)];c.migrate.restype=C.c_int
            rng=random.Random(2026)
            for xs in [[],[0],[-2**31,2**31-1],list(range(-100,100)),[0]*100000,*[[rng.randint(-2**31,2**31-1) for _ in range(n)] for n in range(100)]]:
                data=(' \t'+json.dumps(xs)+'\r\n').encode();out=C.POINTER(C.c_int32)(); n=C.c_size_t()
                self.assertEqual(c.migrate(data,C.byref(out),C.byref(n)),0)
                try:self.assertEqual(out[:n.value],json.loads(data))
                finally:c.release_result(out)
            for bad in [b'',b'[',b'[]x',b'[1,]',b'[01]',b'[-0]',b'[1.0]',b'[true]',b'[null]',b'["1"]',b'[[1]]',b'[1e0]',b'[2147483648]',b'[-2147483649]',b'[18446744073709551616]',b'[-999999999999999999999999]',b'[1/*x*/]',b'[+1]',b'['+b'0,'*100000+b'0]',b' '*1000001,None]:
                n=C.c_size_t(123);out=C.POINTER(C.c_int32)();self.assertNotEqual(c.migrate(bad,C.byref(out),C.byref(n)),0,bad[:100] if bad else bad);self.assertEqual(n.value,123);self.assertFalse(out)

    @unittest.skipUnless(available('numpy','pandas'),'NumPy and pandas required')
    def test_extrema_native(self):
        import numpy as np
        import pandas as pd
        rng=random.Random(17)
        for op in ('min','max'):
            a=pyfunction(gen(op+'_i32','pandas','numpy')); b=pyfunction(gen(op+'_i32','numpy','pandas'))
            oracle=min if op=='min' else max
            for xs in [[0],[-2**31,2**31-1],[-5,-5],*[ [rng.randint(-2**31,2**31-1) for _ in range(n)] for n in range(1,100)]]:
                x=np.array(xs,dtype=np.int32); y=pd.Series(xs,dtype='int32');self.assertEqual(a(x),oracle(xs));self.assertEqual(b(y),oracle(xs))
            for bad in [np.array([],dtype=np.int32),np.array([1],dtype=np.int64),np.array([[1]],dtype=np.int32),np.zeros(1000001,dtype=np.int32)]:
                with self.assertRaises(ValueError):a(bad)
            for bad in [pd.Series([],dtype='int32'),pd.Series([1,None])]:
                with self.assertRaises(ValueError):b(bad)

    @unittest.skipUnless(shutil.which('gcc') and pkg('zlib') and pkg('openssl'),'zlib and OpenSSL required')
    def test_binary_native(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            c=native(Path(td)/'adler',gen('adler32','guava','zlib'),'zlib',libraries); c.migrate.argtypes=[C.c_char_p,C.c_size_t,C.POINTER(C.c_uint32)];c.migrate.restype=C.c_int
            b=native(Path(td)/'base64',gen('base64_encode','qt','openssl'),'openssl',libraries);b.migrate.argtypes=[C.c_char_p,C.c_size_t];b.migrate.restype=C.c_void_p
            rng=random.Random(123)
            for data in [b'',b'\0',bytes(range(256)),b'\xff'*1000000,*[rng.randbytes(n) for n in range(130)]]:
                out=C.c_uint32();self.assertEqual(c.migrate(data,len(data),C.byref(out)),0);self.assertEqual(out.value,zlib.adler32(data))
                p=b.migrate(data,len(data));self.assertTrue(p)
                try:self.assertEqual(C.string_at(p),base64.b64encode(data))
                finally:b.release_result(p)
            self.assertEqual(c.migrate(None,0,C.byref(out)),0);self.assertEqual(out.value,1)
            self.assertNotEqual(c.migrate(None,1,C.byref(out)),0);self.assertFalse(b.migrate(None,1));self.assertFalse(b.migrate(b'a',1000001))

    @unittest.skipUnless(shutil.which('gcc') and pkg('sqlite3'),'SQLite required')
    def test_sql_delete_native(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            root=Path(td);c=native(root/'delete',gen('sql_delete_key','dapper','sqlite'),'sqlite3',libraries);c.migrate.argtypes=[C.c_void_p,C.c_int32,C.POINTER(C.c_int32)];c.migrate.restype=C.c_int
            api=sqlite_api(libraries);api.sqlite3_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)];api.sqlite3_close.argtypes=[C.c_void_p];api.sqlite3_exec.argtypes=[C.c_void_p,C.c_char_p,C.c_void_p,C.c_void_p,C.c_void_p]
            dbfile=root/'native.db'; rng=random.Random(28); values=[-2**31,2**31-1,0,*[rng.randint(-20,20) for _ in range(1000)]]
            for filename in [dbfile,root/'oracle.db']:
                with closing(sqlite3.connect(filename)) as con, con:
                    con.execute('CREATE TABLE items(item_key INTEGER NOT NULL)');con.executemany('INSERT INTO items VALUES (?)',[(v,) for v in values])
            db=C.c_void_p();self.assertEqual(api.sqlite3_open(str(dbfile).encode(),C.byref(db)),0)
            try:
                with closing(sqlite3.connect(root/'oracle.db',isolation_level=None)) as oracle,closing(sqlite3.connect(dbfile)) as actual:
                    out=C.c_int32(-1)
                    self.assertEqual(api.sqlite3_exec(db,b'BEGIN',None,None,None),0);self.assertNotEqual(c.migrate(db,0,C.byref(out)),0);self.assertEqual(out.value,-1);self.assertEqual(api.sqlite3_exec(db,b'ROLLBACK',None,None,None),0)
                    for key in [-2**31,2**31-1,*range(-22,23),0]:
                        expected=oracle.execute('DELETE FROM items WHERE item_key=?',(key,)).rowcount
                        self.assertEqual(c.migrate(db,key,C.byref(out)),0);self.assertEqual(out.value,expected)
                        self.assertEqual(actual.execute('SELECT item_key FROM items ORDER BY rowid').fetchall(),oracle.execute('SELECT item_key FROM items ORDER BY rowid').fetchall())
            finally:self.assertEqual(api.sqlite3_close(db),0)

    @unittest.skipUnless(shutil.which('gcc') and pkg('sqlite3'),'SQLite required')
    def test_sql_insert_update_native(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            root=Path(td); ins=native(root/'insert',gen('sql_insert_key','dapper','sqlite'),'sqlite3',libraries); upd=native(root/'update',gen('sql_update_key','dapper','sqlite'),'sqlite3',libraries)
            ins.migrate.argtypes=[C.c_void_p,C.c_int32,C.POINTER(C.c_int32)];ins.migrate.restype=C.c_int
            upd.migrate.argtypes=[C.c_void_p,C.c_int32,C.c_int32,C.POINTER(C.c_int32)];upd.migrate.restype=C.c_int
            api=sqlite_api(libraries);api.sqlite3_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)];api.sqlite3_close.argtypes=[C.c_void_p];api.sqlite3_exec.argtypes=[C.c_void_p,C.c_char_p,C.c_void_p,C.c_void_p,C.c_void_p]
            dbfile=root/'native.db'; db=C.c_void_p(); self.assertEqual(api.sqlite3_open(str(dbfile).encode(),C.byref(db)),0)
            try:
                self.assertEqual(api.sqlite3_exec(db,b'CREATE TABLE items(item_key INTEGER NOT NULL)',None,None,None),0)
                with closing(sqlite3.connect(':memory:',isolation_level=None)) as oracle,closing(sqlite3.connect(dbfile)) as actual:
                    oracle.execute('CREATE TABLE items(item_key INTEGER NOT NULL)')
                    rng=random.Random(919); out=C.c_int32(-1)
                    for v in [-2**31,2**31-1,0,*[rng.randrange(-10,11) for _ in range(200)]]:
                        self.assertEqual(ins.migrate(db,v,C.byref(out)),0);self.assertEqual(out.value,oracle.execute('INSERT INTO items VALUES (?)',(v,)).rowcount)
                    for key,replacement in [(0,0),(2**31-1,-2**31),(-2**31,2**31-1),(999,0),*[(rng.randrange(-10,11),rng.randrange(-10,11)) for _ in range(60)]]:
                        self.assertEqual(upd.migrate(db,key,replacement,C.byref(out)),0);self.assertEqual(out.value,oracle.execute('UPDATE items SET item_key=? WHERE item_key=?',(replacement,key)).rowcount)
                        self.assertEqual(actual.execute('SELECT item_key FROM items ORDER BY rowid').fetchall(),oracle.execute('SELECT item_key FROM items ORDER BY rowid').fetchall())
            finally:self.assertEqual(api.sqlite3_close(db),0)

    def test_bounded_inputs(self):
        from universal_migrator.frameworks.migration import batch, main
        from universal_migrator.frameworks.catalog import inventory
        from universal_migrator.io import read_bounded_text
        from contextlib import redirect_stderr
        from io import StringIO
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);fragment=root/'fragment.txt'; fragment.write_text('x'*250001)
            with self.assertRaises(Unsupported): read_bounded_text(fragment,250000)
            with self.assertRaises(Unsupported): read_bounded_text(root,250000)
            with redirect_stderr(StringIO()),self.assertRaises(SystemExit) as rejected:
                main(['lower',str(fragment),str(root/'out'),'--source-framework','numpy','--target-framework','pandas','--type','i32_vector','--accept-contract'])
            self.assertEqual(rejected.exception.code,2);self.assertFalse((root/'out').exists())
            (root/'requirements.txt').write_text('numpy\n'+' '*2000000)
            inv=inventory(root);self.assertEqual(inv['evidence'],[]);self.assertEqual(len(inv['parse_errors']),1)
            # Every file is individually within bounds; the aggregate is not.
            fragment.write_text(OPERATIONS['sum_i32']['numpy']+' '*249000)
            manifest=root/'jobs.json';manifest.write_text(json.dumps({'jobs':[{'id':str(i),'mode':'lower','source':fragment.name,'source_framework':'numpy','target_framework':'pandas','type':'i32_vector'} for i in range(17)]}))
            with self.assertRaisesRegex(Unsupported,'batch total input'):batch(manifest)

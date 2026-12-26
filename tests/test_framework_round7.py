"""Differential tests using native libraries and independent reference operations."""
import base64
from contextlib import ExitStack
import ctypes as C
import json
import random
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.frameworks.registry import EXTRA7, EMITTERS7
from universal_migrator.frameworks.migration import lower
from test_framework_migration import available, pkg, pyfunction
from test_framework_round5 import gen, native, sqlite_api

class FrameworkRound7Tests(unittest.TestCase):
    def test_generation(self):
        self.assertEqual(set(EXTRA7),set(EMITTERS7))
        for op,spec in EXTRA7.items():
            for source,fragment in spec.apis.items():
                for target in spec.apis:
                    files=gen(op,source,target)
                    self.assertEqual(files,gen(op,source,target))
                    self.assertEqual(json.loads(files['migration-report.json'])['contract'],spec.contract)
                with self.assertRaises(Unsupported): lower(source,source,fragment+' + 1',spec.types[0])
                with self.assertRaises(Unsupported): lower(source,source,fragment,'unsupported')

    @unittest.skipUnless(available('numpy','pandas'),'NumPy and pandas required')
    def test_dot(self):
        import numpy as np
        import pandas as pd
        a=pyfunction(gen('dot_i32_bounded','pandas','numpy'))
        b=pyfunction(gen('dot_i32_bounded','numpy','pandas'))
        rng=random.Random(29)
        pairs=[([],[]),([1000000,-1000000],[1000000,1000000]),([1000000]*1000000,[1000000]*1000000)]
        pairs.extend(([rng.randint(-1000000,1000000) for _ in range(n)],[rng.randint(-1000000,1000000) for _ in range(n)]) for n in range(100))
        for x,y in pairs:
            expected=sum(i*j for i,j in zip(x,y))
            self.assertEqual(a(np.array(x,dtype=np.int32),np.array(y,dtype=np.int32)),expected)
            self.assertEqual(b(pd.Series(x,dtype='int32'),pd.Series(y,dtype='int32')),expected)
        x=np.array([1],dtype=np.int32)
        for y in (np.array([1000001],dtype=np.int32),np.array([],dtype=np.int32),np.array([1],dtype=np.int64),np.array([[1]],dtype=np.int32)):
            with self.assertRaises(ValueError):a(x,y)
        with self.assertRaises(ValueError): b(pd.Series([1],dtype='int32'),pd.Series([1],index=[2],dtype='int32'))

    @unittest.skipUnless(available('numpy','pandas'),'NumPy and pandas required')
    def test_sort(self):
        import numpy as np
        import pandas as pd
        a=pyfunction(gen('sort_i32_copy','pandas','numpy'));b=pyfunction(gen('sort_i32_copy','numpy','pandas'))
        rng=random.Random(87)
        for xs in [[],[0],[2**31-1,-2**31,0,0],*[ [rng.randrange(-10,11) for _ in range(n)] for n in range(100)]]:
            x=np.array(xs,dtype=np.int32);y=pd.Series(xs,dtype='int32',index=list(reversed(range(len(xs)))))
            self.assertEqual(a(x).tolist(),sorted(xs));self.assertEqual(b(y).tolist(),sorted(xs))
            self.assertEqual(x.tolist(),xs);self.assertEqual(y.tolist(),xs)
        with self.assertRaises(ValueError):a(np.array([1.5]))
        with self.assertRaises(ValueError):b(pd.Series([1,None]))

    @unittest.skipUnless(shutil.which('gcc') and pkg('openssl'),'OpenSSL required')
    def test_base64_native(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            c=native(Path(td)/'decode',gen('base64_decode_canonical','guava','openssl'),'openssl',libraries)
            c.migrate.argtypes=[C.c_char_p,C.c_size_t,C.POINTER(C.c_void_p),C.POINTER(C.c_size_t)];c.migrate.restype=C.c_int
            rng=random.Random(77)
            for data in [b'',b'\0',bytes(range(256)),b'\xff'*750000,*[rng.randbytes(n) for n in range(256)]]:
                encoded=base64.b64encode(data);out=C.c_void_p();n=C.c_size_t()
                self.assertEqual(c.migrate(encoded,len(encoded),C.byref(out),C.byref(n)),0)
                try:self.assertEqual(C.string_at(out,n.value),data)
                finally:c.release_result(out)
            for invalid in [b'A',b'AB==',b'AAB=',b'====',b'AA=A',b'AA==\n',b'AA-_',b'\0AAA',b'AA==AAAA',b'AA===',b'A'*1000004]:
                out=C.c_void_p();n=C.c_size_t(123)
                self.assertNotEqual(c.migrate(invalid,len(invalid),C.byref(out),C.byref(n)),0,invalid[:20]);self.assertFalse(out);self.assertEqual(n.value,123)

    @unittest.skipUnless(shutil.which('gcc') and pkg('sqlite3'),'SQLite required')
    def test_transaction_native(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            root=Path(td);c=native(root/'insert',gen('sql_insert_batch','dapper','sqlite'),'sqlite3',libraries)
            c.migrate.argtypes=[C.c_void_p,C.POINTER(C.c_int32),C.c_size_t,C.POINTER(C.c_int32)];c.migrate.restype=C.c_int
            api=sqlite_api(libraries);api.sqlite3_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)];api.sqlite3_close.argtypes=[C.c_void_p];api.sqlite3_exec.argtypes=[C.c_void_p,C.c_char_p,C.c_void_p,C.c_void_p,C.c_void_p];api.sqlite3_get_autocommit.argtypes=[C.c_void_p]
            filename=root/'db.sqlite'; db=C.c_void_p();self.assertEqual(api.sqlite3_open(str(filename).encode(),C.byref(db)),0)
            schema='CREATE TABLE items(item_key INTEGER NOT NULL UNIQUE CHECK(item_key != 7))'
            oracle=sqlite3.connect(':memory:',isolation_level=None);actual=sqlite3.connect(filename)
            try:
                self.assertEqual(api.sqlite3_exec(db,schema.encode(),None,None,None),0);oracle.execute(schema)
                for values in [[],[0,-2**31,2**31-1],[2,3,0],[4,7,5],[6,6],list(range(100,1100)),[1,8]]:
                    out=C.c_int32(-1);arr=(C.c_int32*len(values))(*values)
                    try:expected=oracle.execute('INSERT INTO items(item_key) SELECT value FROM json_each(?) ORDER BY key',(json.dumps(values),)).rowcount
                    except sqlite3.IntegrityError:expected=None
                    rc=c.migrate(db,arr,len(values),C.byref(out))
                    if expected is None:self.assertNotEqual(rc,0);self.assertEqual(out.value,-1)
                    else:self.assertEqual(rc,0);self.assertEqual(out.value,expected)
                    self.assertEqual(api.sqlite3_get_autocommit(db),1)
                    self.assertEqual(actual.execute('SELECT item_key FROM items ORDER BY rowid').fetchall(),oracle.execute('SELECT item_key FROM items ORDER BY rowid').fetchall())
                self.assertEqual(api.sqlite3_exec(db,b'BEGIN',None,None,None),0)
                self.assertNotEqual(c.migrate(db,None,0,C.byref(out)),0)
                self.assertEqual(api.sqlite3_get_autocommit(db),0)
                self.assertEqual(api.sqlite3_exec(db,b'ROLLBACK',None,None,None),0)
            finally:actual.close();oracle.close();self.assertEqual(api.sqlite3_close(db),0)

    @unittest.skipUnless(available('fastapi') and shutil.which('gcc'),'FastAPI and gcc required')
    @unittest.skipUnless(pkg('json-c'),'json-c required')
    def test_boolean_json(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            c=native(Path(td)/'json',gen('json_bool_vector','fastapi','json-c'),'json-c',libraries)
            c.migrate.argtypes=[C.POINTER(C.c_bool),C.c_size_t];c.migrate.restype=C.c_void_p
            f=pyfunction(gen('json_bool_vector','json-c','fastapi'));g=pyfunction(gen('json_bool_vector','fastapi','flask')) if available('flask') else None
            rng=random.Random(29)
            for xs in [[],[True],[False],[True,False]*500000,*[[bool(rng.randrange(2)) for _ in range(n)] for n in range(100)]]:
                a=(C.c_bool*len(xs))(*xs);p=c.migrate(a,len(xs));self.assertTrue(p)
                try:
                    result=json.loads(C.string_at(p));self.assertEqual(result,xs);self.assertTrue(all(type(x) is bool for x in result))
                    self.assertEqual(json.loads(f(xs)),result)
                    if g is not None:self.assertEqual(json.loads(g(xs)),result)
                finally:c.release_result(p)
            for bad in [[0],[1],[None],['true'],[True]*1000001]:
                with self.assertRaises(ValueError):f(bad)
                if g is not None:
                    with self.assertRaises(ValueError):g(bad)
            self.assertFalse(c.migrate(None,1));self.assertFalse(c.migrate(None,1000001))

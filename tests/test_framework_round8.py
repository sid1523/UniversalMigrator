"""Native differential and fail-closed tests for Round 8."""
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
from universal_migrator.frameworks.registry import EXTRA8, EMITTERS8
from universal_migrator.frameworks.migration import lower, batch, main, OPERATIONS, TYPES
from universal_migrator.frameworks.functions import lower_function, PARAMETERS, FUNCTION_IMPORTS
from test_framework_migration import available, pkg, pyfunction
from test_framework_round5 import gen, native, sqlite_api

class FrameworkRound8Tests(unittest.TestCase):
    def test_generation(self):
        self.assertEqual(EXTRA8.keys(),EMITTERS8.keys())
        for op,spec in EXTRA8.items():
            for source,fragment in spec.apis.items():
                for target in spec.apis:
                    files=gen(op,source,target)
                    self.assertEqual(files,gen(op,source,target))
                    self.assertEqual(json.loads(files['migration-report.json'])['operation'],op)
                with self.assertRaises(Unsupported): lower(source,source,fragment+' + 1',spec.types[0])
                with self.assertRaises(Unsupported): lower(source,source,fragment,'unsupported')

    @unittest.skipUnless(available('numpy','pandas'),'NumPy and pandas required')
    def test_matrix_product(self):
        import numpy as np
        import pandas as pd
        a=pyfunction(gen('matmul_i32_bounded','pandas','numpy'))
        b=pyfunction(gen('matmul_i32_bounded','numpy','pandas'))
        rng=random.Random(172)
        for m,k,n in [(1,1,1),(2,3,4),(256,256,256),*[(rng.randint(1,10),rng.randint(1,10),rng.randint(1,10)) for _ in range(70)]]:
            x=[[rng.randint(-1000000,1000000) for _ in range(k)] for _ in range(m)]
            y=[[rng.randint(-1000000,1000000) for _ in range(n)] for _ in range(k)]
            if m==256: x=[[1000000]*k for _ in range(m)];y=[[-1000000]*n for _ in range(k)]
            expected=[[sum(i*j for i,j in zip(row,col)) for col in zip(*y)] for row in x]
            xn=np.array(x,dtype='int32');yn=np.array(y,dtype='int32');xp=pd.DataFrame(x,dtype='int32');yp=pd.DataFrame(y,dtype='int32')
            ar=a(xn,yn);br=b(xp,yp)
            self.assertEqual(ar.tolist(),expected);self.assertEqual(br.to_numpy().tolist(),expected)
            self.assertEqual(ar.dtype,np.dtype('int64'));self.assertTrue(all(d==np.dtype('int64') for d in br.dtypes))
            self.assertEqual(xn.tolist(),x);self.assertEqual(xp.to_numpy().tolist(),x)
        x=np.array([[1]],dtype='int32')
        for y in (np.array([1],dtype='int32'),np.array([[1]],dtype='int64'),np.zeros((0,1),dtype='int32'),np.array([[1000001]],dtype='int32'),np.zeros((2,1),dtype='int32'),np.zeros((1,257),dtype='int32')):
            with self.assertRaises(ValueError): a(x,y)
        with self.assertRaises(ValueError): b(pd.DataFrame([[1]],dtype='int32',columns=[5]),pd.DataFrame([[1]],dtype='int32'))

    @unittest.skipUnless(available('numpy','pandas'),'NumPy and pandas required')
    def test_transpose_independence(self):
        import numpy as np
        import pandas as pd
        a=pyfunction(gen('transpose_i32_copy','eigen','numpy'))
        b=pyfunction(gen('transpose_i32_copy','numpy','pandas'))
        for rows,cols in [(1,1),(2,3),(256,1),(1,256)]:
            x=np.arange(rows*cols,dtype='int32').reshape(rows,cols);x[0,0]=-2**31
            p=pd.DataFrame(x.copy());expected=x.T.tolist()
            y=a(x);q=b(p);self.assertEqual(y.tolist(),expected);self.assertEqual(q.to_numpy().tolist(),expected)
            y[0,0]=7;q.iloc[0,0]=8;self.assertEqual(x[0,0],-2**31);self.assertEqual(p.iloc[0,0],-2**31)
        with self.assertRaises(ValueError): a(np.zeros((0,1),dtype='int32'))
        with self.assertRaises(ValueError): b(pd.DataFrame([[1]],dtype='int64'))

    @unittest.skipUnless(shutil.which('gcc') and pkg('json-c'),'json-c required')
    def test_bool_decode_native(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            c=native(Path(td)/'json',gen('json_decode_bool_vector','serde','json-c'),'json-c',libraries)
            c.migrate.argtypes=[C.c_char_p,C.POINTER(C.c_void_p),C.POINTER(C.c_size_t)];c.migrate.restype=C.c_int
            rng=random.Random(19)
            for vals in [[],[True],[False],[True,False]*50000,*[[bool(rng.randrange(2)) for _ in range(n)] for n in range(120)]]:
                text=(' \r\n'+json.dumps(vals, separators=(',\t',':'))+'\n').encode();out=C.c_void_p();n=C.c_size_t()
                self.assertEqual(c.migrate(text,C.byref(out),C.byref(n)),0)
                try:self.assertEqual(list((C.c_bool*n.value).from_address(out.value)),json.loads(text))
                finally:c.release_result(out)
            for invalid in [b'',b'null',b'[0]',b'[1]',b'[null]',b'["true"]',b'[TRUE]',b'[false,]',b'[true false]',b'[false][]',b'[false/*x*/]',b'\xef\xbb\xbf[true]',b'[true\x0b]',b'['+b'true,'*100000+b'true]',b' '*1000001]:
                out=C.c_void_p();n=C.c_size_t(123)
                self.assertNotEqual(c.migrate(invalid,C.byref(out),C.byref(n)),0,invalid[:20]);self.assertFalse(out);self.assertEqual(n.value,123)

    @unittest.skipUnless(shutil.which('gcc') and pkg('sqlite3'),'SQLite required')
    def test_sorted_read_native(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            root=Path(td);c=native(root/'read',gen('sql_read_sorted_keys','dapper','sqlite'),'sqlite3',libraries)
            c.migrate.argtypes=[C.c_void_p,C.POINTER(C.c_void_p),C.POINTER(C.c_size_t)];c.migrate.restype=C.c_int
            api=sqlite_api(libraries);api.sqlite3_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)];api.sqlite3_close.argtypes=[C.c_void_p]
            path=root/'db'; oracle=sqlite3.connect(path,isolation_level=None);oracle.execute('CREATE TABLE items(item_key INTEGER NOT NULL)')
            db=C.c_void_p();self.assertEqual(api.sqlite3_open(str(path).encode(),C.byref(db)),0)
            try:
                rng=random.Random(53)
                for vals in [[],[0,0,-2**31,2**31-1],[rng.randint(-100,100) for _ in range(100000)]]:
                    oracle.execute('DELETE FROM items');oracle.executemany('INSERT INTO items VALUES (?)',((x,) for x in vals)) if len(vals)<100 else None
                    if len(vals)>=100:
                        oracle.execute('BEGIN');oracle.executemany('INSERT INTO items VALUES (?)',((x,) for x in vals));oracle.execute('COMMIT')
                    out=C.c_void_p();n=C.c_size_t(123)
                    self.assertEqual(c.migrate(db,C.byref(out),C.byref(n)),0)
                    try: self.assertEqual(list((C.c_int32*n.value).from_address(out.value)) if n.value else [],sorted(vals))
                    finally:c.release_result(out)
                    self.assertEqual(oracle.execute('SELECT COUNT(*) FROM items').fetchone()[0],len(vals))
                oracle.execute('INSERT INTO items VALUES (9)');out=C.c_void_p();n=C.c_size_t(123)
                self.assertNotEqual(c.migrate(db,C.byref(out),C.byref(n)),0);self.assertFalse(out);self.assertEqual(n.value,123)
                for bad in ('wrong',2**31,1.5):
                    oracle.execute('DELETE FROM items');oracle.execute('INSERT INTO items VALUES (?)',(bad,))
                    self.assertNotEqual(c.migrate(db,C.byref(out),C.byref(n)),0);self.assertFalse(out);self.assertEqual(n.value,123)
            finally:oracle.close();self.assertEqual(api.sqlite3_close(db),0)

    def test_function_recognition(self):
        for op,params in PARAMETERS.items():
            for source,(module,symbol,_) in FUNCTION_IMPORTS.items():
                if source not in OPERATIONS[op]: continue
                canonical=OPERATIONS[op][source]
                imp=f'from {module} import {symbol}' if symbol else f'import {module}'
                source_code=f'{imp}\ndef calc({",".join(params)}):\n    return {canonical}\n'
                for target in OPERATIONS[op]:
                    for typ in TYPES[op]:
                        actual=lower_function(source,target,source_code,typ);expected=lower(source,target,canonical,typ)
                        self.assertEqual({k:v for k,v in actual.items() if k!='migration-report.json'},{k:v for k,v in expected.items() if k!='migration-report.json'})
        source='import numpy as np\ndef product(a,b):\n    return np.matmul(a.astype(np.int64),b.astype(np.int64))\n'
        actual=lower_function('numpy','pandas',source,'bounded_i32_matrix_pair')
        self.assertEqual(json.loads(actual['migration-report.json'])['source_parameters'],['a','b'])
        for bad in [source+'print(1)',source.replace('import numpy','import evil'),source.replace('def product','@evil\ndef product'),source.replace('(a,b)','(np,b)'),source.replace('(a,b)','(a,b=1)'),source.replace('np.matmul','np.dot'),source.replace('a.astype(np.int64),b.astype(np.int64)','b.astype(np.int64),a.astype(np.int64)'),source.replace('return','x=1\n    return')]:
            with self.assertRaises(Unsupported):lower_function('numpy','pandas',bad,'bounded_i32_matrix_pair')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'source.py').write_text(source)
            job=dict(id='matrix',mode='function',source='source.py',source_framework='numpy',target_framework='eigen',type='bounded_i32_matrix_pair')
            manifest=root/'jobs.json';manifest.write_text(json.dumps({'jobs':[job]}));self.assertIn('matrix/migration.cpp',batch(manifest))
            self.assertEqual(main(['function',str(root/'source.py'),str(root/'out'),'--source-framework','numpy','--target-framework','eigen','--type','bounded_i32_matrix_pair','--accept-contract']),0)
            self.assertTrue((root/'out'/'migration.cpp').is_file())

    @unittest.skipUnless(available('fastapi') and shutil.which('gcc'),'FastAPI and gcc required')
    @unittest.skipUnless(pkg('json-c'),'json-c required')
    def test_real_source_function(self):
        source='from fastapi.responses import JSONResponse as Response\ndef encode(flags):\n    return Response(content=flags).body.decode("utf-8")\n'
        files=lower_function('fastapi','json-c',source,'bool_vector')
        for bad in [source.replace('fastapi.responses','untrusted'),source.replace('import JSONResponse','import Other'),source.replace('def encode(flags)','def Response(flags)'),source.replace('def encode(flags)','def encode(Response)'),source.replace('def encode(flags)','def __debug__(flags)'),source.replace('content=flags','content=[True]')]:
            with self.assertRaises(Unsupported):lower_function('fastapi','json-c',bad,'bool_vector')
        # Only the test fixture is executed, not arbitrary input to the migrator.
        scope={};exec(source,scope)
        with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
            c=native(Path(td)/'encode',files,'json-c',libraries);c.migrate.argtypes=[C.POINTER(C.c_bool),C.c_size_t];c.migrate.restype=C.c_void_p
            for v in ([],[True],[False,True],[False]*1000):
                p=c.migrate((C.c_bool*len(v))(*v),len(v));self.assertTrue(p)
                try:self.assertEqual(json.loads(C.string_at(p)),json.loads(scope['encode'](v)))
                finally:c.release_result(p)

if __name__=='__main__':unittest.main()

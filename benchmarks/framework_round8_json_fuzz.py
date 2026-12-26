"""Independent standard-library oracle for the generated native bool decoder."""
import ctypes as C
from contextlib import ExitStack
import json
from pathlib import Path
import random
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_framework_round5 import gen,native


def run():
    rng=random.Random(863)
    with tempfile.TemporaryDirectory() as td, ExitStack() as libraries:
        c=native(Path(td)/'decode',gen('json_decode_bool_vector','serde','json-c'),'json-c',libraries)
        c.migrate.argtypes=[C.c_char_p,C.POINTER(C.c_void_p),C.POINTER(C.c_size_t)];c.migrate.restype=C.c_int
        accepted=0
        for i in range(10000):
            text=json.dumps([bool(rng.randrange(2)) for _ in range(rng.randrange(20))])
            if i%5:
                for _ in range(rng.randrange(1,5)):
                    j=rng.randrange(len(text)+1)
                    text=text[:j]+rng.choice(['',' ','\n','t','f','0','1','[',']',',','"','\t','\r','\x0b','\x80'])+text[j+rng.randrange(2):]
            try:
                x=json.loads(text);valid=type(x) is list and all(type(v) is bool for v in x)
            except (ValueError,RecursionError):valid=False
            out=C.c_void_p();n=C.c_size_t(123)
            rc=c.migrate(text.encode(),C.byref(out),C.byref(n))
            if (rc==0)!=valid: raise RuntimeError((text,valid,rc))
            if valid:
                try:
                    if list((C.c_bool*n.value).from_address(out.value))!=x: raise RuntimeError('output mismatch')
                finally:c.release_result(out)
                accepted+=1
            elif out.value is not None or n.value!=123: raise RuntimeError('changed output on rejection')
        print(f'10000 deterministic mutation cases against Python JSON oracle: {accepted} accepted, {10000-accepted} rejected, 0 mismatches')

if __name__=='__main__':run()

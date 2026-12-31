import threading, queue, array, zlib, math, cmath, struct
from concurrent.futures import ThreadPoolExecutor, as_completed, wait
from collections import ChainMap; from string import Template
total=0; lock=threading.Lock(); q=queue.Queue(); ev=threading.Event(); loc=threading.local(); loc.v=1
def work(n,*,k=1):
    global total
    for i in range(100):
        with lock: total+=n*k
    q.put((n,threading.current_thread().name)); print(hasattr(loc,"v")); ev.set()
ts=[threading.Thread(target=work,args=(i,),kwargs={"k":2},name=f"t{i}") for i in range(4)]
[t.start() for t in ts]; [t.join() for t in ts]; print(total,q.qsize(),sorted(q.get() for _ in range(4)),ev.wait(),loc.v,q.empty())
class T(threading.Thread):
    def __init__(s,n): super().__init__(); s.n=n
    def run(s): s.r=s.n**2
t=T(7); t.start(); t.join(); print(t.r,t.is_alive(),t.name)
try: t.start()
except RuntimeError as e: print(e)
def f(x):
    if x==3: raise ValueError("three")
    return x*x
with ThreadPoolExecutor(max_workers=3) as ex:
    fs={ex.submit(f,i):i for i in range(5)}
    print(sorted((fs[x],x.result() if not x.exception() else repr(x.exception())) for x in as_completed(fs))); print(list(ex.map(pow,[2,3],[5,2]))); d,nd=wait([ex.submit(f,1)]); print(len(d),len(nd))
try: ex.submit(f,1)
except RuntimeError as e: print(e)
pq=queue.PriorityQueue(); [pq.put(x) for x in (3,1,2)]; print([pq.get() for _ in range(3)])
try: pq.get_nowait()
except queue.Empty: print("empty")
a=array.array("i",[1,2,3]); a.append(4); a[1]=-9; print(a,a[1:3],len(a),a.itemsize,a.tobytes(),sum(a),array.array("d",[1,2.5]),a==array.array("i",[1,-9,3,4]),4 in a)
for bad in (lambda:a.append(2**31),lambda:a.append("x"),lambda:array.array("B",[256])):
    try: bad()
    except Exception as e: print(type(e).__name__,e)
print(zlib.crc32(b"x"*1000),zlib.adler32(b"x"*9999),zlib.crc32(b"b",zlib.crc32(b"a")))
c=ChainMap({"a":1},{"a":2,"b":3}); c["z"]=9; print(c,c["b"],dict(c),len(c),list(c),c.parents,c.new_child({"a":0})["a"],"b" in c,c.get("q",5))
try: c["nope"]
except KeyError as e: print("KeyError",e)
print(Template("$a ${b}x $$ $c").safe_substitute(a=1,b=2),Template("$a").substitute({"a":"q"}))
try: Template("$a").substitute()
except KeyError as e: print(e)
z=complex(1,2); print(z*z,z/(1-1j),abs(z),z.conjugate(),-z,z==1+2j,2*z,z-1,1j,(2+0j),z**3,z.real,[x.hex() for x in (0.1,-2.5,0.0,1e-320,1e300)],pow(3,-1,11),pow(38,-2,97))
m=memoryview(bytearray(range(10))); m[2:4]=b"zz"; print(bytes(m[1:5]),m[-1],m.tolist(),m[2:]==b"zz\x04\x05\x06\x07\x08\t",len(m),m.nbytes)

"""Programs that once gave a wrong result, a crash or code that does not compile. Each target prints what the original prints, or refuses."""
import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source

PROGRAMS = {
    "py_over": ("python", r"""class A:
    def __init__(self) -> None:
        self.n: int = 2
    def sq(self) -> int:
        return self.n * self.n
    def both(self) -> int:
        return self.sq() + self.sq()
class B(A):
    def __init__(self) -> None:
        super().__init__()
        self.m: int = 10
    def sq(self) -> int:
        return self.m
a = A()
print(a.sq(), a.both())
b = B()
print(b.sq(), b.both())
"""),
    "py_prop": ("python", r"""class A:
    def __init__(self) -> None:
        self.n: int = 2
    @property
    def sq(self) -> int:
        self.n += 1
        return self.n * self.n
    def both(self) -> int:
        return self.sq + self.sq
class B(A):
    def __init__(self) -> None:
        super().__init__()
        self.m: int = 10
    @property
    def sq(self) -> int:
        return self.m
a = A()
print(a.sq, a.both(), a.n)
b = B()
print(b.sq, b.both(), b.n)
print(f"{a.sq:>5}|{a.sq}")
"""),
    "py_empty": ("python", r"""def n(m: list[list[int]]) -> int:
    return len(m)
def mk(k: int) -> list[list[int]]:
    if k == 0:
        return []
    return [[k], []]
class Box:
    def __init__(self) -> None:
        self.r: list[list[int]] = []
    def put(self, row: list[int]) -> None:
        self.r.append(row)
print(n([]), n([[], [1]]), len(mk(0)), len(mk(2)))
b = Box()
b.put([])
b.put([4])
print(len(b.r), len(b.r[0]), b.r[1][0])
"""),
    "py_nested": ("python", r"""def f(m: list[list[int]]) -> bool:
    return any(x > 3 for r in m for x in r)
def g(m: list[list[int]]) -> bool:
    return all(x > 0 for r in m if len(r) > 1 for x in r if x != 2)
n = 0
def hit(x: int) -> bool:
    print("hit", x)
    return x == 2
print(f([[1,2],[3,4]]), f([]), g([[0],[1,2]]), g([[1,0],[5,5]]))
print(any(hit(x) for r in [[1,2],[3,4]] for x in r))
print(all(not hit(x) for r in [[1,2],[3,4]] for x in r))
"""),
    "py_fixed": ("python", r"""for x in [0.5, 1.5, 2.675, -0.04, 1e16, 123.456]:
    print(f"{x:.0f} {x:8.2f} {x:<9.1f}| {x:^10.3f}|{x:.1f}")
print(f"{7:.2f} {-3:6.1f}")
"""),
    "c_wrap": ("c", r"""#include <stdio.h>
#include <string.h>
#include <stdlib.h>
int main(void){ unsigned long long U=18446744073709551615ULL; long long x=(long long)U; printf("%lld\n",x); printf("%lld\n",(long long)U); return 0; }
"""),
    "c_fmt": ("c", r"""#include <stdio.h>
#include <string.h>
#include <stdlib.h>
int main(void){ unsigned char b=200; short h=-5; long long L=-9000000000LL; unsigned long long U=18446744073709551615ULL; printf("%3d|%-5d|%6d\n",b,h,h); printf("%llu %lld %21llu\n",U,L,U); printf("%d%%|%5s|%-3d|\n",50,"ab",1); printf("%u %u %5u\n",b,h,h); printf("%d %lld %llu\n",(int)U,(long long)U,(unsigned long long)L); return 0; }
"""),
    "c_fixed": ("c", r"""#include <stdio.h>
#include <string.h>
#include <stdlib.h>
int main(void){ double v[]={0.5,1.5,2.5,-0.5,0.125,1e15,123456.789,-0.0,2.675,1e-7,999.9995,1e22}; for(int i=0;i<12;i++) printf("[%.0f] [%.2f] [%10.3f] [%-9.1f] %f\n",v[i],v[i],v[i],v[i],v[i]); return 0; }
"""),
    "c_enum": ("c", r"""#include <stdio.h>
#include <string.h>
#include <stdlib.h>
enum Color { RED=1, GREEN=RED<<2, BLUE }; typedef enum { LOW=-3, MID, HIGH=5 } Level; static int f(Level l){ return l*2; }
int main(void){ enum Color c=BLUE; Level l=LOW; int a[HIGH]={1}; printf("%d %d %d %d\n",c,GREEN,l,f(HIGH)); printf("%d\n", c-10<0); printf("%d\n", l<0); if(c==BLUE) printf("blue %d\n",a[4]); int RED=9; printf("%d\n",RED); switch(l){case LOW: printf("low\n"); break; default: printf("other\n");} return 0; }
"""),
    "c_enum_unsigned": ("c", r"""#include <stdio.h>
#include <string.h>
#include <stdlib.h>
enum E { A=1, B=2 }; int main(void){ enum E e=A; int d=e-B; printf("%d %d %u\n", d, e-B<0, (unsigned)(e-B)); return 0; }
"""),
    "c_swap_rows": ("c", r"""#include <stdio.h>
#include <string.h>
#include <stdlib.h>
static void sw(int *a,int *b,int n){ for(int i=0;i<n;i++){ int t=a[i]; a[i]=b[i]; b[i]=t; } }
int main(void){ int a[3]={1,2,3}, b[3]={4,5,6}; sw(a,b,3); printf("%d %d %d\n",a[0],b[2],a[2]); return 0; }
"""),
    "cpp_lists": ("cpp", r"""#include <iostream>
#include <vector>
std::vector<int> mk(int k){ if(k==0) return {}; return std::vector<int>{k,k+1}; }
int sum(const std::vector<std::vector<int>>& g){ int s=0; for(size_t i=0;i<g.size();i++) for(size_t j=0;j<g[i].size();j++) s+=g[i][j]; return s; }
int main(){ std::vector<std::vector<int>> g{{1},{2,3}}; std::cout<<sum(g)<<std::endl; std::vector<int> v=mk(4); std::cout<<v[1]<<v.size()<<mk(0).size()<<std::endl; return 0; }
"""),
    "cpp_ref": ("cpp", r"""#include <iostream>
#include <vector>
using namespace std;
void add(vector<int>& a,int x){ a.push_back(x); a[0]=x; }
void reset(vector<int>& a){ a = vector<int>{7}; }
void cp(vector<int> a){ a[0]=99; }
void cl(vector<int>& a){ a.clear(); a.push_back(3); }
int main(){ vector<int> v{1,2}; add(v,5); cout<<v[0]<<" "<<v.size()<<endl; cp(v); cout<<v[0]<<endl; reset(v); cout<<v[0]<<v.size()<<endl; cl(v); cout<<v[0]<<v.size()<<endl; vector<vector<int>> g{{1},{2}}; add(g[1],8); cout<<g[1][0]<<g[1].size()<<endl; }
"""),
    "rust_dec": ("rust", r"""fn main(){ let v:Vec<f64> = vec![0.5,1.5,2.5,-0.04,0.125,-3.14159,999.9995]; for x in v.iter(){ println!("[{:.0}] [{:.2}] [{:10.3}] [{:<9.1}] [{:^11.2}]",x,x,x,x,x); } }
"""),
}
REFUSED = {
    "py_over": ["c", "cpp", "rust", "javascript", "typescript"],
    "py_prop": ["c", "cpp", "rust", "javascript", "typescript"],
    "py_empty": ["c"],
    "py_nested": ["c"],
    "cpp_lists": ["c"],
    "cpp_ref": ["python", "c", "java", "csharp", "javascript", "typescript"],
}
CASES = [(name, target) for name, (source, _) in PROGRAMS.items() for target in oracle.ALL_LANGS if target != source]


@pytest.mark.parametrize("name, target", CASES)
def test_prints_the_same_or_is_refused(name, target):
    lang, source = PROGRAMS[name]
    if target in REFUSED.get(name, ()):
        with pytest.raises(ValueError):
            migrate_source(source, lang, target, use_cache=False)
        return
    ready = oracle.available_toolchains()
    if not (ready[lang] and ready[target]):
        pytest.skip(f"cannot run {lang} or {target} here")
    want = oracle.observe_program(source, lang)
    assert want[0] == 0 and want[1]
    assert oracle.observe_program(migrate_source(source, lang, target, use_cache=False), target)[:2] == want[:2]


def test_a_pointer_that_walks_through_structs_is_refused_by_name():
    source = """#include <stdio.h>
typedef struct { int id; int n; } Item;
int main(void) { Item v[2] = {{1, 2}, {3, 4}}; int s = 0; for (Item *p = v; p < v + 2; p++) s += p->n; printf("%d", s); return 0; }
"""
    with pytest.raises(ValueError, match="the pointer p, which walks through an array"):
        migrate_source(source, "c", "java", use_cache=False)

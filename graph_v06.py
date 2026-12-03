"""Typed nominal records with separate integer/reference slots.
C and C++ trace strong references, including cycles. Python/Java use their
native tracing heaps. Rust emits an original tracing arena (uncompiled).
"""
C_REC='''
typedef struct RecData { size_t n; int64_t *ints; struct RecData **refs; } *Rec;
'''
C_FUN='''
static Rec rec_new(int64_t tag,size_t n){if(n==SIZE_MAX || n+1>SIZE_MAX/sizeof(int64_t) || n+1>SIZE_MAX/sizeof(Rec))trap();Rec r=(Rec)alloc_obj(sizeof(*r),2);r->n=n+1;r->ints=(int64_t*)calloc(r->n,sizeof(int64_t));r->refs=(Rec*)calloc(r->n,sizeof(Rec));if(!r->ints||!r->refs)trap();r->ints[0]=tag;return r;}
static void rec_check(Rec r,size_t i){if(!r||i>=r->n)trap();}
static int64_t rec_get_int(Rec r,size_t i){rec_check(r,i);return r->ints[i];}
static Rec rec_get_ref(Rec r,size_t i){rec_check(r,i);return r->refs[i];}
static void rec_set_int(Rec r,size_t i,int64_t x){rec_check(r,i);r->ints[i]=x;}
static void rec_set_ref(Rec r,size_t i,Rec x){rec_check(r,i);r->refs[i]=x;}
'''
C_RELEASE='''static void release(Obj *o) {
    if(o->array==1) free(((Arr)o->p)->p);
    else if(o->array==2){Rec r=(Rec)o->p;free(r->ints);free(r->refs);}
    free(o->p);free(o);
}
'''
C_GC='''static void mark_ptr(RootIndex index,const void *pointer,Obj **work,size_t *count) {
    Obj *object=find_root(index,pointer);
    if(object&&!object->marked){object->marked=1;work[(*count)++]=object;}
}
static void gc(void) {
    RootIndex index=index_roots();
    if(live>SIZE_MAX/sizeof(Obj*))trap();
    Obj **work=live?(Obj**)malloc(live*sizeof(Obj*)):NULL;
    if(live&&!work)trap();
    size_t count=0;
    for(Frame *f=frames;f;f=f->prev)for(size_t i=0;i<f->n;i++)mark_ptr(index,f->roots[i],work,&count);
    while(count){
        Obj *o=work[--count];
        if(o->array==2){Rec r=(Rec)o->p;for(size_t i=0;i<r->n;i++)mark_ptr(index,r->refs[i],work,&count);}
    }
    free(work);free(index.slots);sweep();
}
'''
PY_FUN='''
def rec_new(tag,n): return [tag]+[None]*n
def rec_get_int(r,i): return r[i]
def rec_get_ref(r,i): return r[i]
def rec_set_int(r,i,x): r[i]=x
def rec_set_ref(r,i,x): r[i]=x
'''
JAVA_FUN='''
    static final class Rec { final long[] ints; final Rec[] refs; Rec(long tag,int n){ints=new long[n+1];refs=new Rec[n+1];ints[0]=tag;} }
    static Rec rec_new(long tag,int n){return new Rec(tag,n);}
    static long rec_get_int(Rec r,int i){return r.ints[i];}
    static Rec rec_get_ref(Rec r,int i){return r.refs[i];}
    static void rec_set_int(Rec r,int i,long x){r.ints[i]=x;}
    static void rec_set_ref(Rec r,int i,Rec x){r.refs[i]=x;}
'''
CSHARP_FUN='''
    private sealed class Rec {
        internal readonly long[] Ints;
        internal readonly Rec[] Refs;
        internal Rec(long tag, int count) {
            Ints = new long[count + 1];
            Refs = new Rec[count + 1];
            Ints[0] = tag;
        }
    }
    private static Rec rec_new(long tag, int count) => new Rec(tag, count);
    private static long rec_get_int(Rec r, int i) => r.Ints[i];
    private static Rec rec_get_ref(Rec r, int i) => r.Refs[i];
    private static void rec_set_int(Rec r, int i, long value) => r.Ints[i] = value;
    private static void rec_set_ref(Rec r, int i, Rec value) => r.Refs[i] = value;
'''
RUST_FUN='''
// Original tracing arena; handles are rooted by emitted RAII frames.
type Rec = Option<usize>;
struct RecData { ints: Vec<i64>, refs: Vec<Rec> }
struct RecHeap { slots: Vec<Option<RecData>>, free: Vec<usize>, roots: Vec<Vec<Rec>>, live: usize, next_collection: usize }
impl RecHeap {
    fn new()->Self {Self{slots:Vec::new(),free:Vec::new(),roots:Vec::new(),live:0,next_collection:32}}
    fn allocate(&mut self,tag:i64,n:usize)->Rec {
        let mut ints=vec![0;n+1];ints[0]=tag;
        let data=Some(RecData{ints,refs:vec![None;n+1]});self.live+=1;
        if let Some(i)=self.free.pop(){self.slots[i]=data;Some(i)}
        else {let i=self.slots.len();self.slots.push(data);Some(i)}
    }
    fn get(&self,r:Rec)->&RecData {self.slots[r.expect("null record")].as_ref().expect("unrooted record")}
    fn get_mut(&mut self,r:Rec)->&mut RecData {self.slots[r.expect("null record")].as_mut().expect("unrooted record")}
    fn collect(&mut self) {
        let mut work:Vec<usize>=self.roots.iter().flat_map(|f|f.iter().filter_map(|r|*r)).collect();
        let mut marked=vec![false;self.slots.len()];
        while let Some(i)=work.pop(){if marked[i]{continue;}let r=self.slots[i].as_ref().expect("unrooted record");marked[i]=true;work.extend(r.refs.iter().filter_map(|r|*r));}
        for i in 0..self.slots.len(){if self.slots[i].is_some()&&!marked[i]{self.slots[i]=None;self.free.push(i);self.live-=1;}}
    }
    fn tick(&mut self){
        if self.live>=self.next_collection {
            self.collect();
            self.next_collection=self.live.saturating_add((self.live/2).max(32));
        }
    }
}
std::thread_local!{static REC_HEAP:RefCell<RecHeap>=RefCell::new(RecHeap::new());}
struct RecFrame{index:usize}
impl RecFrame {
    fn new(n:usize)->Self{REC_HEAP.with(|h|{let mut h=h.borrow_mut();let index=h.roots.len();h.roots.push(vec![None;n]);Self{index}})}
    fn set(&self,i:usize,r:Rec){REC_HEAP.with(|h|h.borrow_mut().roots[self.index][i]=r);}
}
impl Drop for RecFrame{fn drop(&mut self){REC_HEAP.with(|h|{let mut h=h.borrow_mut();assert_eq!(h.roots.len(),self.index+1);h.roots.pop();});}}
fn rec_gc_tick(){REC_HEAP.with(|h|h.borrow_mut().tick());}
fn rec_new(tag:i64,n:usize)->Rec{REC_HEAP.with(|h|h.borrow_mut().allocate(tag,n))}
fn rec_get_int(r:Rec,i:usize)->i64{REC_HEAP.with(|h|h.borrow().get(r).ints[i])}
fn rec_get_ref(r:Rec,i:usize)->Rec{REC_HEAP.with(|h|h.borrow().get(r).refs[i])}
fn rec_set_int(r:Rec,i:usize,x:i64){REC_HEAP.with(|h|h.borrow_mut().get_mut(r).ints[i]=x);}
fn rec_set_ref(r:Rec,i:usize,x:Rec){REC_HEAP.with(|h|h.borrow_mut().get_mut(r).refs[i]=x);}
'''
class GraphMixin:
    def erase(self,t):
        if t=='null' or t.rstrip('?') in self.classes:return 'record'
        return super().erase(t)
    def typ(self,t):
        if self.erase(t)=='record':return 'Rec'
        return super().typ(t)
    def initial(self,t):
        if self.erase(t)=='record':return 'None' if self.r else 'null' if self.class_target else 'NULL'
        return super().initial(t)
    def expr(self,e):
        k=e[0]
        if k=='null':return 'None' if self.py or self.r else 'null' if self.class_target else 'NULL'
        if k=='var' and self.r and self.erase(self.env[e[1]])=='record':return 'v_'+e[1]+'.clone()'
        if k=='null_test':
            v=self.expr(e[1]);neg=e[2]
            if self.r:return '('+('!' if neg else '')+v+'.is_none())'
            if self.py:return '('+v+(' is not None' if neg else ' is None')+')'
            return '('+v+(' != ' if neg else ' == ')+('null' if self.class_target else 'NULL')+')'
        if k=='record_new':return f'rec_new({e[1]}, {e[2]})'
        if k=='field_get':return 'rec_get_'+('int' if e[1]=='int' else 'ref')+'('+self.expr(e[2])+', '+str(e[3])+')'
        return super().expr(e)
    def prologue(self,ir,n,a,d):
        self.graph_roots={}
        if not self.r:return super().prologue(ir,n,a,d)
        self.graph_roots={v:i for i,v in enumerate(sorted(v for v,t in self.env.items() if self.erase(t)=='record'))}
        if not self.graph_roots:return []
        p='    '*d;out=[p+f'let rec_frame=RecFrame::new({len(self.graph_roots)});']
        for v,_ in a:
            if v in self.graph_roots:out.append(p+f'rec_frame.set({self.graph_roots[v]},v_{v});')
        return out
    def stmts(self,body,d):
        out=[];p='    '*d
        for s in body:
            if s[0]=='field_set':out.append(p+'rec_set_'+('int' if s[1]=='int' else 'ref')+'('+self.expr(s[2])+', '+str(s[3])+', '+self.expr(s[4])+')'+('' if self.py else ';'))
            else:
                out+=super().stmts([s],d)
                if self.r and s[0]=='set' and s[1] in self.graph_roots:
                    out.append(p+f'rec_frame.set({self.graph_roots[s[1]]},v_{s[1]});');out.append(p+'rec_gc_tick();')
        return out or ([p+'pass'] if self.py else [])
    def c_managed_runtime(self):
        from advanced import C_MANAGED_HEAD, C_MANAGED_SWEEP, C_MANAGED_TAIL
        return C_REC+C_MANAGED_HEAD+C_RELEASE+C_MANAGED_SWEEP+C_GC+C_MANAGED_TAIL+C_FUN

    def render(self,ir):
        code=super().render(ir)
        if self.c:
            return code
        if self.j:pos=code.index('\n    static boolean truth');fun=JAVA_FUN
        elif self.cs:pos=code.index('\n    private static bool truth');fun=CSHARP_FUN
        elif self.r:pos=code.index('\ntype Arr =');fun=RUST_FUN
        else:pos=0;fun=PY_FUN
        return code[:pos]+fun+code[pos:]

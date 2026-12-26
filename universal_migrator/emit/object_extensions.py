"""Consolidated nominal record graph and deterministic exception extensions."""
# --- Graph record runtime & mixin ---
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
        from universal_migrator.emit.managed_runtime import (
            C_MANAGED_HEAD,
            C_MANAGED_SWEEP,
            C_MANAGED_TAIL,
        )
        return C_REC+C_MANAGED_HEAD+C_RELEASE+C_MANAGED_SWEEP+C_GC+C_MANAGED_TAIL+C_FUN

    def runtime_helpers(self):
        base = super().runtime_helpers()
        if self.c:
            return base
        extra = JAVA_FUN if self.j else CSHARP_FUN if self.cs else RUST_FUN if self.r else PY_FUN
        return base + extra


# --- Deterministic exception normalization & emitter ---
"""Explicit deterministic typed exception propagation for the advanced Python subset.
No native unwinding is needed across generated functions. ANF ensures that
all remaining expression operands and effects are skipped after a raise.
"""
from universal_migrator.emit.advanced import AdvancedEmit
from universal_migrator.ir.object_nodes import L, V
from universal_migrator.ir.object_normalization import Normalize
from universal_migrator.legacy.exception_contract import NAMES
from universal_migrator.legacy.frontend import Unsupported

PENDING=('exc_pending',)
CLEAR=('unary','not','bool',PENDING)

class ExceptionNormalize(Normalize):
    def protect(self,seq):
        return [('if',CLEAR,[s],[]) for s in seq]
    def pre(self,e,expected=None):
        p,v=super().expr(e,expected=expected)
        def nested(seq):
            return self.protect([('if',s[1],nested(s[2]),nested(s[3])) if s[0]=='if' else s for s in seq])
        return nested(p),v
    def block(self,body,flag=None):
        out=[]
        for s in body:
            k=s[0];q=[]
            if k=='set':
                p,v=self.pre(s[3],s[2]);q=p+self.protect([('set',s[1],s[2],v)])
            elif k=='field_set':
                p,v=self.pre(s[4],s[1]);r,a=self.pre(s[2]);q=p+r+self.protect([('field_set',s[1],a,s[3],v)])
            elif k=='store':
                p,v=self.pre(s[3]);r,a=self.pre(V(s[1]));z,i=self.pre(s[2]);q=p+r+z+self.protect([('store',a[1],i,v)])
            elif k=='append':
                p,a=self.pre(V(s[1]));r,v=self.pre(s[2]);q=p+r+self.protect([('append',a[1],v)])
            elif k in ('return','print'):
                p,v=self.pre(s[2],s[1]);q=p+self.protect([(k,s[1],v)])
            elif k=='if':
                p,v=self.pre(s[1]);q=p+self.protect([('if',v,self.block(s[2]),self.block(s[3]))])
            elif k=='while':
                p,v=self.pre(s[1]);q=[('while',CLEAR,p+[('if',PENDING,[('break',)],[]),('if',('unary','not','bool',v),[('break',)],[])]+self.block(s[2]))]
            elif k=='range':
                _,n,lim,stop,b=s;p,v=self.pre(stop);i=self.temp('int');q=p+self.protect([('set',lim,'int',v),('set',i,'int',L(0)),('while',('binary','and','bool',CLEAR,('binary','<','int',V(i),V(lim))),[('set',n,'int',V(i)),('set',i,'int',('binary','+','int',V(i),L(1)))]+self.block(b))])
            elif k=='exc_try':
                # Select only the first matching handler. New exceptions raised
                # by a handler or else suite must propagate to the outer scope.
                chain=[]
                for tags,handler in reversed(s[2]):
                    tests=[('binary','==','int',('exc_kind',),L(tag)) for tag in tags]
                    cond=tests[0]
                    for test in tests[1:]:cond=('binary','or','bool',cond,test)
                    chain=[('if',cond,[('exc_clear',)]+self.block(handler),chain)]
                q=self.protect([('scope',self.block(s[1])+[('if',PENDING,chain,self.block(s[3]))])])
            elif k=='exc_raise':
                p,v=self.pre(s[2]);q=p+self.protect([('exc_raise',s[1],v)])
            elif k in ('break','continue'):q=self.protect([s])
            else:raise Unsupported('unknown exception normalization statement '+k)
            out.extend(q)
        return out
    def run(self):
        super().run()
        for i,(n,a,t,b) in enumerate(self.ir.funcs):
            self.ir.funcs[i]=(n,a,t,b+[('exc_default',t)])
        self.ir.main.append(('exc_finish',));return self.ir

# C owns a separate message buffer while an exception is pending; the tracing
# heap may otherwise reclaim a message created in a returning stack frame.
_NAMES_C=','.join('"'+n+'"' for n in NAMES)
RUNTIMES={
'python':"""
_exc_message = None
_exc_kind = 0
_EXC_TYPES = (None, ValueError, TypeError, IndexError, KeyError, OverflowError, ZeroDivisionError, LookupError, ArithmeticError)
def exc_pending(): return _exc_kind != 0
def exc_kind(): return _exc_kind
def exc_raise(kind,message):
    global _exc_message,_exc_kind
    _exc_kind=kind
    _exc_message=message
def exc_clear():
    global _exc_message,_exc_kind
    _exc_message=None
    _exc_kind=0
def exc_finish():
    if exc_pending(): raise _EXC_TYPES[_exc_kind](_exc_message)
""",
'c':r"""
#include <string.h>
static char *exc_message;
static int64_t exc_tag;
static int exc_pending(void){return exc_tag!=0;}
static int64_t exc_kind(void){return exc_tag;}
static void exc_clear(void){free(exc_message);exc_message=NULL;exc_tag=0;}
static void exc_raise(int64_t kind,const char *message){size_t n=strlen(message);if(n==SIZE_MAX)trap();char *p=(char*)malloc(n+1);if(!p)trap();memcpy(p,message,n+1);exc_clear();exc_message=p;exc_tag=kind;}
static void exc_finish(void){if(exc_pending()){const char *names[]={"",@NAMES@};fprintf(stderr,"%s: %s\n",names[exc_tag],exc_message);exc_clear();exit(2);}}
""".replace('@NAMES@',_NAMES_C),
'java':"""
    static String exc_message; static long exc_tag;
    static boolean exc_pending(){return exc_tag!=0;}
    static long exc_kind(){return exc_tag;}
    static void exc_raise(long kind,String message){exc_tag=kind;exc_message=message;}
    static void exc_clear(){exc_tag=0;exc_message=null;}
    static void exc_finish(){if(exc_pending()){String[] names={"",@NAMES@};throw new IllegalArgumentException(names[(int)exc_tag]+": "+exc_message);}}
""".replace('@NAMES@',_NAMES_C),
'csharp':"""
    private static string exc_message; private static long exc_tag;
    private static bool exc_pending() => exc_tag != 0;
    private static long exc_kind() => exc_tag;
    private static void exc_raise(long kind,string message) { exc_tag=kind;exc_message=message; }
    private static void exc_clear() { exc_tag=0;exc_message=null; }
    private static void exc_finish() { if(exc_pending()){string[] names={"",@NAMES@};throw new ArgumentException(names[(int)exc_tag]+": "+exc_message);} }
""".replace('@NAMES@',_NAMES_C),
'rust':"""
std::thread_local! { static EXC_MESSAGE: RefCell<Option<(i64,String)>> = RefCell::new(None); }
fn exc_pending()->bool {EXC_MESSAGE.with(|m|m.borrow().is_some())}
fn exc_kind()->i64 {EXC_MESSAGE.with(|m|m.borrow().as_ref().map(|x|x.0).unwrap_or(0))}
fn exc_raise(kind:i64,message:String){EXC_MESSAGE.with(|m|*m.borrow_mut()=Some((kind,message)));}
fn exc_clear(){EXC_MESSAGE.with(|m|*m.borrow_mut()=None);}
fn exc_finish(){EXC_MESSAGE.with(|m|{if let Some((kind,s))=m.borrow().as_ref(){let names=["",@NAMES@];panic!("{}: {}",names[*kind as usize],s);}});}
""".replace('@NAMES@',_NAMES_C)}
RUNTIMES['cpp']=RUNTIMES['c']

class ExceptionEmit(AdvancedEmit):
    def expr(self,e):
        if e[0]=='exc_pending':return 'exc_pending()'
        if e[0]=='exc_kind':return 'exc_kind()'
        return super().expr(e)
    def stmts(self,body,d):
        out=[];p='    '*d;end='' if self.py else ';'
        for s in body:
            k=s[0]
            if k=='scope':out+=self.stmts(s[1],d)
            elif k=='exc_raise':out.append(p+'exc_raise('+str(s[1])+', '+self.expr(s[2])+')'+end)
            elif k in ('exc_clear','exc_finish'):out.append(p+k+'()'+end)
            elif k=='exc_default':
                t=self.erase(s[1]);defaults={'int':'0','float':'0.0','bool':'False' if self.py else 'false' if self.class_target or self.r else '0','str':'None' if self.py else 'String::new()' if self.r else 'null' if self.class_target else 'NULL','record':'None' if self.py or self.r else 'null' if self.class_target else 'NULL','list':'None' if self.py else 'Rc::new(RefCell::new(Vec::new()))' if self.r else 'null' if self.class_target else 'NULL'}
                if self.c:out.append(p+'pop(&frame);')
                out.append(p+'return '+defaults[t]+end)
            else:out+=super().stmts([s],d)
        return out or ([p+'pass'] if self.py else [])
    def runtime_helpers(self):
        return super().runtime_helpers() + RUNTIMES[self.t]

"""Explicit deterministic typed exception propagation for the advanced Python subset.
No native unwinding is needed across generated functions. ANF ensures that
all remaining expression operands and effects are skipped after a raise.
"""
from advanced import Normalize, AdvancedEmit, L, V
from frontend import Unsupported
from exception_contract import NAMES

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
    def render(self,ir):
        code=super().render(ir)
        # Insert helpers before generated forward declarations / methods; for
        # Java they must remain inside Main, for Rust after RefCell import.
        if self.j:pos=code.index('\n    static boolean truth')
        elif self.cs:pos=code.index('\n    private static bool truth')
        elif self.c:
            pos=code.index('\nstatic int64_t add')
        elif self.r:pos=code.index('\ntype Arr =')
        else:pos=0
        return code[:pos]+RUNTIMES[self.t]+code[pos:]

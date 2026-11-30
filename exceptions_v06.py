"""Explicit deterministic ValueError propagation for the advanced Python subset.
No native unwinding is needed across generated functions. ANF ensures that
all remaining expression operands and effects are skipped after a raise.
"""
from advanced import Normalize, AdvancedEmit, L, V
from frontend import Unsupported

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
                # The handler check must not be guarded by !pending.
                q=self.protect([('scope',self.block(s[1])+[('if',PENDING,[('exc_clear',)]+self.block(s[2]),[])])])
            elif k=='exc_raise':q=self.protect([s])
            elif k in ('break','continue'):q=self.protect([s])
            else:raise Unsupported('unknown exception normalization statement '+k)
            out.extend(q)
        return out
    def run(self):
        super().run()
        for i,(n,a,t,b) in enumerate(self.ir.funcs):
            self.ir.funcs[i]=(n,a,t,b+[('exc_default',t)])
        self.ir.main.append(('exc_finish',));return self.ir

RUNTIMES={
'python':'''\n_exc_message = None
def exc_pending(): return _exc_message is not None
def exc_raise(message):
    global _exc_message
    _exc_message = message
def exc_clear():
    global _exc_message
    _exc_message = None
def exc_finish():
    if exc_pending(): raise ValueError(_exc_message)
''',
'c':'''\nstatic const char *exc_message;
static int exc_pending(void){return exc_message!=NULL;}
static void exc_raise(const char *message){exc_message=message;}
static void exc_clear(void){exc_message=NULL;}
static void exc_finish(void){if(exc_pending()){fprintf(stderr,"ValueError: %s\\n",exc_message);exit(2);}}
''',
'java':'''\n    static String exc_message;
    static boolean exc_pending(){return exc_message!=null;}
    static void exc_raise(String message){exc_message=message;}
    static void exc_clear(){exc_message=null;}
    static void exc_finish(){if(exc_pending())throw new IllegalArgumentException("ValueError: "+exc_message);}
''',
'csharp':'''\n    private static string exc_message;
    private static bool exc_pending() => exc_message != null;
    private static void exc_raise(string message) => exc_message = message;
    private static void exc_clear() => exc_message = null;
    private static void exc_finish() { if (exc_pending()) throw new ArgumentException("ValueError: " + exc_message); }
''',
'rust':'''\nstd::thread_local! { static EXC_MESSAGE: RefCell<Option<String>> = RefCell::new(None); }
fn exc_pending()->bool {EXC_MESSAGE.with(|m|m.borrow().is_some())}
fn exc_raise(message:String){EXC_MESSAGE.with(|m|*m.borrow_mut()=Some(message));}
fn exc_clear(){EXC_MESSAGE.with(|m|*m.borrow_mut()=None);}
fn exc_finish(){EXC_MESSAGE.with(|m|{if let Some(s)=m.borrow().as_ref(){panic!("ValueError: {}",s);}});}
'''}
RUNTIMES['cpp']=RUNTIMES['c']

class ExceptionEmit(AdvancedEmit):
    def expr(self,e):
        if e[0]=='exc_pending':return 'exc_pending()'
        return super().expr(e)
    def stmts(self,body,d):
        out=[];p='    '*d;end='' if self.py else ';'
        for s in body:
            k=s[0]
            if k=='scope':out+=self.stmts(s[1],d)
            elif k=='exc_raise':out.append(p+'exc_raise('+self.expr(s[1])+')'+end)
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

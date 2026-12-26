"""Original target emitters and checked integer runtime."""

def ident(s):return 'v_'+s

def locals_in(body):
    out=set()
    for n in body:
        if n[0]=='set':out.add(n[1])
        elif n[0]=='if':out|=locals_in(n[2])|locals_in(n[3])
        elif n[0]=='while':out|=locals_in(n[2])
    return out

C_RUNTIME='''#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
static void trap(void) { fputs("integer domain error\\n", stderr); exit(2); }
static int64_t add(int64_t a,int64_t b) { int64_t r; if(__builtin_add_overflow(a,b,&r)) trap(); return r; }
static int64_t sub(int64_t a,int64_t b) { int64_t r; if(__builtin_sub_overflow(a,b,&r)) trap(); return r; }
static int64_t mul(int64_t a,int64_t b) { int64_t r; if(__builtin_mul_overflow(a,b,&r)) trap(); return r; }
static int64_t neg(int64_t a) { return sub(0,a); }
static int64_t fldiv(int64_t a,int64_t b) { if(!b || (a==INT64_MIN && b==-1)) trap(); int64_t q=a/b,r=a%b; return q-(r!=0 && ((r<0)!=(b<0))); }
static int64_t tdiv(int64_t a,int64_t b) { if(!b || (a==INT64_MIN && b==-1)) trap(); return a/b; }
static int64_t tmod(int64_t a,int64_t b) { if(!b) trap(); if(a==INT64_MIN && b==-1) return 0; return a%b; }
static int64_t flmod(int64_t a,int64_t b) { if(!b) trap(); if(a==INT64_MIN && b==-1) return 0; int64_t r=a%b; return (r!=0 && ((r<0)!=(b<0))) ? r+b : r; }
'''
JAVA_RUNTIME='''public class Main {
    static boolean truth(boolean b) { return b; }
    static long add(long a,long b) { return Math.addExact(a,b); }
    static long sub(long a,long b) { return Math.subtractExact(a,b); }
    static long mul(long a,long b) { return Math.multiplyExact(a,b); }
    static long neg(long a) { return Math.negateExact(a); }
    static long fldiv(long a,long b) { if(a==Long.MIN_VALUE && b==-1) throw new ArithmeticException("overflow"); return Math.floorDiv(a,b); }
    static long tdiv(long a,long b) { if(a==Long.MIN_VALUE && b==-1) throw new ArithmeticException("overflow"); return a/b; }
    static long tmod(long a,long b) { return a%b; }
    static long flmod(long a,long b) { return Math.floorMod(a,b); }
'''
CSHARP_RUNTIME='''using System;
public static class Program {
    static Program() { Console.OutputEncoding = new System.Text.UTF8Encoding(false); }
    private static bool truth(bool value) => value;
    private static long add(long a, long b) => checked(a + b);
    private static long sub(long a, long b) => checked(a - b);
    private static long mul(long a, long b) => checked(a * b);
    private static long neg(long a) => checked(-a);
    private static long tdiv(long a, long b) => checked(a / b);
    private static long tmod(long a, long b) { if (a == long.MinValue && b == -1) return 0; return a % b; }
    private static long fldiv(long a, long b) { long q = checked(a / b); long r = a % b; return r != 0 && ((r < 0) != (b < 0)) ? q - 1 : q; }
    private static long flmod(long a, long b) { if (a == long.MinValue && b == -1) return 0; long r = a % b; return r != 0 && ((r < 0) != (b < 0)) ? checked(r + b) : r; }
    private static double float_div(double a, double b) { if (b == 0.0) throw new DivideByZeroException(); return a / b; }
    private static string cat(string a, string b) => a + b;
    private static long slen(string s) {
        long count = 0;
        for (int i = 0; i < s.Length; i++, count++) if (char.IsSurrogatePair(s, i)) i++;
        return count;
    }
    private static long abs_i64(long a) => Math.Abs(a);
    private static long sign_i64(long a) => Math.Sign(a);
    private static long str_last_index_of(string value, string search) =>
        search.Length == 0 ? value.Length : value.LastIndexOf(search, StringComparison.Ordinal);
    private static long clamp_i64(long value, long low, long high) {
        if (low > high) throw new ArgumentException("minimum exceeds maximum");
        return Math.Max(low, Math.Min(value, high));
    }
'''
RUST_RUNTIME='''#![allow(unused_mut, unused_assignments, dead_code, unreachable_code)]
fn add(a:i64,b:i64)->i64 { a.checked_add(b).expect("overflow") }
fn sub(a:i64,b:i64)->i64 { a.checked_sub(b).expect("overflow") }
fn mul(a:i64,b:i64)->i64 { a.checked_mul(b).expect("overflow") }
fn neg(a:i64)->i64 { a.checked_neg().expect("overflow") }
fn fldiv(a:i64,b:i64)->i64 { let q=a.checked_div(b).expect("integer domain error"); let r=a%b; q-if r!=0 && ((r<0)!=(b<0)) {1} else {0} }
fn tdiv(a:i64,b:i64)->i64 { a.checked_div(b).expect("integer domain error") }
fn tmod(a:i64,b:i64)->i64 { if a==i64::MIN && b == -1 {return 0;} a.checked_rem(b).expect("integer domain error") }
fn flmod(a:i64,b:i64)->i64 { if a==i64::MIN && b == -1 {return 0;} let r=a%b; if r!=0 && ((r<0)!=(b<0)) {r+b} else {r} }
'''
class Emit:
    def __init__(self,target):
        self.target=target;self.r=target=='rust';self.j=target=='java';self.cs=target=='csharp'
        self.class_target=self.j or self.cs;self.t='i64' if self.r else 'long' if self.class_target else 'int64_t'
    def expr(self,n):
        k=n[0]
        if k=='lit':
            x=n[1]
            if x==-2**63:return 'i64::MIN' if self.r else 'Long.MIN_VALUE' if self.j else 'long.MinValue' if self.cs else 'INT64_MIN'
            return str(x)+('i64' if self.r else 'L' if self.class_target else 'LL')
        if k=='var':return ident(n[1])
        if k=='call':return 'f_'+n[1]+'('+', '.join(map(self.expr,n[2]))+')'
        if k=='cmp':return '('+self.expr(n[2])+' '+n[1]+' '+self.expr(n[3])+')'
        if k=='logic':return '('+(' '+n[1]+' ').join(map(self.expr,n[2]))+')'
        if k=='not':return '(!'+self.expr(n[1])+')'
        if k=='bool':return str(n[1]).lower() if self.r or self.class_target else '1' if n[1] else '0'
        return {'div':'fldiv','mod':'flmod'}.get(k,k)+'('+', '.join(map(self.expr,n[1:]))+')'
    def body(self,body,depth):
        out=[];p='    '*depth
        for n in body:
            k=n[0]
            if k=='set':out.append(p+ident(n[1])+' = '+self.expr(n[2])+';')
            elif k in ('break','continue'):out.append(p+k+';')
            elif k=='return':out.append(p+'return '+self.expr(n[1])+';')
            elif k=='print':
                e=self.expr(n[1]);out.append(p+(f'println!("{{}}", {e});' if self.r else f'System.out.println({e});' if self.j else f'Console.WriteLine({e});' if self.cs else f'printf("%" PRId64 "\\n", (int64_t)({e}));'))
            elif k in ('if','while'):
                cond=self.expr(n[1]);cond='truth('+cond+')' if self.class_target and k=='while' else cond;out.append(p+k+' '+(cond if self.r else '('+cond+')')+' {');out+=self.body(n[2],depth+1);out.append(p+'}')
                if k=='if' and n[3]:out[-1]+=' else {';out+=self.body(n[3],depth+1);out.append(p+'}')
        return out
    def signature(self,name,args):
        if self.r:return 'fn f_'+name+'('+', '.join('mut '+ident(a)+': i64' for a in args)+') -> i64'
        return 'static '+self.t+' f_'+name+'('+(', '.join(self.t+' '+ident(a) for a in args) or ('' if self.class_target else 'void'))+')'
    def render(self,ir):
        lines=[RUST_RUNTIME if self.r else JAVA_RUNTIME if self.j else CSHARP_RUNTIME if self.cs else C_RUNTIME];depth=1 if self.class_target else 0;p='    '*depth
        if not(self.r or self.class_target):lines += [self.signature(n,a)+';' for n,a,_ in ir.funcs]
        for name,args,body in ir.funcs+[(None,[],ir.main)]:
            sig=self.signature(name,args) if name else 'fn main()' if self.r else 'public static void main(String[] args)' if self.j else 'public static void Main(string[] args)' if self.cs else 'int main(void)'
            lines.append(p+sig+' {')
            for v in sorted(locals_in(body)-set(args)):
                lines.append(p+'    '+(f'let mut {ident(v)}: i64 = 0;' if self.r else f'{self.t} {ident(v)} = 0;'))
            lines+=self.body(body,depth+1)
            if name is None and not(self.r or self.class_target):lines.append('    return 0;')
            lines.append(p+'}')
        if self.class_target:lines.append('}')
        return '\n'.join(lines)+'\n'


PY_RUNTIME = """def ck(x):
    if not -(2**63) <= x < 2**63: raise OverflowError('integer domain error')
    return x

def add(a,b): return ck(a+b)
def sub(a,b): return ck(a-b)
def mul(a,b): return ck(a*b)
def neg(a): return ck(-a)
def fldiv(a,b): return ck(a//b)
def flmod(a,b): return ck(a%b)
def tdiv(a,b):
    q=abs(a)//abs(b)
    return ck(-q if (a<0)!=(b<0) else q)
def tmod(a,b):
    if a==-(2**63) and b==-1: return 0
    return ck(a-tdiv(a,b)*b)
"""
class PythonEmit(Emit):
    def __init__(self):super().__init__('python')
    def expr(self,n):
        k=n[0]
        if k=='lit':return str(n[1])
        if k=='bool':return str(n[1])
        if k=='not':return '(not '+self.expr(n[1])+')'
        if k=='logic':return '('+(' and ' if n[1]=='&&' else ' or ').join(map(self.expr,n[2]))+')'
        return super().expr(n)
    def body(self,body,depth):
        p='    '*depth;out=[]
        for n in body:
            k=n[0]
            if k=='set':out.append(p+ident(n[1])+' = '+self.expr(n[2]))
            elif k in ('break','continue'):out.append(p+k)
            elif k=='print':out.append(p+'print('+self.expr(n[1])+')')
            elif k=='return':out.append(p+'return '+self.expr(n[1]))
            elif k in ('if','while'):
                out.append(p+k+' '+self.expr(n[1])+':');out+=self.body(n[2],depth+1)
                if k=='if' and n[3]:out.append(p+'else:');out+=self.body(n[3],depth+1)
        return out or [p+'pass']
    def render(self,ir):
        out=[PY_RUNTIME]
        for name,args,body in ir.funcs:
            out.append('def f_'+name+'('+', '.join(map(ident,args))+'):');out+=self.body(body,1);out.append('')
        out.append('def main():');out+=self.body(ir.main,1);out.append('\nif __name__ == "__main__":\n    main()')
        return '\n'.join(out)+'\n'

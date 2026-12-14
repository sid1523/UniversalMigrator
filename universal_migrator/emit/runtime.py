"""Runtime helper source embedded by the portable emitter."""


C_TEXT_INT=r'''
static const char *text_i64(int64_t value) {
    char buffer[21];
    int length=snprintf(buffer,sizeof(buffer),"%" PRId64,value);
    if(length<0 || (size_t)length>=sizeof(buffer)) trap();
    return cat(buffer, "");
}
static const char *text_i32(int32_t value) {
    char buffer[12];
    int length=snprintf(buffer,sizeof(buffer),"%" PRId32,value);
    if(length<0 || (size_t)length>=sizeof(buffer)) trap();
    return cat(buffer, "");
}
'''
C_EXTRA=r'''
#include <string.h>
#include <stddef.h>
typedef struct Mem { void *p; struct Mem *next; } Mem;
static Mem *mem_head;
static Mem *mem_mark(void) { return mem_head; }
static void mem_release(Mem *mark) { while(mem_head != mark) { Mem *n=mem_head->next; free(mem_head->p); free(mem_head); mem_head=n; } }
static void cleanup(void) { mem_release(NULL); }
static void *alloc(size_t n) { void *p=malloc(n?n:1); Mem *m=(Mem*)malloc(sizeof(Mem)); if(!p || !m) trap(); m->p=p; m->next=mem_head; mem_head=m; return p; }
typedef struct { int64_t n; int64_t *p; } Arr;
static Arr make_arr(const int64_t *p,int64_t n) { Arr a; a.n=n; int64_t *q=(int64_t*)alloc((size_t)n*sizeof(int64_t)); if(n) memcpy(q,p,(size_t)n*sizeof(int64_t)); a.p=q; return a; }
static Arr zeros_i64(int64_t n) { if(n<0 || (uint64_t)n>SIZE_MAX/sizeof(int64_t)) trap(); Arr a; a.n=n; a.p=(int64_t*)alloc((size_t)n*sizeof(int64_t)); for(int64_t i=0;i<n;i++) a.p[i]=0; return a; }
static int64_t parse_i64(const char *s) { const unsigned char *p=(const unsigned char*)s; int negative=0; if(*p=='+' || *p=='-') { negative=*p=='-'; ++p; } if(!*p) trap(); uint64_t limit=negative?(uint64_t)INT64_MAX+1u:(uint64_t)INT64_MAX,value=0; for(;*p;++p) { if(*p<'0' || *p>'9') trap(); uint64_t digit=(uint64_t)(*p-'0'); if(value>(limit-digit)/10u) trap(); value=value*10u+digit; } if(negative) return value==limit?INT64_MIN:-(int64_t)value; return (int64_t)value; }
static int py_int_space(unsigned char c) { return c==' ' || (c>=9 && c<=13); }
static int64_t parse_python_i64(const char *s) {
    const unsigned char *p=(const unsigned char*)s;
    while(py_int_space(*p)) ++p;
    size_t n=strlen((const char*)p);
    while(n && py_int_space(p[n-1])) --n;
    char *clean=(char*)malloc(n+1); if(!clean) trap(); size_t j=0;
    for(size_t i=0;i<n;++i) {
        if(p[i]=='_') {
            if(i==0 || i+1==n || p[i-1]<'0' || p[i-1]>'9' || p[i+1]<'0' || p[i+1]>'9') trap();
        } else clean[j++]=(char)p[i];
    }
    clean[j]=0; int64_t value=parse_i64(clean); free(clean); return value;
}
static void array_copy(Arr s,int64_t si,Arr d,int64_t di,int64_t n) { if(si<0 || di<0 || n<0 || si>s.n-n || di>d.n-n) trap(); if(s.p==d.p) memmove(d.p+di,s.p+si,(size_t)n*sizeof(int64_t)); else memcpy(d.p+di,s.p+si,(size_t)n*sizeof(int64_t)); }
static int64_t idx(Arr a,int64_t i) { if(i<0) i+=a.n; if(i<0 || i>=a.n) trap(); return a.p[i]; }
static int64_t nidx(Arr a,int64_t i) { if(i<0 || i>=a.n) trap(); return a.p[i]; }
static void store(Arr a,int64_t i,int64_t v) { if(i<0) i+=a.n; if(i<0 || i>=a.n) trap(); a.p[i]=v; }
static void nstore(Arr a,int64_t i,int64_t v) { if(i<0 || i>=a.n) trap(); a.p[i]=v; }
static int64_t alen(Arr a) { return a.n; }
static int64_t slen(const char *s) { int64_t n=0; while(*s) { if(((unsigned char)*s & 0xc0)!=0x80) ++n; ++s; } return n; }
static int64_t utf16len_n(const char *s,size_t bytes) {
    int64_t n=0; size_t i=0;
    while(i<bytes) {
        unsigned char c=(unsigned char)s[i];
        if(c<0x80) { ++n; ++i; }
        else if(c>=0xc2 && c<=0xdf) {
            if(bytes-i<2) trap();
            unsigned char c1=(unsigned char)s[i+1];
            if((c1&0xc0)!=0x80) trap();
            ++n; i+=2;
        } else if(c>=0xe0 && c<=0xef) {
            if(bytes-i<3) trap();
            unsigned char c1=(unsigned char)s[i+1], c2=(unsigned char)s[i+2];
            if((c1&0xc0)!=0x80 || (c2&0xc0)!=0x80) trap();
            if((c==0xe0 && c1<0xa0) || (c==0xed && c1>=0xa0)) trap();
            ++n; i+=3;
        } else if(c>=0xf0 && c<=0xf4) {
            if(bytes-i<4) trap();
            unsigned char c1=(unsigned char)s[i+1], c2=(unsigned char)s[i+2], c3=(unsigned char)s[i+3];
            if((c1&0xc0)!=0x80 || (c2&0xc0)!=0x80 || (c3&0xc0)!=0x80) trap();
            if((c==0xf0 && c1<0x90) || (c==0xf4 && c1>=0x90)) trap();
            n+=2; i+=4;
        } else trap();
    }
    return n;
}
static int64_t utf16len(const char *s) { return utf16len_n(s, strlen(s)); }
static const char *cat(const char *a,const char *b) { size_t x=strlen(a),y=strlen(b); if(y==SIZE_MAX || x>SIZE_MAX-y-1) trap(); char *s=(char*)alloc(x+y+1); memcpy(s,a,x); memcpy(s+x,b,y+1); return s; }
static int seq(const char *a,const char *b) { return strcmp(a,b)==0; }
static int str_contains(const char *a,const char *b) { return strstr(a,b)!=NULL; }
static int str_starts_with(const char *a,const char *b) { size_t n=strlen(b); return strlen(a)>=n && memcmp(a,b,n)==0; }
static int str_ends_with(const char *a,const char *b) { size_t x=strlen(a),n=strlen(b); return x>=n && memcmp(a+x-n,b,n)==0; }
static const char *str_replace(const char *s,const char *old,const char *replacement) {
    size_t oldn=strlen(old),newn=strlen(replacement),count=0,inputn=strlen(s);
    if(!oldn) trap();
    const char *p=s;
    while((p=strstr(p,old))!=NULL) { ++count; p+=oldn; }
    if(newn>oldn && count>(SIZE_MAX-inputn)/(newn-oldn)) trap();
    size_t outputn=newn>=oldn?inputn+count*(newn-oldn):inputn-count*(oldn-newn);
    if(outputn==SIZE_MAX) trap();
    char *out=(char*)alloc(outputn+1);const char *read=s;char *write=out;
    while((p=strstr(read,old))!=NULL) { size_t prefix=(size_t)(p-read);memcpy(write,read,prefix);write+=prefix;memcpy(write,replacement,newn);write+=newn;read=p+oldn; }
    size_t tail=strlen(read);memcpy(write,read,tail+1);return out;
}
static int64_t str_index_of(const char *a,const char *b) { const char *p=strstr(a,b); return p?utf16len_n(a,(size_t)(p-a)):-1; }
static int64_t str_last_index_of(const char *a,const char *b) { if(!*b) return utf16len(a); const char *p=a,*found=NULL; while((p=strstr(p,b))!=NULL) { found=p; ++p; } return found?utf16len_n(a,(size_t)(found-a)):-1; }
static int64_t min_i64(int64_t a,int64_t b) { return a<b?a:b; }
static int64_t max_i64(int64_t a,int64_t b) { return a>b?a:b; }
static int64_t abs_i64(int64_t a) { if(a==INT64_MIN) trap(); return a<0?-a:a; }
static int64_t sign_i64(int64_t a) { return (a>0)-(a<0); }
static int64_t clamp_i64(int64_t v,int64_t lo,int64_t hi) { if(lo>hi) trap(); return v<lo?lo:v>hi?hi:v; }
static int32_t add32(int32_t a,int32_t b) { return (int32_t)((uint32_t)a+(uint32_t)b); }
static int32_t sub32(int32_t a,int32_t b) { return (int32_t)((uint32_t)a-(uint32_t)b); }
static int32_t mul32(int32_t a,int32_t b) { return (int32_t)((uint32_t)a*(uint32_t)b); }
static int32_t neg32(int32_t a) { return (int32_t)(0u-(uint32_t)a); }
static int32_t tdiv32(int32_t a,int32_t b) { if(!b) trap(); if(a==INT32_MIN && b==-1) return INT32_MIN; return a/b; }
static int32_t tmod32(int32_t a,int32_t b) { if(!b) trap(); if(a==INT32_MIN && b==-1) return 0; return a%b; }
static int32_t fldiv32(int32_t a,int32_t b) { if(!b) trap(); if(a==INT32_MIN && b==-1) return INT32_MIN; int32_t q=a/b,r=a%b; return q-(r!=0 && ((r<0)!=(b<0))); }
static int32_t flmod32(int32_t a,int32_t b) { if(!b) trap(); if(a==INT32_MIN && b==-1) return 0; int32_t r=a%b; return (r!=0 && ((r<0)!=(b<0))) ? r+b : r; }
static int32_t ck32(int64_t v) { if(v<INT32_MIN || v>INT32_MAX) trap(); return (int32_t)v; }
static int32_t ck_add32(int32_t a,int32_t b) { return ck32((int64_t)a+(int64_t)b); }
static int32_t ck_sub32(int32_t a,int32_t b) { return ck32((int64_t)a-(int64_t)b); }
static int32_t ck_mul32(int32_t a,int32_t b) { return ck32((int64_t)a*(int64_t)b); }
static int32_t ck_neg32(int32_t a) { return ck32(-(int64_t)a); }
static int32_t ck_tdiv32(int32_t a,int32_t b) { if(!b || (a==INT32_MIN && b==-1)) trap(); return a/b; }
static int32_t ck_tmod32(int32_t a,int32_t b) { if(!b || (a==INT32_MIN && b==-1)) trap(); return a%b; }
static int32_t min_i32(int32_t a,int32_t b) { return a<b?a:b; }
static int32_t max_i32(int32_t a,int32_t b) { return a>b?a:b; }
static int32_t abs_i32(int32_t a) { return a<0?neg32(a):a; }
static int32_t ck_abs_i32(int32_t a) { if(a==INT32_MIN) trap(); return a<0?-a:a; }
static int32_t sign_i32(int32_t a) { return (a>0)-(a<0); }
static int32_t clamp_i32(int32_t v,int32_t lo,int32_t hi) { if(lo>hi) trap(); return v<lo?lo:v>hi?hi:v; }
static double float_div(double a,double b) { if(b==0.0) trap(); return a/b; }
'''+C_TEXT_INT
CPP_EXTRA=r'''
#include <initializer_list>
static Arr make_list(std::initializer_list<int64_t> a) { return make_arr(a.begin(),(int64_t)a.size()); }
'''
CSHARP_EXTRA='''    private static long[] zeros_i64(long n) { if (n < 0 || n > int.MaxValue) throw new OverflowException("invalid array length"); return new long[(int)n]; }
    private static long parse_i64(string s) {
        int i = s.Length > 0 && (s[0] == '+' || s[0] == '-') ? 1 : 0;
        if (i == s.Length) throw new FormatException();
        for (; i < s.Length; i++) if (s[i] < '0' || s[i] > '9') throw new FormatException();
        return long.Parse(s, System.Globalization.NumberStyles.AllowLeadingSign, System.Globalization.CultureInfo.InvariantCulture);
    }
    private static long parse_python_i64(string s) {
        s = s.Trim(' ', (char)9, (char)10, (char)11, (char)12, (char)13);
        for (int i=0; i<s.Length; ++i)
            if (s[i]=='_' && (i==0 || i+1==s.Length || s[i-1]<'0' || s[i-1]>'9' || s[i+1]<'0' || s[i+1]>'9')) throw new FormatException();
        return parse_i64(s.Replace("_", ""));
    }
    private static void array_copy(long[] s, long si, long[] d, long di, long n) {
        if (si < 0 || di < 0 || n < 0 || si > s.LongLength - n || di > d.LongLength - n) throw new IndexOutOfRangeException();
        Array.Copy(s, (int)si, d, (int)di, (int)n);
    }
    private static long alen(long[] a) => a.LongLength;
    private static long idx(long[] a, long i) => nidx(a, i < 0 ? i + a.LongLength : i);
    private static void store(long[] a, long i, long v) => nstore(a, i < 0 ? i + a.LongLength : i, v);
    private static long nidx(long[] a, long i) { if (i < 0 || i >= a.LongLength) throw new IndexOutOfRangeException(); return a[(int)i]; }
    private static void nstore(long[] a, long i, long v) { if (i < 0 || i >= a.LongLength) throw new IndexOutOfRangeException(); a[(int)i] = v; }
    private static int add32(int a, int b) => unchecked(a + b);
    private static int sub32(int a, int b) => unchecked(a - b);
    private static int mul32(int a, int b) => unchecked(a * b);
    private static int neg32(int a) => unchecked(-a);
    private static int tdiv32(int a, int b) { if (b == 0) throw new DivideByZeroException(); if (a == int.MinValue && b == -1) return int.MinValue; return a / b; }
    private static int tmod32(int a, int b) { if (b == 0) throw new DivideByZeroException(); if (a == int.MinValue && b == -1) return 0; return a % b; }
    private static int fldiv32(int a, int b) { if (b == 0) throw new DivideByZeroException(); if (a == int.MinValue && b == -1) return int.MinValue; int q = a / b, r = a % b; return r != 0 && ((r < 0) != (b < 0)) ? q - 1 : q; }
    private static int flmod32(int a, int b) { if (b == 0) throw new DivideByZeroException(); if (a == int.MinValue && b == -1) return 0; int r = a % b; return r != 0 && ((r < 0) != (b < 0)) ? r + b : r; }
    private static int ck32(long a) => checked((int)a);
    private static int ck_add32(int a, int b) => checked(a + b);
    private static int ck_sub32(int a, int b) => checked(a - b);
    private static int ck_mul32(int a, int b) => checked(a * b);
    private static int ck_neg32(int a) => checked(-a);
    private static int ck_tdiv32(int a, int b) => checked(a / b);
    private static int ck_tmod32(int a, int b) { if (b == 0) throw new DivideByZeroException(); if (a == int.MinValue && b == -1) throw new OverflowException(); return a % b; }
    private static int abs_i32(int a) => a == int.MinValue ? int.MinValue : Math.Abs(a);
    private static int ck_abs_i32(int a) => Math.Abs(a);
    private static int sign_i32(int a) => Math.Sign(a);
    private static int clamp_i32(int v, int lo, int hi) { if (lo > hi) throw new ArgumentException("minimum exceeds maximum"); return Math.Max(lo, Math.Min(v, hi)); }
'''
JAVA_EXTRA='''    static long idx(long[] a,long i) { if(i<0) i+=a.length; if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); return a[(int)i]; }
    static void store(long[] a,long i,long v) { if(i<0) i+=a.length; if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); a[(int)i]=v; }
    static long nidx(long[] a,long i) { if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); return a[(int)i]; }
    static void nstore(long[] a,long i,long v) { if(i<0 || i>=a.length) throw new IndexOutOfBoundsException(); a[(int)i]=v; }
    static long alen(long[] a) { return a.length; }
    static long[] zeros_i64(long n) { if(n<0 || n>Integer.MAX_VALUE) throw new NegativeArraySizeException(); return new long[(int)n]; }
    static long parse_i64(String s) { if(s.isEmpty()) throw new NumberFormatException(); int i=(s.charAt(0)=='+' || s.charAt(0)=='-')?1:0; if(i==s.length()) throw new NumberFormatException(); for(;i<s.length();i++) if(s.charAt(i)<'0' || s.charAt(i)>'9') throw new NumberFormatException(); return Long.parseLong(s); }
    static long parse_python_i64(String s) {
        int a=0,b=s.length();
        while(a<b && (s.charAt(a)==' ' || (s.charAt(a)>=9 && s.charAt(a)<=13))) ++a;
        while(b>a && (s.charAt(b-1)==' ' || (s.charAt(b-1)>=9 && s.charAt(b-1)<=13))) --b;
        s=s.substring(a,b);
        for(int i=0;i<s.length();++i)
            if(s.charAt(i)=='_' && (i==0 || i+1==s.length() || s.charAt(i-1)<'0' || s.charAt(i-1)>'9' || s.charAt(i+1)<'0' || s.charAt(i+1)>'9')) throw new NumberFormatException();
        return parse_i64(s.replace("_",""));
    }
    static void array_copy(long[] s,long si,long[] d,long di,long n) { if(si<0 || di<0 || n<0 || si>s.length-n || di>d.length-n) throw new IndexOutOfBoundsException(); System.arraycopy(s,(int)si,d,(int)di,(int)n); }
    static long slen(String s) { return s.codePointCount(0,s.length()); }
    static String cat(String a,String b) { return a+b; }
    static boolean seq(String a,String b) { return a.equals(b); }
    static long abs_i64(long a) { if(a==Long.MIN_VALUE) throw new ArithmeticException("integer overflow"); return Math.abs(a); }
    static long sign_i64(long a) { return Long.signum(a); }
    static long clamp_i64(long v,long lo,long hi) { if(lo>hi) throw new IllegalArgumentException("minimum exceeds maximum"); return Math.max(lo,Math.min(v,hi)); }
    static int add32(int a,int b) { return a+b; }
    static int sub32(int a,int b) { return a-b; }
    static int mul32(int a,int b) { return a*b; }
    static int neg32(int a) { return -a; }
    static int tdiv32(int a,int b) { return a/b; }
    static int tmod32(int a,int b) { return a%b; }
    static int fldiv32(int a,int b) { return Math.floorDiv(a,b); }
    static int flmod32(int a,int b) { return Math.floorMod(a,b); }
    static int ck32(long a) { return Math.toIntExact(a); }
    static int ck_add32(int a,int b) { return Math.addExact(a,b); }
    static int ck_sub32(int a,int b) { return Math.subtractExact(a,b); }
    static int ck_mul32(int a,int b) { return Math.multiplyExact(a,b); }
    static int ck_neg32(int a) { return Math.negateExact(a); }
    static int ck_tdiv32(int a,int b) { if(a==Integer.MIN_VALUE && b==-1) throw new ArithmeticException("overflow"); return a/b; }
    static int ck_tmod32(int a,int b) { if(b==0) throw new ArithmeticException("/ by zero"); if(a==Integer.MIN_VALUE && b==-1) throw new ArithmeticException("overflow"); return a%b; }
    static int abs_i32(int a) { return Math.abs(a); }
    static int ck_abs_i32(int a) { if(a==Integer.MIN_VALUE) throw new ArithmeticException("overflow"); return Math.abs(a); }
    static int sign_i32(int a) { return Integer.signum(a); }
    static int clamp_i32(int v,int lo,int hi) { if(lo>hi) throw new IllegalArgumentException("minimum exceeds maximum"); return Math.max(lo,Math.min(v,hi)); }
    static double float_div(double a,double b) { if(b==0.0) throw new ArithmeticException(); return a/b; }
'''
RUST_EXTRA='''use std::rc::Rc;
use std::cell::RefCell;
type Arr = Rc<RefCell<Vec<i64>>>;
fn idx(a:Arr,mut i:i64)->i64 { let a=a.borrow(); let n=a.len() as i64; if i<0 {i+=n;} assert!(i>=0 && i<n); a[i as usize] }
fn nidx(a:Arr,i:i64)->i64 { let a=a.borrow(); let n=a.len() as i64; assert!(i>=0 && i<n); a[i as usize] }
fn store(a:Arr,mut i:i64,v:i64) { let mut a=a.borrow_mut(); let n=a.len() as i64; if i<0 {i+=n;} assert!(i>=0 && i<n); a[i as usize]=v; }
fn nstore(a:Arr,i:i64,v:i64) { let mut a=a.borrow_mut(); let n=a.len() as i64; assert!(i>=0 && i<n); a[i as usize]=v; }
fn zeros_i64(n:i64)->Arr { assert!(n>=0); Rc::new(RefCell::new(vec![0;n as usize])) }
fn parse_i64(s:String)->i64 { let bytes=s.as_bytes();let start=if bytes.first()==Some(&b'+') || bytes.first()==Some(&b'-') {1} else {0};assert!(start<bytes.len() && bytes[start..].iter().all(|b|b.is_ascii_digit()));s.parse::<i64>().expect("signed integer outside i64 domain") }
fn parse_python_i64(s:String)->i64 {
    let bytes=s.trim_matches(|c:char| c==' ' || (c as u32>=9 && c as u32<=13)).as_bytes();
    let mut clean=String::with_capacity(bytes.len());
    for (i,&b) in bytes.iter().enumerate() {
        if b==b'_' { assert!(i>0 && i+1<bytes.len() && bytes[i-1].is_ascii_digit() && bytes[i+1].is_ascii_digit()); }
        else { assert!(b.is_ascii()); clean.push(b as char); }
    }
    parse_i64(clean)
}
fn array_copy(s:Arr,si:i64,d:Arr,di:i64,n:i64) { let values={let source=s.borrow();let len=source.len() as i64;assert!(si>=0 && n>=0 && si<=len-n);source[si as usize..(si+n) as usize].to_vec()};let mut target=d.borrow_mut();let len=target.len() as i64;assert!(di>=0 && di<=len-n);target[di as usize..(di+n) as usize].copy_from_slice(&values); }
fn alen(a:Arr)->i64 {a.borrow().len() as i64}
fn slen(s:String)->i64 {s.chars().count() as i64}
fn utf16len(s:String)->i64 {s.encode_utf16().count() as i64}
fn cat(mut a:String,b:String)->String {a.push_str(&b);a}
fn seq(a:String,b:String)->bool {a==b}
fn str_contains(a:String,b:String)->bool {a.contains(b.as_str())}
fn str_starts_with(a:String,b:String)->bool {a.starts_with(b.as_str())}
fn str_ends_with(a:String,b:String)->bool {a.ends_with(b.as_str())}
fn str_replace(a:String,old:String,new:String)->String {a.replace(old.as_str(),new.as_str())}
fn str_index_of(a:String,b:String)->i64 {a.find(b.as_str()).map(|i|a[..i].encode_utf16().count() as i64).unwrap_or(-1)}
fn str_last_index_of(a:String,b:String)->i64 {a.rfind(b.as_str()).map(|i|a[..i].encode_utf16().count() as i64).unwrap_or(-1)}
fn min_i64(a:i64,b:i64)->i64 {a.min(b)}
fn max_i64(a:i64,b:i64)->i64 {a.max(b)}
fn abs_i64(a:i64)->i64 {a.checked_abs().expect("integer overflow")}
fn sign_i64(a:i64)->i64 {a.signum()}
fn clamp_i64(v:i64,lo:i64,hi:i64)->i64 {assert!(lo<=hi);v.clamp(lo,hi)}
fn add32(a:i32,b:i32)->i32 {a.wrapping_add(b)}
fn sub32(a:i32,b:i32)->i32 {a.wrapping_sub(b)}
fn mul32(a:i32,b:i32)->i32 {a.wrapping_mul(b)}
fn neg32(a:i32)->i32 {a.wrapping_neg()}
fn tdiv32(a:i32,b:i32)->i32 {a.wrapping_div(b)}
fn tmod32(a:i32,b:i32)->i32 {a.wrapping_rem(b)}
fn fldiv32(a:i32,b:i32)->i32 {assert!(b!=0);if a==i32::MIN && b==-1 {return i32::MIN;} let q=a/b;let r=a%b;q-if r!=0 && ((r<0)!=(b<0)) {1} else {0}}
fn flmod32(a:i32,b:i32)->i32 {assert!(b!=0);if a==i32::MIN && b==-1 {return 0;} let r=a%b;if r!=0 && ((r<0)!=(b<0)) {r+b} else {r}}
fn ck32(a:i64)->i32 {assert!(a>=i32::MIN as i64 && a<=i32::MAX as i64,"signed 32-bit overflow");a as i32}
fn ck_add32(a:i32,b:i32)->i32 {a.checked_add(b).expect("overflow")}
fn ck_sub32(a:i32,b:i32)->i32 {a.checked_sub(b).expect("overflow")}
fn ck_mul32(a:i32,b:i32)->i32 {a.checked_mul(b).expect("overflow")}
fn ck_neg32(a:i32)->i32 {a.checked_neg().expect("overflow")}
fn ck_tdiv32(a:i32,b:i32)->i32 {a.checked_div(b).expect("integer domain error")}
fn ck_tmod32(a:i32,b:i32)->i32 {a.checked_rem(b).expect("integer domain error")}
fn min_i32(a:i32,b:i32)->i32 {a.min(b)}
fn max_i32(a:i32,b:i32)->i32 {a.max(b)}
fn abs_i32(a:i32)->i32 {a.wrapping_abs()}
fn ck_abs_i32(a:i32)->i32 {a.checked_abs().expect("integer overflow")}
fn sign_i32(a:i32)->i32 {a.signum()}
fn clamp_i32(v:i32,lo:i32,hi:i32)->i32 {assert!(lo<=hi);v.clamp(lo,hi)}
fn float_div(a:f64,b:f64)->f64 {assert!(b!=0.0);a/b}
'''
PY_EXTRA='''def idx(a,i): return a[i]
def store(a,i,v): a[i]=v
def nidx(a,i):
    if i<0 or i>=len(a): raise IndexError('array index out of range')
    return a[i]
def nstore(a,i,v):
    if i<0 or i>=len(a): raise IndexError('array index out of range')
    a[i]=v
def zeros_i64(n):
    if n<0: raise ValueError('negative array length')
    return [0]*n
def parse_i64(s):
    start=1 if s.startswith(('+','-')) else 0
    if start==len(s) or any(c<'0' or c>'9' for c in s[start:]): raise ValueError('invalid signed decimal')
    digits=s[start:].lstrip('0')
    if len(digits)>19: raise OverflowError('signed 64-bit overflow')
    value=int(digits or '0')
    return ck(-value if s[0]=='-' else value)
def parse_python_i64(s):
    import re
    s=s.strip(' '+''.join(map(chr,range(9,14))))
    if not re.fullmatch('[+-]?[0-9](?:_?[0-9])*',s): raise ValueError('invalid signed decimal')
    return parse_i64(s.replace('_',''))
def array_copy(source,source_index,target,target_index,count):
    if source_index<0 or target_index<0 or count<0 or source_index>len(source)-count or target_index>len(target)-count:
        raise IndexError('array copy range out of bounds')
    target[target_index:target_index+count]=source[source_index:source_index+count]
def alen(a): return len(a)
def slen(a): return len(a)
def cat(a,b): return a+b
def seq(a,b): return a==b
def str_contains(a,b): return b in a
def str_starts_with(a,b): return a.startswith(b)
def str_ends_with(a,b): return a.endswith(b)
def str_replace(a,old,new): return a.replace(old,new)
def str_index_of(a,b):
    index=a.find(b)
    return -1 if index<0 else len(a[:index].encode('utf-16-le','surrogatepass'))//2
def str_last_index_of(a,b):
    index=a.rfind(b)
    return -1 if index<0 else len(a[:index].encode('utf-16-le','surrogatepass'))//2
def abs_i64(a):
    if a == -(1<<63): raise OverflowError('signed 64-bit overflow')
    return abs(a)
def sign_i64(a): return (a>0)-(a<0)
def clamp_i64(v,lo,hi):
    if lo>hi: raise ValueError('minimum exceeds maximum')
    return max(lo,min(v,hi))
def wrap32(x):
    return ((x+0x80000000)&0xffffffff)-0x80000000
def ck32(x):
    if not -(1<<31)<=x<(1<<31): raise OverflowError('signed 32-bit overflow')
    return x
def add32(a,b): return wrap32(a+b)
def sub32(a,b): return wrap32(a-b)
def mul32(a,b): return wrap32(a*b)
def neg32(a): return wrap32(-a)
def tdiv32(a,b):
    q=abs(a)//abs(b)
    return wrap32(-q if (a<0)!=(b<0) else q)
def tmod32(a,b):
    q=abs(a)//abs(b)
    return wrap32(a-(-q if (a<0)!=(b<0) else q)*b)
def fldiv32(a,b): return wrap32(a//b)
def flmod32(a,b): return wrap32(a%b)
def ck_add32(a,b): return ck32(a+b)
def ck_sub32(a,b): return ck32(a-b)
def ck_mul32(a,b): return ck32(a*b)
def ck_neg32(a): return ck32(-a)
def ck_tdiv32(a,b):
    q=abs(a)//abs(b)
    return ck32(-q if (a<0)!=(b<0) else q)
def ck_tmod32(a,b):
    if a==-(1<<31) and b==-1: raise OverflowError('signed 32-bit overflow')
    q=abs(a)//abs(b)
    return ck32(a-(-q if (a<0)!=(b<0) else q)*b)
def abs_i32(a): return wrap32(abs(a))
def ck_abs_i32(a): return ck32(abs(a))
def sign_i32(a): return (a>0)-(a<0)
def clamp_i32(v,lo,hi):
    if lo>hi: raise ValueError('minimum exceeds maximum')
    return max(lo,min(v,hi))
def float_div(a,b): return a/b
def ieee_div(a,b):
    if b!=0.0: return a/b
    from math import copysign, isnan
    if a==0.0 or isnan(a): return float('nan')
    return copysign(float('inf'),copysign(1.0,a)*copysign(1.0,b))
'''

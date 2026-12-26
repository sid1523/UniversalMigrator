"""Typed portable operations for Unicode scalar strings and i64 lists.

These operations are only reachable via the explicitly opted-in legacy IR.
All string positions are Unicode code-point positions (not UTF-16 or bytes).
The existing portable domain excludes NUL, surrogates and invalid UTF-8.
"""
from universal_migrator.legacy.frontend import Unsupported

# Receiver and arguments are uniformly typed; no target-specific pair mappings.
METHODS = {
    ('str', 'find'): ('cp_find', ('str',), 'int'),
    ('str', 'rfind'): ('cp_rfind', ('str',), 'int'),
    ('str', 'count'): ('cp_count', ('str',), 'int'),
    ('str', 'startswith'): ('cp_starts', ('str',), 'bool'),
    ('str', 'endswith'): ('cp_ends', ('str',), 'bool'),
    ('str', 'removeprefix'): ('cp_remove_prefix', ('str',), 'str'),
    ('str', 'removesuffix'): ('cp_remove_suffix', ('str',), 'str'),
    ('str', 'isascii'): ('cp_ascii', (), 'bool'),
    ('str', 'replace'): ('cp_replace', ('str', 'str'), 'str'),
    ('list', 'count'): ('list_count', ('int',), 'int'),
    ('list', 'index'): ('list_index', ('int',), 'int'),
    ('list', 'copy'): ('list_copy', (), 'list'),
}
METHOD_NAMES = frozenset(name for _, name in METHODS)
METHOD_NAMES |= {'upper'}
STRING_TRIM = frozenset(('strip', 'lstrip', 'rstrip'))
METHOD_NAMES |= STRING_TRIM

# Native array APIs share the same value and mutation operations. The native
# search operation deliberately differs from Python list.index on a miss.
ARRAY_VALUES = {
    'list_appended': (('list', 'int'), 'list'),
    'list_equal': (('list', 'list'), 'bool'),
    'list_resize_copy': (('list', 'int'), 'list'),
    'list_find': (('list', 'int'), 'int'),
    'list_rfind': (('list', 'int'), 'int'),
}
ARRAY_MUTATIONS = {'list_sort': ('list',), 'list_reverse': ('list',)}


def resolve_method(receiver, name, types):
    spec = METHODS.get((receiver, name))
    if spec is None or spec[1] != types:
        raise Unsupported('unsupported portable method signature: ' + receiver + '.' + name)
    return spec[0], spec[2]


C = r'''
static int64_t cp_bound(int64_t x,int64_t n) { if(x<0) x+=n; return x<0?0:x>n?n:x; }
static size_t cp_offset(const char *s,int64_t n) {
    size_t i=0; while(n>0 && s[i]) { ++i; while(((unsigned char)s[i]&0xc0)==0x80) ++i; --n; } return i;
}
static const char *cp_bytes(const char *s,size_t lo,size_t hi) {
    size_t n=hi-lo; if(n==SIZE_MAX) trap(); char *out=(char*)alloc(n+1); memcpy(out,s+lo,n);out[n]=0;return out;
}
static const char *cp_slice(const char *s,int64_t lo,int64_t hi) {
    int64_t n=slen(s);lo=cp_bound(lo,n);hi=cp_bound(hi,n);if(hi<lo)hi=lo;
    return cp_bytes(s,cp_offset(s,lo),cp_offset(s,hi));
}
static const char *cp_at(const char *s,int64_t i) {int64_t n=slen(s);if(i<0)i+=n;if(i<0||i>=n)trap();return cp_slice(s,i,i+1);}
static int64_t cp_find(const char *s,const char *b) {
    const char *p=strstr(s,b);if(!p)return -1;int64_t n=0;for(const char *q=s;q<p;++q)if(((unsigned char)*q&0xc0)!=0x80)++n;return n;
}
static int64_t cp_rfind(const char *s,const char *b) {
    if(!*b)return slen(s);const char *p=s,*last=NULL;while((p=strstr(p,b))) {last=p;++p;}if(!last)return -1;
    int64_t n=0;for(const char *q=s;q<last;++q)if(((unsigned char)*q&0xc0)!=0x80)++n;return n;
}
static int64_t cp_count(const char *s,const char *b) {size_t k=strlen(b);if(!k)return add(slen(s),1);int64_t n=0;while((s=strstr(s,b))) {n=add(n,1);s+=k;}return n;}
static int cp_starts(const char *s,const char *b) {return str_starts_with(s,b);}
static int cp_ends(const char *s,const char *b) {return str_ends_with(s,b);}
static const char *cp_remove_prefix(const char *s,const char *b) {return cp_starts(s,b)?s+strlen(b):s;}
static const char *cp_remove_suffix(const char *s,const char *b) {return cp_ends(s,b)?cp_bytes(s,0,strlen(s)-strlen(b)):s;}
static int cp_ascii(const char *s) {for(;*s;++s)if((unsigned char)*s>=128)return 0;return 1;}
static const char *cp_replace(const char *s,const char *b,const char *r) {
    if(*b)return str_replace(s,b,r);
    size_t bytes=strlen(s),k=strlen(r),n=(size_t)slen(s);if(n==SIZE_MAX||bytes==SIZE_MAX|| (k && n+1>(SIZE_MAX-bytes-1)/k))trap();
    char *out=(char*)alloc(bytes+(n+1)*k+1),*p=out;memcpy(p,r,k);p+=k;
    for(size_t i=0;i<bytes;) {size_t j=i+1;while(((unsigned char)s[j]&0xc0)==0x80)++j;memcpy(p,s+i,j-i);p+=j-i;memcpy(p,r,k);p+=k;i=j;}*p=0;return out;
}
static Arr list_slice(Arr a,int64_t lo,int64_t hi) {lo=cp_bound(lo,a.n);hi=cp_bound(hi,a.n);if(hi<lo)hi=lo;return make_arr(a.p? a.p+lo:NULL,hi-lo);}
static Arr list_copy(Arr a) {return list_slice(a,0,a.n);}
static int64_t list_count(Arr a,int64_t v) {int64_t n=0;for(int64_t i=0;i<a.n;++i)if(a.p[i]==v)++n;return n;}
static int64_t list_find(Arr a,int64_t v) {for(int64_t i=0;i<a.n;++i)if(a.p[i]==v)return i;return -1;}
static int64_t list_rfind(Arr a,int64_t v) {for(int64_t i=a.n;i>0;--i)if(a.p[i-1]==v)return i-1;return -1;}
static int64_t list_index(Arr a,int64_t v) {int64_t i=list_find(a,v);if(i<0)trap();return i;}
static int list_equal(Arr a,Arr b) {return a.n==b.n && (!a.n||memcmp(a.p,b.p,(size_t)a.n*sizeof(int64_t))==0);}
static Arr list_resize_copy(Arr a,int64_t n) {if(n<0||n>2147483647)trap();Arr r=zeros_i64(n);int64_t k=n<a.n?n:a.n;if(k)memcpy(r.p,a.p,(size_t)k*sizeof(int64_t));return r;}
static Arr list_appended(Arr a,int64_t x) {Arr r=list_resize_copy(a,a.n+1);r.p[a.n]=x;return r;}
static int list_cmp_i64(const void *a,const void *b) {int64_t x=*(const int64_t*)a,y=*(const int64_t*)b;return (x>y)-(x<y);}
static void list_sort(Arr a) {if(a.n>1)qsort(a.p,(size_t)a.n,sizeof(int64_t),list_cmp_i64);}
static void list_reverse(Arr a) {for(int64_t i=0;i<a.n/2;++i){int64_t j=a.n-i-1,t=a.p[i];a.p[i]=a.p[j];a.p[j]=t;}}
'''
JAVA = '''
    static long cp_bound(long x,long n) {if(x<0)x+=n;return Math.max(0,Math.min(x,n));}
    static String cp_slice(String s,long lo,long hi) {long n=slen(s);lo=cp_bound(lo,n);hi=Math.max(lo,cp_bound(hi,n));return s.substring(s.offsetByCodePoints(0,(int)lo),s.offsetByCodePoints(0,(int)hi));}
    static String cp_at(String s,long i) {long n=slen(s);if(i<0)i+=n;if(i<0||i>=n)throw new IndexOutOfBoundsException();return cp_slice(s,i,i+1);}
    static long cp_find(String s,String b) {int i=s.indexOf(b);return i<0?-1:s.codePointCount(0,i);}
    static long cp_rfind(String s,String b) {int i=s.lastIndexOf(b);return i<0?-1:s.codePointCount(0,i);}
    static long cp_count(String s,String b) {if(b.isEmpty())return slen(s)+1;long n=0;int i=0;while((i=s.indexOf(b,i))>=0){++n;i+=b.length();}return n;}
    static boolean cp_starts(String s,String b) {return s.startsWith(b);}
    static boolean cp_ends(String s,String b) {return s.endsWith(b);}
    static String cp_remove_prefix(String s,String b) {return s.startsWith(b)?s.substring(b.length()):s;}
    static String cp_remove_suffix(String s,String b) {return s.endsWith(b)?s.substring(0,s.length()-b.length()):s;}
    static boolean cp_ascii(String s) {return s.chars().allMatch(c->c<128);}
    static String cp_replace(String s,String b,String r) {if(!b.isEmpty())return s.replace(b,r);StringBuilder out=new StringBuilder(r);s.codePoints().forEach(c->out.appendCodePoint(c).append(r));return out.toString();}
    static long[] list_slice(long[] a,long lo,long hi) {lo=cp_bound(lo,a.length);hi=Math.max(lo,cp_bound(hi,a.length));return java.util.Arrays.copyOfRange(a,(int)lo,(int)hi);}
    static long[] list_copy(long[] a) {return a.clone();}
    static long list_count(long[] a,long v) {long n=0;for(long x:a)if(x==v)++n;return n;}
    static long list_find(long[] a,long v) {for(int i=0;i<a.length;++i)if(a[i]==v)return i;return -1;}
    static long list_rfind(long[] a,long v) {for(int i=a.length;i>0;--i)if(a[i-1]==v)return i-1;return -1;}
    static long list_index(long[] a,long v) {long i=list_find(a,v);if(i<0)throw new IllegalArgumentException("value not in list");return i;}
    static boolean list_equal(long[] a,long[] b) {return java.util.Arrays.equals(a,b);}
    static long[] list_resize_copy(long[] a,long n) {if(n<0||n>Integer.MAX_VALUE)throw new IllegalArgumentException();return java.util.Arrays.copyOf(a,(int)n);}
    static long[] list_appended(long[] a,long x) {long[] r=list_resize_copy(a,a.length+1L);r[a.length]=x;return r;}
    static void list_sort(long[] a) {java.util.Arrays.sort(a);}
    static void list_reverse(long[] a) {for(int i=0;i<a.length/2;++i){int j=a.length-1-i;long t=a[i];a[i]=a[j];a[j]=t;}}
'''
CSHARP = '''
    private static long cp_bound(long x,long n) {if(x<0)x+=n;return Math.Max(0,Math.Min(x,n));}
    private static int cp_offset(string s,long n) {int i=0;while(n-->0){i+=char.IsSurrogatePair(s,i)?2:1;}return i;}
    private static string cp_slice(string s,long lo,long hi) {long n=slen(s);lo=cp_bound(lo,n);hi=Math.Max(lo,cp_bound(hi,n));int a=cp_offset(s,lo);return s.Substring(a,cp_offset(s,hi)-a);}
    private static string cp_at(string s,long i) {long n=slen(s);if(i<0)i+=n;if(i<0||i>=n)throw new IndexOutOfRangeException();return cp_slice(s,i,i+1);}
    private static long cp_find(string s,string b) {int i=s.IndexOf(b,StringComparison.Ordinal);return i<0?-1:slen(s.Substring(0,i));}
    private static long cp_rfind(string s,string b) {if(b.Length==0)return slen(s);int i=s.LastIndexOf(b,StringComparison.Ordinal);return i<0?-1:slen(s.Substring(0,i));}
    private static long cp_count(string s,string b) {if(b.Length==0)return slen(s)+1;long n=0;int i=0;while((i=s.IndexOf(b,i,StringComparison.Ordinal))>=0){++n;i+=b.Length;}return n;}
    private static bool cp_starts(string s,string b) => s.StartsWith(b,StringComparison.Ordinal);
    private static bool cp_ends(string s,string b) => s.EndsWith(b,StringComparison.Ordinal);
    private static string cp_remove_prefix(string s,string b) => cp_starts(s,b)?s.Substring(b.Length):s;
    private static string cp_remove_suffix(string s,string b) => cp_ends(s,b)?s.Substring(0,s.Length-b.Length):s;
    private static bool cp_ascii(string s) {foreach(char c in s)if(c>=128)return false;return true;}
    private static string cp_replace(string s,string b,string r) {if(b.Length!=0)return s.Replace(b,r);var outp=new System.Text.StringBuilder(r);for(int i=0;i<s.Length;){int n=char.IsSurrogatePair(s,i)?2:1;outp.Append(s,i,n).Append(r);i+=n;}return outp.ToString();}
    private static long[] list_slice(long[] a,long lo,long hi) {lo=cp_bound(lo,a.LongLength);hi=Math.Max(lo,cp_bound(hi,a.LongLength));var r=new long[(int)(hi-lo)];Array.Copy(a,(int)lo,r,0,r.Length);return r;}
    private static long[] list_copy(long[] a) => (long[])a.Clone();
    private static long list_count(long[] a,long v) {long n=0;foreach(long x in a)if(x==v)++n;return n;}
    private static long list_find(long[] a,long v) => Array.IndexOf(a,v);
    private static long list_rfind(long[] a,long v) => Array.LastIndexOf(a,v);
    private static long list_index(long[] a,long v) {long i=list_find(a,v);if(i<0)throw new ArgumentException("value not in list");return i;}
    private static bool list_equal(long[] a,long[] b) {if(a.Length!=b.Length)return false;for(int i=0;i<a.Length;++i)if(a[i]!=b[i])return false;return true;}
    private static long[] list_resize_copy(long[] a,long n) {var r=zeros_i64(n);Array.Copy(a,r,Math.Min(a.Length,r.Length));return r;}
    private static long[] list_appended(long[] a,long x) {var r=list_resize_copy(a,a.LongLength+1);r[a.Length]=x;return r;}
    private static void list_sort(long[] a) => Array.Sort(a);
    private static void list_reverse(long[] a) => Array.Reverse(a);
'''
RUST = '''
fn cp_bound(mut x:i64,n:i64)->i64 {if x<0{x+=n;} x.clamp(0,n)}
fn cp_slice(s:String,lo:i64,hi:i64)->String {let n=s.chars().count() as i64;let a=cp_bound(lo,n);let b=cp_bound(hi,n).max(a);s.chars().skip(a as usize).take((b-a) as usize).collect()}
fn cp_at(s:String,mut i:i64)->String {let n=s.chars().count() as i64;if i<0{i+=n;}assert!(i>=0&&i<n);cp_slice(s,i,i+1)}
fn cp_find(s:String,b:String)->i64 {s.find(b.as_str()).map(|i|s[..i].chars().count() as i64).unwrap_or(-1)}
fn cp_rfind(s:String,b:String)->i64 {s.rfind(b.as_str()).map(|i|s[..i].chars().count() as i64).unwrap_or(-1)}
fn cp_count(s:String,b:String)->i64 {s.matches(b.as_str()).count() as i64}
fn cp_starts(s:String,b:String)->bool {s.starts_with(b.as_str())}
fn cp_ends(s:String,b:String)->bool {s.ends_with(b.as_str())}
fn cp_remove_prefix(s:String,b:String)->String {s.strip_prefix(b.as_str()).unwrap_or(s.as_str()).to_owned()}
fn cp_remove_suffix(s:String,b:String)->String {s.strip_suffix(b.as_str()).unwrap_or(s.as_str()).to_owned()}
fn cp_ascii(s:String)->bool {s.is_ascii()}
fn cp_replace(s:String,b:String,r:String)->String {s.replace(b.as_str(),r.as_str())}
fn list_slice(a:Arr,lo:i64,hi:i64)->Arr {let a=a.borrow();let n=a.len() as i64;let lo=cp_bound(lo,n);let hi=cp_bound(hi,n).max(lo);Rc::new(RefCell::new(a[lo as usize..hi as usize].to_vec()))}
fn list_copy(a:Arr)->Arr {let values=a.borrow().clone();Rc::new(RefCell::new(values))}
fn list_count(a:Arr,v:i64)->i64 {a.borrow().iter().filter(|&&x|x==v).count() as i64}
fn list_find(a:Arr,v:i64)->i64 {a.borrow().iter().position(|&x|x==v).map(|i|i as i64).unwrap_or(-1)}
fn list_rfind(a:Arr,v:i64)->i64 {a.borrow().iter().rposition(|&x|x==v).map(|i|i as i64).unwrap_or(-1)}
fn list_index(a:Arr,v:i64)->i64 {let i=list_find(a,v);assert!(i>=0,"value not in list");i}
fn list_equal(a:Arr,b:Arr)->bool {a.borrow().as_slice()==b.borrow().as_slice()}
fn list_resize_copy(a:Arr,n:i64)->Arr {assert!(n>=0&&n<=2147483647);let a=a.borrow();let mut r=a[..a.len().min(n as usize)].to_vec();r.resize(n as usize,0);Rc::new(RefCell::new(r))}
fn list_appended(a:Arr,x:i64)->Arr {a.borrow_mut().push(x);a}
fn list_sort(a:Arr) {a.borrow_mut().sort_unstable();}
fn list_reverse(a:Arr) {a.borrow_mut().reverse();}
'''
PYTHON = '''
def cp_slice(s,lo,hi): return s[lo:hi]
def cp_at(s,i): return s[i]
def cp_find(s,b): return s.find(b)
def cp_rfind(s,b): return s.rfind(b)
def cp_count(s,b): return s.count(b)
def cp_starts(s,b): return s.startswith(b)
def cp_ends(s,b): return s.endswith(b)
def cp_remove_prefix(s,b): return s.removeprefix(b)
def cp_remove_suffix(s,b): return s.removesuffix(b)
def cp_ascii(s): return s.isascii()
def cp_replace(s,b,r): return s.replace(b,r)
def list_slice(a,lo,hi): return a[lo:hi]
def list_copy(a): return a.copy()
def list_count(a,v): return a.count(v)
def list_index(a,v): return a.index(v)
def list_find(a,v): return a.index(v) if v in a else -1
def list_rfind(a,v): return next((i for i in range(len(a)-1,-1,-1) if a[i]==v),-1)
def list_equal(a,b): return a==b
def list_resize_copy(a,n):
    if not 0<=n<=2147483647: raise ValueError('invalid Java array length')
    return a[:n]+[0]*max(0,n-len(a))
def list_sort(a): a.sort()
def list_reverse(a): a.reverse()
def list_appended(a,x):
    a.append(x)
    return a
'''
RUNTIMES = {'python': PYTHON, 'c': C, 'cpp': C, 'java': JAVA, 'rust': RUST, 'csharp': CSHARP}

# Unicode scalar conversion, rejecting strings whose code-point count is not one.
RUNTIMES['python'] += "\ndef cp_ord(s): return ord(s)\n"
C_ORD = r"""
static int64_t cp_ord(const char *s) {
    if(slen(s)!=1)trap();const unsigned char *p=(const unsigned char*)s;
    unsigned int c=*p++;if(c<128)return c;
    unsigned int n=c<224?1:c<240?2:3;c&=n==1?31:n==2?15:7;
    while(n--)c=(c<<6)|(*p++&63);return c;
}
"""
for _target in ('c','cpp'): RUNTIMES[_target] += C_ORD
RUNTIMES['java'] += "\n    static long cp_ord(String s){if(slen(s)!=1)throw new IllegalArgumentException();return s.codePointAt(0);}\n"
RUNTIMES['csharp'] += "\n    private static long cp_ord(string s){if(slen(s)!=1)throw new ArgumentException();return char.ConvertToUtf32(s,0);}\n"
RUNTIMES['rust'] += "\nfn cp_ord(s:String)->i64 {let mut c=s.chars();let v=c.next().expect(\"empty string\");assert!(c.next().is_none());v as i64}\n"

RUNTIMES['python'] += "\ndef nonnegative_i64(n):\n    if n < 0: raise ValueError('argument outside mathematical domain')\n    return n\n"
for _target in ('c','cpp'): RUNTIMES[_target] += "\nstatic int64_t nonnegative_i64(int64_t n){if(n<0)trap();return n;}\n"
RUNTIMES['java'] += "\n    static long nonnegative_i64(long n){if(n<0)throw new IllegalArgumentException(\"mathematical domain\");return n;}\n"
RUNTIMES['csharp'] += "\n    private static long nonnegative_i64(long n){if(n<0)throw new ArgumentOutOfRangeException();return n;}\n"
RUNTIMES['rust'] += "\nfn nonnegative_i64(n:i64)->i64{assert!(n>=0,\"mathematical domain\");n}\n"

# The portable text domain excludes embedded NUL and unpaired surrogates.
RUNTIMES['python'] += '''
def cp_chr(n):
    if not 0 < n <= 0x10ffff or 0xd800 <= n <= 0xdfff: raise ValueError('invalid portable Unicode scalar')
    return chr(n)
'''
C_CHR = r'''
static const char *cp_chr(int64_t n) {
    if(n<=0||n>0x10ffff||(n>=0xd800&&n<=0xdfff))trap();
    unsigned int v=(unsigned int)n;char *p=(char*)alloc(5);size_t k=0;
    if(v<0x80)p[k++]=(char)v;
    else if(v<0x800){p[k++]=(char)(0xc0|(v>>6));p[k++]=(char)(0x80|(v&63));}
    else if(v<0x10000){p[k++]=(char)(0xe0|(v>>12));p[k++]=(char)(0x80|((v>>6)&63));p[k++]=(char)(0x80|(v&63));}
    else {p[k++]=(char)(0xf0|(v>>18));p[k++]=(char)(0x80|((v>>12)&63));p[k++]=(char)(0x80|((v>>6)&63));p[k++]=(char)(0x80|(v&63));}
    p[k]=0;return p;
}
'''
for _target in ('c','cpp'): RUNTIMES[_target] += C_CHR
RUNTIMES['java'] += '\n    static String cp_chr(long n){if(n<=0||n>0x10ffff||(n>=0xd800&&n<=0xdfff))throw new IllegalArgumentException();return new String(Character.toChars((int)n));}\n'
RUNTIMES['csharp'] += '\n    private static string cp_chr(long n){if(n<=0||n>0x10ffff||(n>=0xd800&&n<=0xdfff))throw new ArgumentException();return char.ConvertFromUtf32((int)n);}\n'
RUNTIMES['rust'] += '\nfn cp_chr(n:i64)->String{assert!(n>0&&n<=0x10ffff);char::from_u32(n as u32).expect("invalid scalar").to_string()}\n'

"""Narrow, explicitly modeled behaviors for the four-language benchmark."""
from itertools import product

from four_medium import Probe


def cases(*values):
    return tuple(product(*values))


DECIMALS = (0, 1, -1, 9, -9, 10, -10, 99, -100, 999, 1000, 2147483647, -2147483648,
            4294967295, 4294967296, 10**18, -(10**18), 2**62)
DIGITS = '''
def probe(n):
    size = 1
    if n < 0:
        n = -n
        size = 2
    while n >= 10:
        n = n // 10
        size = size + 1
    return size
'''
GCD = '''
def probe(a, b):
    while b != 0:
        rest = a % b
        a = b
        b = rest
    return a
'''
SIGNED32 = '''
def probe(n):
    low = n % 4294967296
    if low < 0:
        low = low + 4294967296
    if low >= 2147483648:
        low = low - 4294967296
    return low
'''
CLAMP = '''
def clamp(x, low, high):
    if x < low:
        x = low
    if x > high:
        x = high
    return x
'''
TRIPLE = '''
def probe(a, b, c, x, y, z):
    if a < x or (a == x and b < y) or (a == x and b == y and c < z):
        return -1
    if a > x or (a == x and b > y) or (a == x and b == y and c > z):
        return 1
    return 0
'''
VERSIONS = ((0, 0, 0), (0, 10, 100), (1, 0, 0), (1, 0, 10), (1, 2, 0), (2, 0, 0))


def cpp_probes():
    return {
        'fmt': Probe(DIGITS, cases(DECIMALS), '''
#define FMT_HEADER_ONLY
#include <fmt/format.h>
static int64_t probe(int64_t n) { return fmt::format_int(n).size(); }
'''),
        'json': Probe('''
def probe(n):
    if n >= -32 and n <= 127:
        return 1
    if n >= -128 and n <= 255:
        return 2
    if n >= -32768 and n <= 65535:
        return 3
    if n >= -2147483648 and n <= 4294967295:
        return 5
    return 9
''', cases((-2147483649, -2147483648, -32769, -32768, -129, -128, -33, -32, -1,
            0, 127, 128, 255, 256, 65535, 65536, 4294967295, 4294967296, 2**62)), '''
#include <nlohmann/json.hpp>
static int64_t probe(int64_t n) { return nlohmann::json::to_msgpack(nlohmann::json(n)).size(); }
'''),
        'rapidjson': Probe('''
def probe(c):
    if c < 128:
        return 256 + c
    if c < 2048:
        return (256 + 192 + c // 64) * 256 + 128 + c % 64
    if c < 65536:
        return ((256 + 224 + c // 4096) * 256 + 128 + (c // 64) % 64) * 256 + 128 + c % 64
    return (((256 + 240 + c // 262144) * 256 + 128 + (c // 4096) % 64) * 256 + 128 + (c // 64) % 64) * 256 + 128 + c % 64
''', cases((0, 9, 65, 127, 128, 233, 2047, 2048, 8364, 55295, 57344, 65535, 65536, 128512, 1114111)), '''
#include <rapidjson/encodings.h>
#include <rapidjson/stringbuffer.h>
static int64_t probe(int64_t n) {
    rapidjson::StringBuffer out;
    rapidjson::UTF8<>::Encode(out, static_cast<unsigned>(n));
    int64_t result = 1;
    for (size_t i = 0; i < out.GetSize(); i++) result = result * 256 + (unsigned char)out.GetString()[i];
    return result;
}
'''),
        'glm': Probe(CLAMP + '''
def probe(a, b, c, low, high):
    return (clamp(a, low, high) * 128 + clamp(b, low, high)) * 128 + clamp(c, low, high)
''', tuple((a, b, c, lo, hi) for a, b, c in product((-33, -1, 0, 5, 23), repeat=3)
           for lo, hi in ((-8, 8), (0, 0))), '''
#include <glm/glm.hpp>
static int64_t probe(int64_t a, int64_t b, int64_t c, int64_t lo, int64_t hi) {
    auto value = glm::clamp(glm::ivec3(a,b,c), (int)lo, (int)hi);
    return (value.x * 128 + value.y) * 128 + value.z;
}
'''),
        'fast_float': Probe('''
def probe(n, trailing):
    size = 1
    number = n
    if number < 0:
        number = -number
        size = 2
    while number >= 10:
        number = number // 10
        size = size + 1
    return n * 32 + size
''', cases((0, 1, -1, 12, -12, 999, -99000, 1048576, -1048576), (0, 1)), '''
#include <fast_float/fast_float.h>
#include <string>
static int64_t probe(int64_t n, int64_t trailing) {
    auto text = std::to_string(n) + (trailing ? "tail" : "");
    double value = 0;
    auto res = fast_float::from_chars(text.data(), text.data()+text.size(), value);
    if (res.ec != std::errc{}) abort();
    return static_cast<int64_t>(value) * 32 + (res.ptr - text.data());
}
'''),
        'robin-hood-hashing': Probe('''
def probe(first, second, query, remove):
    if remove == query:
        return -1
    if second == query:
        return 20
    if first == query:
        return 10
    return -1
''', cases((0, 1, 2), (0, 1, 2), (0, 1, 2, 3), (0, 1, 2, 3)), '''
#include <robin_hood.h>
static int64_t probe(int64_t first, int64_t second, int64_t query, int64_t remove) {
    robin_hood::unordered_flat_map<int64_t,int> m;
    m[first]=10;
    m[second]=20;
    m.erase(remove);
    auto found=m.find(query);
    return found==m.end() ? -1 : found->second;
}
'''),
        'range-v3': Probe('''
def probe(start, end, step):
    total = 0
    while start < end:
        total = total + start
        start = start + step
    return total
''', cases((-8, -1, 0, 5), (5, 9, 11), (1, 2, 3, 8)), '''
#include <range/v3/view/iota.hpp>
#include <range/v3/view/stride.hpp>
static int64_t probe(int64_t start, int64_t end, int64_t step) {
    int64_t total = 0;
    for (auto value : ranges::views::iota(start, end) | ranges::views::stride(step)) total += value;
    return total;
}
'''),
        'variant': Probe('''
def probe(tag, n):
    if tag == 0:
        return n * 3
    if tag == 1:
        return n * 5
    if n != 0:
        return 1
    return 0
''', cases((0, 1, 2), (-12, -1, 0, 1, 4, 99)), '''
#include <mpark/variant.hpp>
struct Visitor {
    int64_t operator()(int v) const { return 3*v; }
    int64_t operator()(long long v) const { return 5*v; }
    int64_t operator()(bool v) const { return v; }
};
static int64_t probe(int64_t tag,int64_t n) {
    mpark::variant<int,long long,bool> v;
    if(tag==0) v=static_cast<int>(n);
    else if(tag==1) v=static_cast<long long>(n);
    else v=(n!=0);
    return mpark::visit(Visitor{},v);
}
'''),
        'magic_enum': Probe('''
def probe(n):
    if n == -3:
        return 0
    if n == 4:
        return 1
    if n == 39:
        return 2
    return -1
''', cases((-128, -4, -3, -2, 0, 3, 4, 5, 38, 39, 40, 127, 128)), '''
#include <magic_enum/magic_enum.hpp>
enum class Sample { High=39, Low=-3, Middle=4 };
static int64_t probe(int64_t n) {
    auto index=magic_enum::enum_index(static_cast<Sample>(n));
    return index ? static_cast<int64_t>(*index) : -1;
}
'''),
        'expected': Probe('''
def probe(n, d, fallback):
    if d == 0:
        return fallback
    return n // d
''', cases((-15, -1, 0, 1, 7, 55), (-5, -1, 0, 1, 3, 5), (-11, 13)), '''
#include <tl/expected.hpp>
static int64_t probe(int64_t n,int64_t d,int64_t fallback) {
    auto computed=d ? tl::expected<int64_t,int>{n/d} : tl::expected<int64_t,int>{tl::unexpected<int>{1}};
    return computed.value_or(fallback);
}
'''),
    }


def rust_probes():
    return {
        'num-integer': Probe(GCD, cases((0, 1, 2, 6, 24, 97, 1024, 99999), (0, 1, 2, 7, 12, 1024)), '''
use num_integer::Integer;
fn probe(a:i64,b:i64)->i64 { Integer::gcd(&a,&b) }
''', crates=(('num_traits', 'rust-num/num-traits', ('std',)), ('num_integer', None, ('std',)))),
        'num-traits': Probe('''
def probe(n, power):
    result = 1
    while power > 0:
        result = result * n
        power = power - 1
    return result
''', cases((-5, -2, -1, 0, 1, 2, 7, 12), (0, 1, 2, 3, 7, 12)), '''
fn probe(n:i64,p:i64)->i64 { num_traits::pow(n,p as usize) }
''', crates=(('num_traits', None, ('std',)),)),
        'semver': Probe(TRIPLE, tuple(a+b for a,b in product(VERSIONS,repeat=2)), '''
fn probe(a:i64,b:i64,c:i64,x:i64,y:i64,z:i64)->i64 {
    semver::Version::new(a as u64,b as u64,c as u64)
        .cmp(&semver::Version::new(x as u64,y as u64,z as u64)) as i64
}
''', crates=(('semver', None, ('std',)),)),
        'log': Probe('''
def probe(n, threshold):
    if n <= threshold:
        return n
    return 0
''', cases(range(1,6),range(6)), '''
fn probe(n:i64,t:i64)->i64 {
    let level=log::Level::iter().nth(n as usize-1).unwrap();
    let filter=log::LevelFilter::iter().nth(t as usize).unwrap();
    if level <= filter { level as i64 } else { 0 }
}
''', crates=(('log', None, ('std',)),)),
        'byteorder': Probe(SIGNED32, cases((0,1,127,128,255,256,65535,65536,2**31-1,2**31,2**32-1,2**32,2**40)), '''
use byteorder::{ByteOrder, LittleEndian};
fn probe(n:i64)->i64 { LittleEndian::read_i32(&n.to_le_bytes()) as i64 }
''', crates=(('byteorder', None, ('std',)),)),
        'rust-base64': Probe('''
def probe(n, pad):
    size = (n // 3) * 4
    tail = n % 3
    if tail == 0:
        return size
    if pad != 0:
        return size + 4
    return size + tail + 1
''', cases((0,1,2,3,4,5,7,32,1023,1024,1000000000), (0,1)), '''
fn probe(n:i64,pad:i64)->i64 { base64::encoded_len(n as usize,pad!=0).unwrap() as i64 }
''', crates=(('base64', None, ('std','alloc')),)),
        'bitflags': Probe('''
def probe(flags, required):
    while required > 0:
        if required % 2 == 1 and flags % 2 == 0:
            return 0
        required = required // 2
        flags = flags // 2
    return 1
''', cases(range(8),range(8)), '''
bitflags::bitflags! {
    struct Options: u8 { const A=1; const B=2; const C=4; }
}
fn probe(n:i64,r:i64)->i64 {
    Options::from_bits(n as u8).unwrap().contains(Options::from_bits(r as u8).unwrap()) as i64
}
''', crates=(('bitflags', None, ()),)),
        'itertools': Probe('''
def probe(low, high, n):
    lower = low - n
    if lower < 0:
        lower = 0
    if high < 0:
        return lower * 128 + 127
    upper = high - n
    if upper < 0:
        upper = 0
    return lower * 128 + upper
''', tuple((a,b,n) for a,b,n in product((0,2,7),(-1,3,9),(0,1,5,13)) if b < 0 or b >= a), '''
type SizeHint = (usize, Option<usize>);
fn probe(lo:i64,hi:i64,n:i64)->i64 {
    let (lo,hi)=sub_scalar((lo as usize, (hi>=0).then_some(hi as usize)),n as usize);
    lo as i64*128+hi.unwrap_or(127) as i64
}
''', members=(('src/size_hint.rs', r'pub fn sub_scalar\b'),)),
        'memchr': Probe('''
def probe(data, length, a, b):
    i = 0
    while i < length:
        byte = data % 256
        if byte == a or byte == b:
            return i
        data = data // 256
        i = i + 1
    return -1
''', tuple((int.from_bytes(data,'little'),len(data),a,b) for data in
           (b'',b'a',b'abca',b'\0\xff\x80\x05',b'bbbbbbb',b'bcdea\x80')
           for a,b in ((97,98),(0,255),(128,65),(1,2),(97,97))), '''
fn probe(n:i64,len:i64,a:i64,b:i64)->i64 {
    memchr::memchr2(a as u8,b as u8,&n.to_le_bytes()[..len as usize]).map_or(-1,|i|i as i64)
}
''', crates=(('memchr', None, ('std','alloc')),)),
        'itoa': Probe(DIGITS, cases(DECIMALS), '''
fn probe(n:i64)->i64 { itoa::Buffer::new().format(n).len() as i64 }
''', crates=(('itoa', None, ()),)),
    }


PACKED_TEXT = '''
def byte_at(data, i):
    while i > 0:
        data = data // 256
        i = i - 1
    return data % 256
'''
JAVA_TEXT = '''
static String text(long data,long n) {
    StringBuilder s=new StringBuilder();
    for(long i=0;i<n;i++) { s.append((char)(data%256)); data/=256; }
    return s.toString();
}
'''


def text_args(data):
    return int.from_bytes(data, 'little'), len(data)


def java_probes():
    math = 'guava/src/com/google/common/math/'
    util = 'roaringbitmap/src/main/java/org/roaringbitmap/Util.java'
    compare = 'src/main/java/junit/framework/ComparisonCompactor.java'
    return {
        'commons-lang': Probe('''
def probe(data, n, fallback):
    if n == 0:
        return fallback
    sign = 1
    total = 0
    if data % 256 == 45 or data % 256 == 43:
        if data % 256 == 45:
            sign = -1
        data = data // 256
        n = n - 1
    if n == 0:
        return fallback
    while n > 0:
        digit = data % 256 - 48
        if digit < 0 or digit > 9:
            return fallback
        total = total * 10 + digit
        data = data // 256
        n = n - 1
    return total * sign
''', tuple((*text_args(s), fallback) for s,fallback in product(
            (b'',b'0',b'123',b'-99',b'+99',b' 42',b'1x',b'+',b':8',b'00',b'1234567'), (-5,42))),
             JAVA_TEXT + '''
static long probe(long a,long n,long fallback) { return toInt(text(a,n),(int)fallback); }
''', members=(('src/main/java/org/apache/commons/lang3/math/NumberUtils.java',
               r'public static int toInt\(final String str, final int defaultValue\)'),)),
        'commons-codec': Probe('''
def probe(c):
    if c >= 48 and c <= 57:
        return c - 48
    if c >= 65 and c <= 70:
        return c - 55
    if c >= 97 and c <= 102:
        return c - 87
    return -1
''', cases(tuple(range(40,112))+(0,127,160,255)), '''
static class DecoderException extends Exception {
    DecoderException(String message,Object... arguments) { super(String.format(message,arguments)); }
}
static long probe(long n) {
    try { return toDigit((char)n,0); }
    catch (DecoderException error) { return -1; }
}
''', members=(('src/main/java/org/apache/commons/codec/binary/Hex.java', r'protected static int toDigit\('),)),
        'guava': Probe(GCD, cases((0,1,2,7,11,1024,2147483647),(0,1,3,7,96,1024,2147483647)), '''
static int min(int a,int b) { return Math.min(a,b); }
static long probe(long a,long b) { return gcd((int)a,(int)b); }
''', members=((math+'IntMath.java',r'public static int gcd\('),
             (math+'MathPreconditions.java',r'static int checkNonNegative\('))),
        'gson': Probe(SIGNED32, cases(DECIMALS+(-2147483649,2147483648,-4294967297,-4294967296)), '''
String value;
java.math.BigDecimal asBigDecimal() { return new java.math.BigDecimal(value); }
static long probe(long n) {
    Main instance=new Main();
    instance.value=Long.toString(n);
    return instance.intValue();
}
''', members=(('gson/src/main/java/com/google/gson/internal/LazilyParsedNumber.java',r'public int intValue\('),)),
        'jsoup': Probe('''
def probe(n):
    if n == 32 or n == 9 or n == 10 or n == 12 or n == 13:
        return 3
    if n == 160:
        return 2
    return 0
''', cases(tuple(range(40))+(65,127,160,0x2000,0x2028,0xFEFF)), '''
static long probe(long c) { return (isWhitespace((int)c)?1:0)+(isActuallyWhitespace((int)c)?2:0); }
''', members=(('src/main/java/org/jsoup/internal/StringUtil.java',r'public static boolean isWhitespace\('),
             ('src/main/java/org/jsoup/internal/StringUtil.java',r'public static boolean isActuallyWhitespace\('))),
        'jackson-core': Probe('''
def probe(n):
    return n // 1000
''', cases((0,1,999,1000,1001,1999,9999,10000,999999,1000000,123456789,999999999)), '''
static long probe(long n) { return divBy1000((int)n); }
''', members=(('src/main/java/tools/jackson/core/io/NumberOutput.java',r'public static int divBy1000\('),)),
        'RoaringBitmap': Probe('''
def probe(n):
    word = n % 4294967296
    if word < 0:
        word = word + 4294967296
    return (word // 65536) * 100000 + word % 65536
''', cases(DECIMALS+(65535,65536,65537,2147483648)), '''
static long probe(long n) { return highbits((int)n)*100000L+lowbits((int)n); }
''', members=((util,r'protected static char highbits\(int '),(util,r'protected static char lowbits\(int '))),
        'JCTools': Probe('''
def probe(n, alignment):
    power = 1
    while power < n:
        power = power * 2
    aligned = ((n + alignment - 1) // alignment) * alignment
    return power * 2147483648 + aligned
''', cases((1,2,3,4,5,63,64,65,1023,65537,1073741824), (1,2,8,64,1024)), '''
static final int MAX_POW2 = 1 << 30;
static long probe(long n,long a) { return roundToPowerOfTwo((int)n)*2147483648L+align(n,(int)a); }
''', members=(('jctools-core/src/main/java/org/jctools/util/Pow2.java',r'public static int roundToPowerOfTwo\('),
             ('jctools-core/src/main/java/org/jctools/util/Pow2.java',r'public static long align\('),
             ('jctools-core/src/main/java/org/jctools/util/Pow2.java',r'public static boolean isPowerOfTwo\('))),
        'JOML': Probe('''
def probe(x, y):
    return x * x + y * y
''', cases((-2147483647,-65536,-8,-1,0,1,7,65536,2147483647), (-30,-1,0,32,2147483647)), '''
static long probe(long x,long y) { return lengthSquared((int)x,(int)y); }
''', members=(('src/main/java/org/joml/Vector2i.java',r'public static long lengthSquared\(int x, int y\)'),)),
        'junit4': Probe(PACKED_TEXT + '''
def probe(a, length, b, length_b):
    prefix = 0
    run = 1
    while prefix < length and prefix < length_b and run == 1:
        if byte_at(a, prefix) == byte_at(b, prefix):
            prefix = prefix + 1
        else:
            run = 0
    a_end = length - 1
    b_end = length_b - 1
    suffix = 1
    run = 1
    while a_end >= prefix and b_end >= prefix and run == 1:
        if byte_at(a, a_end) == byte_at(b, b_end):
            suffix = suffix + 1
            a_end = a_end - 1
            b_end = b_end - 1
        else:
            run = 0
    return prefix * 100 + suffix
''', tuple((*text_args(a), *text_args(b)) for a,b in product(
            (b'',b'a',b'ab',b'abc',b'axc',b'az',b'xyzabc',b'abcdef'), repeat=2)), JAVA_TEXT + '''
String fExpected, fActual;
int fPrefix, fSuffix;
static long probe(long a,long na,long b,long nb) {
    Main m=new Main();
    m.fExpected=text(a,na); m.fActual=text(b,nb);
    m.findCommonPrefix(); m.findCommonSuffix();
    return m.fPrefix*100L+m.fSuffix;
}
''', members=((compare,r'private void findCommonPrefix\('),(compare,r'private void findCommonSuffix\('))),
    }


def csharp_probes():
    pad = 'MoreLinq/Pad.cs'
    arity = 'src/System.CommandLine/ArgumentArity.cs'
    color = 'src/Colourful/Spaces/RGB/RGBColor.cs'
    bits = 'Src/Enums.NET/Numerics/Number.cs'
    size = 'src/Humanizer/Bytes/ByteSize.cs'
    return {
        'Newtonsoft.Json': Probe(DIGITS, cases(tuple(n for n in DECIMALS if n >= 0) +
            (10**10-1,10**10,10**15-1,10**15,10**18-1)), '''
static long probe(long n) => IntLength((ulong)n);
''', members=(('Src/Newtonsoft.Json/Utilities/MathUtils.cs',r'public static int IntLength\(ulong'),)),
        'mathnet-numerics': Probe('''
def probe(n, d):
    return ((n % d) + d) % d
''', cases((-109,-12,-5,-1,0,1,5,12,109),(-11,-5,-1,1,4,11)), '''
static long probe(long a,long b) => Modulus(a,b);
''', members=(('src/Numerics/Euclid.cs',r'public static long Modulus\(long'),)),
        'MoreLINQ': Probe('''
def probe(n, width, fill):
    output = 1
    i = 0
    while i < n:
        output = output * 128 + i
        i = i + 1
    while i < width:
        output = output * 128 + fill
        i = i + 1
    return output
''', cases((0,1,3,5,7),(0,1,4,7),(0,9,127)), '''
static long probe(long n,long width,long fill) {
    long result=1;
    foreach (var value in PadImpl(Enumerable.Range(0,(int)n),(int)width,(int)fill,null))
        result=result*128+value;
    return result;
}
''', members=((pad,r'static IEnumerable<T> PadImpl<T>\('),)),
        'nodatime': Probe('''
def probe(ticks):
    days = ticks // 864000000000
    rest = ticks % 864000000000
    if rest < 0:
        days = days - 1
        rest = rest + 864000000000
    return days * 1000000000000 + rest
''', cases((-1000000000000000,-1728000000001,-864000000001,-864000000000,-863999999999,-1,
            0,1,863999999999,864000000000,864000000001,1000000000000000)), '''
const long TicksPerDay=864000000000L;
static long probe(long t) {
    var d=TicksToDaysAndTickOfDay(t,out long rest);
    return d*1000000000000L+rest;
}
''', members=(('src/NodaTime/Utility/TickArithmetic.cs',r'internal static int TicksToDaysAndTickOfDay\('),)),
        'Humanizer': Probe('''
def probe(eighths, from_bits):
    if from_bits != 0:
        return eighths
    result = eighths // 8
    if eighths % 8 > 0:
        result = result + 1
    return result
''', cases((-65,-64,-63,-17,-9,-8,-7,-1,0,1,7,8,9,63,64,65,8193),(0,1)), '''
struct ByteSize(double byteSize) {
    /* pinned members */
}
static long probe(long n,long fromBits) {
    var value=fromBits!=0 ? ByteSize.FromBits(n) : new ByteSize(n/64d);
    return value.Bits;
}
''', members=((size,r'public const long BitsInByte\b'),(size,r'public long Bits(?=\s*\{)'),
             (size,r'public static ByteSize FromBits\('))),
        'serilog': Probe('''
def probe(event_level, minimum):
    if event_level >= minimum:
        return event_level + 1
    return 0
''', cases(range(6),range(6)), '''
static long probe(long e,long minimum) {
    var level=(LogEventLevel)e;
    return level >= (LogEventLevel)minimum ? (long)level+1 : 0;
}
''', members=(('src/Serilog/Events/LogEventLevel.cs',r'public enum LogEventLevel\b'),)),
        'command-line-api': Probe('''
def probe(low, high):
    if low < 0 or high < low or high > 100000:
        return -1
    return low * 131072 + high
''', cases((-1,0,1,100,100000),(-1,0,1,100,100000,100001)), '''
readonly struct ArgumentArity {
    /* pinned members */
}
static long probe(long lo,long hi) {
    try {
        var value=new ArgumentArity((int)lo,(int)hi);
        return value.MinimumNumberOfValues*131072L+value.MaximumNumberOfValues;
    } catch(ArgumentException) { return -1; }
}
''', members=((arity,r'private const int MaximumArity\b'),
             (arity,r'public ArgumentArity\('),
             (arity,r'public int MinimumNumberOfValues\b'),
             (arity,r'public int MaximumNumberOfValues\b'),
             (arity,r'internal bool IsNonDefault\b'))),
        'Enums.NET': Probe('''
def probe(n):
    total = 0
    while n > 0:
        total = total + n % 2
        n = n // 2
    return total
''', cases((0,1,2,3,7,255,256,0x12345678,2**31,2**40,2**62,2**63-1)), '''
static long probe(long n) => BitCount(n);
''', members=((bits,r'public static int BitCount\(long'),)),
        'BenchmarkDotNet': Probe(CLAMP+'''
def probe(n, low, high):
    return clamp(n, low, high)
''', tuple((n,lo,hi) for n,(lo,hi) in product(
            (-99,-11,-1,0,1,11,99),((-10,10),(0,0),(0,20),(4,-4)))), '''
static int Min(int a,int b)=>Math.Min(a,b);
static int Max(int a,int b)=>Math.Max(a,b);
static long probe(long n,long lo,long hi) => Clamp((int)n,(int)lo,(int)hi);
''', members=(('src/BenchmarkDotNet/Mathematics/MathHelper.cs',r'public static int Clamp\('),)),
        'Colourful': Probe('''
def probe(r, g, b, x, y, z):
    if r == x and g == y and b == z:
        return 1
    return 0
''', tuple(a+b for a,b in product(((0,0,0),(1,2,3),(1,2,4),(1,5,3),(2,2,3),(255,255,255)),repeat=2)), '''
readonly struct RGBColor {
    /* pinned members */
}
static long probe(long r,long g,long b,long x,long y,long z) {
    return new RGBColor(r,g,b).Equals(new RGBColor(x,y,z)) ? 1 : 0;
}
''', members=((color,r'public RGBColor\(in double r, in double g, in double b\)'),
             (color,r'public readonly double R\b'),(color,r'public readonly double G\b'),
             (color,r'public readonly double B\b'),(color,r'public bool Equals\(RGBColor other\)'))),
    }


def probes():
    return {**cpp_probes(), **java_probes(), **rust_probes(), **csharp_probes()}

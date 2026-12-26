"""Consolidated framework extension operations and emitters (folded from legacy round modules)."""
from universal_migrator.frameworks.extended import EXTRA as _EXTRA5
from universal_migrator.frameworks.extended import Operation, cs, java, native, rust
from universal_migrator.frameworks.versions import PYTHON_WEB_DEPS, VERSIONS
from universal_migrator.legacy.frontend import Unsupported

# --- Round 6 operations ---
EXTRA6 = {
 'json_decode_i32_vector': Operation({
    'flask':'flask.json.loads(text)', 'json-c':'json_tokener_parse(text)',
    'nlohmann':'nlohmann::json::parse(text)', 'jackson':'new ObjectMapper().readValue(text, int[].class)',
    'serde':'serde_json::from_str::<Vec<i32>>(text).unwrap()', 'newtonsoft':'JsonConvert.DeserializeObject<int[]>(text)',
 }, ('json_i32_text',), 'Decode a JSON array of at most 100000 signed int32 values, at most 1000000 ASCII bytes. Standard JSON whitespace; no negative zero, floats, nulls, strings, booleans or nested values.',
 ('Canonical library configuration; valid JSON in stated domain. Native json-c/nlohmann source result is interpreted as an integer sequence, with caller-owned lifetime; C input is valid NUL-terminated text without embedded NUL. Errors outside domain are not equivalent.',)),
 **{name+'_i32': Operation({'numpy':f'numpy.{name}(values)', 'pandas':f'values.{name}()', 'eigen':f'values.{name}Coeff()'}, ('nonempty_i32_vector',), f'Exact {name} of a nonempty dense int32 vector of length 1..1000000, without missing values.') for name in ('min','max')},
 'adler32': Operation({'zlib':'adler32(1, values, length)', 'guava':'Hashing.adler32().hashBytes(values).padToLong()'}, ('bytes',), 'Adler-32 unsigned numeric checksum of 0..1000000 bytes, initial value 1.', ('Source memory is valid and length is exact; for empty zlib input use a valid non-null pointer.',)),
 'base64_encode': Operation({'openssl':'EVP_EncodeBlock(out, values, length)', 'guava':'BaseEncoding.base64().encode(values)', 'qt':'values.toBase64()'}, ('bytes',), 'RFC 4648 standard padded Base64 ASCII encoding of 0..1000000 bytes, no line wrapping.', ('OpenSSL source result is the bytes written to out excluding NUL, not the returned length; caller owns sufficient storage. Qt uses default encoding options.',)),
 'sql_delete_key': Operation({'sqlite':'sqlite3_prepare_v2(db, "DELETE FROM items WHERE item_key = ?1", -1, &statement, NULL)', 'dapper':'connection.Execute("DELETE FROM items WHERE item_key = @key", new { key })'}, ('i32_delete_key',), 'Delete matching rows in an autocommit database and return the number directly deleted (0..INT32_MAX).', ('Equivalent logical dataset and table items(item_key INTEGER NOT NULL) with at most INT32_MAX rows; Dapper uses a SQLite provider with the same direct changes semantics; no triggers, cascades, concurrent operations, filters, transaction or provider-specific side effects. SQLite source statement is freshly prepared DELETE FROM items WHERE item_key = ?1 with key bound; observable result is direct changes count, not step status.',)),
 'assert_i32_not_equal': Operation({'junit':'Assertions.assertNotEquals(expected, actual)', 'xunit':'Assert.NotEqual(expected, actual)'}, ('i32_pair',), 'Pass iff signed int32 inputs differ; failure message, class and stack trace outside contract.'),
}

# A narrow lexical gate prevents coercion of JSON booleans, floats, comments,
# noncanonical numbers and strings by permissive libraries. Parsing itself is
# performed by the selected third-party framework.
NUMBER = r'(?:0|-?[1-9][0-9]{0,9})'

def decode(f):
    if f=='flask':
        return {'migration.py':f'''import re
import flask.json
_NUMBER = re.compile({NUMBER!r})
def migrate(text):
    if type(text) is not str or len(text)>1000000:
        raise ValueError("outside migration domain")
    body=text.strip(" \\t\\r\\n")
    if not (body.startswith("[") and body.endswith("]")):
        raise ValueError("outside migration domain")
    body=body[1:-1].strip(" \\t\\r\\n")
    if body:
        parts=body.split(",")
        if len(parts)>100000 or any(not _NUMBER.fullmatch(part.strip(" \\t\\r\\n")) for part in parts):
            raise ValueError("outside migration domain")
    result=flask.json.loads(text)
    if len(result)>100000 or any(type(x) is not int or not -(2**31)<=x<2**31 for x in result):
        raise ValueError("outside migration domain")
    return result
''','requirements.txt':PYTHON_WEB_DEPS['flask']+'\n'}
    if f=='json-c':
        return native(r'''#include <json-c/json.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
static void ws(const char **p) { while (**p && strchr(" \t\r\n", **p)) ++*p; }
static int grammar(const char *p) {
    ws(&p); if (*p++!='[') return 0; ws(&p);
    size_t count=0;
    if (*p!=']') for (;;) {
        if (++count>100000) return 0;
        const char *start=p;
        if (*p=='0') ++p;
        else { if (*p=='-') ++p; if (*p<'1'||*p>'9') return 0;
            do { ++p; } while (*p>='0'&&*p<='9'); }
        if (p-start>11) return 0;
        ws(&p); if (*p!=',') break; ++p; ws(&p);
    }
    if (*p++!=']') return 0;
    ws(&p); return *p==0;
}
/* Returns 0 on success; caller frees *out. Outputs unchanged on failure. */
int migrate(const char *text, int32_t **out, size_t *count) {
    if (!text||!out||!count||strlen(text)>1000000||!grammar(text)) return -1;
    struct json_object *obj=json_tokener_parse(text);
    if (!obj) return -1;
    int rc=-1; int32_t *v=NULL;
    if (!json_object_is_type(obj,json_type_array)) goto done;
    size_t n=json_object_array_length(obj);
    if (n>100000) goto done;
    v=malloc((n?n:1)*sizeof(*v)); if (!v) goto done;
    for (size_t i=0;i<n;++i) {
        struct json_object *x=json_object_array_get_idx(obj,i);
        if (!x||!json_object_is_type(x,json_type_int)) goto done;
        int64_t k=json_object_get_int64(x);
        if (k<INT32_MIN||k>INT32_MAX) goto done;
        v[i]=(int32_t)k;
    }
    *out=v; *count=n; v=NULL; rc=0;
done: free(v); json_object_put(obj); return rc;
}
''','C','find_package(PkgConfig REQUIRED)\npkg_check_modules(JSONC REQUIRED IMPORTED_TARGET json-c)','PkgConfig::JSONC')
    if f=='nlohmann':
        return native('''#include <nlohmann/json.hpp>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>
static bool ws(char c) { return c==' '||c=='\\t'||c=='\\r'||c=='\\n'; }
static bool valid(const std::string& s) {
    size_t i=0, count=0;
    auto skip=[&](){while(i<s.size()&&ws(s[i])) ++i;};
    skip(); if(i==s.size()||s[i++]!='[') return false; skip();
    if(i<s.size()&&s[i]!=']') for(;;) {
        if(++count>100000) return false;
        size_t start=i;
        if(i<s.size()&&s[i]=='0') ++i;
        else {
            if(i<s.size()&&s[i]=='-') ++i;
            if(i==s.size()||s[i]<'1'||s[i]>'9') return false;
            do {++i;} while(i<s.size()&&s[i]>='0'&&s[i]<='9');
        }
        if(i-start>11) return false;
        skip(); if(i==s.size()||s[i]!=',') break; ++i; skip();
    }
    if(i==s.size()||s[i++]!=']') return false;
    skip(); return i==s.size();
}
std::vector<int32_t> migrate(const std::string& text) {
    if(text.size()>1000000||!valid(text)) throw std::invalid_argument("outside migration domain");
    auto a=nlohmann::json::parse(text);
    if(!a.is_array()||a.size()>100000) throw std::invalid_argument("outside migration domain");
    std::vector<int32_t> out; out.reserve(a.size());
    for(const auto& x:a) {
        if(!x.is_number_integer()) throw std::invalid_argument("outside migration domain");
        if(x.is_number_unsigned() && x.get<uint64_t>()>INT32_MAX) throw std::invalid_argument("outside migration domain");
        auto v=x.get<int64_t>(); if(v<INT32_MIN||v>INT32_MAX) throw std::invalid_argument("outside migration domain");
        out.push_back(static_cast<int32_t>(v));
    } return out;
}
''','CXX','find_package(nlohmann_json 3.11 REQUIRED)','nlohmann_json::nlohmann_json')
    if f=='jackson':
        return java('''import com.fasterxml.jackson.databind.*;
public final class Migration {
 static boolean ws(char c) { return c==' '||c=='\\t'||c=='\\r'||c=='\\n'; }
 static String trim(String s) { int a=0,b=s.length(); while(a<b&&ws(s.charAt(a))) a++; while(b>a&&ws(s.charAt(b-1))) b--; return s.substring(a,b); }
 static boolean valid(String text) {
    String s=trim(text); if(!s.startsWith("[")||!s.endsWith("]")) return false;
    s=trim(s.substring(1,s.length()-1)); if(s.isEmpty()) return true;
    String[] parts=s.split(",",-1); if(parts.length>100000) return false;
    for(String p:parts) { p=trim(p); if(p.length()>11 || !p.matches("0|-?[1-9][0-9]{0,9}")) return false; }
    return true;
 }
 public static int[] migrate(String text) throws java.io.IOException {
    if(text==null || text.length()>1000000 || !valid(text)) throw new IllegalArgumentException();
    JsonNode a=new ObjectMapper().enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS).readTree(text);
    if(a==null || !a.isArray() || a.size()>100000) throw new IllegalArgumentException();
    int[] out=new int[a.size()];
    for(int i=0;i<out.length;i++) { JsonNode x=a.get(i); if(!x.isIntegralNumber()||!x.canConvertToInt()) throw new IllegalArgumentException(); out[i]=x.intValue(); }
    return out;
 }
}
''','com.fasterxml.jackson.core','jackson-databind',VERSIONS['jackson'])
    if f=='serde':
        return rust('''fn valid(text: &str) -> bool {
 let ws=|c: char| matches!(c, ' '|'\\t'|'\\r'|'\\n');
 let s=text.trim_matches(ws);
 let Some(body)=s.strip_prefix('[').and_then(|s| s.strip_suffix(']')) else {return false};
 let body=body.trim_matches(ws); if body.is_empty() { return true; }
 for (i,p) in body.split(',').enumerate() {
    if i>=100000 {return false;}
    let p=p.trim_matches(ws); if p=="0" {continue;}
    let d=p.strip_prefix('-').unwrap_or(p).as_bytes();
    if d.is_empty()||d.len()>10||!(b'1'..=b'9').contains(&d[0])||!d.iter().all(|b| b.is_ascii_digit()) {return false;}
 }
 true
}
pub fn migrate(text: &str) -> Result<Vec<i32>, &'static str> {
 if text.len()>1000000 || !valid(text) { return Err("outside migration domain"); }
 let v: Vec<i32> = serde_json::from_str(text).map_err(|_| "invalid JSON integer array")?;
 if v.len()>100000 { return Err("outside migration domain"); } Ok(v)
}
''',f'serde_json="{VERSIONS["serde_json"]}"')
    if f=='newtonsoft':
        return cs('''using System;
using Newtonsoft.Json.Linq;
public static class Migration {
 static string Trim(string s) => s.Trim(' ','\\t','\\r','\\n');
 static bool Valid(string text) {
    string s=Trim(text); if(!s.StartsWith("[",StringComparison.Ordinal)||!s.EndsWith("]",StringComparison.Ordinal)) return false;
    s=Trim(s.Substring(1,s.Length-2)); if(s.Length==0) return true;
    var parts=s.Split(','); if(parts.Length>100000) return false;
    foreach(var part in parts) { var p=Trim(part); if(p=="0") continue;
        if(p.StartsWith("-",StringComparison.Ordinal)) p=p.Substring(1);
        if(p.Length==0||p.Length>10||p[0]<'1'||p[0]>'9') return false;
        foreach(char c in p) if(c<'0'||c>'9') return false;
    } return true;
 }
 public static int[] Migrate(string text) {
    if(text==null || text.Length>1000000 || !Valid(text)) throw new ArgumentException();
    var a=JArray.Parse(text); if(a.Count>100000) throw new ArgumentException();
    var result=new int[a.Count];
    for(int i=0;i<a.Count;i++) { if(a[i].Type!=JTokenType.Integer) throw new ArgumentException(); result[i]=(int)a[i]; }
    return result;
 }
}
''',('Newtonsoft.Json',VERSIONS['newtonsoft_json']))
    raise Unsupported('JSON decode target unavailable')

def reduction(f, op):
    if f in ('numpy','pandas'):
        check="type(values) is not numpy.ndarray or values.ndim != 1" if f=='numpy' else 'type(values) is not pandas.Series'
        expr=f'numpy.{op}(values)' if f=='numpy' else f'values.{op}()'
        return {'migration.py':f'''import numpy
{'import pandas' if f=='pandas' else ''}
def migrate(values):
    if {check} or values.dtype != numpy.dtype('int32') or not 1 <= len(values) <= 1000000:
        raise ValueError("outside migration domain")
    return int({expr})
''','requirements.txt':'numpy==2.3.5\n'+('pandas==2.2.3\n' if f=='pandas' else '')}
    if f=='eigen':
        return native(f'''#include <Eigen/Core>
#include <cstdint>
#include <stdexcept>
std::int32_t migrate(const Eigen::Matrix<std::int32_t,Eigen::Dynamic,1>& values) {{
 if(values.size()<1||values.size()>1000000) throw std::invalid_argument("outside migration domain");
 return values.{op}Coeff();
}}
''','CXX','find_package(Eigen3 3.3 REQUIRED NO_MODULE)','Eigen3::Eigen')
    raise Unsupported('reduction target unavailable')

def adler(f):
    if f=='zlib':
        return native('''#include <zlib.h>
#include <stdint.h>
#include <stddef.h>
int migrate(const unsigned char *values,size_t length,uint32_t *out) {
    if (!out || length>1000000 || (!values && length)) return -1;
    const unsigned char dummy=0;
    *out=(uint32_t)adler32(1,values?values:&dummy,(uInt)length); return 0;
}
''','C','find_package(ZLIB REQUIRED)','ZLIB::ZLIB')
    if f=='guava':
        return java('''import com.google.common.hash.Hashing;
public final class Migration {
 public static long migrate(byte[] values) {
    if(values==null || values.length>1000000) throw new IllegalArgumentException();
    return Hashing.adler32().hashBytes(values).padToLong();
 }
}
''','com.google.guava','guava',VERSIONS['guava'])
    raise Unsupported('Adler target unavailable')

def base64(f):
    if f=='openssl':
        return native('''#include <openssl/evp.h>
#include <stdlib.h>
#include <stddef.h>
/* Owned NUL-terminated output; caller frees it. */
char *migrate(const unsigned char *values,size_t length) {
    if(length>1000000 || (!values && length)) return NULL;
    size_t n=4*((length+2)/3); unsigned char *out=malloc(n+1);
    if(!out) return NULL;
    const unsigned char dummy=0;
    int rc=EVP_EncodeBlock(out,values?values:&dummy,(int)length);
    if(rc<0 || (size_t)rc!=n) { free(out); return NULL; }
    return (char*)out;
}
''','C','find_package(OpenSSL REQUIRED)','OpenSSL::Crypto')
    if f=='guava':
        return java('''import com.google.common.io.BaseEncoding;
public final class Migration {
 public static String migrate(byte[] values) {
    if(values==null || values.length>1000000) throw new IllegalArgumentException();
    return BaseEncoding.base64().encode(values);
 }
}
''','com.google.guava','guava',VERSIONS['guava'])
    if f=='qt':
        return native('''#include <QByteArray>
#include <stdexcept>
QByteArray migrate(const QByteArray& values) {
    if(values.size()>1000000) throw std::invalid_argument("outside migration domain");
    return values.toBase64();
}
''','CXX','find_package(Qt6 REQUIRED COMPONENTS Core)','Qt6::Core')
    raise Unsupported('Base64 target unavailable')

SQL_MUTATIONS = {
    'delete': ('DELETE FROM items WHERE item_key = ?1', 'DELETE FROM items WHERE item_key = @key'),
    'insert': ('INSERT INTO items(item_key) VALUES (?1)', 'INSERT INTO items(item_key) VALUES (@key)'),
    'update': ('UPDATE items SET item_key = ?2 WHERE item_key = ?1', 'UPDATE items SET item_key = @replacement WHERE item_key = @key'),
}

def sql_mutation(f, op):
    sql, dapper = SQL_MUTATIONS[op]
    extra_arg = ',int32_t replacement' if op=='update' else ''
    extra_bind = 'if(rc==SQLITE_OK) rc=sqlite3_bind_int(stmt,2,replacement);' if op=='update' else ''
    if f=='sqlite':
        return native(f'''#include <sqlite3.h>
#include <stdint.h>
#include <stddef.h>
/* Caller owns open connection; no concurrent use. Output unchanged on failure. */
int migrate(sqlite3 *db,int32_t key{extra_arg},int32_t *out) {{
    if(!db || !out || !sqlite3_get_autocommit(db)) return SQLITE_MISUSE;
    sqlite3_stmt *stmt=NULL;
    int rc=sqlite3_prepare_v2(db,"{sql}",-1,&stmt,NULL);
    if(rc!=SQLITE_OK) {{ sqlite3_finalize(stmt); return rc; }}
    rc=sqlite3_bind_int(stmt,1,key);
    {extra_bind}
    if(rc==SQLITE_OK) rc=sqlite3_step(stmt);
    int fin=sqlite3_finalize(stmt);
    if(rc!=SQLITE_DONE) return rc;
    if(fin!=SQLITE_OK) return fin;
    sqlite3_int64 n=sqlite3_changes64(db);
    if(n<0 || n>INT32_MAX) return SQLITE_RANGE;
    *out=(int32_t)n; return SQLITE_OK;
}}
''','C','find_package(SQLite3 3.37 REQUIRED)','SQLite::SQLite3')
    if f=='dapper':
        arg=',int replacement' if op=='update' else ''
        bindings='key,replacement' if op=='update' else 'key'
        return cs(f'''using System.Data;
using Dapper;
public static class Migration {{
 public static int Migrate(IDbConnection connection,int key{arg}) {{
    if(connection==null || connection.State!=ConnectionState.Open) throw new System.ArgumentException();
    return connection.Execute("{dapper}",new {{{bindings}}});
 }}
}}
''',('Dapper',VERSIONS['dapper']))
    raise Unsupported('SQL mutation target unavailable')

for _op in ('insert','update'):
    _native, _dapper = SQL_MUTATIONS[_op]
    _params = 'key, replacement' if _op=='update' else 'key'
    EXTRA6['sql_'+_op+'_key'] = Operation(
        {'sqlite':f'sqlite3_prepare_v2(db, "{_native}", -1, &statement, NULL)', 'dapper':f'connection.Execute("{_dapper}", new {{ {_params} }})'},
        ('i32_'+_op+'_key',),
        'Insert one row and return 1.' if _op=='insert' else 'Replace all matching int32 item_key values with replacement and return the number matched, including equal-value replacements.',
        ('Autocommit SQLite-compatible database; equivalent items(item_key INTEGER NOT NULL) dataset with at most INT32_MAX rows before and after mutation. No constraints beyond NOT NULL, triggers, cascades, concurrent use, pending transactions, filters or provider-specific side effects.',
         f'SQLite source statement is freshly prepared {_native}, with parameter bindings {_params}; observable result is direct changes count, not step status. Dapper connection uses a SQLite provider with the same direct changes semantics. Successful calls only.'),
    )

def not_equal(f):
    if f=='junit':
        return java('''import org.junit.jupiter.api.Assertions;
public final class Migration {
 public static void migrate(int expected,int actual) { Assertions.assertNotEquals(expected,actual); }
}
''','org.junit.jupiter','junit-jupiter',VERSIONS['junit'])
    if f=='xunit':
        return cs('''using Xunit;
public static class Migration {
 public static void Migrate(int expected,int actual) { Assert.NotEqual(expected,actual); }
}
''',('xunit.assert',VERSIONS['xunit']))
    raise Unsupported('assert target unavailable')

EMITTERS6={'json_decode_i32_vector':decode,'min_i32':lambda f:reduction(f,'min'),'max_i32':lambda f:reduction(f,'max'),'adler32':adler,'base64_encode':base64,'sql_delete_key':lambda f:sql_mutation(f,'delete'),'sql_insert_key':lambda f:sql_mutation(f,'insert'),'sql_update_key':lambda f:sql_mutation(f,'update'),'assert_i32_not_equal':not_equal}

# --- Round 7 operations ---
EXTRA7 = {
 'dot_i32_bounded': Operation({'numpy':'numpy.dot(left.astype(numpy.int64), right.astype(numpy.int64))','pandas':'left.astype("int64").dot(right.astype("int64"))','eigen':'left.cast<std::int64_t>().dot(right.cast<std::int64_t>())'}, ('bounded_i32_vector_pair',), 'Exact int64 dot product of equal-length dense int32 vectors, length 0..1000000, each element in [-1000000,1000000].', ('pandas indices are identical default RangeIndex objects; no missing values. Every partial sum fits int64.',)),
 'sort_i32_copy': Operation({'numpy':'numpy.sort(values)','pandas':'values.sort_values(ignore_index=True)','eigen':'std::sort(values.data(), values.data() + values.size())'}, ('i32_sort_vector',), 'Ascending dense int32 sequence of length 0..1000000; duplicates preserved and original caller vector unchanged.', ('Eigen source values is a private mutable copy with no aliases; observable result is that copy, not void return. pandas indices and container metadata are not observed; no missing values.',)),
 'sql_insert_batch': Operation({'sqlite':'sqlite3_prepare_v2(db, "INSERT INTO items(item_key) SELECT value FROM json_each(?1) ORDER BY key", -1, &statement, NULL)','dapper':'connection.Execute("INSERT INTO items(item_key) SELECT value FROM json_each(@json) ORDER BY key", new { json })'}, ('i32_atomic_insert_vector',), 'Insert 0..100000 signed int32 keys in order atomically; return inserted row count. On uniqueness or CHECK constraint failure, no inserted rows remain.', ('Open autocommit SQLite connection exclusively owned for operation; SQLite JSON support for source/Dapper. Table items(item_key INTEGER NOT NULL) may have UNIQUE or CHECK constraints with default ABORT policy. No triggers, foreign keys, concurrent use, custom SQL functions or external effects.', 'SQLite source statement is INSERT INTO items(item_key) SELECT value FROM json_each(?1) ORDER BY key with canonical JSON integer array bound; observable result is direct changes count, not step status. Dapper json binding is same array; target accepts typed int32 vector. Native failure types and storage failures outside contract.',)),
 'base64_decode_canonical': Operation({'openssl':'EVP_DecodeBlock(out, text, length)','guava':'BaseEncoding.base64().decode(text)','qt':'QByteArray::fromBase64(text)'}, ('canonical_base64',), 'Decode canonical RFC 4648 standard padded Base64 ASCII, at most 1000000 encoded bytes, into exact binary bytes; empty input permitted.', ('Canonical source spelling including zero unused pad bits; no whitespace or URL-safe alphabet. OpenSSL observable output length excludes padding bytes; buffer valid and sufficiently large. Invalid input rejection is target domain enforcement, not source error equivalence.',)),
}

def numerical(f,op):
    dot=op=='dot_i32_bounded'
    if f in ('numpy','pandas'):
        pd=f=='pandas'
        guard=("type(v) is pandas.Series and v.dtype == numpy.dtype('int32') and len(v)<=1000000" if pd else "type(v) is numpy.ndarray and v.ndim==1 and v.dtype==numpy.dtype('int32') and len(v)<=1000000")
        if pd and dot: guard+=' and isinstance(v.index,pandas.RangeIndex) and v.index.equals(pandas.RangeIndex(len(v)))'
        code=f'def valid(v):\n    return {guard}\n'
        if dot:
            code+='''def migrate(left,right):
    if not valid(left) or not valid(right) or len(left)!=len(right):
        raise ValueError("outside migration domain")
    if any(bool(((v < -1000000) | (v > 1000000)).any()) for v in (left,right)):
        raise ValueError("outside migration domain")
    return int('''+EXTRA7[op].apis[f]+')\n'
        else: code+='def migrate(values):\n    if not valid(values): raise ValueError("outside migration domain")\n    return '+EXTRA7[op].apis[f]+'\n'
        return {'migration.py':'import numpy\n'+('import pandas\n' if pd else '')+code,'requirements.txt':f'numpy=={VERSIONS["numpy"]}\n'+(f'pandas=={VERSIONS["pandas"]}\n' if pd else '')}
    if f=='eigen':
        code='''#include <Eigen/Core>
#include <algorithm>
#include <cstdint>
#include <stdexcept>
using Vector = Eigen::Matrix<std::int32_t,Eigen::Dynamic,1>;
'''
        if dot: code+='''std::int64_t migrate(const Vector& left,const Vector& right) {
    if(left.size()!=right.size() || left.size()>1000000 ||
       (left.array() < -1000000).any() || (left.array() > 1000000).any() ||
       (right.array() < -1000000).any() || (right.array() > 1000000).any())
        throw std::invalid_argument("outside migration domain");
    if(left.size()==0) return 0;
    return left.cast<std::int64_t>().dot(right.cast<std::int64_t>());
}
'''
        else: code+='''Vector migrate(const Vector& values) {
    if(values.size()>1000000) throw std::invalid_argument("outside migration domain");
    Vector result=values;
    if(result.size()>1) std::sort(result.data(),result.data()+result.size());
    return result;
}
'''
        return native(code,'CXX','find_package(Eigen3 3.3 REQUIRED NO_MODULE)','Eigen3::Eigen')
    raise Unsupported('numerical target unavailable')

def insert_batch(f):
    if f=='sqlite':
        return native('''#include <sqlite3.h>
#include <stdint.h>
#include <stddef.h>
/* Caller owns connection. Output unchanged on failure. */
int migrate(sqlite3 *db,const int32_t *values,size_t n,int32_t *out) {
    if(!db || !out || (!values && n) || n>100000 || !sqlite3_get_autocommit(db)) return SQLITE_MISUSE;
    int rc=sqlite3_exec(db,"BEGIN",NULL,NULL,NULL);
    if(rc!=SQLITE_OK) return rc;
    sqlite3_stmt *stmt=NULL;
    rc=sqlite3_prepare_v2(db,"INSERT INTO items(item_key) VALUES (?1)",-1,&stmt,NULL);
    for(size_t i=0;rc==SQLITE_OK && i<n;++i) {
        rc=sqlite3_bind_int(stmt,1,values[i]);
        if(rc==SQLITE_OK) {
            rc=sqlite3_step(stmt);
            if(rc==SQLITE_DONE) rc=sqlite3_reset(stmt);
        }
    }
    int fin=sqlite3_finalize(stmt);
    if(rc==SQLITE_OK) rc=fin;
    if(rc==SQLITE_OK) rc=sqlite3_exec(db,"COMMIT",NULL,NULL,NULL);
    if(rc!=SQLITE_OK) {
        if(!sqlite3_get_autocommit(db)) {
            int rollback=sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
            if(rollback!=SQLITE_OK) return rollback;
        }
        return rc;
    }
    *out=(int32_t)n; return SQLITE_OK;
}
''','C','find_package(SQLite3 3.37 REQUIRED)','SQLite::SQLite3')
    if f=='dapper':
        return cs('''using System.Data;
using System.Text.Json;
using Dapper;
public static class Migration {
 public static int Migrate(IDbConnection connection,int[] values) {
    if(connection==null || connection.State!=ConnectionState.Open || values==null || values.Length>100000)
        throw new System.ArgumentException();
    string json=JsonSerializer.Serialize(values);
    return connection.Execute("INSERT INTO items(item_key) SELECT value FROM json_each(@json) ORDER BY key",new {json});
 }
}
''',('Dapper',VERSIONS['dapper']))
    raise Unsupported('SQL batch target unavailable')

def base64_decode(f):
    if f=='openssl':
        return native(r'''#include <openssl/evp.h>
#include <stdlib.h>
#include <stddef.h>
#include <string.h>
/* On success caller frees *out; outputs unchanged on failure. */
int migrate(const char *text,size_t n,unsigned char **out,size_t *length) {
    if(!out||!length||(!text&&n)||n>1000000||n%4) return -1;
    size_t pad=0;
    if(n&&text[n-1]=='=') ++pad;
    if(n>1&&text[n-2]=='=') ++pad;
    for(size_t i=0;i<n-pad;++i) {
        unsigned char c=(unsigned char)text[i];
        if(!((c>='A'&&c<='Z')||(c>='a'&&c<='z')||(c>='0'&&c<='9')||c=='+'||c=='/')) return -1;
    }
    for(size_t i=n-pad;i<n;++i) if(text[i]!='=') return -1;
    unsigned char *buf=malloc(3*(n/4)+1), *check=malloc(n+1);
    if(!buf||!check) { free(buf); free(check); return -1; }
    int got=n?EVP_DecodeBlock(buf,(const unsigned char*)text,(int)n):0;
    if(got<0||(size_t)got<pad) goto fail;
    size_t actual=(size_t)got-pad;
    int encoded=EVP_EncodeBlock(check,buf,(int)actual);
    if(encoded<0||(size_t)encoded!=n||(n&&memcmp(check,text,n))) goto fail;
    free(check); *out=buf; *length=actual; return 0;
fail: free(buf); free(check); return -1;
}
''','C','find_package(OpenSSL REQUIRED)','OpenSSL::Crypto')
    if f=='guava':
        return java('''import com.google.common.io.BaseEncoding;
public final class Migration {
 public static byte[] migrate(String text) {
    if(text==null || text.length()>1000000 || text.length()%4!=0) throw new IllegalArgumentException();
    BaseEncoding b=BaseEncoding.base64(); byte[] result=b.decode(text);
    if(!b.encode(result).equals(text)) throw new IllegalArgumentException();
    return result;
 }
}
''','com.google.guava','guava',VERSIONS['guava'])
    if f=='qt':
        return native('''#include <QByteArray>
#include <stdexcept>
QByteArray migrate(const QByteArray& text) {
    if(text.size()>1000000 || text.size()%4!=0) throw std::invalid_argument("outside migration domain");
    auto result=QByteArray::fromBase64(text);
    if(result.toBase64()!=text) throw std::invalid_argument("outside migration domain");
    return result;
}
''','CXX','find_package(Qt6 REQUIRED COMPONENTS Core)','Qt6::Core')
    raise Unsupported('Base64 decode target unavailable')

EMITTERS7={'dot_i32_bounded':lambda f:numerical(f,'dot_i32_bounded'),'sort_i32_copy':lambda f:numerical(f,'sort_i32_copy'),'sql_insert_batch':insert_batch,'base64_decode_canonical':base64_decode}

# JSON booleans are not integers in the semantic domain, even in Python.
EXTRA7['json_bool_vector']=Operation(dict(_EXTRA5['json_i32_vector'].apis),('bool_vector',),
 'Equal parsed JSON boolean array of length 0..1000000. No numeric coercion, nulls or byte-level equality.',
 ('json-c source is a non-null array of JSON booleans; Qt source is a QJsonArray of booleans; other sources receive dense bool sequences. No custom serializers.',))

def bool_vector(f):
    if f in ('fastapi','flask','django'):
        imports={'fastapi':'from fastapi.responses import JSONResponse','flask':'import flask.json','django':'from django.core.serializers.json import DjangoJSONEncoder'}
        return {'migration.py':f'{imports[f]}\n\ndef migrate(values):\n    if type(values) is not list or len(values)>1000000 or any(type(v) is not bool for v in values):\n        raise ValueError("outside migration domain")\n    return {EXTRA7["json_bool_vector"].apis[f]}\n','requirements.txt':PYTHON_WEB_DEPS[f]+'\n'}
    if f=='json-c':
        return native('''#include <json-c/json.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
/* Caller owns returned string; NULL indicates failure. */
char *migrate(const bool *values,size_t length) {
    if(length>1000000||(!values&&length)) return NULL;
    struct json_object *a=json_object_new_array_ext((int)length);
    if(!a) return NULL;
    for(size_t i=0;i<length;++i) {
        struct json_object *v=json_object_new_boolean(values[i]);
        if(!v) { json_object_put(a); return NULL; }
        if(json_object_array_add(a,v)!=0) { json_object_put(v); json_object_put(a); return NULL; }
    }
    const char *s=json_object_to_json_string_ext(a,JSON_C_TO_STRING_PLAIN);
    char *out=NULL;
    if(s) { size_t n=strlen(s)+1; out=malloc(n); if(out) memcpy(out,s,n); }
    json_object_put(a); return out;
}
''','C','find_package(PkgConfig REQUIRED)\npkg_check_modules(JSONC REQUIRED IMPORTED_TARGET json-c)','PkgConfig::JSONC')
    if f=='nlohmann':
        return native('''#include <nlohmann/json.hpp>
#include <vector>
#include <string>
#include <stdexcept>
std::string migrate(const std::vector<bool>& values) {
    if(values.size()>1000000) throw std::invalid_argument("outside migration domain");
    auto result=nlohmann::json::array();
    for(bool v:values) result.push_back(v);
    return result.dump();
}
''','CXX','find_package(nlohmann_json 3.11 REQUIRED)','nlohmann_json::nlohmann_json')
    if f=='qt':
        return native('''#include <QJsonArray>
#include <QJsonDocument>
#include <QByteArray>
#include <vector>
#include <stdexcept>
QByteArray migrate(const std::vector<bool>& values) {
    if(values.size()>1000000) throw std::invalid_argument("outside migration domain");
    QJsonArray a; for(bool v:values) a.append(v);
    return QJsonDocument(a).toJson(QJsonDocument::Compact);
}
''','CXX','find_package(Qt6 REQUIRED COMPONENTS Core)','Qt6::Core')
    if f=='jackson':
        return java('''import com.fasterxml.jackson.databind.ObjectMapper;
public final class Migration {
 public static String migrate(boolean[] values) throws com.fasterxml.jackson.core.JsonProcessingException {
    if(values==null||values.length>1000000) throw new IllegalArgumentException();
    return new ObjectMapper().writeValueAsString(values);
 }
}
''','com.fasterxml.jackson.core','jackson-databind',VERSIONS['jackson'])
    if f=='serde':
        return rust('pub fn migrate(values: &[bool]) -> String {\n assert!(values.len()<=1000000);\n serde_json::to_string(values).unwrap()\n}\n',f'serde_json="{VERSIONS["serde_json"]}"')
    if f=='newtonsoft':
        return cs('''using Newtonsoft.Json;
public static class Migration {
 public static string Migrate(bool[] values) {
    if(values==null||values.Length>1000000) throw new System.ArgumentException();
    return JsonConvert.SerializeObject(values);
 }
}
''',('Newtonsoft.Json',VERSIONS['newtonsoft_json']))
    raise Unsupported('JSON boolean vector target unavailable')

EMITTERS7['json_bool_vector']=bool_vector

# --- Round 8 operations ---
MATRIX = {
    'numpy': 'numpy.matmul(left.astype(numpy.int64), right.astype(numpy.int64))',
    'pandas': 'left.astype("int64").dot(right.astype("int64"))',
    'eigen': '(left.cast<std::int64_t>() * right.cast<std::int64_t>()).eval()',
}
TRANSPOSE = {'numpy':'values.T.copy()', 'pandas':'values.T.copy()', 'eigen':'values.transpose().eval()'}
EXTRA8 = {
    'matmul_i32_bounded': Operation(MATRIX, ('bounded_i32_matrix_pair',),
        'Exact dense int64 matrix product; each dimension 1..256, matching inner dimensions, signed int32 elements in [-1000000,1000000].',
        ('Pandas rows and columns are default RangeIndex, every column is int32; NumPy arrays are two-dimensional; no missing values. Every partial sum fits int64. Output is observed as a dense matrix, not its metadata.',)),
    'transpose_i32_copy': Operation(TRANSPOSE, ('i32_matrix',),
        'Independent dense int32 transposed copy; each dimension 1..256; original unchanged.',
        ('Pandas default RangeIndex rows and columns, int32 columns; no missing values. Matrix values only, not memory layout or metadata.',)),
    'json_decode_bool_vector': Operation({
        'flask':'flask.json.loads(text)', 'json-c':'json_tokener_parse(text)',
        'nlohmann':'nlohmann::json::parse(text)', 'jackson':'new ObjectMapper().readValue(text, boolean[].class)',
        'serde':'serde_json::from_str::<Vec<bool>>(text).unwrap()', 'newtonsoft':'JsonConvert.DeserializeObject<bool[]>(text)',
        'qt':'QJsonDocument::fromJson(text).array()',
    }, ('json_bool_text',), 'Decode a JSON array of 0..100000 booleans, at most 1000000 ASCII bytes, standard JSON whitespace only. No nulls, numbers, strings or trailing tokens.',
        ('Canonical library configuration and valid JSON; result observed as dense boolean sequence. Native C input is valid NUL-terminated text without embedded NUL; Qt input is QByteArray. Invalid inputs are rejected by target guards, not a claim of equivalent error types.',)),
    'sql_read_sorted_keys': Operation({
        'sqlite':'sqlite3_prepare_v2(db, "SELECT item_key FROM items ORDER BY item_key LIMIT 100001", -1, &statement, NULL)',
        'dapper':'connection.Query<int>("SELECT item_key FROM items ORDER BY item_key LIMIT 100001").ToArray()',
    }, ('i32_sorted_keys',), 'Read all 0..100000 signed int32 item_key values in ascending numerical order, including duplicates; no mutation.',
        ('Caller owns open SQLite connection with equivalent logical snapshot, no concurrent mutations, table items(item_key INTEGER NOT NULL) containing only signed int32 integers. Source SQLite statement is SELECT item_key FROM items ORDER BY item_key LIMIT 100001; observe entire result sequence, not sqlite3_step status. Dapper uses SQLite provider. Larger result sets outside contract.',)),
}


def matrix(f, product):
    if f in ('numpy','pandas'):
        pd = f == 'pandas'
        guard = ("type(v) is pandas.DataFrame and all(d == numpy.dtype('int32') for d in v.dtypes) and isinstance(v.index,pandas.RangeIndex) and isinstance(v.columns,pandas.RangeIndex) and v.index.equals(pandas.RangeIndex(v.shape[0])) and v.columns.equals(pandas.RangeIndex(v.shape[1]))" if pd else "type(v) is numpy.ndarray and v.ndim == 2 and v.dtype == numpy.dtype('int32')")
        source = 'import numpy\n' + ('import pandas\n' if pd else '')
        source += f'\ndef valid(v):\n    return ({guard}) and all(1 <= n <= 256 for n in v.shape)\n'
        if product:
            source += '''\ndef migrate(left,right):
    if not valid(left) or not valid(right) or left.shape[1]!=right.shape[0]:
        raise ValueError("outside migration domain")
    for v in (left,right):
        a=numpy.asarray(v)
        if ((a < -1000000) | (a > 1000000)).any():
            raise ValueError("outside migration domain")
    return ''' + MATRIX[f] + '\n'
        else:
            source += '\ndef migrate(values):\n    if not valid(values): raise ValueError("outside migration domain")\n    return '+TRANSPOSE[f]+'\n'
        return {'migration.py':source,'requirements.txt':'numpy==2.3.5\n'+('pandas==2.2.3\n' if pd else '')}
    if f == 'eigen':
        source = '''#include <Eigen/Core>
#include <cstdint>
#include <stdexcept>
using Matrix = Eigen::Matrix<std::int32_t,Eigen::Dynamic,Eigen::Dynamic>;
using Wide = Eigen::Matrix<std::int64_t,Eigen::Dynamic,Eigen::Dynamic>;
static bool valid(const Matrix& v) {
 return v.rows()>=1 && v.rows()<=256 && v.cols()>=1 && v.cols()<=256;
}
'''
        if product:
            source += '''Wide migrate(const Matrix& left,const Matrix& right) {
 if(!valid(left)||!valid(right)||left.cols()!=right.rows() ||
    (left.array() < -1000000).any() || (left.array() > 1000000).any() ||
    (right.array() < -1000000).any() || (right.array() > 1000000).any())
    throw std::invalid_argument("outside migration domain");
 return ''' + MATRIX[f] + ''';
}
'''
        else:
            source += '''Matrix migrate(const Matrix& values) {
 if(!valid(values)) throw std::invalid_argument("outside migration domain");
 return values.transpose().eval();
}
'''
        return native(source,'CXX','find_package(Eigen3 3.3 REQUIRED NO_MODULE)','Eigen3::Eigen')
    raise Unsupported('matrix target unavailable')

# Per-token grammar prevents lenient libraries from coercing values. Unlike a
# single repeated regex, these linear scans do not consume recursive stack.
C_GRAMMAR = r'''static void ws(const char **p) { while (**p && strchr(" \t\r\n", **p)) ++*p; }
static int valid(const char *p) {
 ws(&p); if (*p++!='[') return 0; ws(&p);
 size_t count=0;
 if (*p!=']') for (;;) {
    if (++count>100000) return 0;
    if (strncmp(p,"true",4)==0) p+=4;
    else if (strncmp(p,"false",5)==0) p+=5;
    else return 0;
    ws(&p); if (*p!=',') break; ++p; ws(&p);
 }
 if (*p++!=']') return 0;
 ws(&p); return *p==0;
}
'''
CPP_GRAMMAR = r'''static bool valid(std::string_view s) {
 size_t i=0,count=0;
 auto ws=[&](){while(i<s.size()&&(s[i]==' '||s[i]=='\t'||s[i]=='\r'||s[i]=='\n')) ++i;};
 ws(); if(i==s.size()||s[i++]!='[') return false; ws();
 if(i<s.size()&&s[i]!=']') for(;;) {
    if(++count>100000) return false;
    if(s.substr(i,4)=="true") i+=4;
    else if(s.substr(i,5)=="false") i+=5;
    else return false;
    ws(); if(i==s.size()||s[i]!=',') break; ++i; ws();
 }
 if(i==s.size()||s[i++]!=']') return false;
 ws(); return i==s.size();
}
'''


def decode_bool(f):
    if f=='flask':
        return {'migration.py':'''import flask.json

def migrate(text):
    if type(text) is not str or len(text)>1000000:
        raise ValueError("outside migration domain")
    s=text.strip(" \\t\\r\\n")
    if not (s.startswith("[") and s.endswith("]")):
        raise ValueError("outside migration domain")
    s=s[1:-1].strip(" \\t\\r\\n")
    if s:
        parts=s.split(",")
        if len(parts)>100000 or any(p.strip(" \\t\\r\\n") not in ("true","false") for p in parts):
            raise ValueError("outside migration domain")
    return flask.json.loads(text)
''','requirements.txt':PYTHON_WEB_DEPS['flask']+'\n'}
    if f=='json-c':
        return native('''#include <json-c/json.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
'''+C_GRAMMAR+'''/* Output unchanged on failure; caller frees *out on success. */
int migrate(const char *text, bool **out, size_t *count) {
 if(!text||!out||!count||strlen(text)>1000000||!valid(text)) return -1;
 struct json_object *a=json_tokener_parse(text);
 if(!a) return -1;
 bool *v=NULL; int rc=-1;
 if(!json_object_is_type(a,json_type_array)) goto done;
 size_t n=json_object_array_length(a);
 if(n>100000) goto done;
 v=malloc((n?n:1)*sizeof(*v)); if(!v) goto done;
 for(size_t i=0;i<n;++i) {
    struct json_object *x=json_object_array_get_idx(a,i);
    if(!x||!json_object_is_type(x,json_type_boolean)) goto done;
    v[i]=json_object_get_boolean(x)!=0;
 }
 *out=v; *count=n; v=NULL; rc=0;
done: free(v); json_object_put(a); return rc;
}
''','C','find_package(PkgConfig REQUIRED)\npkg_check_modules(JSONC REQUIRED IMPORTED_TARGET json-c)','PkgConfig::JSONC')
    if f in ('nlohmann','qt'):
        head='#include <string_view>\n#include <stdexcept>\n#include <vector>\n'
        if f=='nlohmann':
            return native(head+'#include <nlohmann/json.hpp>\n#include <string>\n'+CPP_GRAMMAR+'''std::vector<bool> migrate(const std::string& text) {
 if(text.size()>1000000||!valid(text)) throw std::invalid_argument("outside migration domain");
 return nlohmann::json::parse(text).get<std::vector<bool>>();
}
''','CXX','find_package(nlohmann_json 3.11 REQUIRED)','nlohmann_json::nlohmann_json')
        return native(head+'#include <QJsonDocument>\n#include <QJsonArray>\n#include <QByteArray>\n'+CPP_GRAMMAR+'''std::vector<bool> migrate(const QByteArray& text) {
 if(text.size()>1000000||!valid(std::string_view(text.constData(),static_cast<size_t>(text.size())))) throw std::invalid_argument("outside migration domain");
 QJsonParseError err; auto a=QJsonDocument::fromJson(text,&err);
 if(err.error!=QJsonParseError::NoError||!a.isArray()) throw std::invalid_argument("invalid JSON");
 std::vector<bool> out;
 for(const auto& x:a.array()) { if(!x.isBool()) throw std::invalid_argument("invalid JSON"); out.push_back(x.toBool()); }
 return out;
}
''','CXX','find_package(Qt6 REQUIRED COMPONENTS Core)','Qt6::Core')
    if f=='jackson':
        return java(r'''import com.fasterxml.jackson.databind.ObjectMapper;
public final class Migration {
 static boolean ws(char c) { return c==' '||c=='\t'||c=='\r'||c=='\n'; }
 static String trim(String s) { int a=0,b=s.length(); while(a<b&&ws(s.charAt(a))) a++; while(b>a&&ws(s.charAt(b-1))) b--; return s.substring(a,b); }
 static boolean valid(String text) {
    String s=trim(text); if(!s.startsWith("[")||!s.endsWith("]")) return false;
    s=trim(s.substring(1,s.length()-1)); if(s.isEmpty()) return true;
    String[] parts=s.split(",",-1); if(parts.length>100000) return false;
    for(String p:parts) { p=trim(p); if(!p.equals("true")&&!p.equals("false")) return false; }
    return true;
 }
 public static boolean[] migrate(String text) throws java.io.IOException {
    if(text==null||text.length()>1000000||!valid(text)) throw new IllegalArgumentException();
    return new ObjectMapper().readValue(text,boolean[].class);
 }
}
''','com.fasterxml.jackson.core','jackson-databind',VERSIONS['jackson'])
    if f=='serde':
        return rust(r'''fn valid(text: &str) -> bool {
 let ws=|c: char| matches!(c, ' '|'\t'|'\r'|'\n');
 let s=text.trim_matches(ws);
 let Some(body)=s.strip_prefix('[').and_then(|s|s.strip_suffix(']')) else {return false};
 let body=body.trim_matches(ws);
 if body.is_empty(){return true;}
 body.split(',').enumerate().all(|(i,p)|i<100000 && matches!(p.trim_matches(ws),"true"|"false"))
}
pub fn migrate(text: &str) -> Result<Vec<bool>, &'static str> {
 if text.len()>1000000||!valid(text){return Err("outside migration domain");}
 serde_json::from_str(text).map_err(|_|"invalid JSON")
}
''',f'serde_json="{VERSIONS["serde_json"]}"')
    if f=='newtonsoft':
        return cs(r'''using Newtonsoft.Json;
public static class Migration {
 static string Trim(string s) => s.Trim(' ','\t','\r','\n');
 public static bool[] Migrate(string text) {
    if(text==null||text.Length>1000000) throw new System.ArgumentException();
    string s=Trim(text);
    if(!s.StartsWith("[",System.StringComparison.Ordinal)||!s.EndsWith("]",System.StringComparison.Ordinal)) throw new System.ArgumentException();
    s=Trim(s.Substring(1,s.Length-2));
    if(s.Length!=0) {
       var parts=s.Split(','); if(parts.Length>100000) throw new System.ArgumentException();
       foreach(var p in parts) if(Trim(p)!="true"&&Trim(p)!="false") throw new System.ArgumentException();
    }
    return JsonConvert.DeserializeObject<bool[]>(text) ?? throw new System.ArgumentException();
 }
}
''',('Newtonsoft.Json',VERSIONS['newtonsoft_json']))
    raise Unsupported('boolean JSON target unavailable')


def read_keys(f):
    if f=='sqlite':
        return native('''#include <sqlite3.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
/* Caller owns connection and frees *out. Outputs unchanged on failure. */
int migrate(sqlite3 *db,int32_t **out,size_t *count) {
 if(!db||!out||!count) return SQLITE_MISUSE;
 sqlite3_stmt *s=NULL; int32_t *v=NULL; size_t n=0,cap=0;
 int rc=sqlite3_prepare_v2(db,"SELECT item_key FROM items ORDER BY item_key LIMIT 100001",-1,&s,NULL);
 if(rc==SQLITE_OK) while((rc=sqlite3_step(s))==SQLITE_ROW) {
    if(n==100000) { rc=SQLITE_TOOBIG; break; }
    if(sqlite3_column_type(s,0)!=SQLITE_INTEGER) {rc=SQLITE_MISMATCH; break;}
    sqlite3_int64 x=sqlite3_column_int64(s,0);
    if(x<INT32_MIN||x>INT32_MAX) {rc=SQLITE_MISMATCH; break;}
    if(n==cap) {
       size_t next=cap?cap*2:16; if(next>100000) next=100000;
       int32_t *p=realloc(v,next*sizeof(*v)); if(!p) {rc=SQLITE_NOMEM; break;}
       v=p; cap=next;
    }
    v[n++]=(int32_t)x;
 }
 if(rc==SQLITE_DONE) rc=SQLITE_OK;
 int fin=sqlite3_finalize(s); if(rc==SQLITE_OK) rc=fin;
 if(rc!=SQLITE_OK) {free(v); return rc;}
 *out=v; *count=n; return SQLITE_OK;
}
''','C','find_package(SQLite3 3.37 REQUIRED)','SQLite::SQLite3')
    if f=='dapper':
        return cs('''using System.Data;
using System.Linq;
using Dapper;
public static class Migration {
 public static int[] Migrate(IDbConnection connection) {
    if(connection==null||connection.State!=ConnectionState.Open) throw new System.ArgumentException();
    var values=connection.Query<long>("SELECT item_key FROM items ORDER BY item_key LIMIT 100001").ToArray();
    if(values.Length>100000) throw new System.ArgumentException();
    return values.Select(x=>checked((int)x)).ToArray();
 }
}
''',('Dapper',VERSIONS['dapper']))
    raise Unsupported('SQL read target unavailable')

EMITTERS8 = {'matmul_i32_bounded':lambda f:matrix(f,True), 'transpose_i32_copy':lambda f:matrix(f,False),
             'json_decode_bool_vector':decode_bool, 'sql_read_sorted_keys':read_keys}

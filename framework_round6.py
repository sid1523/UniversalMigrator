"""Bounded executable framework operations; no implicit source type inference."""
from framework_extended import Operation, native, java, cs, rust
from frontend import Unsupported
from universal_migrator.frameworks.versions import PYTHON_WEB_DEPS, VERSIONS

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

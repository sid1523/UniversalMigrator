"""Bounded numerical, binary and atomic database framework adapters."""
from framework_extended import Operation, native, cs, java
from frontend import Unsupported
from universal_migrator.frameworks.versions import PYTHON_WEB_DEPS, VERSIONS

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
from framework_extended import EXTRA as _EXTRA5, rust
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

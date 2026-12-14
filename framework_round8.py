"""Bounded matrix, JSON and relational adapters; no implicit coercions."""
from framework_extended import Operation, native, java, cs, rust
from frontend import Unsupported
from universal_migrator.frameworks.versions import PYTHON_WEB_DEPS, VERSIONS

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

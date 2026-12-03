"""Additional executable, explicitly typed framework adapters.

These are boundary adapters, not source-language type inference. Each fragment
requires the canonical bindings and success-domain stated in its operation.
"""
from dataclasses import dataclass
from frontend import Unsupported
from dotnet import TARGET_FRAMEWORK

@dataclass(frozen=True)
class Operation:
    apis: dict[str, str]
    types: tuple[str, ...]
    contract: str
    preconditions: tuple[str, ...] = ()

EXTRA = {
    'json_i32_vector': Operation({
        'fastapi':'JSONResponse(content=values).body.decode("utf-8")',
        'flask':'flask.json.dumps(values, ensure_ascii=False, separators=(",", ":"))',
        'django':'DjangoJSONEncoder(separators=(",", ":"), ensure_ascii=False).encode(values)',
        'json-c':'json_object_to_json_string_ext(value, JSON_C_TO_STRING_PLAIN)',
        'nlohmann':'nlohmann::json(values).dump()',
        'jackson':'new ObjectMapper().writeValueAsString(values)',
        'serde':'serde_json::to_string(&values).unwrap()',
        'newtonsoft':'JsonConvert.SerializeObject(values)',
        'qt':'QJsonDocument(values).toJson(QJsonDocument::Compact)',
    }, ('i32_vector',), 'Equal parsed JSON array of up to 1000000 signed int32 elements; no nulls, custom serializers, or byte-level equality.',
    ('json-c source binding is a non-null JSON array of int32 values; Qt source binding is a QJsonArray of int32 JSON numbers; other source bindings are dense integer sequences.',)),
    'count_nonzero_i32': Operation({
        'numpy':'numpy.count_nonzero(values)',
        'pandas':'values.ne(0).sum()',
        'eigen':'(values.array() != 0).count()',
        'opencv':'cv::countNonZero(values)',
    }, ('i32_vector',), 'Exact count of nonzero elements of a dense signed int32 vector of length 0..1000000. No missing values or multidimensional arrays.',
    ('OpenCV input is a one-column CV_32SC1 Mat; empty vector is represented by an empty Mat with no elements.',)),
    'sha256_hex': Operation({
        'openssl':'SHA256(values, length, digest)',
        'guava':'Hashing.sha256().hashBytes(values).toString()',
    }, ('bytes',), 'SHA-256 digest of up to 1000000 bytes, returned as 64 lowercase hexadecimal characters.',
    ('OpenSSL source output is the 32 digest bytes written on successful SHA256 call, converted to lowercase hex; do not interpret the returned pointer as text.',)),
    'sql_count_key': Operation({
        'sqlite':'sqlite3_prepare_v2(db, "SELECT COUNT(*) FROM items WHERE item_key = ?1", -1, &statement, NULL)',
        'dapper':'connection.QuerySingle<long>("SELECT COUNT(*) FROM items WHERE item_key = @key", new { key })',
        'efcore':'context.Set<Item>().LongCount(item => item.ItemKey == key)',
        'hibernate':'session.createQuery("select count(i) from Item i where i.itemKey = :key", Long.class).setParameter("key", key).getSingleResult()',
    }, ('i32_key',), 'Read-only parameterized count of rows whose non-null signed int32 item_key equals key. Caller provides open database/session and equivalent committed logical dataset. Result is nonnegative int64.',
    ('SQL table items(item_key INTEGER NOT NULL) has no implicit filters; source SQLite statement is freshly prepared SELECT COUNT(*) FROM items WHERE item_key = ?1 and parameter 1 is bound to key; the observable source result is column 0 of SQLITE_ROW, not sqlite3_step return code.', 'ORM entity Item maps exactly to items and item_key; no filters, pending changes, interceptors, or concurrent modifications; provider supports 64-bit count. All calls succeed; connection/session lifetime stays with caller.')),
    'http_status': Operation({
        'curl':'curl_easy_getinfo(handle, CURLINFO_RESPONSE_CODE, &status)',
        'reqwest':'response.status().as_u16()',
    }, ('http_response',), 'Return numeric HTTP status (100..599) of an already completed HTTP request. No request execution or body/header equivalence.',
    ('libcurl caller owns a valid easy handle after successful completed HTTP transfer; observable result is status out parameter after CURLE_OK. Reqwest caller owns the completed Response. Same HTTP response is supplied.',)),
    'assert_i32_equal': Operation({
        'junit':'Assertions.assertEquals(expected, actual)',
        'xunit':'Assert.Equal(expected, actual)',
    }, ('i32_pair',), 'Pass iff two signed int32 inputs are equal; otherwise signal native test assertion failure. Failure message/type/stack trace outside contract.',
    ('Source expected and actual bindings are primitive signed int32, no custom comparers or assertion overloads.',)),
    'cli_verbose_flag': Operation({
        'clap':'matches.get_flag("verbose")',
        'qt':'parser.isSet("verbose")',
    }, ('cli_args',), 'Parse argument vector containing either no arguments or one --verbose argument (excluding program name); return boolean presence.',
    ('Source parser is configured with a single optional verbose flag, already parsed successfully; short aliases, repeats, help, unknown arguments, and error output outside contract.',)),
    'task_i32_result': Operation({
        'tokio':'task.await.unwrap()',
        'qt':'task.result()',
    }, ('task_i32',), 'Wait for one successful task producing signed int32 and return that value; no scheduling, cancellation, thread affinity, panic or failure equivalence.',
    ('Caller supplies a started Tokio JoinHandle<i32> or QFuture<int> with exactly one successful result, and no observable effects other than that result. Qt blocking call must be allowed by caller.',)),
}

def cmake(language, body, links, extra=''):
    ext='c' if language=='C' else 'cpp'
    standard='c_std_99' if language=='C' else 'cxx_std_17'
    return f'cmake_minimum_required(VERSION 3.16)\nproject(migration {language})\n{body}\nadd_library(migration STATIC migration.{ext})\ntarget_link_libraries(migration PUBLIC {links})\ntarget_compile_features(migration PUBLIC {standard})\n{extra}'

def cargo(deps):
    return '[package]\nname="migration"\nversion="0.1.0"\nedition="2021"\n[dependencies]\n'+deps+'\n'

def maven(group, artifact, version):
    return f'<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion><groupId>migration</groupId><artifactId>migration</artifactId><version>1.0.0</version><properties><maven.compiler.source>17</maven.compiler.source><maven.compiler.target>17</maven.compiler.target></properties><dependencies><dependency><groupId>{group}</groupId><artifactId>{artifact}</artifactId><version>{version}</version></dependency></dependencies></project>\n'

def csproj(*deps, nullable=True):
    option = '<Nullable>enable</Nullable>' if nullable else ''
    return f'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>{TARGET_FRAMEWORK}</TargetFramework>'+option+'</PropertyGroup><ItemGroup>'+''.join(f'<PackageReference Include="{name}" Version="{version}" />' for name,version in deps)+'</ItemGroup></Project>\n'

def java(code,group,artifact,version):
    return {'src/main/java/Migration.java':code,'pom.xml':maven(group,artifact,version)}

def cs(code,*deps, nullable=True):
    return {'Migration.cs':code,'Migration.csproj':csproj(*deps, nullable=nullable)}

def native(code,lang,body,links,extra=''):
    return {'migration.c' if lang=='C' else 'migration.cpp':code,'CMakeLists.txt':cmake(lang,body,links,extra)}

def rust(code,deps):
    return {'src/lib.rs':code,'Cargo.toml':cargo(deps)}

def json_vector(f):
    if f in ('fastapi','flask','django'):
        imports={'fastapi':'from fastapi.responses import JSONResponse','flask':'import flask.json','django':'from django.core.serializers.json import DjangoJSONEncoder'}
        deps={'fastapi':'fastapi==0.128.2','flask':'Flask==3.1.2','django':'Django==5.2.8'}
        return {'migration.py':f'{imports[f]}\n\ndef migrate(values):\n    if type(values) is not list or len(values)>1000000 or not all(type(v) is int and -(2**31)<=v<2**31 for v in values):\n        raise ValueError("outside migration domain")\n    return {EXTRA["json_i32_vector"].apis[f]}\n','requirements.txt':deps[f]+'\n'}
    if f=='json-c':
        return native('''#include <json-c/json.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
/* Caller owns returned string. NULL indicates failure. */
char *migrate(const int32_t *values, size_t length) {
    if (length>1000000 || (!values && length)) return NULL;
    struct json_object *arr=json_object_new_array_ext((int)length);
    if (!arr) return NULL;
    for (size_t i=0;i<length;i++) {
        struct json_object *v=json_object_new_int(values[i]);
        if (!v) { json_object_put(arr); return NULL; }
        if (json_object_array_add(arr,v)!=0) { json_object_put(v); json_object_put(arr); return NULL; }
    }
    const char *s=json_object_to_json_string_ext(arr,JSON_C_TO_STRING_PLAIN);
    char *out=NULL;
    if (s) { size_t n=strlen(s)+1; out=malloc(n); if (out) memcpy(out,s,n); }
    json_object_put(arr); return out;
}
''','C','find_package(PkgConfig REQUIRED)\npkg_check_modules(JSONC REQUIRED IMPORTED_TARGET json-c)','PkgConfig::JSONC')
    if f=='nlohmann':
        return native('''#include <nlohmann/json.hpp>
#include <cstdint>
#include <vector>
#include <stdexcept>
#include <string>
std::string migrate(const std::vector<std::int32_t>& values) {
    if (values.size()>1000000) throw std::invalid_argument("outside migration domain");
    return nlohmann::json(values).dump();
}
''','CXX','find_package(nlohmann_json 3.11 REQUIRED)','nlohmann_json::nlohmann_json')
    if f=='qt':
        return native('''#include <QJsonArray>
#include <QJsonDocument>
#include <QByteArray>
#include <cstdint>
#include <vector>
#include <stdexcept>
QByteArray migrate(const std::vector<std::int32_t>& values) {
    if (values.size()>1000000) throw std::invalid_argument("outside migration domain");
    QJsonArray array;
    for (auto v:values) array.append(static_cast<int>(v));
    return QJsonDocument(array).toJson(QJsonDocument::Compact);
}
''','CXX','find_package(Qt6 REQUIRED COMPONENTS Core)','Qt6::Core')
    if f=='jackson':
        return java('''import com.fasterxml.jackson.databind.ObjectMapper;
public final class Migration {
 public static String migrate(int[] values) throws com.fasterxml.jackson.core.JsonProcessingException {
  if (values==null || values.length>1000000) throw new IllegalArgumentException("outside migration domain");
  return new ObjectMapper().writeValueAsString(values);
 }
}
''','com.fasterxml.jackson.core','jackson-databind','2.20.1')
    if f=='serde':
        return rust('pub fn migrate(values: &[i32]) -> String {\n assert!(values.len()<=1000000);\n serde_json::to_string(values).unwrap()\n}\n','serde_json="=1.0.145"')
    if f=='newtonsoft':
        return cs('''using Newtonsoft.Json;
public static class Migration {
 public static string Migrate(int[] values) {
  if(values==null || values.Length>1000000) throw new System.ArgumentException("outside migration domain");
  return JsonConvert.SerializeObject(values);
 }
}
''',('Newtonsoft.Json','13.0.4'))
    raise Unsupported('JSON vector target unavailable')

def count_nonzero(f):
    if f in ('numpy','pandas'):
        test='type(values) is numpy.ndarray and values.ndim==1 and values.dtype==numpy.dtype("int32") and values.size<=1000000' if f=='numpy' else 'type(values) is pandas.Series and values.dtype==numpy.dtype("int32") and len(values)<=1000000'
        deps='numpy==2.3.5\n'+('pandas==2.2.3\n' if f=='pandas' else '')
        return {'migration.py':'import numpy\n'+('import pandas\n' if f=='pandas' else '')+f'\ndef migrate(values):\n    if not ({test}):\n        raise ValueError("outside migration domain")\n    return int({EXTRA["count_nonzero_i32"].apis[f]})\n','requirements.txt':deps}
    if f=='eigen':
        return native('''#include <Eigen/Core>
#include <cstdint>
#include <stdexcept>
std::int64_t migrate(const Eigen::Matrix<std::int32_t,Eigen::Dynamic,1>& values) {
    if(values.size()>1000000) throw std::invalid_argument("outside migration domain");
    return (values.array()!=0).count();
}
''','CXX','find_package(Eigen3 3.3 REQUIRED NO_MODULE)','Eigen3::Eigen')
    if f=='opencv':
        return native('''#include <opencv2/core.hpp>
#include <cstdint>
#include <stdexcept>
std::int64_t migrate(const cv::Mat& values) {
    if(values.empty()) return 0;
    if(values.dims!=2 || values.cols!=1 || values.type()!=CV_32SC1 || values.total()>1000000)
        throw std::invalid_argument("outside migration domain");
    return cv::countNonZero(values);
}
''','CXX','find_package(OpenCV REQUIRED COMPONENTS core)','${OpenCV_LIBS}','target_include_directories(migration PUBLIC ${OpenCV_INCLUDE_DIRS})\n')
    raise Unsupported('count target unavailable')

def sha256(f):
    if f=='openssl':
        return native('''#include <openssl/sha.h>
#include <stddef.h>
/* Caller supplies at least 65 writable bytes. 0 on success. */
int migrate(const unsigned char *values,size_t length,char out[65]) {
    static const char hex[]="0123456789abcdef";
    static const unsigned char empty=0;
    unsigned char digest[SHA256_DIGEST_LENGTH];
    if (!out || length>1000000 || (!values && length)) return -1;
    if (!SHA256(values?values:&empty,length,digest)) return -1;
    for (size_t i=0;i<sizeof digest;i++) { out[2*i]=hex[digest[i]>>4]; out[2*i+1]=hex[digest[i]&15]; }
    out[64]='\\0'; return 0;
}
''','C','find_package(OpenSSL REQUIRED)','OpenSSL::Crypto')
    if f=='guava':
        return java('''import com.google.common.hash.Hashing;
public final class Migration {
 public static String migrate(byte[] values) {
  if(values==null || values.length>1000000) throw new IllegalArgumentException("outside migration domain");
  return Hashing.sha256().hashBytes(values).toString();
 }
}
''','com.google.guava','guava','33.5.0-jre')
    raise Unsupported('digest target unavailable')

def sql_count(f):
    if f=='sqlite':
        return native('''#include <sqlite3.h>
#include <stdint.h>
/* Caller owns open db. Returns SQLite status; only writes out on success. */
int migrate(sqlite3 *db,int32_t key,int64_t *out) {
    if(!db || !out) return SQLITE_MISUSE;
    sqlite3_stmt *stmt=0;
    int rc=sqlite3_prepare_v2(db,"SELECT COUNT(*) FROM items WHERE item_key = ?1",-1,&stmt,0);
    if(rc!=SQLITE_OK) { sqlite3_finalize(stmt); return rc; }
    rc=sqlite3_bind_int(stmt,1,key);
    sqlite3_int64 value=0;
    if(rc==SQLITE_OK) {
        rc=sqlite3_step(stmt);
        if(rc==SQLITE_ROW && sqlite3_column_type(stmt,0)==SQLITE_INTEGER) {
            value=sqlite3_column_int64(stmt,0); rc=sqlite3_step(stmt);
            rc=rc==SQLITE_DONE ? SQLITE_OK : (rc==SQLITE_ROW ? SQLITE_ERROR : rc);
        } else if(rc==SQLITE_ROW || rc==SQLITE_DONE) rc=SQLITE_ERROR;
    }
    int fin=sqlite3_finalize(stmt);
    if(rc==SQLITE_OK) rc=fin;
    if(rc==SQLITE_OK) *out=value;
    return rc;
}
''','C','find_package(SQLite3 REQUIRED)','SQLite::SQLite3')
    if f=='dapper':
        return cs('''using System.Data;
using Dapper;
public static class Migration {
 public static long Migrate(IDbConnection connection,int key) {
  if(connection==null || connection.State!=ConnectionState.Open) throw new System.ArgumentException("open connection required");
  return connection.QuerySingle<long>("SELECT COUNT(*) FROM items WHERE item_key = @key",new { key });
 }
}
''',('Dapper','2.1.66'))
    if f=='efcore':
        return cs('''using System.Linq;
using Microsoft.EntityFrameworkCore;
using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;
[Table("items")]
public sealed class Item {
 [Key,Column("id")] public long Id {get;set;}
 [Column("item_key")] public int ItemKey {get;set;}
}
public static class Migration {
 public static long Migrate(DbContext context,int key) {
  return context.Set<Item>().LongCount(item=>item.ItemKey==key);
 }
}
''',('Microsoft.EntityFrameworkCore.Relational','8.0.11'))
    if f=='hibernate':
        files=java('''import org.hibernate.Session;
public final class Migration {
 public static long migrate(Session session,int key) {
  return session.createQuery("select count(i) from Item i where i.itemKey = :key",Long.class).setParameter("key",key).getSingleResult();
 }
}
''','org.hibernate.orm','hibernate-core','6.6.13.Final')
        files['src/main/java/Item.java']='''import jakarta.persistence.*;
@Entity @Table(name="items")
public class Item {
 @Id @Column(name="id") private long id;
 @Column(name="item_key",nullable=false) private int itemKey;
 protected Item() {}
}
'''
        return files
    raise Unsupported('SQL target unavailable')

def http_status(f):
    if f=='curl':
        return native('''#include <curl/curl.h>
/* Caller owns handle after completed HTTP transfer. */
int migrate(CURL *handle,long *out) {
    long status=0;
    if(!handle || !out) return -1;
    if(curl_easy_getinfo(handle,CURLINFO_RESPONSE_CODE,&status)!=CURLE_OK || status<100 || status>599) return -1;
    *out=status; return 0;
}
''','C','find_package(CURL REQUIRED)','CURL::libcurl')
    if f=='reqwest':
        return rust('pub fn migrate(response: &reqwest::Response) -> u16 {\n let status=response.status().as_u16();\n assert!((100..=599).contains(&status));\n status\n}\n','reqwest="=0.12.24"')
    raise Unsupported('HTTP target unavailable')

def assertions(f):
    if f=='junit':
        return java('''import org.junit.jupiter.api.Assertions;
public final class Migration {
 public static void migrate(int expected,int actual) { Assertions.assertEquals(expected,actual); }
}
''','org.junit.jupiter','junit-jupiter','5.11.4')
    if f=='xunit':
        return cs('''using Xunit;
public static class Migration {
 public static void Migrate(int expected,int actual) { Assert.Equal(expected,actual); }
}
''',('xunit.assert','2.9.3'))
    raise Unsupported('assert target unavailable')

def flags(f):
    if f=='clap':
        return rust('''use clap::{Arg,ArgAction,Command};
pub fn migrate(args: &[&str]) -> bool {
 assert!(args.is_empty() || (args.len()==1 && args[0]=="--verbose"));
 let matches=Command::new("migration").arg(Arg::new("verbose").long("verbose").action(ArgAction::SetTrue))
     .try_get_matches_from(std::iter::once("migration").chain(args.iter().copied())).unwrap();
 matches.get_flag("verbose")
}
''','clap="=4.5.51"')
    if f=='qt':
        return native('''#include <QCommandLineParser>
#include <QCommandLineOption>
#include <QStringList>
#include <stdexcept>
bool migrate(const QStringList& args) {
    if(!args.isEmpty() && (args.size()!=1 || args[0]!="--verbose")) throw std::invalid_argument("outside migration domain");
    QCommandLineParser parser; parser.addOption(QCommandLineOption(QStringLiteral("verbose")));
    QStringList full{QStringLiteral("migration")}; full.append(args);
    if(!parser.parse(full)) throw std::invalid_argument("invalid arguments");
    return parser.isSet(QStringLiteral("verbose"));
}
''','CXX','find_package(Qt6 REQUIRED COMPONENTS Core)','Qt6::Core')
    raise Unsupported('CLI target unavailable')

def tasks(f):
    if f=='tokio':
        return rust('pub async fn migrate(task: tokio::task::JoinHandle<i32>) -> i32 { task.await.unwrap() }\n','tokio={version="=1.48.0",features=["rt"]}')
    if f=='qt':
        return native('#include <QFuture>\nint migrate(const QFuture<int>& task) { return task.result(); }\n','CXX','find_package(Qt6 REQUIRED COMPONENTS Core)','Qt6::Core')
    raise Unsupported('task target unavailable')

EMITTERS={'json_i32_vector':json_vector,'count_nonzero_i32':count_nonzero,'sha256_hex':sha256,'sql_count_key':sql_count,'http_status':http_status,'assert_i32_equal':assertions,'cli_verbose_flag':flags,'task_i32_result':tasks}

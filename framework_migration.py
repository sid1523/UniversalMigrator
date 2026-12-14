"""Closed, explicitly typed third-party API fragments lowered to executable helpers.
No source execution, imports, implicit dependency resolution or equivalence claim
outside the documented API contract. Source symbols must be canonically bound.
"""
from __future__ import annotations
import argparse, ast, json, re
from pathlib import Path
from frontend import Unsupported
from migration_io import write_new_directory, json_bytes, parse_manifest, source_path, read_bounded_text
from framework_catalog import LIBRARIES, inventory
from framework_web import WEB, ALL_WEB_SOURCE, lower_web
from framework_checksums import CRC_APIS, emit_crc
from framework_extended import EXTRA as EXTRA5, EMITTERS as EMITTERS5, native, java, cs, rust
from universal_migrator.frameworks.versions import PYTHON_WEB_DEPS, VERSIONS
from framework_round6 import EXTRA6, EMITTERS6

from framework_round7 import EXTRA7, EMITTERS7
from framework_round8 import EXTRA8, EMITTERS8

EXTRA = {}
EMITTERS = {}
for registry, emitters in ((EXTRA5, EMITTERS5), (EXTRA6, EMITTERS6), (EXTRA7, EMITTERS7), (EXTRA8, EMITTERS8)):
    if EXTRA.keys() & registry.keys() or registry.keys() != emitters.keys():
        raise RuntimeError('invalid framework operation registry')
    EXTRA.update(registry)
    EMITTERS.update(emitters)
from framework_dynamic_web import lower_dynamic
from framework_functions import lower_function

# A fragment is an expression with a single pre-bound `value` (or `values`).
JSON_APIS = {
 'fastapi':'JSONResponse(content=value).body.decode("utf-8")',
 'flask':'flask.json.dumps(value, ensure_ascii=False, separators=(",", ":"))',
 'django':'DjangoJSONEncoder(separators=(",", ":"), ensure_ascii=False).encode(value)',
 'json-c':'json_object_to_json_string_ext(value, JSON_C_TO_STRING_PLAIN)',
 'nlohmann':'nlohmann::json(value).dump()',
 'jackson':'new ObjectMapper().writeValueAsString(value)',
 'serde':'serde_json::to_string(&value).unwrap()',
 'newtonsoft':'JsonConvert.SerializeObject(value)',
}
SUM_APIS = {
 'numpy':'numpy.sum(values, dtype=numpy.int64)',
 'pandas':"values.astype('int64').sum(skipna=False)",
 'eigen':'values.cast<std::int64_t>().sum()',
}
OPERATIONS={'json_scalar':JSON_APIS,'sum_i32':SUM_APIS,'crc32':CRC_APIS}
TYPES={'json_scalar':('i32','bool','ascii'),'sum_i32':('i32_vector',),'crc32':('bytes',)}
OPERATIONS.update({key: op.apis for key,op in EXTRA.items()})
TYPES.update({key: op.types for key,op in EXTRA.items()})

def _match_fragment(language, actual, expected):
    if language=='python':
        try: return ast.dump(ast.parse(actual.strip(),mode='eval'),include_attributes=False)==ast.dump(ast.parse(expected,mode='eval'),include_attributes=False)
        except (SyntaxError, ValueError, RecursionError): return False
    # Exact match after stripping surrounding whitespace. No token rewriting,
    # comment stripping, or regex guesses about user-defined symbols.
    return actual.strip()==expected

def recognize(framework, fragment, value_type):
    if framework not in LIBRARIES: raise Unsupported('unknown framework')
    if len(fragment)>250000: raise Unsupported('framework fragment exceeds size bound')
    matches = []
    for operation,apis in OPERATIONS.items():
        if framework in apis and value_type in TYPES[operation] and _match_fragment(LIBRARIES[framework].language,fragment,apis[framework]):
            matches.append(operation)
    if len(matches) == 1:
        return matches[0]
    raise Unsupported('FRAMEWORK_API_UNSUPPORTED: unrecognized expression, signature, or type contract')

# Helpers validate the target-side runtime domain where feasible. All helpers
# use their target library, rather than implementing a lookalike stdlib operation.
def _python_json(f,t):
    imports={'fastapi':'from fastapi.responses import JSONResponse','flask':'import flask.json','django':'from django.core.serializers.json import DjangoJSONEncoder'}
    checks={'i32':'type(value) is int and -(2**31) <= value < 2**31','bool':'type(value) is bool','ascii':'type(value) is str and all(32 <= ord(c) <= 126 for c in value)'}
    return {'migration.py':f'{imports[f]}\n\ndef migrate(value):\n    if not ({checks[t]}):\n        raise ValueError("outside migration domain")\n    return {JSON_APIS[f]}\n','requirements.txt':PYTHON_WEB_DEPS[f]+'\n'}

def _native_json(f,t):
    if f=='json-c':
        typ={'i32':'int32_t','bool':'bool','ascii':'const char *'}[t]; create={'i32':'json_object_new_int(value)','bool':'json_object_new_boolean(value)','ascii':'json_object_new_string(value)'}[t]
        check='if (!value) return NULL;\n    for (const unsigned char *p=(const unsigned char *)value; *p; ++p) { if (*p<32 || *p>126) return NULL; }' if t=='ascii' else ''
        return native(f'''#include <json-c/json.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
/* Returns an owned string; caller must free it. NULL means failure. */
char *migrate({typ} value) {{
    {check}
    struct json_object *obj = {create};
    if (!obj) return NULL;
    const char *encoded = json_object_to_json_string_ext(obj, JSON_C_TO_STRING_PLAIN);
    char *result = NULL;
    if (encoded) {{ size_t n = strlen(encoded)+1; result = malloc(n); if (result) memcpy(result, encoded, n); }}
    json_object_put(obj);
    return result;
}}
''', 'C', 'find_package(PkgConfig REQUIRED)\npkg_check_modules(JSONC REQUIRED IMPORTED_TARGET json-c)', 'PkgConfig::JSONC')
    if f=='nlohmann':
        typ={'i32':'std::int32_t','bool':'bool','ascii':'const std::string&'}[t]
        check='for (unsigned char c : value) if (c < 32 || c > 126) throw std::invalid_argument("outside migration domain");' if t=='ascii' else ''
        return native(f'#include <nlohmann/json.hpp>\n#include <cstdint>\n#include <string>\n#include <stdexcept>\nstd::string migrate({typ} value) {{ {check} return nlohmann::json(value).dump(); }}\n', 'CXX', 'find_package(nlohmann_json 3.11 REQUIRED)', 'nlohmann_json::nlohmann_json')
    if f=='jackson':
        typ={'i32':'int','bool':'boolean','ascii':'String'}[t]
        check='if (value == null || !value.chars().allMatch(c -> c >= 32 && c <= 126)) throw new IllegalArgumentException("outside migration domain");' if t=='ascii' else ''
        return java(f'import com.fasterxml.jackson.databind.ObjectMapper;\npublic final class Migration {{\n public static String migrate({typ} value) throws com.fasterxml.jackson.core.JsonProcessingException {{ {check} return new ObjectMapper().writeValueAsString(value); }}\n}}\n', 'com.fasterxml.jackson.core', 'jackson-databind', VERSIONS['jackson'])
    if f=='serde':
        typ={'i32':'i32','bool':'bool','ascii':'&str'}[t]
        check='assert!(value.bytes().all(|c| (32..=126).contains(&c)), "outside migration domain");' if t=='ascii' else ''
        return rust(f'pub fn migrate(value: {typ}) -> String {{ {check} serde_json::to_string(&value).unwrap() }}\n', f'serde_json="{VERSIONS["serde_json"]}"')
    if f=='newtonsoft':
        typ={'i32':'int','bool':'bool','ascii':'string'}[t]
        check='if (value == null || !System.Linq.Enumerable.All(value, c => c >= 32 && c <= 126)) throw new System.ArgumentException("outside migration domain");' if t=='ascii' else ''
        return cs(f'using Newtonsoft.Json;\npublic static class Migration {{ public static string Migrate({typ} value) {{ {check} return JsonConvert.SerializeObject(value); }} }}\n', ('Newtonsoft.Json', VERSIONS['newtonsoft_json']), nullable=False)
    raise Unsupported('no JSON emitter')

def _sum(f):
    # Max element count 1,000,000: int32 summation cannot overflow int64,
    # irrespective of reduction order. No nulls, missing values or broadcasting.
    if f=='numpy': return {'migration.py':'''import numpy

def migrate(values):
    if type(values) is not numpy.ndarray or values.ndim != 1 or values.dtype != numpy.dtype('int32') or values.size > 1000000:
        raise ValueError("outside migration domain")
    return int(numpy.sum(values, dtype=numpy.int64))
''','requirements.txt':'numpy==2.3.5\n'}
    if f=='pandas': return {'migration.py':'''import pandas
import numpy

def migrate(values):
    if type(values) is not pandas.Series or values.dtype != numpy.dtype('int32') or len(values) > 1000000:
        raise ValueError("outside migration domain")
    return int(values.astype('int64').sum(skipna=False))
''','requirements.txt':'pandas==2.2.3\nnumpy==2.3.5\n'}
    if f=='eigen': return native('''#include <Eigen/Core>
#include <cstdint>
#include <stdexcept>
std::int64_t migrate(const Eigen::Matrix<std::int32_t, Eigen::Dynamic, 1>& values) {
    if (values.size() > 1000000) throw std::invalid_argument("outside migration domain");
    return values.cast<std::int64_t>().sum();
}
''', 'CXX', 'find_package(Eigen3 3.3 REQUIRED NO_MODULE)', 'Eigen3::Eigen')
    raise Unsupported('no sum emitter')

def lower(source_framework, target_framework, fragment, value_type):
    op=recognize(source_framework,fragment,value_type)
    if target_framework not in OPERATIONS[op]: raise Unsupported('FRAMEWORK_TARGET_UNSUPPORTED: no equivalent emitter')
    # Eigen's raw int32 sum and pandas' dtype-dependent sum are not valid
    # source patterns without proven widening. Use widened expression instead.
    if op=='json_scalar':
        files=_python_json(target_framework,value_type) if LIBRARIES[target_framework].language=='python' else _native_json(target_framework,value_type)
    elif op=='sum_i32': files=_sum(target_framework)
    elif op=='crc32': files=emit_crc(target_framework)
    else: files=EMITTERS[op](target_framework)
    report={'source_framework':source_framework,'target_framework':target_framework,'operation':op,'value_type':value_type,
            'verification':'generated; native build and differential execution not performed by this command',
            'contract':('JSON parsed scalar equality, not encoded byte equality; valid int32, bool, or printable ASCII string without NUL; successful calls only' if op=='json_scalar' else '1D dense int32 vector, at most 1000000 elements, signed int64 sum; successful calls only' if op=='sum_i32' else 'CRC-32/ISO-HDLC unsigned 32-bit numeric result over at most 1000000 bytes; exact length and valid readable source memory required; successful calls only'),
            'preconditions':['canonical framework symbols and input bindings established by caller; fragment is not arbitrary source code','json-c source value is a non-null object of the declared scalar JSON type with default serializer; other APIs receive the declared primitive directly','no side effects, custom serializers, framework configuration or runtime monkey-patching','caller adapts target argument and return ownership/types; errors and resource exhaustion outside contract']}
    if op in EXTRA:
        report['contract']=EXTRA[op].contract
        report['preconditions']=['canonical framework symbols and typed source bindings established by caller; fragment is not arbitrary source code','caller adapts target types, ownership and failure handling; successful calls only unless assertion operation',*EXTRA[op].preconditions]
    return {**{k:v.encode('utf-8') for k,v in files.items()},'migration-report.json':json_bytes(report)}

def capabilities():
    return [{'id':key,'language':lib.language,'name':lib.name,'package':lib.package,'category':lib.category,'operations':[op for op,apis in OPERATIONS.items() if key in apis], 'web_source':key in ALL_WEB_SOURCE,'web_target':key in WEB,'dynamic_web_source':key in ALL_WEB_SOURCE,'dynamic_web_target':key in WEB} for key,lib in LIBRARIES.items()]

def operation_catalog():
    """Expose canonical signatures rather than making callers read source code."""
    return [{'operation':name,'types':TYPES[name], 'frameworks':dict(apis),
             'contract':EXTRA[name].contract if name in EXTRA else {
                 'json_scalar':'Equal parsed JSON scalar in declared type domain.',
                 'sum_i32':'Dense bounded int32 vector, exact int64 sum.',
                 'crc32':'CRC-32/ISO-HDLC over at most 1000000 bytes.'}[name],
             'preconditions':list(EXTRA[name].preconditions) if name in EXTRA else ['See migration-report.json for input and ownership contracts.']}
            for name,apis in OPERATIONS.items()]


_JOB_ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}')


def batch(manifest_path):
    """All-or-nothing batch compilation to isolated target project directories.

    No dependency merging or whole-program equivalence is implied. Every job
    must independently satisfy the same restricted contracts as the single-job CLI.
    """
    manifest=parse_manifest(read_bounded_text(manifest_path,250000))
    if not isinstance(manifest,dict) or set(manifest)!={'jobs'} or not isinstance(manifest['jobs'],list) or not 1<=len(manifest['jobs'])<=128:
        raise Unsupported('expected manifest with 1..128 jobs')
    root=manifest_path.resolve().parent
    ids=set(); files={}; reports=[]; source_bytes=0; output_bytes=0
    for job in manifest['jobs']:
        if not isinstance(job,dict): raise Unsupported('invalid batch job')
        mode=job.get('mode'); fields={'id','mode','source','source_framework','target_framework'}
        if mode in ('lower','function'): fields.add('type')
        if mode not in ('lower','function','web','web-dynamic') or set(job)!=fields or not all(type(x) is str for x in job.values()):
            raise Unsupported('invalid job fields or mode')
        ident=job['id']
        if not _JOB_ID_RE.fullmatch(ident) or ident.lower() in ids:
            raise Unsupported('invalid or duplicate job id')
        ids.add(ident.lower())
        s=job['source_framework']; t=job['target_framework']
        if s not in LIBRARIES or t not in LIBRARIES: raise Unsupported('unknown batch framework')
        suffixes={'.txt'} if mode=='lower' else {'.py'} if mode=='function' else {'.py','.java','.rs','.cs'}
        path=source_path(root,job['source'],suffixes,set())
        source=read_bounded_text(path,250000)
        source_bytes+=len(source.encode('utf-8'))
        if source_bytes>4000000: raise Unsupported('batch total input exceeds size bound')
        try:
            emitted=((lower if mode=='lower' else lower_function)(s,t,source,job['type']) if mode in ('lower','function') else (lower_web if mode=='web' else lower_dynamic)(s,t,source))
        except Unsupported as exc:
            raise Unsupported(f'job {ident}: {exc}') from exc
        output_bytes+=sum(map(len,emitted.values()))
        if output_bytes>16000000: raise Unsupported('batch total output exceeds size bound')
        for name,data in emitted.items(): files[f'{ident}/{name}']=data
        reports.append({'id':ident,'source':job['source'],'report':f'{ident}/migration-report.json','operation':json.loads(emitted['migration-report.json'])['operation']})
    files['batch-report.json']=json_bytes({'jobs':reports,'verification':'generated isolated projects; no builds, dependency resolution, or inter-project linking performed'})
    return files


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('list'); sub.add_parser('operations'); inv=sub.add_parser('inventory'); inv.add_argument('repository',type=Path)
    run=sub.add_parser('lower'); run.add_argument('fragment',type=Path); run.add_argument('output',type=Path); run.add_argument('--source-framework',required=True); run.add_argument('--target-framework',required=True); run.add_argument('--type',required=True); run.add_argument('--accept-contract',action='store_true',required=True,help='acknowledge explicit typed fragment preconditions and unverified target build')
    fn=sub.add_parser('function'); fn.add_argument('source',type=Path); fn.add_argument('output',type=Path); fn.add_argument('--source-framework',required=True); fn.add_argument('--target-framework',required=True); fn.add_argument('--type',required=True); fn.add_argument('--accept-contract',action='store_true',required=True)
    for command in ('web','web-dynamic'):
        web=sub.add_parser(command); web.add_argument('source',type=Path); web.add_argument('output',type=Path); web.add_argument('--source-framework',required=True); web.add_argument('--target-framework',required=True); web.add_argument('--accept-contract',action='store_true',required=True,help='acknowledge restricted GET-only contract and unverified target build')
    batch_parser=sub.add_parser('batch'); batch_parser.add_argument('manifest',type=Path); batch_parser.add_argument('output',type=Path); batch_parser.add_argument('--accept-contract',action='store_true',required=True,help='acknowledge individual restricted contracts and isolated unverified outputs')
    args=parser.parse_args(argv)
    try:
        if args.command=='list': print(json.dumps(capabilities(),indent=2))
        elif args.command=='operations': print(json.dumps(operation_catalog(),indent=2))
        elif args.command=='batch': write_new_directory(args.output,batch(args.manifest))
        elif args.command=='inventory': print(json.dumps(inventory(args.repository),indent=2))
        elif args.command=='function': write_new_directory(args.output,lower_function(args.source_framework,args.target_framework,read_bounded_text(args.source,250000),args.type))
        elif args.command in ('web','web-dynamic'):
            emitter=lower_web if args.command=='web' else lower_dynamic
            write_new_directory(args.output,emitter(args.source_framework,args.target_framework,read_bounded_text(args.source,250000)))
        else: write_new_directory(args.output,lower(args.source_framework,args.target_framework,read_bounded_text(args.fragment,250000),args.type))
    except (ValueError,OSError,RecursionError) as exc: parser.exit(2,f'framework migration rejected: {exc}\n')
    return 0

"""Restricted dynamic GET routes returning a JSON object with one path value.

Only canonical Python modules are accepted. No source execution, dynamic
imports, implicit coercions, middleware, or arbitrary expressions.
"""
import ast
import json
import re

from universal_migrator.frameworks.web import (
    _JSON_STRING,
    _NATIVE_FILES,
    _PYTHON_WEB_SETUP,
    NATIVE_WEB,
    SOURCE_WEB,
    WEB,
    _canonical_python_web_body,
    _expr,
    _stmt,
    emit_web,
)
from universal_migrator.io import json_bytes
from universal_migrator.legacy.frontend import Unsupported

_DYN_KEY_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,63}')
_DYN_ROUTE_RES = {
    'fastapi': re.compile(r'(/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)/\{value\}'),
    'flask': re.compile(r'(/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)/<value>'),
    'django': re.compile(r'([A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)/<str:value>'),
}
_NATIVE_DYN_ROUTE_RE = _DYN_ROUTE_RES['fastapi']
_NATIVE_DYN_RES = {
    'spring': re.compile(rf'@GetMapping\(value=({_JSON_STRING}), produces="application/json"\)\n public java\.util\.Map<String,String> route\d+\(@PathVariable\("value"\) String value\) \{{ return java\.util\.Map\.of\(({_JSON_STRING}),value\); \}}'),
    'aspnet': re.compile(rf'app\.MapGet\(({_JSON_STRING}), \(string value\) => Results\.Json\(new System\.Collections\.Generic\.Dictionary<string,string> \{{ \[({_JSON_STRING})\] = value \}}\)\);'),
    'axum': re.compile(rf'\.route\(({_JSON_STRING}), get\(\|Path\(value\): Path<String>\| async move \{{ Json\(serde_json::json!\(\{{({_JSON_STRING}): value\}}\)\) \}}\)\)'),
}
_DYN_SIG_DUMPS = {
    fw: ast.dump(ast.parse(sig).body[0].args, include_attributes=False)
    for fw, sig in (
        ('fastapi', 'def f(value: str): pass'),
        ('flask', 'def f(value): pass'),
        ('django', 'def f(request, value): pass'),
    )
}
_DYN_EXPECTED_DUMP = {
    'flask': ast.dump(_expr('jsonify'), include_attributes=False),
    'django': ast.dump(_expr('JsonResponse'), include_attributes=False),
}
_DYN_VALUE_DUMP = ast.dump(_expr('value'), include_attributes=False)
_DYN_APP_GET_DUMP = ast.dump(_expr('app.get'), include_attributes=False)
_DYN_URLPATTERNS_DUMP = ast.dump(_stmt('urlpatterns = []').targets[0], include_attributes=False)
_DYN_PATH_DUMP = ast.dump(_expr('path'), include_attributes=False)

# A distinct operation from the static route contract: no mixed modules yet.
def recognize_dynamic(framework, source):
    if framework in NATIVE_WEB: return recognize_native_dynamic(framework,source)
    if framework not in SOURCE_WEB or len(source)>250000:
        raise Unsupported('dynamic web source unavailable or too large')
    body = _canonical_python_web_body(framework, source, 3, 'expected canonical framework imports and initialization')
    functions=body[2:-1] if framework=='django' else body[2:]
    views={}; routes={}; names=set()
    route_re = _DYN_ROUTE_RES[framework]
    sig_dump = _DYN_SIG_DUMPS[framework]
    seen_prefixes_lower = set()
    def add(pattern,key):
        # Fixed, non-reserved prefixes and a single final parameter. Path
        # argument domain excludes encoded, slash, Unicode and empty values.
        match=route_re.fullmatch(pattern)
        if not match: raise Unsupported('expected static prefix and one final string path parameter named value')
        prefix=('/' if framework=='django' else '')+match[1]
        prefix_l = prefix.lower()
        if prefix.split('/')[1].lower() in ('docs','redoc','openapi','static','swagger','error') or prefix_l in seen_prefixes_lower:
            raise Unsupported('reserved or duplicate route prefix')
        seen_prefixes_lower.add(prefix_l)
        routes[prefix]=key
    for fn in functions:
        if not isinstance(fn,ast.FunctionDef) or fn.name in names or fn.name.startswith('__') or fn.name in ('app','urlpatterns','FastAPI','Flask','jsonify','JsonResponse','path','str') or fn.returns or getattr(fn,'type_params',[]) or len(fn.body)!=1 or not isinstance(fn.body[0],ast.Return):
            raise Unsupported('expected unique single-return handlers')
        names.add(fn.name)
        if ast.dump(fn.args, include_attributes=False) != sig_dump: raise Unsupported('dynamic handler signature unsupported')
        value=fn.body[0].value
        if framework!='fastapi':
            if not isinstance(value,ast.Call) or ast.dump(value.func, include_attributes=False) != _DYN_EXPECTED_DUMP[framework] or len(value.args)!=1 or value.keywords:
                raise Unsupported('expected framework JSON response with no options')
            value=value.args[0]
        if not isinstance(value,ast.Dict) or len(value.keys)!=1 or not isinstance(value.keys[0],ast.Constant) or type(value.keys[0].value) is not str or not _DYN_KEY_RE.fullmatch(value.keys[0].value) or ast.dump(value.values[0], include_attributes=False) != _DYN_VALUE_DUMP:
            raise Unsupported('expected literal single-key object containing value')
        key=value.keys[0].value
        if framework=='django':
            if fn.decorator_list: raise Unsupported('unexpected Django decorator')
            views[fn.name]=key; continue
        if len(fn.decorator_list)!=1: raise Unsupported('expected GET decorator')
        dec=fn.decorator_list[0]
        if not isinstance(dec,ast.Call) or ast.dump(dec.func, include_attributes=False) != _DYN_APP_GET_DUMP or len(dec.args)!=1 or dec.keywords or not isinstance(dec.args[0],ast.Constant) or type(dec.args[0].value) is not str:
            raise Unsupported('expected literal GET route')
        add(dec.args[0].value,key)
    if framework=='django':
        table=body[-1]
        if not isinstance(table,ast.Assign) or len(table.targets)!=1 or ast.dump(table.targets[0], include_attributes=False) != _DYN_URLPATTERNS_DUMP or not isinstance(table.value,ast.List): raise Unsupported('expected literal urlpatterns')
        used=set()
        for item in table.value.elts:
            if not isinstance(item,ast.Call) or ast.dump(item.func, include_attributes=False) != _DYN_PATH_DUMP or len(item.args)!=2 or item.keywords or not isinstance(item.args[0],ast.Constant) or type(item.args[0].value) is not str or not isinstance(item.args[1],ast.Name) or item.args[1].id not in views:
                raise Unsupported('invalid Django dynamic path')
            used.add(item.args[1].id); add(item.args[0].value,views[item.args[1].id])
        if used!=set(views): raise Unsupported('unbound view')
    if not 1<=len(routes)<=128: raise Unsupported('route count must be 1..128')
    return routes


def emit_dynamic(framework,routes):
    if framework not in WEB: raise Unsupported('dynamic web target unavailable')
    from universal_migrator.frameworks.versions import VERSIONS
    # Reuse existing pinned manifests and standalone settings.
    files=emit_web(framework,{})
    lit=json.dumps
    if framework in SOURCE_WEB:
        parts = [_PYTHON_WEB_SETUP[framework]]
        for i,(prefix,key) in enumerate(routes.items()):
            obj='{'+repr(key)+': value}'
            if framework=='fastapi': parts.append(f'\n@app.get({prefix+"/{value}"!r})\ndef route_{i}(value: str):\n    return {obj}\n')
            elif framework=='flask': parts.append(f'\n@app.get({prefix+"/<value>"!r})\ndef route_{i}(value):\n    return jsonify({obj})\n')
            else: parts.append(f'\ndef route_{i}(request, value):\n    return JsonResponse({obj})\n')
        if framework=='django':
            parts.append('\nurlpatterns = [\n'+''.join(f'    path({prefix[1:]+"/<str:value>"!r}, route_{i}),\n' for i,prefix in enumerate(routes))+']\n')
            files['urls.py']=''.join(parts)
        else: files['app.py']=''.join(parts)
    elif framework=='spring':
        parts = [files['src/main/java/migration/Application.java'].rsplit('}',1)[0]]
        for i,(prefix,key) in enumerate(routes.items()):
            if len((prefix+'/{value}').encode('ascii'))>=65535:
                raise Unsupported('dynamic route exceeds JVM string constant limit')
            parts.append(f' @GetMapping(value={lit(prefix+"/{value}")}, produces="application/json")\n public java.util.Map<String,String> route{i}(@PathVariable("value") String value) {{ return java.util.Map.of({lit(key)},value); }}\n')
        parts.append('}\n')
        files['src/main/java/migration/Application.java']=''.join(parts)
    elif framework=='aspnet':
        parts = [files['Program.cs'].rsplit('app.Run();',1)[0]]
        for prefix,key in routes.items():
            parts.append(f'app.MapGet({lit(prefix+"/{value}")}, (string value) => Results.Json(new System.Collections.Generic.Dictionary<string,string> {{ [{lit(key)}] = value }}));\n')
        parts.append('app.Run();\n')
        files['Program.cs']=''.join(parts)
    else:
        parts = ['use axum::{Router, routing::get, extract::Path, Json};\n#[tokio::main]\nasync fn main() {\n let app = Router::new()\n']
        for prefix,key in routes.items():
            parts.append(f'  .route({lit(prefix+"/{value}")}, get(|Path(value): Path<String>| async move {{ Json(serde_json::json!({{{lit(key)}: value}})) }}))\n')
        parts.append(' ;\n let listener = tokio::net::TcpListener::bind("127.0.0.1:3000").await.unwrap();\n axum::serve(listener, app).await.unwrap();\n}\n')
        files['src/main.rs']=''.join(parts); files['Cargo.toml']+=f'serde_json="{VERSIONS["serde_json"]}"\n'
    return files


def recognize_native_dynamic(framework,source):
    if framework not in NATIVE_WEB or len(source)>250000: raise Unsupported('native dynamic source unavailable or too large')
    routes={}
    seen_lower = set()
    try:
        for m in _NATIVE_DYN_RES[framework].finditer(source):
            path=json.loads(m[1]); key=json.loads(m[2])
            match=_NATIVE_DYN_ROUTE_RE.fullmatch(path)
            if not match or not _DYN_KEY_RE.fullmatch(key): raise Unsupported('invalid dynamic route')
            prefix=match[1]
            prefix_l = prefix.lower()
            if prefix.split('/')[1].lower() in ('docs','redoc','openapi','static','swagger','error') or prefix_l in seen_lower: raise Unsupported('reserved or duplicate route')
            seen_lower.add(prefix_l)
            routes[prefix]=key
    except (ValueError,TypeError,RecursionError) as exc:
        raise Unsupported('invalid canonical native dynamic route') from exc
    if not 1<=len(routes)<=128 or emit_dynamic(framework,routes)[_NATIVE_FILES[framework]].strip()!=source.strip():
        raise Unsupported('native dynamic source must exactly match the supported canonical application')
    return routes


def lower_dynamic(source_framework,target_framework,source):
    routes=recognize_dynamic(source_framework,source)
    files=emit_dynamic(target_framework,routes)
    report={'source_framework':source_framework,'target_framework':target_framework,'operation':'dynamic_json_get_string','routes':routes,'verification':'generated; native build and differential execution not performed by this command','source_contract':'canonical Python subset or exact canonical native application; framework dependency and environment preconditions assumed','contract':'Successful GET on exact case-sensitive prefix plus one nonempty ASCII [A-Za-z0-9_-] segment, status 200 and equal parsed one-key JSON object. No other methods, unknown routes, redirects, content negotiation, middleware, auth, headers, deployment, query strings or percent encoding.'}
    return {**{k:v.encode() for k,v in files.items()},'migration-report.json':json_bytes(report)}

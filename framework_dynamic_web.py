"""Restricted dynamic GET routes returning a JSON object with one path value.

Only canonical Python modules are accepted. No source execution, dynamic
imports, implicit coercions, middleware, or arbitrary expressions.
"""
import ast
import json
import re
from frontend import Unsupported
from framework_web import WEB, SOURCE_WEB, NATIVE_WEB, _PYTHON_WEB_SETUP, _NATIVE_FILES, _JSON_STRING, _canonical_python_web_body, _same, _stmt, _expr, emit_web
from migration_io import json_bytes

# A distinct operation from the static route contract: no mixed modules yet.
def recognize_dynamic(framework, source):
    if framework in NATIVE_WEB: return recognize_native_dynamic(framework,source)
    if framework not in SOURCE_WEB or len(source)>250000:
        raise Unsupported('dynamic web source unavailable or too large')
    body = _canonical_python_web_body(framework, source, 3, 'expected canonical framework imports and initialization')
    functions=body[2:-1] if framework=='django' else body[2:]
    views={}; routes={}; names=set()
    def add(pattern,key):
        # Fixed, non-reserved prefixes and a single final parameter. Path
        # argument domain excludes encoded, slash, Unicode and empty values.
        syntax={'fastapi':r'(/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)/\{value\}',
                'flask':r'(/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)/<value>',
                'django':r'([A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)/<str:value>'}[framework]
        match=re.fullmatch(syntax,pattern)
        if not match: raise Unsupported('expected static prefix and one final string path parameter named value')
        prefix=('/' if framework=='django' else '')+match[1]
        if prefix.split('/')[1].lower() in ('docs','redoc','openapi','static','swagger','error') or prefix.lower() in {p.lower() for p in routes}:
            raise Unsupported('reserved or duplicate route prefix')
        routes[prefix]=key
    for fn in functions:
        if not isinstance(fn,ast.FunctionDef) or fn.name in names or fn.name.startswith('__') or fn.name in ('app','urlpatterns','FastAPI','Flask','jsonify','JsonResponse','path','str') or fn.returns or getattr(fn,'type_params',[]) or len(fn.body)!=1 or not isinstance(fn.body[0],ast.Return):
            raise Unsupported('expected unique single-return handlers')
        names.add(fn.name)
        signature={'fastapi':'def f(value: str): pass','flask':'def f(value): pass','django':'def f(request, value): pass'}[framework]
        if not _same(fn.args,ast.parse(signature).body[0].args): raise Unsupported('dynamic handler signature unsupported')
        value=fn.body[0].value
        if framework!='fastapi':
            expected='jsonify' if framework=='flask' else 'JsonResponse'
            if not isinstance(value,ast.Call) or not _same(value.func,_expr(expected)) or len(value.args)!=1 or value.keywords:
                raise Unsupported('expected framework JSON response with no options')
            value=value.args[0]
        if not isinstance(value,ast.Dict) or len(value.keys)!=1 or not isinstance(value.keys[0],ast.Constant) or type(value.keys[0].value) is not str or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}',value.keys[0].value) or not _same(value.values[0],_expr('value')):
            raise Unsupported('expected literal single-key object containing value')
        key=value.keys[0].value
        if framework=='django':
            if fn.decorator_list: raise Unsupported('unexpected Django decorator')
            views[fn.name]=key; continue
        if len(fn.decorator_list)!=1: raise Unsupported('expected GET decorator')
        dec=fn.decorator_list[0]
        if not isinstance(dec,ast.Call) or not _same(dec.func,_expr('app.get')) or len(dec.args)!=1 or dec.keywords or not isinstance(dec.args[0],ast.Constant) or type(dec.args[0].value) is not str:
            raise Unsupported('expected literal GET route')
        add(dec.args[0].value,key)
    if framework=='django':
        table=body[-1]
        if not isinstance(table,ast.Assign) or len(table.targets)!=1 or not _same(table.targets[0],_stmt('urlpatterns = []').targets[0]) or not isinstance(table.value,ast.List): raise Unsupported('expected literal urlpatterns')
        used=set()
        for item in table.value.elts:
            if not isinstance(item,ast.Call) or not _same(item.func,_expr('path')) or len(item.args)!=2 or item.keywords or not isinstance(item.args[0],ast.Constant) or type(item.args[0].value) is not str or not isinstance(item.args[1],ast.Name) or item.args[1].id not in views:
                raise Unsupported('invalid Django dynamic path')
            used.add(item.args[1].id); add(item.args[0].value,views[item.args[1].id])
        if used!=set(views): raise Unsupported('unbound view')
    if not 1<=len(routes)<=128: raise Unsupported('route count must be 1..128')
    return routes


def emit_dynamic(framework,routes):
    if framework not in WEB: raise Unsupported('dynamic web target unavailable')
    # Reuse existing pinned manifests and standalone settings.
    files=emit_web(framework,{})
    lit=json.dumps
    if framework in SOURCE_WEB:
        code=_PYTHON_WEB_SETUP[framework]
        for i,(prefix,key) in enumerate(routes.items()):
            obj='{'+repr(key)+': value}'
            if framework=='fastapi': code+=f'\n@app.get({prefix+"/{value}"!r})\ndef route_{i}(value: str):\n    return {obj}\n'
            elif framework=='flask': code+=f'\n@app.get({prefix+"/<value>"!r})\ndef route_{i}(value):\n    return jsonify({obj})\n'
            else: code+=f'\ndef route_{i}(request, value):\n    return JsonResponse({obj})\n'
        if framework=='django':
            code+='\nurlpatterns = [\n'+''.join(f'    path({prefix[1:]+"/<str:value>"!r}, route_{i}),\n' for i,prefix in enumerate(routes))+']\n'; files['urls.py']=code
        else: files['app.py']=code
    elif framework=='spring':
        code=files['src/main/java/migration/Application.java'].rsplit('}',1)[0]
        for i,(prefix,key) in enumerate(routes.items()):
            if len((prefix+'/{value}').encode('ascii'))>=65535:
                raise Unsupported('dynamic route exceeds JVM string constant limit')
            code+=f' @GetMapping(value={lit(prefix+"/{value}")}, produces="application/json")\n public java.util.Map<String,String> route{i}(@PathVariable("value") String value) {{ return java.util.Map.of({lit(key)},value); }}\n'
        files['src/main/java/migration/Application.java']=code+'}\n'
    elif framework=='aspnet':
        code=files['Program.cs'].rsplit('app.Run();',1)[0]
        for prefix,key in routes.items():
            code+=f'app.MapGet({lit(prefix+"/{value}")}, (string value) => Results.Json(new System.Collections.Generic.Dictionary<string,string> {{ [{lit(key)}] = value }}));\n'
        files['Program.cs']=code+'app.Run();\n'
    else:
        code='use axum::{Router, routing::get, extract::Path, Json};\n#[tokio::main]\nasync fn main() {\n let app = Router::new()\n'
        for prefix,key in routes.items():
            code+=f'  .route({lit(prefix+"/{value}")}, get(|Path(value): Path<String>| async move {{ Json(serde_json::json!({{{lit(key)}: value}})) }}))\n'
        code+=' ;\n let listener = tokio::net::TcpListener::bind("127.0.0.1:3000").await.unwrap();\n axum::serve(listener, app).await.unwrap();\n}\n'
        files['src/main.rs']=code; files['Cargo.toml']+='serde_json="=1.0.145"\n'
    return files


def recognize_native_dynamic(framework,source):
    if framework not in NATIVE_WEB or len(source)>250000: raise Unsupported('native dynamic source unavailable or too large')
    q=_JSON_STRING
    patterns={
        'spring':rf'@GetMapping\(value=({q}), produces="application/json"\)\n public java\.util\.Map<String,String> route\d+\(@PathVariable\("value"\) String value\) \{{ return java\.util\.Map\.of\(({q}),value\); \}}',
        'aspnet':rf'app\.MapGet\(({q}), \(string value\) => Results\.Json\(new System\.Collections\.Generic\.Dictionary<string,string> \{{ \[({q})\] = value \}}\)\);',
        'axum':rf'\.route\(({q}), get\(\|Path\(value\): Path<String>\| async move \{{ Json\(serde_json::json!\(\{{({q}): value\}}\)\) \}}\)\)',
    }
    routes={}
    try:
        for m in re.finditer(patterns[framework],source):
            path=json.loads(m[1]); key=json.loads(m[2])
            match=re.fullmatch(r'(/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)/\{value\}',path)
            if not match or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}',key): raise Unsupported('invalid dynamic route')
            prefix=match[1]
            if prefix.split('/')[1].lower() in ('docs','redoc','openapi','static','swagger','error') or prefix.lower() in {p.lower() for p in routes}: raise Unsupported('reserved or duplicate route')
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

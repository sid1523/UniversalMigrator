"""Closed static JSON GET application contract; not a general web application port."""
import ast
import json
import re
from frontend import Unsupported
from dotnet import TARGET_FRAMEWORK
from universal_migrator.frameworks.versions import PYTHON_WEB_DEPS, VERSIONS
from migration_io import json_bytes

WEB = ('fastapi','flask','django','spring','axum','aspnet')
SOURCE_WEB = ('fastapi','flask','django')
NATIVE_WEB = ('spring','axum','aspnet')
ALL_WEB_SOURCE = SOURCE_WEB + NATIVE_WEB
_PYTHON_WEB_SETUP = {
    'fastapi': 'from fastapi import FastAPI\napp = FastAPI()\n',
    'flask': 'from flask import Flask, jsonify\napp = Flask(__name__, static_folder=None)\n',
    'django': 'from django.http import JsonResponse\nfrom django.urls import path\n',
}


def _same(a,b):
    return ast.dump(a,include_attributes=False)==ast.dump(b,include_attributes=False)


def _stmt(s): return ast.parse(s).body[0]


def _expr(s): return ast.parse(s,mode='eval').body


_STATIC_PATH_RE = re.compile(r'/(?:[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)?')
_SETUP_DUMPS = {
    fw: tuple(ast.dump(stmt, include_attributes=False) for stmt in ast.parse(code).body)
    for fw, code in _PYTHON_WEB_SETUP.items()
}
_STATIC_SIG_DUMPS = {
    True: ast.dump(ast.parse('def f(request): pass').body[0].args, include_attributes=False),
    False: ast.dump(ast.parse('def f(): pass').body[0].args, include_attributes=False),
}
_JSONRESPONSE_DUMP = ast.dump(_expr('JsonResponse'), include_attributes=False)
_FALSE_DUMP = ast.dump(_expr('False'), include_attributes=False)
_APP_GET_DUMP = ast.dump(_expr('app.get'), include_attributes=False)
_JSONIFY_DUMP = ast.dump(_expr('jsonify'), include_attributes=False)
_URLPATTERNS_DUMP = ast.dump(_stmt('urlpatterns = []').targets[0], include_attributes=False)
_PATH_DUMP = ast.dump(_expr('path'), include_attributes=False)


def _canonical_python_web_body(framework, source, minimum, mismatch):
    try: body = ast.parse(source).body
    except SyntaxError as exc: raise Unsupported(str(exc)) from exc
    expected = _SETUP_DUMPS[framework]
    if len(body) < minimum or any(ast.dump(a, include_attributes=False) != b for a, b in zip(body, expected)):
        raise Unsupported(mismatch)
    return body


def _json_value(node, depth=0):
    if depth>16: raise Unsupported('JSON nesting exceeds 16')
    if isinstance(node,ast.Constant):
        v=node.value
        if v is None or type(v) is bool: return v
        if type(v) is int and -(2**31)<=v<2**31: return v
        if type(v) is str and len(v)<=4096 and all(32<=ord(c)<=126 for c in v): return v
    if isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.USub) and isinstance(node.operand,ast.Constant) and type(node.operand.value) is int and 0<=node.operand.value<=2**31: return -node.operand.value
    if isinstance(node,ast.List) and len(node.elts)<=1024: return [_json_value(v,depth+1) for v in node.elts]
    if isinstance(node,ast.Dict) and len(node.keys)<=1024:
        result={}
        for k,v in zip(node.keys,node.values):
            key=_json_value(k,depth+1)
            if type(key) is not str or key in result: raise Unsupported('JSON requires unique literal string keys')
            result[key]=_json_value(v,depth+1)
        return result
    raise Unsupported('unsupported JSON literal')


def _path(p):
    if type(p) is not str or not _STATIC_PATH_RE.fullmatch(p) or p in ('/docs','/redoc','/openapi.json','/static','/docs/oauth2-redirect'):
        raise Unsupported('route must be a literal non-reserved static path')
    return p


def recognize_web(framework, source):
    if framework in NATIVE_WEB: return recognize_native_web(framework,source)
    if framework not in SOURCE_WEB: raise Unsupported('web source frontend unavailable')
    if len(source)>250000: raise Unsupported('web source exceeds size bound')
    minimum = 4 if framework == 'django' else 3
    mismatch = 'expected canonical Django imports' if framework == 'django' else 'expected canonical imports and app initialization'
    body = _canonical_python_web_body(framework, source, minimum, mismatch)
    routes={}; names=set()
    if framework in ('fastapi','flask'):
        funcs=body[2:]
    else:
        funcs=body[2:-1]; table=body[-1]; views={}
    for fn in funcs:
        if not isinstance(fn,ast.FunctionDef) or fn.name in names or fn.name.startswith('__') or fn.name in ('app','urlpatterns','FastAPI','Flask','jsonify','JsonResponse','path') or fn.returns or getattr(fn,'type_params',[]) or len(fn.body)!=1 or not isinstance(fn.body[0],ast.Return): raise Unsupported('only unique single-return synchronous handlers supported')
        names.add(fn.name)
        if ast.dump(fn.args, include_attributes=False) != _STATIC_SIG_DUMPS[framework=='django']: raise Unsupported('handler signature unsupported')
        val=fn.body[0].value
        if framework=='django':
            if fn.decorator_list or not isinstance(val,ast.Call) or ast.dump(val.func, include_attributes=False) != _JSONRESPONSE_DUMP or len(val.args)!=1 or len(val.keywords)!=1 or val.keywords[0].arg!='safe' or ast.dump(val.keywords[0].value, include_attributes=False) != _FALSE_DUMP: raise Unsupported('expected JsonResponse(value, safe=False)')
            views[fn.name]=_json_value(val.args[0]); continue
        if len(fn.decorator_list)!=1: raise Unsupported('expected one GET decorator')
        dec=fn.decorator_list[0]
        if not isinstance(dec,ast.Call) or ast.dump(dec.func, include_attributes=False) != _APP_GET_DUMP or len(dec.args)!=1 or dec.keywords or not isinstance(dec.args[0],ast.Constant): raise Unsupported('expected @app.get(literal)')
        path=_path(dec.args[0].value)
        if framework=='flask':
            if not isinstance(val,ast.Call) or ast.dump(val.func, include_attributes=False) != _JSONIFY_DUMP or len(val.args)!=1 or val.keywords: raise Unsupported('expected jsonify(literal)')
            val=val.args[0]
        if path in routes: raise Unsupported('duplicate route')
        routes[path]=_json_value(val)
    if framework=='django':
        if not isinstance(table,ast.Assign) or len(table.targets)!=1 or ast.dump(table.targets[0], include_attributes=False) != _URLPATTERNS_DUMP or not isinstance(table.value,ast.List): raise Unsupported('expected literal urlpatterns')
        for item in table.value.elts:
            if not isinstance(item,ast.Call) or ast.dump(item.func, include_attributes=False) != _PATH_DUMP or len(item.args)!=2 or item.keywords or not isinstance(item.args[0],ast.Constant) or type(item.args[0].value) is not str or not isinstance(item.args[1],ast.Name) or item.args[1].id not in views: raise Unsupported('unsupported Django URL pattern')
            path=_path('/'+item.args[0].value)
            if path in routes: raise Unsupported('duplicate route')
            routes[path]=views[item.args[1].id]
        if {item.args[1].id for item in table.value.elts}!=set(views): raise Unsupported('unbound Django view')
    if len({p.lower() for p in routes}) != len(routes): raise Unsupported('case-insensitive route collision')
    if not routes or len(routes)>128: raise Unsupported('route count must be 1..128')
    return routes


def emit_web(framework,routes):
    if framework not in WEB: raise Unsupported('web target unavailable')
    if framework in SOURCE_WEB:
        parts = [_PYTHON_WEB_SETUP[framework]]
        dep = PYTHON_WEB_DEPS[framework] + '\n'
        for i,(p,v) in enumerate(routes.items()):
            if framework=='django': parts.append(f'\ndef route_{i}(request):\n    return JsonResponse({v!r}, safe=False)\n')
            else: parts.append(f'\n@app.get({p!r})\ndef route_{i}():\n    return '+(f'jsonify({v!r})' if framework=='flask' else repr(v))+'\n')
        if framework=='django':
            parts.append('\nurlpatterns = [\n'+''.join(f'    path({p[1:]!r}, route_{i}),\n' for i,p in enumerate(routes)) + ']\n')
            return {'urls.py':''.join(parts),'settings.py':'import os\nSECRET_KEY = os.environ["DJANGO_SECRET_KEY"]\nROOT_URLCONF = "urls"\nALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]\n','requirements.txt':dep}
        return {'app.py':''.join(parts),'requirements.txt':dep}
    def wire(v): return json.dumps(v,ensure_ascii=True,separators=(',',':'))
    def literal(v): return json.dumps(v,ensure_ascii=True)
    if framework=='spring':
        parts = ['''package migration;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.web.bind.annotation.*;
import org.springframework.http.*;
@SpringBootApplication
@RestController
public class Application {
 public static void main(String[] args) { SpringApplication.run(Application.class,args); }
''']
        for i,(p,v) in enumerate(routes.items()):
            payload=wire(v)
            # javac rejects literals at 65535 bytes, even though the
            # class-file length field can represent that value. ASCII is exact.
            if len(payload.encode('ascii'))>=65535 or len(p.encode('ascii'))>=65535:
                raise Unsupported('static JSON response exceeds JVM string constant limit')
            parts.append(f' @GetMapping(value={literal(p)}, produces="application/json")\n public ResponseEntity<String> route{i}() {{ return ResponseEntity.ok().contentType(MediaType.APPLICATION_JSON).body({literal(payload)}); }}\n')
        parts.append('}\n')
        return {'src/main/java/migration/Application.java':''.join(parts),'pom.xml':f'''<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion><parent><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-parent</artifactId><version>{VERSIONS["spring_boot"]}</version><relativePath/></parent><groupId>migration</groupId><artifactId>migration</artifactId><version>1.0.0</version><properties><java.version>17</java.version></properties><dependencies><dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-web</artifactId></dependency></dependencies><build><plugins><plugin><groupId>org.springframework.boot</groupId><artifactId>spring-boot-maven-plugin</artifactId></plugin></plugins></build></project>\n'''}
    if framework=='aspnet':
        parts = ['var builder = WebApplication.CreateBuilder(args);\nvar app = builder.Build();\n']
        for p,v in routes.items(): parts.append(f'app.MapGet({literal(p)}, () => Results.Text({literal(wire(v))}, "application/json"));\n')
        parts.append('app.Run();\n')
        return {'Program.cs':''.join(parts),'Migration.csproj':f'<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup><TargetFramework>{TARGET_FRAMEWORK}</TargetFramework><ImplicitUsings>enable</ImplicitUsings></PropertyGroup></Project>\n'}
    parts = ['use axum::{Router, routing::get, http::header};\n#[tokio::main]\nasync fn main() {\n let app = Router::new()\n']
    for p,v in routes.items(): parts.append(f'  .route({literal(p)}, get(|| async {{ ([(header::CONTENT_TYPE, "application/json")], {literal(wire(v))}) }}))\n')
    parts.append(' ;\n let listener = tokio::net::TcpListener::bind("127.0.0.1:3000").await.unwrap();\n axum::serve(listener, app).await.unwrap();\n}\n')
    return {'src/main.rs':''.join(parts),'Cargo.toml':f'[package]\nname="migration"\nversion="0.1.0"\nedition="2021"\n[dependencies]\naxum="{VERSIONS["axum"]}"\ntokio={{version="{VERSIONS["tokio"]}",features=["macros","rt-multi-thread","net"]}}\n'}


# Native source acceptance is deliberately limited to canonical generated
# applications. Extract candidate literals, validate the same domain as Python,
# and require byte-for-byte canonical reconstruction (outer whitespace excepted).
# An extra handler, middleware, import or changed response cannot pass this check.
_JSON_STRING=r'"(?:[^"\\\x00-\x1f]|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*"'
_NATIVE_FILES={'spring':'src/main/java/migration/Application.java','axum':'src/main.rs','aspnet':'Program.cs'}

def recognize_native_web(framework,source):
    if framework not in NATIVE_WEB or len(source)>250000: raise Unsupported('native web source unavailable or too large')
    q=_JSON_STRING
    patterns={
        'spring':rf'@GetMapping\(value=({q}), produces="application/json"\)\n public ResponseEntity<String> route\d+\(\) \{{ return ResponseEntity\.ok\(\)\.contentType\(MediaType\.APPLICATION_JSON\)\.body\(({q})\); \}}',
        'aspnet':rf'app\.MapGet\(({q}), \(\) => Results\.Text\(({q}), "application/json"\)\);',
        'axum':rf'\.route\(({q}), get\(\|\| async \{{ \(\[\(header::CONTENT_TYPE, "application/json"\)\], ({q})\) \}}\)\)',
    }
    routes={}
    try:
        for m in re.finditer(patterns[framework],source):
            path=_path(json.loads(m[1])); value=json.loads(json.loads(m[2]))
            if path.lower() in {p.lower() for p in routes}: raise Unsupported('duplicate route')
            # repr is generated only from JSON primitives, never executed.
            routes[path]=_json_value(ast.parse(repr(value),mode='eval').body)
    except (ValueError,SyntaxError,RecursionError,TypeError) as exc:
        raise Unsupported('invalid canonical native JSON route') from exc
    if not 1<=len(routes)<=128 or emit_web(framework,routes)[_NATIVE_FILES[framework]].strip()!=source.strip():
        raise Unsupported('native web source must exactly match the supported canonical application')
    return routes


def lower_web(source_framework,target_framework,source):
    routes=recognize_web(source_framework,source)
    files=emit_web(target_framework,routes)
    report={'source_framework':source_framework,'target_framework':target_framework,'operation':'static_json_get','routes':routes,'verification':'generated; native build and differential execution not performed by this command','source_contract':'canonical Python subset or exact canonical native application; framework dependency and environment preconditions assumed', 'contract':'GET on exact declared path, successful 200 response with application/json and equal parsed JSON, in a fresh standalone app; no claim about other HTTP methods, unknown routes, redirects, middleware, auth, docs, settings, content negotiation, headers, deployment, or byte representation'}
    return {**{k:v.encode() for k,v in files.items()},'migration-report.json':json_bytes(report)}

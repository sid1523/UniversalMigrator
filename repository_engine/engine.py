"""Repository orchestration and conservative target-specific planning."""
from collections import Counter, defaultdict
from pathlib import Path
import hashlib
import json
from .model import Graph, STAGES
from .inventory import inventory, Limits
from .builds import Builds
from .sources import ParseCache, resolve


def analyze(root, *, limits=Limits(), cache=None, attach=None):
    root=Path(root).absolute(); graph=Graph(); facts={}; manifests={}
    cache=cache if cache is not None else ParseCache()
    for fid,data in inventory(root,graph,limits):
        node=graph.nodes[fid]
        if node['build_system']: manifests[fid]=data
        if node['language'] and not node['build_system']:
            try: facts[fid]=cache.parse(node['language'],data)
            except (UnicodeError,SyntaxError,ValueError,RecursionError,ImportError) as exc:
                node['parse_status']='rejected'; graph.diag(fid,'SOURCE_ANALYSIS_REJECTED',str(exc))
    from .requirements import expand
    expand(root,graph,manifests,limits)
    builds=Builds(graph,manifests); builds.run()
    if attach is not None: attach(graph)
    resolve(graph,facts)
    from .resolution import enrich
    enrich(graph)
    # Compilation commands are separate from linker targets, with exact local paths.
    contexts=defaultdict(list)
    for ident,node in list(graph.nodes.items()):
        if node['kind']!='compile-unit': continue
        directory=Path(node['directory']); source=Path(node['file'])
        if not directory.is_absolute(): graph.diag(ident,'COMPILE_DIRECTORY_UNRESOLVED',node['directory']); continue
        try:
            candidate=(directory/source).resolve().relative_to(root.resolve()).as_posix()
        except (ValueError,OSError,RuntimeError): graph.diag(ident,'COMPILE_PATH_UNRESOLVED',node['file']); continue
        if candidate in builds.files:
            fid=builds.files[candidate]; graph.edge(ident,fid,'source'); contexts[fid].append(ident)
            graph.edge(fid,ident,'compile-context-candidate')
            # Include options are recorded per compilation unit; no cross-config merge
            # or compiler-preprocessor claim. A missing include remains unresolved.
            opts=node.get('option_evidence',{}); info=facts.get(fid,{})
            for imp in info.get('imports',[]):
                if 'quoted' not in imp: continue
                search=([str((root/candidate).parent)]+opts.get('quote_include_dirs',[]) if imp['quoted'] else [])+opts.get('include_dirs',[])+opts.get('system_include_dirs',[])
                for d in search:
                    try: local=(directory/d/imp['module']).resolve().relative_to(root.resolve()).as_posix()
                    except (ValueError,OSError,RuntimeError): continue
                    if local in builds.files: graph.edge(ident,builds.files[local],'include-candidate',str(imp['line']))
            graph.diag(ident,'COMPILE_CONTEXT_UNEVALUATED','recorded command; compiler semantics and target membership not verified')
        else: graph.diag(ident,'COMPILE_PATH_UNRESOLVED',candidate)
    for fid,variants in sorted(contexts.items()):
        if len(variants)>1: graph.diag(fid,'MULTIPLE_COMPILE_CONTEXTS',str(len(variants)))
    # A standalone entry is a candidate, not a proof that the build consists of one file.
    memberships={e.target for e in graph.edges if e.kind in ('source','source-candidate') and graph.nodes[e.source]['kind']=='target'}
    for fid,info in sorted(facts.items()):
        node=graph.nodes[fid]
        if info['entry'] and fid not in memberships:
            tid='entry:'+node['path']; graph.node(tid,'target',name=node['path'],language=node['language'],target_type='entry-candidate')
            graph.edge('repository',tid,'declares'); graph.edge(tid,fid,'source-candidate')
            graph.diag(tid,'BUILD_MEMBERSHIP_UNVERIFIED','standalone entry candidate; not a complete build target')
    return graph


FOLLOW={'source','source-candidate','imports','includes','module','depends','links','manifest','build-input','lock-candidate','resource-candidate','compiler-observation','compiler-dependency','observed-call','reported-declaration','compile-context-candidate','include-candidate','project-reference','lock-version-candidate','lock-unverified-candidate','subdirectory-manifest','lock-manifest','python-call-evidence','binding-candidate','definition-owner','requirements-include','constraint-manifest','resolved-package','declares-symbol','call-site'}

TARGET_SCOPED_DIAGNOSTICS={'COMPILER_LINK_CANDIDATE_MISSING','COMPILER_LINK_CANDIDATE_AMBIGUOUS'}
FRAMEWORK_ECOSYSTEMS={'pypi':'python','uv-lock':'python','poetry-lock':'python','cargo':'rust',
                      'cargo-lock':'rust','maven':'java','gradle':'java','nuget':'csharp'}


def plan(graph, target_language=None, *, max_memberships=1000000):
    targets = sorted(ident for ident, node in graph.nodes.items() if node['kind'] == 'target')
    if not targets:
        return []

    # Project-to-project membership edges are inventory relations, not target dependencies.
    # Every target gets its own project metadata and dependency evidence, but does
    # not automatically acquire unrelated sibling targets.
    adjacency = defaultdict(set)
    outgoing = defaultdict(list)
    for edge in sorted(graph.edges):
        source_is_project = graph.nodes[edge.source]['kind'] == 'project'
        if edge.kind in FOLLOW and not (edge.kind == 'module' and source_is_project):
            adjacency[edge.source].add(edge.target)
        if edge.kind == 'declares' and source_is_project:
            adjacency[edge.target].add(edge.source)
        outgoing[edge.source].append((edge.kind, edge.target, edge.evidence))
    diagnostics = defaultdict(list)
    for d in sorted(graph.diagnostics): diagnostics[d.owner].append((d.code,d.detail))
    from framework_catalog import _match as framework_matches
    frameworks = {}
    for ident,node in graph.nodes.items():
        if node['kind']=='dependency' and (language := FRAMEWORK_ECOSYSTEMS.get(node.get('ecosystem'))):
            choices=sorted(framework_matches(language,node['name']))
            if choices: frameworks[ident]=choices
    encoder = json.JSONEncoder(sort_keys=True, separators=(',', ':'))
    complete_records = {}
    result=[]; memberships=0
    for ident in targets:
        try:
            closure = graph.closure(ident, adjacency=adjacency,
                                    max_nodes=max_memberships - memberships)
        except ValueError as exc:
            raise ValueError('target closure aggregate membership limit exceeded') from exc
        memberships+=len(closure)
        ordered = sorted(closure)
        files=[x for x in ordered if graph.nodes[x]['kind']=='file']
        deps=[x for x in ordered if graph.nodes[x]['kind'] in ('dependency','external-reference')]
        def target_diagnostics(n):
            return [(code,detail) for code,detail in diagnostics.get(n, ())
                    if code not in TARGET_SCOPED_DIAGNOSTICS or detail==ident]
        repository_diagnostics = target_diagnostics('repository')
        blockers = {code for code, _ in repository_diagnostics}
        fingerprint = hashlib.sha256()
        for n in ordered:
            edges = outgoing.get(n, ())
            local_edges = [edge for edge in edges
                           if (edge[2] == ident if edge[0] == 'compiler-link-candidate'
                               else edge[1] in closure)]
            local_diagnostics = target_diagnostics(n)
            blockers.update(code for code, _ in local_diagnostics)
            # Full records can be reused across targets. Records with filtered
            # evidence must always be rendered against the current closure.
            reusable = (len(targets) > 1 and len(local_edges) == len(edges)
                        and len(local_diagnostics) == len(diagnostics.get(n, ())))
            encoded = complete_records.get(n) if reusable else None
            if encoded is None:
                encoded = encoder.encode((n, graph.nodes[n], local_edges, local_diagnostics)).encode() + b'\n'
                if reusable:
                    complete_records[n] = encoded
            fingerprint.update(encoded)
        fingerprint.update(json.dumps(repository_diagnostics,sort_keys=True).encode())
        stages={stage:'not_attempted' for stage in STAGES}; stages['discovery']='partial_evidence'; stages['dependency_resolution']='unverified'; stages['parsing']='partial_evidence'; stages['symbol_resolution']='unverified'
        actions=[{'node':f,'action':'retain_pending_semantic_validation'} for f in files]+[{'node':d,'action':'reject_unverified_dependency_mapping'} for d in deps]
        result.append({'target':ident,'requested_language':target_language,'status':'REVIEW_REQUIRED', 'candidate_files':files,'closure_nodes':ordered,'input_fingerprint':fingerprint.hexdigest(),'dependencies':deps,'blockers':sorted(blockers),'actions':actions,'stages':stages,'success_category':None,
                       'framework_candidates':{dep:frameworks[dep] for dep in deps if dep in frameworks}})
    return result


def report(graph, target_language=None):
    r=graph.report(); r['plans']=plan(graph,target_language)
    projects=[v for v in graph.nodes.values() if v['kind']=='project']
    roots={v['root'] for v in projects}; languages={v['language'] for v in graph.nodes.values() if v['kind']=='file' and v.get('language') and not v['language'].endswith('-header')}
    r['layout_evidence']={'project_roots':sorted(roots),'multiple_project_roots':len(roots)>1,'mixed_language_candidates':len(languages)>1,'workspace_manifests':sorted(v['manifest'] for v in projects if 'workspace' in v),'target_kinds':dict(sorted(Counter(v['target_type'] for v in graph.nodes.values() if v['kind']=='target').items()))}
    r['summary']={'file_count':sum(v['kind']=='file' for v in graph.nodes.values()),'languages':dict(sorted(Counter(v['language'] for v in graph.nodes.values() if v['kind']=='file' and v.get('language')).items())),
                  'systems':dict(sorted(Counter(v['system'] for v in graph.nodes.values() if v['kind']=='project').items())), 'target_count':len(r['plans']), 'diagnostics':dict(sorted(Counter(d.code for d in graph.diagnostics).items())), 'verified_migrations':0}
    return r

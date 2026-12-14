"""Repository orchestration and conservative target-specific planning."""
from collections import Counter, defaultdict
from pathlib import Path
import hashlib
import json
from .model import DIAGNOSTIC_ORDER, EDGE_ORDER, Graph, STAGES
from .inventory import inventory, Limits
from .builds import Builds
from .sources import ParseCache, resolve


_DEFAULT_LIMITS = Limits()


def analyze(root, *, limits=_DEFAULT_LIMITS, cache=None, attach=None):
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
    root_resolved = root.resolve()
    resolved_dir_cache = {}
    contexts=defaultdict(list)
    for ident,node in list(graph.nodes.items()):
        if node['kind']!='compile-unit': continue
        directory=Path(node['directory']); source=Path(node['file'])
        if not directory.is_absolute(): graph.diag(ident,'COMPILE_DIRECTORY_UNRESOLVED',node['directory']); continue
        try:
            candidate=(directory/source).resolve().relative_to(root_resolved).as_posix()
        except (ValueError,OSError,RuntimeError): graph.diag(ident,'COMPILE_PATH_UNRESOLVED',node['file']); continue
        if candidate in builds.files:
            fid=builds.files[candidate]; graph.edge(ident,fid,'source'); contexts[fid].append(ident)
            graph.edge(fid,ident,'compile-context-candidate')
            # Include options are recorded per compilation unit; no cross-config merge
            # or compiler-preprocessor claim. A missing include remains unresolved.
            opts=node.get('option_evidence',{}); info=facts.get(fid,{})
            parent_dir = str((root/candidate).parent)
            q_dirs = [parent_dir] + opts.get('quote_include_dirs',[])
            base_dirs = opts.get('include_dirs',[]) + opts.get('system_include_dirs',[])
            for imp in info.get('imports',[]):
                if 'quoted' not in imp: continue
                search = q_dirs + base_dirs if imp['quoted'] else base_dirs
                mod = imp['module']
                for d in search:
                    key = (directory, d)
                    base_d = resolved_dir_cache.get(key)
                    if base_d is None:
                        try:
                            base_d = (directory / d).resolve()
                        except (ValueError, OSError, RuntimeError):
                            base_d = False
                        resolved_dir_cache[key] = base_d
                    if base_d is False:
                        continue
                    try: local=(base_d/mod).resolve().relative_to(root_resolved).as_posix()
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
_PLAN_ENCODER = json.JSONEncoder(sort_keys=True, separators=(',', ':'))


def plan(graph, target_language=None, *, max_memberships=1000000):
    from framework_catalog import _match as framework_matches

    nodes = graph.nodes
    targets = []
    frameworks = {}
    for ident, node in nodes.items():
        kind = node['kind']
        if kind == 'target':
            targets.append(ident)
        elif kind == 'dependency' and (language := FRAMEWORK_ECOSYSTEMS.get(node.get('ecosystem'))):
            choices = sorted(framework_matches(language, node['name']))
            if choices:
                frameworks[ident] = choices
    if not targets:
        return []
    targets.sort()

    # Project-to-project membership edges are inventory relations, not target dependencies.
    # Every target gets its own project metadata and dependency evidence, but does
    # not automatically acquire unrelated sibling targets.
    adjacency = defaultdict(set)
    outgoing = defaultdict(list)
    for edge in sorted(graph.edges, key=EDGE_ORDER):
        source_is_project = nodes[edge.source]['kind'] == 'project'
        if edge.kind in FOLLOW and not (edge.kind == 'module' and source_is_project):
            adjacency[edge.source].add(edge.target)
        if edge.kind == 'declares' and source_is_project:
            adjacency[edge.target].add(edge.source)
        outgoing[edge.source].append((edge.kind, edge.target, edge.evidence))
    diagnostics = defaultdict(list)
    for d in sorted(graph.diagnostics, key=DIAGNOSTIC_ORDER):
        diagnostics[d.owner].append((d.code, d.detail))
    encoder_encode = _PLAN_ENCODER.encode
    complete_records = {}
    multi_target = len(targets) > 1
    result=[]; memberships=0
    stages_template = {stage: 'not_attempted' for stage in STAGES}
    stages_template['discovery'] = 'partial_evidence'
    stages_template['dependency_resolution'] = 'unverified'
    stages_template['parsing'] = 'partial_evidence'
    stages_template['symbol_resolution'] = 'unverified'
    for ident in targets:
        try:
            closure = graph.closure(ident, adjacency=adjacency,
                                    max_nodes=max_memberships - memberships)
        except ValueError as exc:
            raise ValueError('target closure aggregate membership limit exceeded') from exc
        memberships+=len(closure)
        ordered = sorted(closure)
        files = []
        deps = []
        actions_files = []
        actions_deps = []
        repository_diagnostics = [
            (code, detail) for code, detail in diagnostics.get('repository', ())
            if code not in TARGET_SCOPED_DIAGNOSTICS or detail == ident
        ]
        blockers = {code for code, _ in repository_diagnostics}
        fingerprint = hashlib.sha256()
        for n in ordered:
            node_data = nodes[n]
            nkind = node_data['kind']
            if nkind == 'file':
                files.append(n)
                actions_files.append({'node': n, 'action': 'retain_pending_semantic_validation'})
            elif nkind in ('dependency', 'external-reference'):
                deps.append(n)
                actions_deps.append({'node': n, 'action': 'reject_unverified_dependency_mapping'})
            edges = outgoing.get(n, ())
            local_edges = [edge for edge in edges
                           if (edge[2] == ident if edge[0] == 'compiler-link-candidate'
                               else edge[1] in closure)]
            raw_diags = diagnostics.get(n, ())
            local_diagnostics = [
                (code, detail) for code, detail in raw_diags
                if code not in TARGET_SCOPED_DIAGNOSTICS or detail == ident
            ]
            for code, _ in local_diagnostics:
                blockers.add(code)
            # Full records can be reused across targets. Records with filtered
            # evidence must always be rendered against the current closure.
            reusable = (multi_target and len(local_edges) == len(edges)
                        and len(local_diagnostics) == len(raw_diags))
            encoded = complete_records.get(n) if reusable else None
            if encoded is None:
                encoded = encoder_encode((n, node_data, local_edges, local_diagnostics)).encode() + b'\n'
                if reusable:
                    complete_records[n] = encoded
            fingerprint.update(encoded)
        fingerprint.update(json.dumps(repository_diagnostics,sort_keys=True).encode())
        actions = actions_files + actions_deps
        result.append({'target':ident,'requested_language':target_language,'status':'REVIEW_REQUIRED', 'candidate_files':files,'closure_nodes':ordered,'input_fingerprint':fingerprint.hexdigest(),'dependencies':deps,'blockers':sorted(blockers),'actions':actions,'stages':dict(stages_template),'success_category':None,
                       'framework_candidates':{dep:frameworks[dep] for dep in deps if dep in frameworks}})
    return result


def report(graph, target_language=None):
    r=graph.report(); r['plans']=plan(graph,target_language)
    roots=set(); languages=set(); workspace_manifests=[]; target_kinds=Counter(); lang_counts=Counter(); sys_counts=Counter(); file_count=0
    for v in graph.nodes.values():
        kind = v['kind']
        if kind == 'project':
            roots.add(v['root'])
            if 'workspace' in v:
                workspace_manifests.append(v['manifest'])
            sys_counts[v['system']] += 1
        elif kind == 'file':
            file_count += 1
            lang = v.get('language')
            if lang:
                lang_counts[lang] += 1
                if not lang.endswith('-header'):
                    languages.add(lang)
        elif kind == 'target':
            target_kinds[v['target_type']] += 1
    r['layout_evidence']={'project_roots':sorted(roots),'multiple_project_roots':len(roots)>1,'mixed_language_candidates':len(languages)>1,'workspace_manifests':sorted(workspace_manifests),'target_kinds':dict(sorted(target_kinds.items()))}
    r['summary']={'file_count':file_count,'languages':dict(sorted(lang_counts.items())),
                  'systems':dict(sorted(sys_counts.items())), 'target_count':len(r['plans']), 'diagnostics':dict(sorted(Counter(d.code for d in graph.diagnostics).items())), 'verified_migrations':0}
    return r

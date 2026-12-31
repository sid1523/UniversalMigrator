"""Repository orchestration and conservative target-specific planning."""
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from .builds import Builds
from .inventory import Limits, inventory
from .model import DIAGNOSTIC_ORDER, EDGE_ORDER, STAGES, Graph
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


def target_closures(graph, *, target=None, max_memberships=1000000):
    """Yield target membership without constructing actions or fingerprints."""
    nodes = graph.nodes
    if target is None:
        targets = sorted(n for n, data in nodes.items() if data['kind'] == 'target')
    elif nodes.get(target, {}).get('kind') == 'target':
        targets = [target]
    else:
        raise ValueError('unknown target')
    # Project-to-project membership edges are inventory relations, not target dependencies.
    # Every target gets its own project metadata and dependency evidence, but does
    # not automatically acquire unrelated sibling targets.
    adjacency = defaultdict(list)
    for edge in graph.edges:
        source_is_project = nodes[edge.source]['kind'] == 'project'
        if edge.kind in FOLLOW and not (edge.kind == 'module' and source_is_project):
            adjacency[edge.source].append(edge.target)
        if edge.kind == 'declares' and source_is_project:
            adjacency[edge.target].append(edge.source)
    for ident in targets:
        try:
            closure = graph.closure(ident, adjacency=adjacency, max_nodes=max_memberships)
        except ValueError as exc:
            raise ValueError('target closure aggregate membership limit exceeded') from exc
        max_memberships -= len(closure)
        yield ident, closure


def _included(edge, closure, ident):
    return edge.evidence == ident if edge.kind == 'compiler-link-candidate' else edge.target in closure


def _local_edges(edges, closure, ident, indexes):
    # Wide projects declare thousands of siblings. Probe the smaller closure
    # instead of scanning all declarations once per sibling.
    if len(edges) > max(32, 2 * len(closure)):
        source = edges[0].source
        if source not in indexes:
            by_target, by_scope = defaultdict(list), defaultdict(list)
            for e in edges:
                if e.kind == 'compiler-link-candidate':
                    by_scope[e.evidence].append(e)
                else:
                    by_target[e.target].append(e)
            indexes[source] = by_target, by_scope
        by_target, by_scope = indexes[source]
        local = [e for n in closure for e in by_target.get(n, ())]
        local.extend(by_scope.get(ident, ()))
        local.sort(key=EDGE_ORDER)
        return [(e.kind, e.target, e.evidence) for e in local]
    return [(e.kind, e.target, e.evidence) for e in edges if _included(e, closure, ident)]


def plan(graph, target_language=None, *, max_memberships=1000000):
    return list(iter_plans(graph, target_language, max_memberships=max_memberships))


def plan_target(graph, target, target_language=None):
    if target is None:
        raise ValueError('unknown target')
    return next(iter_plans(graph, target_language, target=target))


def iter_plans(graph, target_language=None, *, target=None, max_memberships=1000000, summary_only=False):
    """Stream plans, optionally omitting presentation data for schedule and impact."""
    from universal_migrator.frameworks.catalog import _match as framework_matches

    nodes = graph.nodes
    closures = target_closures(graph, target=target, max_memberships=max_memberships)
    scope = None
    if target is not None:
        selected = next(closures)
        scope = selected[1]
        closures = (selected,)
        target_count = 1
    else:
        target_count = sum(node['kind'] == 'target' for node in nodes.values())
    if not target_count:
        return
    outgoing = defaultdict(list)
    for edge in graph.edges:
        if scope is None or (edge.source in scope and _included(edge, scope, target)):
            outgoing[edge.source].append(edge)
    for edges in outgoing.values():
        if len(edges) > 1:
            edges.sort(key=EDGE_ORDER)
    indexes = {}
    diagnostics, scoped = defaultdict(list), defaultdict(list)
    relevant = (d for d in graph.diagnostics if scope is None or d.owner in scope or d.owner == 'repository')
    for d in sorted(relevant, key=DIAGNOSTIC_ORDER):
        if d.code in TARGET_SCOPED_DIAGNOSTICS:
            scoped[d.owner, d.detail].append((d.code, d.detail))
        else:
            diagnostics[d.owner].append((d.code, d.detail))

    def local_diagnostics(owner, ident):
        common = diagnostics.get(owner, ())
        extra = scoped.get((owner, ident)) if scoped else None
        return sorted((*common, *extra)) if extra else common

    encoder_encode = _PLAN_ENCODER.encode
    complete_records = {}
    cache_budget = 16 * 1024 * 1024 if target_count > 1 else 0
    frameworks = {}
    stages_template = {stage: 'not_attempted' for stage in STAGES}
    stages_template['discovery'] = 'partial_evidence'
    stages_template['dependency_resolution'] = 'unverified'
    stages_template['parsing'] = 'partial_evidence'
    stages_template['symbol_resolution'] = 'unverified'
    repository_common = json.dumps(diagnostics.get('repository', ()), sort_keys=True).encode()
    for ident, closure in closures:
        ordered = sorted(closure)
        files = []
        deps = []
        repository_diagnostics = local_diagnostics('repository', ident)
        blockers = {code for code, _ in repository_diagnostics}
        fingerprint = hashlib.sha256()
        for n in ordered:
            node_data = nodes[n]
            nkind = node_data['kind']
            if not summary_only and nkind == 'file':
                files.append(n)
            elif not summary_only and nkind in ('dependency', 'external-reference'):
                deps.append(n)
                if nkind == 'dependency' and n not in frameworks:
                    language = FRAMEWORK_ECOSYSTEMS.get(node_data.get('ecosystem'))
                    frameworks[n] = sorted(framework_matches(language, node_data['name'])) if language else []
            edges = outgoing.get(n, ())
            if not edges and not diagnostics and not scoped and (cached := complete_records.get(n)):
                fingerprint.update(cached)
                continue
            local_edges = _local_edges(edges, closure, ident, indexes) if edges else []
            diags = local_diagnostics(n, ident)
            for code, _ in diags:
                blockers.add(code)
            # Full records can be reused across targets. Records with filtered
            # evidence must always be rendered against the current closure.
            reusable = len(local_edges) == len(edges) and (not scoped or (n, ident) not in scoped)
            encoded = complete_records.get(n) if reusable else None
            if encoded is None:
                encoded = encoder_encode((n, node_data, local_edges, diags)).encode() + b'\n'
                # Retain bytes only after a second visit shows the node is shared.
                if reusable and cache_budget >= 128:
                    if n not in complete_records:
                        complete_records[n] = None
                        cache_budget -= 128
                    elif len(encoded) <= cache_budget:
                        complete_records[n] = encoded
                        cache_budget -= len(encoded)
            fingerprint.update(encoded)
        if scoped and ('repository', ident) in scoped:
            fingerprint.update(json.dumps(repository_diagnostics, sort_keys=True).encode())
        else:
            fingerprint.update(repository_common)
        result = {'target': ident, 'closure_nodes': ordered, 'input_fingerprint': fingerprint.hexdigest(),
                  'blockers': sorted(blockers)}
        if not summary_only:
            actions = [{'node': n, 'action': 'retain_pending_semantic_validation'} for n in files]
            actions.extend({'node': n, 'action': 'reject_unverified_dependency_mapping'} for n in deps)
            result.update(requested_language=target_language, status='REVIEW_REQUIRED', candidate_files=files,
                          dependencies=deps, actions=actions, stages=dict(stages_template), success_category=None,
                          framework_candidates={dep: frameworks[dep] for dep in deps if frameworks.get(dep)})
        yield result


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

"""Static manifest orchestration and atomic graph updates."""
import configparser
import hashlib
import json
from bisect import bisect_left
from collections import ChainMap
from copy import copy, deepcopy
from pathlib import PurePosixPath as P
from xml.etree.ElementTree import ParseError

from . import (
    jvm_manifests,
    msbuild_manifests,
    native_manifests,
    node_manifests,
    package_locks,
    python_manifests,
)
from .build_paths import rel as rel
from .build_paths import xml as xml
from .cargo_manifest import cargo
from .model import Graph

READERS = {
    'cargo': cargo,
    'python-project': python_manifests.python_project,
    'requirements': python_manifests.requirements,
    'setuptools': python_manifests.setuptools,
    'cargo-lock': package_locks.lock,
    'poetry-lock': package_locks.lock,
    'uv-lock': package_locks.lock,
    'nuget-lock': package_locks.nuget_lock,
    'npm': node_manifests.npm,
    'maven': jvm_manifests.maven,
    'ant': jvm_manifests.ant,
    'gradle': jvm_manifests.gradle,
    'msbuild-project': msbuild_manifests.msbuild,
    'msbuild': msbuild_manifests.msbuild,
    'solution': msbuild_manifests.solution,
    'nuget': msbuild_manifests.nuget,
    'compile-db': native_manifests.compile_db,
    'cmake': native_manifests.cmake,
    'ninja': native_manifests.ninja,
    'make': native_manifests.make,
    'autotools': native_manifests.make,
    'bazel': native_manifests.bazel,
    'meson': native_manifests.meson,
}


class Builds:
    def __init__(self, graph, manifests):
        self.g = graph
        self.manifests = manifests
        self.files = {node['path']: ident for ident, node in graph.nodes.items() if node['kind'] == 'file'}
        self.paths = sorted(self.files)
        self.projects = {}
        self.targets = {}

    def paths_with_prefix(self, prefix):
        index = bisect_left(self.paths, prefix)
        while index < len(self.paths) and self.paths[index].startswith(prefix):
            yield self.paths[index]
            index += 1

    def sources_with_prefix(self, prefix, language):
        for path in self.paths_with_prefix(prefix):
            ident = self.files[path]
            if self.g.nodes[ident]['language'] == language:
                yield path, ident

    def edit_node(self, ident):
        nodes = self.g.nodes
        if isinstance(nodes, ChainMap) and ident not in nodes.maps[0]:
            nodes[ident] = deepcopy(nodes[ident])
        return nodes[ident]

    def project(self, fid):
        if fid in self.projects: return self.projects[fid]
        f = self.g.nodes[fid]; base = str(P(f['path']).parent)
        ident = 'project:'+f['path']
        self.g.node(ident,'project',root=base,system=f['build_system'],manifest=f['path'])
        self.g.edge('repository',ident,'contains'); self.g.edge(ident,fid,'manifest')
        self.projects[fid] = ident
        return ident

    def target(self, project, name, kind, language, **attrs):
        ident = 'target:'+project.removeprefix('project:')+'#'+str(name)
        self.g.node(ident,'target',name=str(name),target_type=kind,language=language,**attrs)
        self.g.edge(project,ident,'declares'); self.targets[(project,str(name))]=ident
        return ident

    def _ensure_target(self, project, name, kind, language, diag_code, **attrs):
        key = (project, str(name))
        if key in self.targets:
            t = self.targets[key]
            self.g.diag(t, diag_code, str(name))
            return t, True
        return self.target(project, name, kind, language, **attrs), False

    def file(self, owner, base, name, kind='source'):
        try: path=rel(base,name)
        except ValueError as exc: self.g.diag(owner,'PATH_UNRESOLVED',exc); return
        if path in self.files: self.g.edge(owner,self.files[path],kind)
        else: self.g.diag(owner,'FILE_NOT_FOUND',path)

    def dep(self, owner, ecosystem, name, constraint='', scope='runtime', **attrs):
        if not isinstance(name,str) or not name: raise ValueError('invalid dependency name')
        spec = {'ecosystem':ecosystem,'name':name,'constraint':str(constraint),'scope':scope,'declared_by':owner,**attrs}
        key = hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()
        ident = 'dependency:'+key
        self.g.node(ident,'dependency',**spec)
        self.g.edge(owner,ident,'depends')
        return ident

    def run(self):
        for fid, data in sorted(self.manifests.items()):
            system = self.g.nodes[fid]['build_system']
            project = self.project(fid)
            reader = READERS.get(system)
            if reader is None:
                self.g.diag(project, 'BUILD_SYSTEM_UNEVALUATED', system + ' detected; no static evaluator implemented')
                continue

            # Reads see earlier manifests, while writes stay local until this reader succeeds.
            draft = copy(self)
            draft.g = Graph(ChainMap({}, self.g.nodes))
            draft.projects = ChainMap({}, self.projects)
            draft.targets = ChainMap({}, self.targets)
            try:
                reader(draft, fid, data)
            except (ValueError, TypeError, KeyError, AttributeError, IndexError,
                    ParseError, configparser.Error, RecursionError, SyntaxError) as exc:
                self.g.diag(project, 'MANIFEST_REJECTED', str(exc))
                continue
            self.g.nodes.update(draft.g.nodes.maps[0])
            self.g.edges.update(draft.g.edges)
            self.g.diagnostics.update(draft.g.diagnostics)
            self.projects.update(draft.projects.maps[0])
            self.targets.update(draft.targets.maps[0])

        # Associate explicit manifest edges with their corresponding project.
        for e in sorted(self.g.edges):
            if e.kind in ('manifest','subdirectory-manifest') and e.target in self.projects and e.source!=self.projects[e.target]:
                self.g.edge(e.source,self.projects[e.target],'module')
                if self.g.nodes[e.source].get('system')=='requirements' and self.g.nodes[self.projects[e.target]].get('system')=='requirements': self.g.edge(e.source,self.projects[e.target],'requirements-include')

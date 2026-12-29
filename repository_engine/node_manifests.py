"""Static reader for package.json."""
import json
from pathlib import PurePosixPath as P

SCOPES = {'dependencies': 'runtime', 'devDependencies': 'dev', 'peerDependencies': 'peer', 'optionalDependencies': 'optional'}


def npm(builds, fid, data):
    manifest = json.loads(data.decode('utf-8-sig'))
    project = builds.project(fid)
    base = builds.g.nodes[project]['root']
    builds.edit_node(project)['metadata'] = {k: manifest[k] for k in ('name', 'version', 'type', 'main') if isinstance(manifest.get(k), str)}
    for table, scope in SCOPES.items():
        for name, constraint in manifest.get(table, {}).items():
            builds.dep(project, 'npm', name, constraint, scope)

    nested = {str(P(path).parent) + '/' for path in builds.files if P(path).name == 'package.json'}
    prefix = '' if base == '.' else base + '/'
    nested = [folder for folder in nested if folder != './' and folder != prefix and folder.startswith(prefix)]
    sources = {}
    for language in ('typescript', 'javascript'):
        for path, ident in builds.sources_with_prefix(prefix, language):
            if (builds.g.nodes[ident]['role'] == 'production-candidate' and not path.endswith(('.d.ts', '.d.mts', '.d.cts'))
                    and not path.startswith(tuple(nested))):
                sources[path] = (language, ident)
    if sources:
        typed = any(language == 'typescript' for language, _ in sources.values())
        target = builds.target(project, manifest.get('name') or P(base).name or 'package', 'package', 'typescript' if typed else 'javascript')
        for _, ident in sorted(sources.values()):
            builds.g.edge(target, ident, 'source')
    builds.g.diag(project, 'NODE_PACKAGING_UNEVALUATED', 'bundler, exports map and scripts not evaluated')

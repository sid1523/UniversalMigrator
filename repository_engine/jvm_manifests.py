"""Static Maven, Gradle and Ant evidence."""
import re

from .build_paths import rel, xml

_GRADLE_DEP_RE = re.compile(
    r'(?m)^\s*(implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly)\s*\(?\s*["\']([^"\'\n]+)["\']'
)


def maven(builds,fid,data):
    d=xml(data); p=builds.project(fid); base=builds.g.nodes[p]['root']
    builds.edit_node(p)['coordinates']={k:d.findtext(k) for k in ('groupId','artifactId','version','packaging')}
    for module in d.findall('./modules/module'):
        builds.file(p,base,(module.text or '').strip()+'/pom.xml','manifest')
    parent=d.find('parent')
    if parent is not None:
        path=parent.findtext('relativePath',default='../pom.xml')
        if path: builds.file(p,base,path,'manifest')
        builds.dep(p,'maven',(parent.findtext('groupId') or '')+':'+(parent.findtext('artifactId') or ''),parent.findtext('version',''),'parent')
    for path,default in (('./dependencies/dependency','compile'),('./dependencyManagement/dependencies/dependency','managed')):
        for dep in d.findall(path):
            name=dep.findtext('groupId','')+':'+dep.findtext('artifactId','')
            builds.dep(p,'maven',name,dep.findtext('version',''),dep.findtext('scope',default),optional=dep.findtext('optional','false'),type=dep.findtext('type','jar'),classifier=dep.findtext('classifier',''),exclusions=[x.findtext('groupId','')+':'+x.findtext('artifactId','') for x in dep.findall('./exclusions/exclusion')])
    packaging=d.findtext('packaging','jar')
    if packaging!='pom':
        t=builds.target(p,d.findtext('artifactId','main'),packaging,'java')
        src_rel=rel(base,d.findtext('./build/sourceDirectory','src/main/java'))
        src='' if src_rel=='.' else src_rel+'/'
        for _,f in builds.sources_with_prefix(src,'java'):
            builds.g.edge(t,f,'source-candidate')
    builds.g.diag(p,'MAVEN_MODEL_UNEVALUATED','parent properties, profiles, plugins, effective scopes and generated sources unresolved')


def ant(builds,fid,data):
    p=builds.project(fid); base=builds.g.nodes[p]['root']; root=xml(data)
    builds.edit_node(p)['default_target']=root.get('default')
    for item in root.findall('target'):
        name=item.get('name')
        if not name: continue
        t, _ = builds._ensure_target(p,name,'ant-target','java','ANT_DUPLICATE_TARGET',tasks=[x.tag for x in item],condition={k:item.get(k) for k in ('if','unless') if item.get(k)})
        for javac in item.findall('javac'):
            src=javac.get('srcdir','')
            if not src or '$' in src: builds.g.diag(t,'ANT_SOURCE_UNRESOLVED',src); continue
            src_rel=rel(base,src)
            prefix='' if src_rel=='.' else src_rel+'/'
            for _,f in builds.sources_with_prefix(prefix,'java'):
                builds.g.edge(t,f,'source-candidate')
    for item in root.findall('target'):
        t=builds.targets.get((p,item.get('name')))
        if t:
            for name in item.get('depends','').split(','):
                name=name.strip()
                if name and (p,name) in builds.targets: builds.g.edge(t,builds.targets[p,name],'links')
                elif name: builds.g.diag(t,'ANT_TARGET_UNRESOLVED',name)
    builds.g.diag(p,'ANT_MODEL_UNEVALUATED','tasks, includes, properties and classpaths not evaluated')


def gradle(builds,fid,data):
    p=builds.project(fid); text=data.decode('utf-8-sig')
    # Only line-oriented literal declaration candidates; Groovy/Kotlin semantics
    # and comments are not evaluated. Do not use these to authorize migration.
    for m in _GRADLE_DEP_RE.finditer(text):
        parts=m[2].split(':')
        if len(parts)==3 and '$' not in m[2]: builds.dep(p,'maven',':'.join(parts[:2]),parts[2],m[1],evidence='gradle-lexical-candidate')
    builds.g.diag(p,'GRADLE_MODEL_UNEVALUATED','literal dependency candidates only; scripts, plugins, settings and resolution not evaluated')

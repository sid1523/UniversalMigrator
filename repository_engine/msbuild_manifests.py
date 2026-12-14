"""Static MSBuild, solution and NuGet evidence."""
from pathlib import PurePosixPath as P
import re

from .build_paths import xml

_SLN_PROJECT_RE = re.compile(r'(?m)^Project\([^\n]*?\)\s*=\s*"[^"\n]*",\s*"([^"\n]+)"')


def msbuild(builds,fid,data):
    d=xml(data); p=builds.project(fid); base=builds.g.nodes[p]['root']; f=builds.g.nodes[fid]
    builds.edit_node(p)['sdk']=d.get('Sdk','')
    builds.edit_node(p)['properties']=[{'name':n.tag,'value':n.text or '', 'condition':n.get('Condition',group.get('Condition',''))} for group in d.findall('PropertyGroup') for n in group]
    for group in d.findall('ItemGroup'):
        for item in group:
            cond=item.get('Condition',group.get('Condition','')); inc=item.get('Include') or item.get('Update') or ''
            if item.tag in ('PackageReference','PackageVersion','Reference') and inc:
                builds.dep(p,'nuget' if item.tag!='Reference' else 'assembly',inc,item.get('Version',item.findtext('Version','')),condition=cond,reference_kind=item.tag)
            elif item.tag=='ProjectReference' and inc: builds.file(p,base,inc.replace('\\','/'),'manifest')
    if f['build_system']=='msbuild-project':
        kind=d.findtext('./PropertyGroup/OutputType','Library'); language='csharp' if P(f['path']).suffix=='.csproj' else None
        t=builds.target(p,P(f['path']).stem,kind,language)
        explicit=d.findall('./ItemGroup/Compile')
        has_sdk=bool(d.get('Sdk') or d.find('Sdk') is not None)
        default=d.findtext('./PropertyGroup/EnableDefaultCompileItems','true').strip().lower()!='false' and has_sdk
        if default and language=='csharp':
            prefix='' if base=='.' else base+'/'
            for path,fid2 in builds.sources_with_prefix(prefix,'csharp'):
                if not set(P(path[len(prefix):]).parts)&{'bin','obj'}:
                    builds.g.edge(t,fid2,'source-candidate')
        for item in explicit:
            value=item.get('Include')
            if value:
                if any(ch in value for ch in ('*','?')):
                    builds.g.diag(t,'COMPILE_ITEM_UNEVALUATED',str(item.attrib))
                else:
                    builds.file(t,base,value.replace('\\','/'),'source-candidate')
            if item.get('Remove') or item.get('Update'): builds.g.diag(t,'COMPILE_ITEM_UNEVALUATED',str(item.attrib))
    builds.g.diag(p,'MSBUILD_MODEL_UNEVALUATED','conditions, imported props/targets, globs, generators and SDK defaults require evaluation')


def solution(builds,fid,data):
    p=builds.project(fid); base=builds.g.nodes[p]['root']; text=data.decode('utf-8-sig')
    if builds.g.nodes[fid]['path'].endswith('.slnx'):
        for item in xml(data).iter('Project'):
            if item.get('Path'): builds.file(p,base,item.get('Path').replace('\\','/'),'manifest')
    else:
        for m in _SLN_PROJECT_RE.finditer(text):
            path=m[1].replace('\\','/')
            if path.endswith(('.csproj','.fsproj','.vbproj')): builds.file(p,base,path,'manifest')
    builds.g.diag(p,'SOLUTION_CONFIGURATION_UNEVALUATED','solution configuration and project selection not evaluated')


def nuget(builds,fid,data):
    p=builds.project(fid); root=xml(data)
    for item in root.findall('package'):
        if item.get('id'): builds.dep(p,'nuget',item.get('id'),item.get('version',''),framework=item.get('targetFramework',''))
    builds.g.diag(p,'NUGET_CONFIGURATION_UNEVALUATED','package sources, credentials and configuration not evaluated or exported')

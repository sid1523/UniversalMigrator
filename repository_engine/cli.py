"""Read-only inventory, build graph and migration plan CLI."""
import argparse
import json
import sqlite3
import sys
from importlib import import_module
from pathlib import Path

from universal_migrator.io import json_bytes, write_new_directory

from .engine import analyze, report
from .inventory import Limits, read_manifest

_COMMANDS={
    'link':('.linked_console','main'),
    'cxx-port':('.cxx_target','main'), 'generate':('.generate','main'),
    'ninja-collect':(None,'ninja_collect_main'), 'java-collect':(None,'java_collect_main'),
    'corpus':('.corpus','main'), 'snapshot':('.verification','snapshot_main'),
    'observe':('.verification','observe_main'), 'verify':('.verification','main'),
    'verify-suite':('.suite','main'), 'discover-suite':('.suite','discover_main'),
    'schedule':('.schedule','main'), 'impact':('.impact','main'),
    'auto-handoff':(None,'auto_handoff_main'), 'handoff':(None,'handoff_main'),
}


def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in _COMMANDS:
        module, name = _COMMANDS[argv[0]]
        handler = globals()[name] if module is None else getattr(import_module(module,__package__),name)
        return handler(argv[1:])
    p=argparse.ArgumentParser(
        prog='umig repository',
        description=__doc__,
        epilog='Subcommands (run "umig repository <command> --help"):\n  ' + ', '.join(sorted(_COMMANDS)),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument('root',type=Path); p.add_argument('output',type=Path)
    p.add_argument('--cmake-reply',type=Path,action='append',default=[],help='existing CMake File API index JSON; no CMake execution')
    p.add_argument('--cargo-metadata',type=Path,action='append',default=[],help='existing Cargo metadata --format-version 1 JSON')
    p.add_argument('--msbuild-items',type=Path,action='append',default=[],help='existing MSBuild evaluated properties/items JSON')
    p.add_argument('--nuget-assets',type=Path,action='append',default=[],help='existing NuGet project.assets.json')
    p.add_argument('--ninja-evidence',type=Path,action='append',default=[],help='existing Ninja input-closure JSON')
    p.add_argument('--java-evidence',type=Path,action='append',default=[],help='existing javac attribution JSON')
    p.add_argument('--maven-tree',nargs=2,action='append',default=[],metavar=('POM','JSON'),help='resolved Maven dependency:tree JSON for repository-relative POM')
    p.add_argument('--meson-targets',nargs=2,action='append',default=[],metavar=('BUILD_DIR','JSON'),help='existing Meson intro-targets.json')
    p.add_argument('--compiler-evidence',type=Path,action='append',default=[],help='existing analyze api JSON report; no compiler execution')
    p.add_argument('--cache',type=Path,help='trusted local SQLite parse cache outside source tree')
    p.add_argument('--cache-bytes',type=int,default=128*1024*1024)
    p.add_argument('--to',choices=('c','cpp','rust','java','csharp','python'))
    p.add_argument('--max-files',type=int,default=100000); p.add_argument('--max-file-bytes',type=int,default=2*1024*1024); p.add_argument('--max-total-bytes',type=int,default=256*1024*1024)
    a=p.parse_args(argv)
    try:
        root=a.root.resolve(); output=a.output.resolve()
        if output.is_relative_to(root): raise ValueError('output must be outside repository')
        limits=Limits(a.max_files,a.max_file_bytes,a.max_total_bytes)
        def attach_observed(graph):
            if a.cmake_reply:
                from .cmake_evidence import attach as attach_cmake
                for index in a.cmake_reply: attach_cmake(graph,a.root,index)
            if a.cargo_metadata or a.nuget_assets or a.msbuild_items:
                from .evaluated import cargo, connect_msbuild, load, msbuild, nuget
                for path in a.cargo_metadata: cargo(graph,a.root,load(path))
                for path in a.nuget_assets: nuget(graph,a.root,load(path))
                for path in a.msbuild_items: msbuild(graph,a.root,load(path))
                if a.msbuild_items: connect_msbuild(graph)
            if a.maven_tree or a.meson_targets or a.ninja_evidence:
                from .evaluated import load
                from .ninja_evidence import attach as attach_ninja
                for path in a.ninja_evidence: attach_ninja(graph,a.root,load(path))
                from .jvm_meson import maven_tree, meson_targets
                for pom,path in a.maven_tree: maven_tree(graph,a.root,pom,load(path))
                for build,path in a.meson_targets: meson_targets(graph,a.root,build,load(path))
        if a.cache:
            from .cache import PersistentParseCache
            if a.cache.resolve().is_relative_to(root) or a.cache.resolve().is_relative_to(output): raise ValueError('cache must be outside source and output directories')
            with PersistentParseCache(a.cache,max_disk_bytes=a.cache_bytes) as cache:
                graph=analyze(a.root,limits=limits,cache=cache,attach=attach_observed)
                print(json.dumps({'parse_cache_hits':cache.hits,'disk_hits':cache.disk_hits,'disk_writes':cache.disk_writes,'disk_rejections':cache.disk_rejections},sort_keys=True),file=sys.stderr)
        else: graph=analyze(a.root,limits=limits,attach=attach_observed)
        if a.java_evidence:
            from .evaluated import load
            from .java_evidence import attach as attach_java
            for path in a.java_evidence: attach_java(graph,a.root,load(path))
        if a.compiler_evidence:
            from .compiler_evidence import attach
            for evidence in a.compiler_evidence:
                attach(graph,a.root,read_manifest(evidence,32*1024*1024))
            from .compiler_evidence import link_candidates
            link_candidates(graph)
        r=report(graph,a.to)
        write_new_directory(a.output,{'repository-report.json':json_bytes(r)})
        print(json.dumps(r['summary'],sort_keys=True)); return 0
    except (ImportError,OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError,RecursionError,sqlite3.Error) as exc:
        print('repository analysis rejected: '+str(exc),file=sys.stderr); return 2


def handoff_main(argv):
    from universal_migrator.io import write_new_file

    from .handoff import native_flow_manifest
    from .impact import restore
    p=argparse.ArgumentParser(prog='migrator.py repository handoff')
    p.add_argument('root',type=Path); p.add_argument('target_id'); p.add_argument('selection',type=Path); p.add_argument('output',type=Path)
    p.add_argument('--report',type=Path,help='existing repository-report.json with observed build targets')
    a=p.parse_args(argv)
    try:
        if a.output.resolve().is_relative_to(a.root.resolve()): raise ValueError('output must be outside repository')
        config=read_manifest(a.selection,32*1024*1024)
        graph=restore(read_manifest(a.report,128*1024*1024)) if a.report else analyze(a.root)
        result=native_flow_manifest(graph,a.root,a.target_id,config['selections'],config['target_profile'])
        write_new_file(a.output,json_bytes(result)); print('selected-function handoff generated; not a verified migration'); return 0
    except (ValueError,OSError,TypeError,KeyError,AttributeError,RuntimeError,RecursionError) as exc:
        print('handoff rejected: '+str(exc),file=sys.stderr); return 2


def auto_handoff_main(argv):
    from .auto_handoff import propose
    from .impact import restore
    from .inventory import read_manifest
    p=argparse.ArgumentParser(prog='migrator.py repository auto-handoff')
    p.add_argument('root',type=Path); p.add_argument('report',type=Path); p.add_argument('target_id'); p.add_argument('profile',type=Path); p.add_argument('output',type=Path)
    a=p.parse_args(argv)
    try:
        if a.output.resolve().is_relative_to(a.root.resolve()): raise ValueError('output must be outside repository')
        read=lambda path: read_manifest(path,128*1024*1024)
        manifest,evidence=propose(restore(read(a.report)),a.root,a.target_id,read(a.profile))
        write_new_directory(a.output,{'native-selection.json':json_bytes(manifest),'selection-evidence.json':json_bytes(evidence)})
        print('candidate native selection generated; strict native flow revalidation required'); return 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError,RecursionError) as exc:
        print('automatic handoff rejected: '+str(exc),file=sys.stderr); return 2


def java_collect_main(argv):
    import subprocess

    from universal_migrator.io import write_new_file

    from .java_evidence import collect
    p=argparse.ArgumentParser(prog='migrator.py repository java-collect')
    p.add_argument('root',type=Path); p.add_argument('output',type=Path); p.add_argument('files',nargs='+'); p.add_argument('--trusted',action='store_true'); p.add_argument('--timeout',type=int,default=30)
    a=p.parse_args(argv)
    try:
        if a.output.resolve().is_relative_to(a.root.resolve()): raise ValueError('output must be outside repository')
        if not 1<=a.timeout<=120: raise ValueError('timeout outside allowed range')
        write_new_file(a.output,json_bytes(collect(a.root,a.files,trusted=a.trusted,timeout=a.timeout))); return 0
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,subprocess.SubprocessError) as exc:
        print('Java attribution rejected: '+str(exc),file=sys.stderr); return 2


def ninja_collect_main(argv):
    import subprocess

    from universal_migrator.io import write_new_file

    from .ninja_evidence import collect
    p=argparse.ArgumentParser(prog='migrator.py repository ninja-collect')
    p.add_argument('root',type=Path); p.add_argument('build_dir',type=Path); p.add_argument('output',type=Path); p.add_argument('targets',nargs='+'); p.add_argument('--trusted',action='store_true'); p.add_argument('--timeout',type=int,default=15)
    a=p.parse_args(argv)
    try:
        if a.output.resolve().is_relative_to(a.root.resolve()) or a.output.resolve().is_relative_to(a.build_dir.resolve()): raise ValueError('output must be outside source and build directories')
        write_new_file(a.output,json_bytes(collect(a.root,a.build_dir,a.targets,trusted=a.trusted,timeout=a.timeout))); return 0
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,subprocess.SubprocessError) as exc:
        print('Ninja observation rejected: '+str(exc),file=sys.stderr); return 2

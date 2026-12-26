"""Centralized dependency versions and shared manifest builders for framework emitters."""
from universal_migrator.bridges.dotnet import TARGET_FRAMEWORK

VERSIONS = {
    # Python
    'fastapi': '0.128.2',
    'flask': '3.1.2',
    'django': '5.2.8',
    'numpy': '2.3.5',
    'pandas': '2.2.3',
    # Java
    'guava': '33.5.0-jre',
    'jackson': '2.20.1',
    'junit': '5.11.4',
    'hibernate': '6.6.13.Final',
    'spring_boot': '3.5.7',
    'sqlite_jdbc': '3.47.2.0',
    # Rust
    'serde_json': '=1.0.145',
    'axum': '=0.8.6',
    'tokio': '=1.48.0',
    'clap': '=4.5.51',
    'reqwest': '=0.12.24',
    'rusqlite': '0.32',
    'sha2': '0.10',
    'base64': '0.22',
    # C# / .NET
    'newtonsoft_json': '13.0.4',
    'dapper': '2.1.66',
    'efcore': '8.0.11',
    'sqlite_dotnet': '9.0.0',
    'xunit': '2.9.3',
}

PYTHON_WEB_DEPS = {
    'fastapi': f'fastapi=={VERSIONS["fastapi"]}',
    'flask': f'Flask=={VERSIONS["flask"]}',
    'django': f'Django=={VERSIONS["django"]}',
}


def cmake(language, body, links, extra=''):
    ext = 'c' if language == 'C' else 'cpp'
    standard = 'c_std_99' if language == 'C' else 'cxx_std_17'
    return (
        f'cmake_minimum_required(VERSION 3.16)\n'
        f'project(migration {language})\n'
        f'{body}\n'
        f'add_library(migration STATIC migration.{ext})\n'
        f'target_link_libraries(migration PUBLIC {links})\n'
        f'target_compile_features(migration PUBLIC {standard})\n'
        f'{extra}'
    )


def cargo(deps):
    return '[package]\nname="migration"\nversion="0.1.0"\nedition="2021"\n[dependencies]\n' + deps + '\n'


def maven(group, artifact, version):
    return (
        '<project xmlns="http://maven.apache.org/POM/4.0.0">'
        '<modelVersion>4.0.0</modelVersion>'
        '<groupId>migration</groupId><artifactId>migration</artifactId><version>1.0.0</version>'
        '<properties><maven.compiler.source>17</maven.compiler.source>'
        '<maven.compiler.target>17</maven.compiler.target></properties>'
        f'<dependencies><dependency><groupId>{group}</groupId>'
        f'<artifactId>{artifact}</artifactId><version>{version}</version>'
        '</dependency></dependencies></project>\n'
    )


def csproj(*deps, nullable=True):
    option = '<Nullable>enable</Nullable>' if nullable else ''
    refs = ''.join(f'<PackageReference Include="{name}" Version="{version}" />' for name, version in deps)
    return (
        '<Project Sdk="Microsoft.NET.Sdk">'
        f'<PropertyGroup><TargetFramework>{TARGET_FRAMEWORK}</TargetFramework>{option}</PropertyGroup>'
        f'<ItemGroup>{refs}</ItemGroup></Project>\n'
    )


def java(code, group, artifact, version):
    return {'src/main/java/Migration.java': code, 'pom.xml': maven(group, artifact, version)}


def cs(code, *deps, nullable=True):
    return {'Migration.cs': code, 'Migration.csproj': csproj(*deps, nullable=nullable)}


def native(code, lang, body, links, extra=''):
    return {'migration.c' if lang == 'C' else 'migration.cpp': code, 'CMakeLists.txt': cmake(lang, body, links, extra)}


def rust(code, deps):
    return {'src/lib.rs': code, 'Cargo.toml': cargo(deps)}


def native_project(code, lang, find, link):
    ext = 'c' if lang == 'C' else 'cpp'
    return {
        f'migration.{ext}': code,
        'CMakeLists.txt': (
            f'cmake_minimum_required(VERSION 3.16)\n'
            f'project(migration LANGUAGES {lang})\n'
            f'{find}\n'
            f'add_library(migration STATIC migration.{ext})\n'
            f'target_link_libraries(migration PRIVATE {link})\n'
        ),
    }


def java_project(code, group, artifact, version, *, test=False):
    path = 'src/test/java/MigrationTest.java' if test else 'src/main/java/Migration.java'
    scope = '<scope>test</scope>' if test else ''
    return {
        path: code,
        'pom.xml': (
            '<project xmlns="http://maven.apache.org/POM/4.0.0">'
            '<modelVersion>4.0.0</modelVersion>'
            '<groupId>migration</groupId><artifactId>migration</artifactId><version>1.0.0</version>'
            '<properties><maven.compiler.source>17</maven.compiler.source>'
            '<maven.compiler.target>17</maven.compiler.target></properties>'
            f'<dependencies><dependency><groupId>{group}</groupId>'
            f'<artifactId>{artifact}</artifactId><version>{version}</version>{scope}'
            '</dependency></dependencies></project>\n'
        ),
    }


def csharp_project(code, packages, *, nullable=True):
    refs = ''.join(f'<PackageReference Include="{p}" Version="{v}"/>' for p, v in packages)
    null_flag = 'enable' if nullable else 'disable'
    return {
        'Migration.cs': code,
        'Migration.csproj': (
            '<Project Sdk="Microsoft.NET.Sdk">'
            f'<PropertyGroup><TargetFramework>{TARGET_FRAMEWORK}</TargetFramework>'
            f'<Nullable>{null_flag}</Nullable></PropertyGroup>'
            f'<ItemGroup>{refs}</ItemGroup></Project>\n'
        ),
    }


def rust_project(code, deps):
    block = '\n'.join(f'{k} = {v}' for k, v in deps.items())
    return {
        'src/lib.rs': code,
        'Cargo.toml': (
            '[package]\nname = "migration"\nversion = "0.1.0"\nedition = "2021"\n\n'
            f'[dependencies]\n{block}\n'
        ),
    }

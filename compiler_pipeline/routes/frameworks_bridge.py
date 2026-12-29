"""Route-facing bridge over ``universal_migrator.frameworks`` for boundary detection and bindings.

Combines literal manifest inspection from ``universal_migrator.frameworks.catalog``
with bounded JS/TS ``package.json`` and source-import scanning, cross-referenced
against ``frameworks.registry`` (``EXTRA``/``EMITTERS``), ``frameworks.web``,
``frameworks.extensions``, and ``frameworks.versions``.

Returns honest boundary-adapter plans, target framework bindings, and manifest
hints that ``strangle-run`` and flagship routes can consume directly.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat

from compiler_pipeline.routes.stdlib_bridge import normalize_language
from universal_migrator.frameworks import catalog as fw_catalog
from universal_migrator.frameworks import extensions as fw_extensions
from universal_migrator.frameworks import migration as fw_migration
from universal_migrator.frameworks import registry as fw_registry
from universal_migrator.frameworks import versions as fw_versions
from universal_migrator.frameworks import web as fw_web
from universal_migrator.io import is_linked, read_bounded_text

_EXCLUDED_DIRS = frozenset({
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "target",
    "bin",
    "obj",
    "build",
    "dist",
    "__pycache__",
})

_SOURCE_EXTS_BY_LANG: dict[str, tuple[str, ...]] = {
    "python": (".py",),
    "javascript": (".js", ".mjs", ".cjs", ".jsx"),
    "typescript": (".ts", ".mts", ".cts", ".tsx"),
    "java": (".java",),
    "csharp": (".cs",),
    "rust": (".rs",),
    "c": (".c", ".h"),
    "cpp": (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"),
}


@dataclass(frozen=True, slots=True)
class _ExtraFramework:
    key: str
    language: str
    name: str
    package: str
    category: str


# JS/TS ecosystem entries complementing universal_migrator.frameworks.catalog.LIBRARIES
_ECMA_FRAMEWORKS: dict[str, _ExtraFramework] = {
    "express": _ExtraFramework("express", "javascript", "Express", "express", "web"),
    "fastify": _ExtraFramework("fastify", "javascript", "Fastify", "fastify", "web"),
    "koa": _ExtraFramework("koa", "javascript", "Koa", "koa", "web"),
    "nestjs": _ExtraFramework("nestjs", "typescript", "NestJS", "@nestjs/core", "web"),
    "nextjs": _ExtraFramework("nextjs", "typescript", "Next.js", "next", "web"),
    "axios": _ExtraFramework("axios", "javascript", "Axios", "axios", "http"),
    "prisma": _ExtraFramework("prisma", "typescript", "Prisma", "@prisma/client", "orm"),
    "typeorm": _ExtraFramework("typeorm", "typescript", "TypeORM", "typeorm", "orm"),
    "jest": _ExtraFramework("jest", "javascript", "Jest", "jest", "test"),
    "vitest": _ExtraFramework("vitest", "typescript", "Vitest", "vitest", "test"),
}

_NPM_PACKAGE_TO_FRAMEWORK: dict[str, str] = {
    "express": "express",
    "fastify": "fastify",
    "koa": "koa",
    "@nestjs/core": "nestjs",
    "@nestjs/common": "nestjs",
    "next": "nextjs",
    "axios": "axios",
    "@prisma/client": "prisma",
    "prisma": "prisma",
    "typeorm": "typeorm",
    "jest": "jest",
    "vitest": "vitest",
}

_IMPORT_PATTERNS: tuple[tuple[str, tuple[str, ...], re.Pattern[str]], ...] = (
    # Python
    ("flask", ("python",), re.compile(r"^\s*(?:from\s+flask\b|import\s+flask\b)", re.M)),
    ("fastapi", ("python",), re.compile(r"^\s*(?:from\s+fastapi\b|import\s+fastapi\b)", re.M)),
    ("django", ("python",), re.compile(r"^\s*(?:from\s+django\b|import\s+django\b)", re.M)),
    ("numpy", ("python",), re.compile(r"^\s*(?:from\s+numpy\b|import\s+numpy\b)", re.M)),
    ("pandas", ("python",), re.compile(r"^\s*(?:from\s+pandas\b|import\s+pandas\b)", re.M)),
    # JavaScript / TypeScript
    ("express", ("javascript", "typescript"), re.compile(r"""(?:from\s+['"]express['"]|require\(\s*['"]express['"]\s*\))""")),
    ("fastify", ("javascript", "typescript"), re.compile(r"""(?:from\s+['"]fastify['"]|require\(\s*['"]fastify['"]\s*\))""")),
    ("koa", ("javascript", "typescript"), re.compile(r"""(?:from\s+['"]koa['"]|require\(\s*['"]koa['"]\s*\))""")),
    ("nestjs", ("javascript", "typescript"), re.compile(r"""(?:from\s+['"]@nestjs/[^'"]+['"]|require\(\s*['"]@nestjs/[^'"]+['"]\s*\))""")),
    ("nextjs", ("javascript", "typescript"), re.compile(r"""(?:from\s+['"]next(?:/[^'"]+)?['"]|require\(\s*['"]next(?:/[^'"]+)?['"]\s*\))""")),
    ("axios", ("javascript", "typescript"), re.compile(r"""(?:from\s+['"]axios['"]|require\(\s*['"]axios['"]\s*\))""")),
    ("prisma", ("javascript", "typescript"), re.compile(r"""(?:from\s+['"]@prisma/client['"]|require\(\s*['"]@prisma/client['"]\s*\))""")),
    ("typeorm", ("javascript", "typescript"), re.compile(r"""(?:from\s+['"]typeorm['"]|require\(\s*['"]typeorm['"]\s*\))""")),
    ("jest", ("javascript", "typescript"), re.compile(r"""(?:from\s+['"]@jest/globals['"]|require\(\s*['"]jest['"]\s*\))""")),
    ("vitest", ("javascript", "typescript"), re.compile(r"""from\s+['"]vitest['"]""")),
    # Java
    ("spring", ("java",), re.compile(r"^\s*import\s+org\.springframework\.", re.M)),
    ("hibernate", ("java",), re.compile(r"^\s*import\s+(?:org\.hibernate\.|jakarta\.persistence\.)", re.M)),
    ("jackson", ("java",), re.compile(r"^\s*import\s+com\.fasterxml\.jackson\.", re.M)),
    ("junit", ("java",), re.compile(r"^\s*import\s+(?:static\s+)?org\.junit\.", re.M)),
    ("guava", ("java",), re.compile(r"^\s*import\s+com\.google\.common\.", re.M)),
    # C#
    ("aspnet", ("csharp",), re.compile(r"(?:^\s*using\s+Microsoft\.AspNetCore\b|\bWebApplication\.CreateBuilder\b)", re.M)),
    ("efcore", ("csharp",), re.compile(r"^\s*using\s+Microsoft\.EntityFrameworkCore\b", re.M)),
    ("newtonsoft", ("csharp",), re.compile(r"^\s*using\s+Newtonsoft\.Json\b", re.M)),
    ("xunit", ("csharp",), re.compile(r"^\s*using\s+Xunit\b", re.M)),
    ("dapper", ("csharp",), re.compile(r"^\s*using\s+Dapper\b", re.M)),
    # Rust
    ("axum", ("rust",), re.compile(r"^\s*use\s+axum\b", re.M)),
    ("tokio", ("rust",), re.compile(r"(?:^\s*use\s+tokio\b|#\[tokio::main\])", re.M)),
    ("serde", ("rust",), re.compile(r"^\s*use\s+serde(?:_json)?\b", re.M)),
    ("reqwest", ("rust",), re.compile(r"^\s*use\s+reqwest\b", re.M)),
    ("clap", ("rust",), re.compile(r"^\s*use\s+clap\b", re.M)),
    # C / C++
    ("json-c", ("c", "cpp"), re.compile(r'^\s*#\s*include\s*[<"]json-c/', re.M)),
    ("sqlite", ("c", "cpp"), re.compile(r'^\s*#\s*include\s*[<"]sqlite3\.h[>"]', re.M)),
    ("curl", ("c", "cpp"), re.compile(r'^\s*#\s*include\s*[<"]curl/curl\.h[>"]', re.M)),
    ("openssl", ("c", "cpp"), re.compile(r'^\s*#\s*include\s*[<"]openssl/', re.M)),
    ("zlib", ("c", "cpp"), re.compile(r'^\s*#\s*include\s*[<"]zlib\.h[>"]', re.M)),
    ("nlohmann", ("cpp",), re.compile(r'^\s*#\s*include\s*[<"]nlohmann/json\.hpp[>"]', re.M)),
    ("boost", ("cpp",), re.compile(r'^\s*#\s*include\s*[<"]boost/', re.M)),
    ("eigen", ("cpp",), re.compile(r'^\s*#\s*include\s*[<"]Eigen/', re.M)),
    ("opencv", ("cpp",), re.compile(r'^\s*#\s*include\s*[<"]opencv2/', re.M)),
    ("qt", ("cpp",), re.compile(r'^\s*#\s*include\s*[<"]Q[A-Z]\w*[>"]', re.M)),
)

_BOUNDARY_KIND_BY_CATEGORY: dict[str, str] = {
    "web": "http_router",
    "json": "json_codec",
    "orm": "orm_repository",
    "database": "database_gateway",
    "http": "http_client",
    "test": "test_harness",
    "numerical": "numeric_kernel",
    "data": "dataframe_boundary",
    "crypto": "crypto_provider",
    "compression": "compression_codec",
    "async": "async_runtime",
    "cli": "cli_entrypoint",
    "gui": "ui_boundary",
    "vision": "vision_pipeline",
    "general": "utility_library",
}

# Preferred idiomatic target framework per (target_lang, category)
_TARGET_FRAMEWORK_BY_LANG_CATEGORY: dict[tuple[str, str], str] = {
    ("python", "web"): "fastapi",
    ("python", "json"): "flask",
    ("python", "numerical"): "numpy",
    ("python", "data"): "pandas",
    ("java", "web"): "spring",
    ("java", "json"): "jackson",
    ("java", "orm"): "hibernate",
    ("java", "test"): "junit",
    ("java", "general"): "guava",
    ("rust", "web"): "axum",
    ("rust", "json"): "serde",
    ("rust", "http"): "reqwest",
    ("rust", "async"): "tokio",
    ("rust", "cli"): "clap",
    ("csharp", "web"): "aspnet",
    ("csharp", "json"): "newtonsoft",
    ("csharp", "orm"): "efcore",
    ("csharp", "database"): "dapper",
    ("csharp", "test"): "xunit",
    ("c", "json"): "json-c",
    ("c", "database"): "sqlite",
    ("c", "http"): "curl",
    ("c", "crypto"): "openssl",
    ("c", "compression"): "zlib",
    ("cpp", "json"): "nlohmann",
    ("cpp", "numerical"): "eigen",
    ("cpp", "general"): "boost",
    ("cpp", "gui"): "qt",
    ("cpp", "vision"): "opencv",
    ("javascript", "web"): "express",
    ("javascript", "http"): "axios",
    ("javascript", "test"): "jest",
    ("typescript", "web"): "express",
    ("typescript", "http"): "axios",
    ("typescript", "orm"): "prisma",
    ("typescript", "test"): "vitest",
}


def _framework_meta(key: str) -> tuple[str, str, str, str, bool]:
    """Return ``(name, language, package, category, in_catalog)`` for a known framework key."""
    lib = fw_catalog.LIBRARIES.get(key)
    if lib is not None:
        return lib.name, lib.language, lib.package, lib.category, True
    ext = _ECMA_FRAMEWORKS[key]
    return ext.name, ext.language, ext.package, ext.category, False


def _framework_operations(key: str) -> list[str]:
    return sorted(op for op, apis in fw_migration.OPERATIONS.items() if key in apis)


def _pinned_version(framework_key: str) -> str | None:
    version_key = {
        "spring": "spring_boot",
        "serde": "serde_json",
        "newtonsoft": "newtonsoft_json",
    }.get(framework_key, framework_key)
    return fw_versions.VERSIONS.get(version_key)


def _manifest_hint(target_lang: str, target_fw: str) -> dict[str, object]:
    name, _lang, package, category, in_catalog = _framework_meta(target_fw)
    version = _pinned_version(target_fw)
    if target_lang == "python":
        dep = fw_versions.PYTHON_WEB_DEPS.get(target_fw) or (f"{package}=={version}" if version else package)
        return {
            "manifest_file": "requirements.txt",
            "framework": target_fw,
            "name": name,
            "category": category,
            "dependency": dep,
            "version": version,
            "in_catalog": in_catalog,
        }
    if target_lang == "java":
        return {
            "manifest_file": "pom.xml",
            "framework": target_fw,
            "name": name,
            "category": category,
            "dependency": f"{package}:{version}" if version else package,
            "version": version,
            "in_catalog": in_catalog,
        }
    if target_lang == "rust":
        dep = f'{package} = "{version}"' if version else f'{package} = "*"'
        return {
            "manifest_file": "Cargo.toml",
            "framework": target_fw,
            "name": name,
            "category": category,
            "dependency": dep,
            "version": version,
            "in_catalog": in_catalog,
        }
    if target_lang == "csharp":
        if target_fw == "aspnet":
            dep = '<Project Sdk="Microsoft.NET.Sdk.Web">'
        else:
            dep = f'<PackageReference Include="{package}" Version="{version or "*"}" />'
        return {
            "manifest_file": "Migrated.csproj",
            "framework": target_fw,
            "name": name,
            "category": category,
            "dependency": dep,
            "version": version,
            "in_catalog": in_catalog,
        }
    if target_lang in ("javascript", "typescript"):
        return {
            "manifest_file": "package.json",
            "framework": target_fw,
            "name": name,
            "category": category,
            "dependency": f'"{package}": "latest"',
            "version": version,
            "in_catalog": in_catalog,
        }
    # C / C++
    return {
        "manifest_file": "CMakeLists.txt",
        "framework": target_fw,
        "name": name,
        "category": category,
        "dependency": f"find_package({package} REQUIRED)",
        "version": version,
        "in_catalog": in_catalog,
    }


def suggest_target_framework(source_framework: str, target_lang: str) -> dict[str, object] | None:
    """Suggest an idiomatic target framework binding in ``target_lang`` for ``source_framework``."""
    dst = normalize_language(target_lang)
    if source_framework not in fw_catalog.LIBRARIES and source_framework not in _ECMA_FRAMEWORKS:
        return None
    _name, _src_lang, _pkg, category, _in_cat = _framework_meta(source_framework)
    target_fw = _TARGET_FRAMEWORK_BY_LANG_CATEGORY.get((dst, category))
    if target_fw is None:
        return None
    tgt_name, _tlang, tgt_pkg, _tcat, in_catalog = _framework_meta(target_fw)
    src_ops = set(_framework_operations(source_framework))
    tgt_ops = set(_framework_operations(target_fw))
    reusable_ops = sorted(src_ops & tgt_ops)
    web_lower = source_framework in fw_web.ALL_WEB_SOURCE and target_fw in fw_web.WEB
    return {
        "source_framework": source_framework,
        "target_framework": target_fw,
        "target_name": tgt_name,
        "target_language": dst,
        "target_package": tgt_pkg,
        "target_version": _pinned_version(target_fw),
        "category": category,
        "in_catalog": in_catalog,
        "web_lower_supported": web_lower,
        "reusable_operations": reusable_ops,
        "manifest_hint": _manifest_hint(dst, target_fw),
    }


def list_supported_framework_operations(framework: str | None = None) -> list[dict[str, object]]:
    """List framework operations registered across ``frameworks.registry`` and ``frameworks.extensions``."""
    out: list[dict[str, object]] = []
    for item in fw_migration.operation_catalog():
        if framework is not None and framework not in item["frameworks"]:
            continue
        op_name = item["operation"]
        out.append({
            "operation": op_name,
            "types": list(item["types"]),
            "frameworks": sorted(item["frameworks"].keys()),
            "in_registry_extra": op_name in fw_registry.EXTRA,
            "has_emitter": op_name in fw_registry.EMITTERS or op_name in ("json_scalar", "sum_i32", "crc32"),
            "extension_tier": (
                "round6" if op_name in fw_extensions.EXTRA6
                else "round7" if op_name in fw_extensions.EXTRA7
                else "round8" if op_name in fw_extensions.EXTRA8
                else "core_or_round5"
            ),
            "contract": item["contract"],
        })
    return out


def _scan_package_json_and_imports(
    root: Path,
    source_lang: str,
    *,
    max_files: int = 10000,
    max_file_bytes: int = 512 * 1024,
) -> tuple[dict[str, set[str]], dict[str, set[str]], list[dict[str, str]]]:
    """Scan ``package.json`` manifests and source-file imports safely under ``root``."""
    manifest_hits: dict[str, set[str]] = {}
    import_hits: dict[str, set[str]] = {}
    errors: list[dict[str, str]] = []

    exts = set(_SOURCE_EXTS_BY_LANG.get(source_lang, ()))
    if source_lang == "typescript":
        exts.update(_SOURCE_EXTS_BY_LANG["javascript"])
    elif source_lang == "javascript":
        exts.update(_SOURCE_EXTS_BY_LANG["typescript"])

    lang_scope = {source_lang}
    if source_lang in ("javascript", "typescript"):
        lang_scope.update({"javascript", "typescript"})
    elif source_lang in ("c", "cpp"):
        lang_scope.update({"c", "cpp"})

    active_patterns = [
        (fw_key, pattern)
        for fw_key, langs, pattern in _IMPORT_PATTERNS
        if lang_scope.intersection(langs)
    ]

    scanned = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        folder = Path(directory)
        kept_dirs: list[str] = []
        for d in sorted(dirs):
            if d in _EXCLUDED_DIRS:
                continue
            dp = folder / d
            try:
                if is_linked(dp.lstat()):
                    continue
            except OSError:
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        for name in sorted(files):
            path = folder / name
            try:
                st = path.lstat()
                if is_linked(st) or not stat.S_ISREG(st.st_mode):
                    continue
                resolved = path.resolve()
                if not resolved.is_relative_to(root):
                    continue
            except OSError as exc:
                errors.append({"file": str(path), "error": str(exc)})
                continue

            scanned += 1
            if scanned > max_files:
                return manifest_hits, import_hits, errors

            rel = path.relative_to(root).as_posix()

            if name == "package.json":
                try:
                    raw = read_bounded_text(path, max_file_bytes)
                    pkg = json.loads(raw)
                    if isinstance(pkg, dict):
                        for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                            deps = pkg.get(section)
                            if isinstance(deps, dict):
                                for dep_name in deps:
                                    fw_key = _NPM_PACKAGE_TO_FRAMEWORK.get(str(dep_name).lower())
                                    if fw_key is not None:
                                        manifest_hits.setdefault(fw_key, set()).add(rel)
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    errors.append({"file": rel, "error": str(exc)})
                continue

            if path.suffix.lower() not in exts or st.st_size > max_file_bytes:
                continue
            try:
                text = path.read_text(encoding="utf-8-sig", errors="replace")
            except OSError as exc:
                errors.append({"file": rel, "error": str(exc)})
                continue

            for fw_key, pattern in active_patterns:
                if pattern.search(text):
                    import_hits.setdefault(fw_key, set()).add(rel)

    return manifest_hits, import_hits, errors


def detect_framework_boundaries(
    root: Path | str,
    source_lang: str,
    target_lang: str,
) -> dict[str, object]:
    """Detect framework usage under ``root`` and return structured boundary adapters & target bindings.

    Uses ``universal_migrator.frameworks.catalog.inventory`` for manifest evidence
    (Python/Rust/Java/C/C++/C#), supplements with ``package.json`` and source-import
    detection, and cross-references ``frameworks.registry`` / ``frameworks.web`` /
    ``frameworks.extensions`` to produce target framework bindings and manifest hints.
    """
    src = normalize_language(source_lang)
    dst = normalize_language(target_lang)

    root_path = Path(root)
    if not root_path.exists() or not root_path.is_dir():
        raise ValueError(f"framework boundary scan requires an existing directory: {root_path}")
    resolved_root = root_path.resolve()

    inv = fw_catalog.inventory(resolved_root)
    manifest_hits: dict[str, set[str]] = {}
    for ev in inv.get("evidence", []):
        fw_key = str(ev["framework"])
        manifest_hits.setdefault(fw_key, set()).add(str(ev["file"]).replace("\\", "/"))

    extra_manifests, import_hits, scan_errors = _scan_package_json_and_imports(resolved_root, src)
    for fw_key, files in extra_manifests.items():
        manifest_hits.setdefault(fw_key, set()).update(files)

    all_keys = sorted(manifest_hits.keys() | import_hits.keys())

    # Filter to frameworks relevant to source_lang (allowing js<->ts and c<->cpp overlap).
    compatible_src_langs = {src}
    if src in ("javascript", "typescript"):
        compatible_src_langs.update({"javascript", "typescript"})
    elif src in ("c", "cpp"):
        compatible_src_langs.update({"c", "cpp"})

    detected_frameworks: list[dict[str, object]] = []
    boundary_adapters: list[dict[str, object]] = []
    suggested_target_bindings: list[dict[str, object]] = []
    manifest_hints: list[dict[str, object]] = []
    seen_target_bindings: set[tuple[str, str]] = set()
    seen_manifest_hints: set[tuple[str, str]] = set()

    for fw_key in all_keys:
        name, fw_lang, package, category, in_catalog = _framework_meta(fw_key)
        if fw_lang not in compatible_src_langs:
            continue
        m_files = sorted(manifest_hits.get(fw_key, ()))
        s_files = sorted(import_hits.get(fw_key, ()))
        evidence_sources = [label for label, items in (("manifest", m_files), ("import", s_files)) if items]
        supported_ops = _framework_operations(fw_key)
        web_lowerable = fw_key in fw_web.ALL_WEB_SOURCE

        detected_frameworks.append({
            "framework": fw_key,
            "name": name,
            "language": fw_lang,
            "category": category,
            "package": package,
            "manifest_files": m_files,
            "source_files": s_files,
            "evidence_sources": evidence_sources,
            "in_catalog": in_catalog,
            "supported_operations": supported_ops,
            "web_lowerable": web_lowerable,
        })

        suggestion = suggest_target_framework(fw_key, dst)
        boundary_kind = _BOUNDARY_KIND_BY_CATEGORY.get(category, "framework_boundary")
        if suggestion is not None:
            target_fw = str(suggestion["target_framework"])
            reusable_ops = list(suggestion["reusable_operations"])
            web_lower_ok = bool(suggestion["web_lower_supported"])
            if web_lower_ok:
                strategy = "web_route_bridge"
                note = (
                    f"Canonical GET JSON routes can lower via universal_migrator.frameworks.web.lower_web"
                    f" ({fw_key} -> {target_fw}); general middleware/handlers require a strangler HTTP boundary."
                )
            elif reusable_ops:
                strategy = "typed_extension_emitter"
                note = (
                    f"Typed fragments for {', '.join(reusable_ops)} can lower via "
                    f"universal_migrator.frameworks.migration ({fw_key} -> {target_fw})."
                )
            elif category == "web":
                strategy = "strangler_http_boundary"
                note = (
                    f"Isolate {name} HTTP routes behind a strangler boundary and bind {dst} handlers using "
                    f"{suggestion['target_name']}."
                )
            else:
                strategy = "ffi_or_shim_boundary"
                note = (
                    f"Wrap {name} ({category}) behind a dedicated adapter interface mapped to "
                    f"{suggestion['target_name']} in {dst}."
                )

            binding_key = (fw_key, target_fw)
            if binding_key not in seen_target_bindings:
                seen_target_bindings.add(binding_key)
                suggested_target_bindings.append(suggestion)

            hint = suggestion["manifest_hint"]
            hint_key = (str(hint["manifest_file"]), str(hint["framework"]))
            if hint_key not in seen_manifest_hints:
                seen_manifest_hints.add(hint_key)
                manifest_hints.append(hint)
        else:
            target_fw = None
            reusable_ops = []
            web_lower_ok = False
            strategy = "ffi_or_shim_boundary"
            note = f"No built-in {dst} target framework binding for {name} ({category}); isolate behind an explicit adapter."

        boundary_adapters.append({
            "framework": fw_key,
            "name": name,
            "category": category,
            "boundary_kind": boundary_kind,
            "manifest_files": m_files,
            "source_files": s_files,
            "target_framework": target_fw,
            "target_language": dst,
            "adapter_strategy": strategy,
            "reusable_operations": reusable_ops,
            "web_lower_supported": web_lower_ok,
            "notes": note,
        })

    categories_found = sorted({str(d["category"]) for d in detected_frameworks})
    web_frameworks = [str(d["framework"]) for d in detected_frameworks if d["category"] == "web"]

    return {
        "root": str(resolved_root),
        "source_language": src,
        "target_language": dst,
        "detected_frameworks": detected_frameworks,
        "boundary_adapters": boundary_adapters,
        "suggested_target_bindings": suggested_target_bindings,
        "manifest_hints": manifest_hints,
        "parse_errors": [*inv.get("parse_errors", []), *scan_errors],
        "summary": {
            "detected_count": len(detected_frameworks),
            "boundary_adapter_count": len(boundary_adapters),
            "suggested_binding_count": len(suggested_target_bindings),
            "manifest_hint_count": len(manifest_hints),
            "categories": categories_found,
            "web_frameworks": web_frameworks,
            "has_framework_boundaries": bool(detected_frameworks),
        },
        "registry_stats": {
            "catalog_libraries": len(fw_catalog.LIBRARIES),
            "registered_operations": len(fw_migration.OPERATIONS),
            "extension_operations": len(fw_registry.EXTRA),
            "web_targets": list(fw_web.WEB),
        },
        "proof": False,
    }


_CATEGORY_TO_ADAPTER_PACK: dict[str, str] = {
    "logging": "logging",
    "json": "json",
    "http": "http-client",
    "web": "web-api",
    "test": "testing",
}


def recommend_adapter_packs(boundaries: dict[str, object]) -> list[str]:
    """Return sorted built-in adapter pack names matching detected framework boundaries."""
    packs: set[str] = set()
    for item in boundaries.get("detected_frameworks", ()):
        if isinstance(item, dict):
            cat = str(item.get("category", "")).lower()
            pack = _CATEGORY_TO_ADAPTER_PACK.get(cat)
            if pack:
                packs.add(pack)
    return sorted(packs)


def emit_framework_bootstrap(
    boundaries: dict[str, object],
    target_language: str,
    out_dir: Path,
) -> dict[str, object]:
    """Emit minimal offline-deterministic target framework bootstrap/manifests.

    Supports ``python`` (FastAPI), ``csharp`` (ASP.NET Core), and ``java``
    (Spring Boot) when web/API framework boundaries are detected.
    """
    dst = normalize_language(target_language)
    out_path = Path(out_dir)
    summary = boundaries.get("summary") or {}
    web_frameworks = list(summary.get("web_frameworks") or ()) if isinstance(summary, dict) else []
    detected = boundaries.get("detected_frameworks") or ()
    has_web = bool(web_frameworks) or any(
        isinstance(d, dict) and d.get("category") == "web" for d in detected
    )
    if not has_web or dst not in ("python", "csharp", "java"):
        return {
            "emitted": False,
            "target_language": dst,
            "framework": None,
            "files": [],
            "recommended_packs": recommend_adapter_packs(boundaries),
        }

    out_path.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    if dst == "python":
        fw = "fastapi"
        files = {
            "app.py": (
                '"""Generated FastAPI strangler boundary bootstrap."""\n'
                "from __future__ import annotations\n\n"
                "from fastapi import FastAPI\n\n"
                'app = FastAPI(title="Migrated Service", version="1.0.0")\n\n\n'
                '@app.get("/health")\n'
                "def health() -> dict[str, str]:\n"
                '    return {"status": "ok"}\n'
            ),
            "requirements.txt": "fastapi>=0.110\nuvicorn>=0.29\n",
        }
    elif dst == "csharp":
        fw = "aspnet"
        files = {
            "Program.cs": (
                "// Generated ASP.NET Core strangler boundary bootstrap.\n"
                "using Microsoft.AspNetCore.Builder;\n"
                "using Microsoft.AspNetCore.Http;\n\n"
                "var builder = WebApplication.CreateBuilder(args);\n"
                "var app = builder.Build();\n"
                'app.MapGet("/health", () => Results.Ok(new { status = "ok" }));\n'
                "app.Run();\n"
            ),
            "MigratedService.csproj": (
                '<Project Sdk="Microsoft.NET.Sdk.Web">\n'
                "  <PropertyGroup>\n"
                "    <TargetFramework>net8.0</TargetFramework>\n"
                "    <Nullable>enable</Nullable>\n"
                "    <ImplicitUsings>enable</ImplicitUsings>\n"
                "  </PropertyGroup>\n"
                "</Project>\n"
            ),
        }
    else:
        fw = "spring"
        files = {
            "Application.java": (
                "// Generated Spring Boot strangler boundary bootstrap.\n"
                "import org.springframework.boot.SpringApplication;\n"
                "import org.springframework.boot.autoconfigure.SpringBootApplication;\n"
                "import org.springframework.web.bind.annotation.GetMapping;\n"
                "import org.springframework.web.bind.annotation.RestController;\n"
                "import java.util.Map;\n\n"
                "@SpringBootApplication\n"
                "@RestController\n"
                "public class Application {\n"
                '    @GetMapping("/health")\n'
                "    public Map<String, String> health() {\n"
                '        return Map.of("status", "ok");\n'
                "    }\n"
                "    public static void main(String[] args) {\n"
                "        SpringApplication.run(Application.class, args);\n"
                "    }\n"
                "}\n"
            ),
            "pom.xml": (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<project xmlns="http://maven.apache.org/POM/4.0.0">\n'
                "  <modelVersion>4.0.0</modelVersion>\n"
                "  <groupId>umig.migrated</groupId>\n"
                "  <artifactId>migrated-service</artifactId>\n"
                "  <version>1.0.0</version>\n"
                "  <properties><java.version>17</java.version></properties>\n"
                "</project>\n"
            ),
        }

    for rel, text in sorted(files.items()):
        target = out_path / rel
        target.write_text(text, encoding="utf-8", newline="\n")
        written.append(rel)

    return {
        "emitted": True,
        "target_language": dst,
        "framework": fw,
        "out_dir": str(out_path),
        "files": written,
        "recommended_packs": recommend_adapter_packs(boundaries),
    }


__all__ = [
    "detect_framework_boundaries",
    "emit_framework_bootstrap",
    "list_supported_framework_operations",
    "recommend_adapter_packs",
    "suggest_target_framework",
]

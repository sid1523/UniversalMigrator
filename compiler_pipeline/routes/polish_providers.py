"""Opt-in Layer-3 LLM polish provider interface (Ticket 5.1).

Strictly off by default (``provider = "none"``). Never imported during
Layer-1/2 migration, build, comparison, proof, or signing — ``polish.py``
imports this module lazily only when a non-``none`` ``--provider`` is requested.

Supported providers:
- ``none``: No-op provider (zero model calls, zero network).
- ``cmd:<command>``: Local subprocess provider reading JSON prompt on stdin and
  writing rewritten function JSON on stdout.
- ``ollama:<model>`` or ``http://127.0.0.1:<port>[/<model>]``: Strictly
  loopback-only HTTP provider via stdlib ``urllib.request``. Non-loopback hosts
  and redirects to non-loopback hosts are rejected.
- ``env:openai[:<model>]`` / ``env:anthropic[:<model>]`` (also ``openai`` /
  ``anthropic``): Hosted providers via stdlib ``urllib.request`` using
  ``OPENAI_API_KEY`` / ``ANTHROPIC_API_KEY`` (zero third-party SDK deps).

Any non-local / hosted provider requires explicit interactive confirmation
listing the exact provider name, endpoint host, and exact file paths to be
sent. Non-TTY / EOF without ``--yes`` fails closed.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
import ipaddress
import json
import os
import re
import shlex
import subprocess
import sys
from typing import Any, Protocol, TextIO
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_ANTHROPIC_MODEL = "claude-3-5-haiku-latest"
_OPENAI_ENDPOINT = "https://api.openai.com/v1/chat/completions"
_ANTHROPIC_ENDPOINT = "https://api.anthropic.com/v1/messages"

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*\n(.*?)\n```", re.DOTALL | re.IGNORECASE)


class ProviderError(RuntimeError):
    """Raised when a Layer-3 polish provider rejects config or fails."""


class ExternalSendRefusedError(ProviderError):
    """Raised when sending source code to a non-local provider is refused."""


@dataclass(frozen=True)
class PolishRequest:
    file_path: str
    function_name: str
    language: str
    source: str
    style_profile: dict[str, Any] = field(default_factory=dict)
    constraints: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PolishResponse:
    rewritten_source: str
    provider: str
    rationale: str = ""


class PolishProvider(Protocol):
    spec: str
    is_local: bool
    endpoint_host: str
    requires_confirmation: bool

    def polish_function(self, request: PolishRequest) -> PolishResponse:
        ...


def is_loopback_host(host: str | None) -> bool:
    """Return True strictly for localhost or loopback IPv4/IPv6 addresses."""
    if not host:
        return False
    cleaned = host.strip().lower()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    if cleaned == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    if addr.is_loopback:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped.is_loopback
    return False


def validate_loopback_url(url: str) -> urllib.parse.SplitResult:
    """Validate that an HTTP URL targets strictly a loopback host without userinfo."""
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme not in ("http", "https"):
        raise ProviderError(f"loopback provider URL must use http or https: {url!r}")
    if parts.username is not None or parts.password is not None:
        raise ProviderError(f"userinfo not permitted in loopback provider URL: {url!r}")
    if not is_loopback_host(parts.hostname):
        raise ProviderError(
            f"non-loopback host rejected for local ollama provider: {parts.hostname!r}"
        )
    return parts


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTP redirects so a loopback provider can never bounce off-host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise ProviderError(f"HTTP redirect rejected for Layer-3 provider ({code} -> {newurl!r})")


def _build_no_redirect_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirectHandler())


def build_polish_prompt(request: PolishRequest) -> str:
    """Build a deterministic, style-aware Layer-3 polish prompt."""
    style_json = json.dumps(request.style_profile, sort_keys=True)
    constraints_json = json.dumps(request.constraints, sort_keys=True)
    return (
        f"Polish the following {request.language} function `{request.function_name}` "
        f"from `{request.file_path}` for readability only.\n"
        "Strict rules:\n"
        "1. Preserve exact semantics (edge cases, exceptions, NaN, -0.0, integer overflow, Unicode, return types).\n"
        "2. Do NOT add traps, exit(70), bare except, silent exception swallows, side effects, I/O, or new imports.\n"
        "3. Follow the style profile and respect preserve_comments and diff size limits.\n"
        f"Style profile: {style_json}\n"
        f"Constraints: {constraints_json}\n"
        'Respond strictly as JSON: {"rewritten_source": "<function code>", "rationale": "<short note>"}\n'
        "Original function:\n"
        f"{request.source}"
    )


def extract_rewritten_source(raw: str | dict[str, Any]) -> tuple[str, str]:
    """Parse JSON provider response into ``(rewritten_source, rationale)``."""
    data: Any
    if isinstance(raw, dict):
        data = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise ProviderError("provider returned empty response")
        fenced = _FENCED_JSON_RE.search(text)
        if fenced:
            text = fenced.group(1).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProviderError(f"provider returned invalid JSON: {exc}") from exc
    else:
        raise ProviderError(f"unsupported provider payload type: {type(raw).__name__}")

    if not isinstance(data, dict):
        raise ProviderError("provider JSON response must be an object")
    rewritten = data.get("rewritten_source")
    if not isinstance(rewritten, str):
        raise ProviderError("provider JSON response missing string field 'rewritten_source'")
    rationale = data.get("rationale", "")
    if not isinstance(rationale, str):
        rationale = str(rationale)
    return rewritten, rationale


def _split_command(cmd: str) -> list[str]:
    argv = shlex.split(cmd, posix=(sys.platform != "win32"))
    if sys.platform == "win32":
        argv = [
            tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'") else tok
            for tok in argv
        ]
    if not argv:
        raise ProviderError("cmd: provider command is empty")
    return argv


class NoOpProvider:
    """Default Layer-3 provider (`none`): zero calls, zero network."""

    spec = "none"
    is_local = True
    endpoint_host = "none"
    requires_confirmation = False

    def polish_function(self, request: PolishRequest) -> PolishResponse:
        return PolishResponse(rewritten_source=request.source, provider=self.spec, rationale="no-op")


class CommandProvider:
    """Local command provider (`cmd:<command>`): JSON on stdin -> JSON on stdout."""

    def __init__(self, command: str, *, timeout: int = 60) -> None:
        if not command.strip():
            raise ProviderError("cmd: provider requires a non-empty command")
        self.command = command.strip()
        self.argv = _split_command(self.command)
        self.timeout = int(timeout)
        self.spec = f"cmd:{self.command}"
        self.is_local = True
        self.endpoint_host = "local-cmd"
        self.requires_confirmation = False

    def polish_function(self, request: PolishRequest) -> PolishResponse:
        payload = {
            "prompt": build_polish_prompt(request),
            "file_path": request.file_path,
            "function_name": request.function_name,
            "language": request.language,
            "source": request.source,
            "style_profile": request.style_profile,
            "constraints": request.constraints,
        }
        try:
            proc = subprocess.run(
                self.argv,
                input=json.dumps(payload, sort_keys=True).encode("utf-8"),
                capture_output=True,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ProviderError(f"cmd provider failed: {exc}") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).decode("utf-8", "replace")[:300]
            raise ProviderError(f"cmd provider exited {proc.returncode}: {detail}")
        rewritten, rationale = extract_rewritten_source(proc.stdout.decode("utf-8", "replace"))
        return PolishResponse(rewritten_source=rewritten, provider=self.spec, rationale=rationale)


class OllamaProvider:
    """Strictly loopback-only HTTP Ollama provider."""

    def __init__(
        self,
        model: str,
        *,
        base_url: str | None = None,
        timeout: int = 60,
    ) -> None:
        resolved_url = (base_url or os.environ.get("UMIG_OLLAMA_URL") or DEFAULT_OLLAMA_URL).strip()
        parts = validate_loopback_url(resolved_url)
        self.model = (model or "llama3.2").strip()
        self.base_url = f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")
        self.timeout = int(timeout)
        self.spec = f"ollama:{self.model}"
        self.is_local = True
        self.endpoint_host = parts.hostname or "127.0.0.1"
        self.requires_confirmation = False

    def polish_function(self, request: PolishRequest) -> PolishResponse:
        url = f"{self.base_url}/api/generate"
        validate_loopback_url(url)
        body = json.dumps({
            "model": self.model,
            "prompt": build_polish_prompt(request),
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
        }).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        opener = _build_no_redirect_opener()
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                raw_resp = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, ValueError, OSError) as exc:
            raise ProviderError(f"ollama provider error: {exc}") from exc
        if isinstance(raw_resp, dict) and "response" in raw_resp:
            rewritten, rationale = extract_rewritten_source(str(raw_resp["response"]))
        else:
            rewritten, rationale = extract_rewritten_source(raw_resp)
        return PolishResponse(rewritten_source=rewritten, provider=self.spec, rationale=rationale)


class HostedProvider:
    """Opt-in hosted LLM provider (OpenAI / Anthropic) using stdlib urllib.request."""

    def __init__(
        self,
        vendor: str,
        *,
        model: str | None = None,
        timeout: int = 60,
    ) -> None:
        key = vendor.strip().lower()
        if key == "openai":
            self.vendor = "openai"
            self.model = (model or DEFAULT_OPENAI_MODEL).strip()
            self.endpoint_url = _OPENAI_ENDPOINT
            self.endpoint_host = "api.openai.com"
            self.env_var = "OPENAI_API_KEY"
        elif key == "anthropic":
            self.vendor = "anthropic"
            self.model = (model or DEFAULT_ANTHROPIC_MODEL).strip()
            self.endpoint_url = _ANTHROPIC_ENDPOINT
            self.endpoint_host = "api.anthropic.com"
            self.env_var = "ANTHROPIC_API_KEY"
        else:
            raise ValueError(f"unsupported hosted provider vendor: {vendor!r}")
        self.timeout = int(timeout)
        self.spec = f"env:{self.vendor}:{self.model}" if model else f"env:{self.vendor}"
        self.is_local = False
        self.requires_confirmation = True

    def _api_key(self) -> str:
        token = os.environ.get(self.env_var, "").strip()
        if not token:
            raise ProviderError(f"missing API key environment variable: {self.env_var}")
        return token

    def polish_function(self, request: PolishRequest) -> PolishResponse:
        token = self._api_key()
        prompt = build_polish_prompt(request)
        if self.vendor == "openai":
            body = json.dumps({
                "model": self.model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
            }).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            }
        else:
            body = json.dumps({
                "model": self.model,
                "max_tokens": 8192,
                "temperature": 0,
                "messages": [{"role": "user", "content": prompt}],
            }).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "x-api-key": token,
                "anthropic-version": "2023-06-01",
            }
        req = urllib.request.Request(self.endpoint_url, data=body, headers=headers, method="POST")
        opener = _build_no_redirect_opener()
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, ValueError, OSError) as exc:
            raise ProviderError(f"hosted provider {self.vendor} error: {exc}") from exc

        if self.vendor == "openai":
            choices = payload.get("choices") or []
            if not choices or not isinstance(choices[0], dict):
                raise ProviderError("openai response missing choices")
            content = str((choices[0].get("message") or {}).get("content") or "")
        else:
            blocks = payload.get("content") or []
            if not blocks or not isinstance(blocks[0], dict):
                raise ProviderError("anthropic response missing content")
            content = str(blocks[0].get("text") or "")

        rewritten, rationale = extract_rewritten_source(content)
        return PolishResponse(rewritten_source=rewritten, provider=self.spec, rationale=rationale)


def format_external_send_notice(provider: PolishProvider, files: Sequence[str]) -> str:
    """Format the mandatory disclosure shown before sending code to a non-local provider."""
    sorted_files = sorted(set(files))
    lines = [
        "WARNING: External Layer-3 polish provider requested.",
        f"  Provider: {provider.spec}",
        f"  Endpoint host: {provider.endpoint_host}",
        f"  Files to be sent ({len(sorted_files)}):",
    ]
    for path in sorted_files:
        lines.append(f"    - {path}")
    return "\n".join(lines)


def confirm_external_send(
    provider: PolishProvider,
    files: Sequence[str],
    *,
    assume_yes: bool = False,
    input_fn: Callable[[str], str] | None = None,
    output_stream: TextIO | None = None,
    is_tty: bool | None = None,
) -> bool:
    """Require explicit confirmation before sending code to any non-local provider.

    Fails closed (raises ``ExternalSendRefusedError``) on non-TTY / EOF / negative
    answer unless ``assume_yes=True`` is explicitly provided.
    """
    if not getattr(provider, "requires_confirmation", False):
        return True

    stream = output_stream if output_stream is not None else sys.stderr
    notice = format_external_send_notice(provider, files)
    stream.write(notice + "\n")
    stream.flush()

    if assume_yes:
        stream.write("Confirmation bypassed via explicit --yes flag.\n")
        stream.flush()
        return True

    tty_ok = is_tty if is_tty is not None else (input_fn is not None or sys.stdin.isatty())
    if not tty_ok:
        raise ExternalSendRefusedError(
            f"refusing to send {len(set(files))} file(s) to external provider "
            f"{provider.spec!r} ({provider.endpoint_host}) in non-interactive mode without --yes"
        )

    prompt = input_fn if input_fn is not None else input
    try:
        answer = prompt("Proceed with sending these files? [y/N]: ")
    except (EOFError, KeyboardInterrupt) as exc:
        raise ExternalSendRefusedError(
            f"refusing to send files to external provider {provider.spec!r}: confirmation aborted"
        ) from exc

    if answer.strip().lower() not in ("y", "yes"):
        raise ExternalSendRefusedError(
            f"refusing to send files to external provider {provider.spec!r}: declined by user"
        )
    return True


def resolve_provider(spec: str | None, *, timeout: int = 60) -> PolishProvider:
    """Resolve a CLI provider specification into a concrete ``PolishProvider``."""
    raw = (spec or "none").strip()
    lowered = raw.lower()
    if not raw or lowered == "none":
        return NoOpProvider()
    if lowered.startswith("cmd:"):
        return CommandProvider(raw[4:], timeout=timeout)
    if lowered.startswith("ollama:"):
        target = raw[7:].strip()
        if not target:
            raise ProviderError("ollama: provider requires a model name or loopback URL")
        if target.startswith("http://") or target.startswith("https://"):
            parts = validate_loopback_url(target)
            base_url = f"{parts.scheme}://{parts.netloc}"
            model = parts.path.strip("/") or "llama3.2"
            return OllamaProvider(model=model, base_url=base_url, timeout=timeout)
        if "/" in target and not target.startswith("/"):
            # Reject sneaky host/path strings like `evil.com:11434/llama3`
            prefix = target.split("/", 1)[0]
            if "." in prefix or ":" in prefix:
                parts = validate_loopback_url(f"http://{target}")
                return OllamaProvider(model=parts.path.strip("/") or "llama3.2", base_url=f"{parts.scheme}://{parts.netloc}", timeout=timeout)
        # Reject sneaky host:port style like `evil.com:11434`, `10.0.0.1:11434`, `[::1]:11434`, `localhost:11434`
        if ":" in target:
            host_part, port_part = target.rsplit(":", 1)
            if port_part.isdigit() and (
                "." in host_part
                or host_part.startswith("[")
                or host_part.lower() == "localhost"
                or port_part == "11434"
            ):
                parts = validate_loopback_url(f"http://{target}")
                base_url = f"{parts.scheme}://{parts.netloc}"
                return OllamaProvider(model="llama3.2", base_url=base_url, timeout=timeout)
        return OllamaProvider(model=target, timeout=timeout)
    if lowered.startswith("http://") or lowered.startswith("https://"):
        parts = validate_loopback_url(raw)
        base_url = f"{parts.scheme}://{parts.netloc}"
        model = parts.path.strip("/") or "llama3.2"
        return OllamaProvider(model=model, base_url=base_url, timeout=timeout)
    if lowered.startswith("env:"):
        rest = raw[4:].strip()
        if ":" in rest:
            vendor, model = rest.split(":", 1)
        else:
            vendor, model = rest, None
        return HostedProvider(vendor, model=model or None, timeout=timeout)
    if lowered in ("openai", "anthropic"):
        return HostedProvider(lowered, timeout=timeout)
    if lowered.startswith(("openai:", "anthropic:")):
        vendor, model = raw.split(":", 1)
        return HostedProvider(vendor, model=model or None, timeout=timeout)
    raise ValueError(f"unsupported polish provider: {spec!r}")

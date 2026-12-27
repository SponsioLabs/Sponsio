"""``sponsio doctor`` — one-shot environment + wiring smoke test.

The goal is to turn first-run ambiguity into a single, actionable
command:

    $ sponsio doctor
    • Python           3.11.8
    ✓ sponsio import    0.1.0
    ✓ Optional SDKs     langchain, openai (crewai not installed — ok)
    ✓ LLM credentials   GOOGLE_API_KEY present (gemini-2.5-flash-lite, 1500/day free)
    ✓ Project scan      12 tools found in src/
    ✓ Guard smoke-test  contract wires up, data_write visible
    ✓ Runtime mode      observe (shadow — safe default)

    All core checks passed.  Next: ``sponsio scan src/ --out sponsio.yaml``

Each check is a standalone function returning ``CheckResult``.  No check
ever raises — they report ``fail`` / ``skip`` / ``warn`` instead, so
the command always prints a full report even on a broken machine.
"""

from __future__ import annotations

import contextlib
import json
import importlib
import importlib.util
import io
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal

import click


Status = Literal["ok", "warn", "fail", "skip"]


@dataclass
class CheckResult:
    name: str
    status: Status
    detail: str = ""

    @property
    def icon(self) -> str:
        return {"ok": "✓", "warn": "⚠", "fail": "✗", "skip": "•"}[self.status]

    @property
    def color(self) -> str:
        return {
            "ok": "green",
            "warn": "yellow",
            "fail": "red",
            "skip": "bright_black",
        }[self.status]


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------


def check_python() -> CheckResult:
    major, minor = sys.version_info[:2]
    version = f"{major}.{minor}.{sys.version_info[2]}"
    if (major, minor) < (3, 10):
        # Soft warn — Sponsio runtime works on 3.9 (we install with
        # ``--ignore-requires-python``-tolerant deps), but PEP-604 union
        # syntax (``X | Y``) in user tool/contract type hints needs
        # 3.10+, and ``sponsio scan`` will refuse to parse such files
        # cleanly.  Wording is intentionally low-alarm: nothing is
        # broken right now.
        return CheckResult(
            "Python",
            "warn",
            f"{version} — runtime supported; upgrade to 3.10+ for full "
            f"`X | Y` typing in tool signatures",
        )
    return CheckResult("Python", "ok", version)


def check_sponsio_import() -> CheckResult:
    """Confirm the package we're running is the one we think we are.

    Detects the classic "two sponsios on PYTHONPATH" foot-gun where a
    stale editable install shadows a newer wheel or vice versa.
    """
    try:
        import sponsio  # noqa: WPS433 (deliberate runtime import)
    except Exception as e:
        return CheckResult("sponsio import", "fail", f"{type(e).__name__}: {e}")

    version = getattr(sponsio, "__version__", "unknown")
    path = getattr(sponsio, "__file__", "?")
    # Shorten the path so the line doesn't wrap
    short = str(Path(path).parent.name + "/" + Path(path).name) if path else "?"
    return CheckResult("sponsio import", "ok", f"{version} ({short})")


def check_optional_sdks() -> CheckResult:
    """Note which framework SDKs are installed.

    None of them are required — Sponsio integrations import their SDK
    lazily — but knowing which ones are present lets us pick a smoke
    target in the next check and lets users see at a glance why an
    integration sample might ``ImportError``.
    """
    watch = [
        "langchain_core",
        "langgraph",
        "openai",
        "anthropic",
        "google.generativeai",
        "crewai",
        "mcp",
        "agents",  # openai-agents
    ]
    present = []
    missing = []
    for mod in watch:
        # ``find_spec`` on a dotted name imports the PARENT package first,
        # and raises when the parent is absent rather than returning None.
        # So on a minimal install — no ``google`` at all, which is exactly
        # what someone gets from ``pip install sponsio`` — the check whose
        # only job is to report what is missing crashed instead, and
        # doctor opened with a red ✗ on a healthy machine.
        try:
            found = importlib.util.find_spec(mod) is not None
        except (ImportError, ValueError):
            found = False
        # Prefer the user-facing name
        (present if found else missing).append(mod.split(".")[0].replace("_", "-"))

    present = sorted(set(present))
    missing = sorted(set(missing))

    if not present:
        return CheckResult(
            "Optional SDKs",
            "skip",
            "none installed (install langchain / openai / anthropic to use integrations)",
        )
    detail = ", ".join(present)
    if missing:
        detail += f"  (not installed: {', '.join(missing[:3])}{'...' if len(missing) > 3 else ''})"
    return CheckResult("Optional SDKs", "ok", detail)


# Env var → (provider label, default model, note)
_LLM_PROVIDERS: tuple[tuple[str, str, str, str], ...] = (
    ("GEMINI_API_KEY", "Gemini", "gemini-2.5-flash-lite", "1500 req/day free tier"),
    ("GOOGLE_API_KEY", "Gemini", "gemini-2.5-flash-lite", "1500 req/day free tier"),
    ("ANTHROPIC_API_KEY", "Anthropic", "claude-sonnet-5", ""),
    ("OPENAI_API_KEY", "OpenAI", "gpt-5-mini", ""),
)


def check_llm_credentials() -> CheckResult:
    """Report which LLM backend ``sponsio scan --llm`` would pick.

    Does NOT make a network call.  We only check env-var presence,
    matching the same precedence used by
    :class:`sponsio.generation.llm_extraction.UnifiedExtractor`.
    """
    base_url = os.environ.get("OPENAI_BASE_URL")
    if base_url:
        return CheckResult(
            "LLM credentials",
            "ok",
            f"OPENAI_BASE_URL={base_url} (OpenAI-compatible endpoint)",
        )

    for env, label, model, note in _LLM_PROVIDERS:
        if os.environ.get(env):
            detail = f"{env} present → {label} ({model})"
            if note:
                detail += f"  — {note}"
            return CheckResult("LLM credentials", "ok", detail)

    return CheckResult(
        "LLM credentials",
        "warn",
        "no LLM env vars set — ``sponsio scan --llm`` will refuse; rule-based scan still works",
    )


def _config_mode() -> tuple[str, str] | None:
    """The mode a config in the cwd would actually produce, and its source.

    Resolved the way ``sponsio.core`` resolves it — ``runtime.mode``, then
    ``defaults.mode``, then a bare top-level ``mode:`` — rather than by
    reimplementing part of it here. A partial copy is how this check ended
    up reporting "observe" with a green tick for a config that was blocking
    calls at runtime, which is the most dangerous direction to be wrong in;
    it happened twice, once per source left out.
    """
    for name in ("sponsio.yaml", "sponsio.yml"):
        candidate = Path.cwd() / name
        if not candidate.is_file():
            continue
        try:
            from sponsio.config import load_config

            parsed = load_config(candidate)
        except Exception:  # noqa: BLE001 - doctor never fails on a bad file
            return None
        if parsed.runtime.mode:
            return parsed.runtime.mode, "runtime.mode"
        default_mode = parsed.defaults.get("mode")
        if isinstance(default_mode, str):
            return default_mode, "defaults.mode"
        if parsed.top_level_mode:
            return parsed.top_level_mode, "mode"
        return None
    return None


def check_mode() -> CheckResult:
    """Report the effective runtime mode.

    Default is ``observe`` (shadow): contracts evaluate and emit
    audit events but never block the agent.  This is the safe first-
    run default — ``pip install sponsio`` should never be the change
    that takes prod down.  Users opt *in* to enforcement once their
    ``sponsio eval`` numbers say the contracts are tight enough.

    Surfaces ``enforce`` as ``warn`` not because it's wrong but
    because it's worth confirming the user meant it (the env var is
    typically set deliberately by ops, not by hand).
    """
    mode = os.environ.get("SPONSIO_MODE")
    if mode is None:
        # The env var is not the only source. A config's ``defaults.mode``
        # sets the mode too, and reporting "observe" while the yaml on disk
        # says ``enforce`` tells users they are in shadow mode when they are
        # not — the most dangerous direction for this line to be wrong in.
        resolved = _config_mode()
        if resolved is not None:
            config_mode, source = resolved
            if config_mode == "enforce":
                return CheckResult(
                    "Runtime mode",
                    "warn",
                    f"enforce (from sponsio.yaml `{source}`) → violations will BLOCK the agent",
                )
            return CheckResult(
                "Runtime mode", "ok", f"{config_mode} (from sponsio.yaml `{source}`)"
            )
        return CheckResult(
            "Runtime mode",
            "ok",
            "observe (shadow — default; opt in to enforcement with SPONSIO_MODE=enforce)",
        )
    if mode not in ("enforce", "observe"):
        return CheckResult(
            "Runtime mode",
            "fail",
            f"SPONSIO_MODE={mode!r} is invalid (expected ``enforce`` or ``observe``)",
        )
    if mode == "enforce":
        return CheckResult(
            "Runtime mode",
            "warn",
            "SPONSIO_MODE=enforce → violations will BLOCK the agent (run ``sponsio eval`` first to verify FPR)",
        )
    return CheckResult("Runtime mode", "ok", f"SPONSIO_MODE={mode}")


def check_project_scan(path: Path) -> CheckResult:
    """Run the AST scanner (rule-based, no LLM) on the user's project.

    Picks up ``.py`` files under ``path`` and reports how many tools
    the scanner found.  Zero tools isn't a failure — might be an empty
    scaffold — but it's worth flagging so the user knows the scan
    would produce nothing.
    """
    if not path.exists():
        return CheckResult("Project scan", "skip", f"{path} does not exist")

    try:
        from sponsio.discovery.extractors.code_analysis import CodeAnalyzer
    except Exception as e:  # pragma: no cover — should never happen
        return CheckResult("Project scan", "fail", f"analyzer import: {e}")

    from sponsio.discovery.loaders import iter_python_files

    py_files = iter_python_files(path)
    if not py_files:
        return CheckResult(
            "Project scan",
            "skip",
            f"no .py files under {path}",
        )

    analyzer = CodeAnalyzer()
    all_contracts = 0
    for f in py_files[:200]:  # cap to keep doctor snappy
        try:
            source = f.read_text()
        except OSError:
            continue
        try:
            constraints = analyzer.extract_from_source(source)
        except Exception:
            continue
        # ToolInfo count lives on the analyzer state across calls — we
        # report contracts since that's what the user actually ships.
        all_contracts += len(constraints)

    if all_contracts == 0:
        # Frameworks that use built-in tools (Claude Agent SDK's
        # native ``Bash``, MCP servers configured per-host, framework-
        # less projects driving HTTP / DB clients directly) don't
        # expose ``@tool`` decorations for the AST scanner to pick
        # up.  Zero contracts there is the *expected* state, not a
        # warning — the user's job is to author the rules by hand
        # against the tool names the framework will actually emit.
        # Demote to ``skip`` for those so the doctor banner doesn't
        # carry a noisy warn the user can't act on.
        try:
            from sponsio.onboard import detect_framework

            fw = detect_framework(path).framework
        except Exception:  # noqa: BLE001 — pure observability call
            fw = "none"
        if fw in {"claude_agent", "mcp", "none"}:
            return CheckResult(
                "Project scan",
                "skip",
                f"{len(py_files)} .py file(s) scanned, no @tool defs "
                f"({fw} uses built-in tools — author rules by hand "
                f"against the framework's tool names)",
            )
        return CheckResult(
            "Project scan",
            "warn",
            f"{len(py_files)} .py file(s) scanned, 0 contracts proposed (try ``sponsio scan {path} --llm``)",
        )
    return CheckResult(
        "Project scan",
        "ok",
        f"{len(py_files)} .py file(s) scanned, {all_contracts} contract(s) proposed",
    )


def _resolve_yaml_path(path: Path) -> Path | None:
    """Find the sponsio.yaml that ``doctor`` should examine, if any.

    Two search strategies in priority order:
      1. ``path`` IS a yaml file → use it directly.
      2. ``path`` is a dir containing ``sponsio.yaml`` → use it.

    The CLI defaults ``path`` to ``"."``, so strategy (2) already
    covers "user runs ``sponsio doctor`` from their project root".
    We deliberately do **not** fall back to cwd when the user gives
    an explicit unrelated path — silently inspecting a different
    yaml would mask real "missing config" issues and surprise users
    who expect ``doctor /some/dir`` to be self-contained.

    Returns ``None`` when nothing matches; the caller surfaces this as
    ``skip`` rather than ``warn`` because YAML config is optional.
    """
    if path.is_file() and path.suffix in (".yaml", ".yml"):
        return path
    if path.is_dir() and (path / "sponsio.yaml").exists():
        return path / "sponsio.yaml"
    return None


# Pattern for ``${VAR}`` / ``${VAR:-default}`` — same shape the loader
# accepts, kept here as a duplicate (a 1-liner) so doctor can detect
# *unresolved* references in the *raw* YAML before the loader expands
# them.  Without this, a missing env var would just become an empty
# string and the doctor wouldn't know to flag it.
_RAW_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def check_sponsio_yaml(path: Path) -> CheckResult:
    """Validate a project's ``sponsio.yaml`` if present.

    Surfaces three kinds of trouble that bite users on first run:
      * Syntax / schema errors (from ``load_config``).
      * ``${ENV_VAR}`` references whose env var isn't set — caught
        by re-reading the *raw* YAML, since the loader silently
        expands missing vars to ``""``.
      * Missing ``extractor:`` / ``judge:`` sections — not a failure
        (they're optional) but worth pointing out so users know
        ``sponsio scan --config`` and judge resilience knobs are
        available.
    """
    yaml_path = _resolve_yaml_path(path)
    if yaml_path is None:
        return CheckResult(
            "Config file",
            "skip",
            "no sponsio.yaml found (run ``sponsio init`` to create one)",
        )

    try:
        from sponsio.config import ConfigError, load_config
    except Exception as e:  # pragma: no cover
        return CheckResult("Config file", "fail", f"loader import: {e}")

    try:
        cfg = load_config(yaml_path)
    except (ConfigError, FileNotFoundError) as e:
        return CheckResult(
            "Config file",
            "fail",
            f"{yaml_path.name}: {e}",
        )

    # ``load_config`` validates the schema; it does not compile the
    # contracts. A rulebook with a well-formed block whose pattern args
    # are wrong parses cleanly here and then either aborts the run
    # (enforce) or is silently dropped from it (observe) — the doctor is
    # exactly who should have said so first. Compile every agent, since
    # each agent's block compiles independently.
    #
    # Always compile strictly, whatever the project's mode: strictness
    # decides what the *runtime* does with a broken rule, and doctor
    # wants to find it either way. The project's mode then grades it —
    # an enforcing run will not start at all, an observing run will run
    # without that rule.
    try:
        from sponsio.config import config_to_guard_kwargs
    except Exception as e:  # pragma: no cover
        return CheckResult("Config file", "fail", f"compiler import: {e}")

    enforcing = (
        cfg.runtime.mode
        or cfg.defaults.get("mode")
        or cfg.top_level_mode
        or os.environ.get("SPONSIO_MODE")
        or ""
    ).strip().lower() == "enforce"
    for agent_id in cfg.agents:
        try:
            config_to_guard_kwargs(cfg, agent_id, mode="enforce")
        except Exception as e:
            consequence = (
                "this run will not start"
                if enforcing
                else "this rule will not be armed"
            )
            return CheckResult(
                "Config file",
                "fail" if enforcing else "warn",
                f"{yaml_path.name}: a contract does not compile, {consequence} — {e}",
            )

    # Detect unresolved ``${VAR}`` refs by inspecting the raw bytes —
    # the loader has already done expansion at this point so reaching
    # back to the raw string is the only signal we have.
    try:
        raw_text = yaml_path.read_text()
    except OSError as e:
        return CheckResult("Config file", "warn", f"{yaml_path.name}: {e}")

    missing_vars: list[str] = []
    # Strip YAML comment-only lines before scanning — `${VAR}` inside a
    # commented hint (e.g. ``# api_key: ${GOOGLE_API_KEY}``) is not an
    # actual reference and shouldn't trigger a "missing env var" warning.
    # We strip the WHOLE line when it starts with ``#`` after leading
    # whitespace, which is the only form PyYAML treats as a comment.
    scannable_text = "\n".join(
        ln for ln in raw_text.splitlines() if not ln.lstrip().startswith("#")
    )
    for m in _RAW_ENV_RE.finditer(scannable_text):
        var, default = m.group(1), m.group(2)
        if default is not None:
            continue  # has a default — never "missing"
        if not os.environ.get(var):
            missing_vars.append(var)
    if missing_vars:
        unique = sorted(set(missing_vars))
        return CheckResult(
            "Config file",
            "warn",
            f"{yaml_path.name} references unset env var(s): "
            f"{', '.join('$' + v for v in unique)}",
        )

    # Section presence is informational — emit one summary line.
    parts: list[str] = []
    if cfg.extractor.provider or cfg.extractor.api_key:
        parts.append(
            f"extractor={cfg.extractor.provider or '<auto>'}"
            + (f"/{cfg.extractor.model}" if cfg.extractor.model else "")
        )
    if (
        cfg.judge.provider
        or cfg.judge.fallback_mode != "allow"
        or not cfg.judge.circuit_breaker
    ):
        parts.append(
            f"judge={cfg.judge.provider or '<auto>'}"
            f" (fallback={cfg.judge.fallback_mode})"
        )
    if cfg.agents:
        parts.append(f"{len(cfg.agents)} agent(s)")
    detail = f"{yaml_path.name}: " + (", ".join(parts) if parts else "loaded")
    return CheckResult("Config file", "ok", detail)


def check_llm_ping(extractor_section: Any = None) -> CheckResult:
    """Make a real, tiny LLM call to verify connectivity + latency.

    Opt-in via the ``--llm`` flag because:
      * It costs (a few tokens) and takes ~1s.
      * It's the one check that needs network access.
      * Default ``doctor`` should be runnable on a plane.

    Uses ``extractor_section`` if supplied (so a YAML-configured
    project gets pinged with the YAML provider/key); falls back to
    :class:`UnifiedExtractor`'s env-var auto-detection otherwise.
    """
    try:
        from sponsio.generation.llm_extraction import UnifiedExtractor
    except Exception as e:
        return CheckResult("LLM ping", "fail", f"extractor import: {e}")

    kwargs: dict = {}
    if extractor_section is not None:
        if extractor_section.provider:
            kwargs["provider"] = extractor_section.provider
        if extractor_section.model:
            kwargs["model"] = extractor_section.model
        if extractor_section.api_key:
            kwargs["api_key"] = extractor_section.api_key
        if extractor_section.base_url:
            kwargs["base_url"] = extractor_section.base_url

    try:
        ext = UnifiedExtractor(**kwargs)
    except Exception as e:
        return CheckResult(
            "LLM ping",
            "fail",
            f"construct: {type(e).__name__}: {e}",
        )

    # Tiny prompt — enough to round-trip auth + quota.  We use the
    # public ``extract_from_nl`` rather than poking at the private
    # ``_call_*`` adapters; the input is a benign one-liner that
    # almost certainly yields zero constraints — we care about the
    # round-trip, not the model's verdict.
    started = time.monotonic()
    try:
        _ = ext.extract_from_nl("ok")
    except Exception as e:
        elapsed = (time.monotonic() - started) * 1000
        return CheckResult(
            "LLM ping",
            "fail",
            f"{type(e).__name__} after {elapsed:.0f}ms: {e}",
        )
    elapsed_ms = (time.monotonic() - started) * 1000

    provider = getattr(ext, "_provider", "?")
    model = getattr(ext, "_model", "?")
    note = ""
    if elapsed_ms > 5_000:
        note = "  (slow — >5s; consider a faster model for the runtime judge)"
    return CheckResult(
        "LLM ping",
        "ok",
        f"{provider}/{model} round-tripped in {elapsed_ms:.0f}ms{note}",
    )


def check_skill_installed() -> CheckResult:
    """Report whether the Sponsio Agent Skill is installed + healthy
    in any of the discovery directories Cursor / Claude Code / Codex
    look at.

    Three interesting outcomes:

    * **skip** — no skill installed anywhere, and the user hasn't
      chosen to use the skill system (no tool dirs exist at all).
      Not a bug; just surfaces the ``sponsio skill install`` hint so
      users know the feature exists.

    * **ok** — at least one tool has a healthy, up-to-date skill.
      List which ones.

    * **warn** — at least one tool has a stale *copy* (the packaged
      SKILL.md has moved ahead of what's installed).  This is the
      classic ``pip install -U sponsio`` foot-gun: the Python API got
      upgraded but the skill the agent dispatcher reads is still
      V(n-1).  Nudge with the one-line fix.

    * **fail** — an install exists but is structurally broken
      (missing SKILL.md, wrong frontmatter, etc.).  Worth flagging
      loudly because the user thinks they're using Sponsio's skill
      but their agent isn't actually seeing it.
    """
    # Lazy import to avoid a hard cli → doctor circular reference and
    # to keep doctor's module-load cheap when these helpers aren't
    # needed (e.g. ``doctor --json`` in a Lambda).
    try:
        from sponsio.cli import (
            _packaged_skill_source,
            _SKILL_TOOL_DIRS,
            _verify_skill_install_target,
        )
    except Exception as e:  # pragma: no cover — cli always importable
        return CheckResult("Agent Skill", "skip", f"cli helpers unavailable: {e}")

    try:
        src = _packaged_skill_source()
    except FileNotFoundError as e:
        # The wheel itself is missing the skill data.  That's a
        # packaging bug, not a user config issue — flag it.
        return CheckResult("Agent Skill", "fail", f"packaged skill missing: {e}")

    probes = [
        _verify_skill_install_target(name, parent, src)
        for name, parent in _SKILL_TOOL_DIRS.items()
    ]

    ok = [p for p in probes if p.status == "ok"]
    drift = [p for p in probes if p.status == "drift"]
    broken = [p for p in probes if p.status == "broken"]

    if broken:
        names = ", ".join(p.tool for p in broken)
        return CheckResult(
            "Agent Skill",
            "fail",
            f"broken at {names} — re-run `sponsio skill install --force`",
        )
    if drift:
        # Drift = the installed SKILL.md content has diverged from the
        # packaged source (typically because the user ran ``pip install
        # -U sponsio`` without re-running ``sponsio skill install``).
        # The skill still works — it's just one minor version behind —
        # so we don't ``warn`` it: there's a dedicated ``sponsio skill``
        # subcommand for managing skill installs and pushing users
        # toward it from every ``sponsio onboard`` / ``sponsio doctor``
        # run is noise.  Demoted to ``skip`` so the line stays
        # diagnostic but doesn't tick the warn counter.
        names = ", ".join(p.tool for p in drift)
        return CheckResult(
            "Agent Skill",
            "skip",
            f"installed at {names} (one minor version behind packaged source)",
        )
    if ok:
        names = ", ".join(p.tool for p in ok)
        # Distinguish link vs copy so users know whether they're on
        # auto-upgrade rails or need to manually re-install after
        # ``pip install -U``.
        modes = sorted({p.mode for p in ok})
        return CheckResult(
            "Agent Skill",
            "ok",
            f"installed in {names} ({', '.join(modes)})",
        )

    # Nothing installed anywhere.  Check whether any of the tool
    # discovery dirs exist — if they do, the user has at least one
    # agent that would accept a skill; give them the specific hint.
    any_dir = any(parent.is_dir() for _, parent in _SKILL_TOOL_DIRS.items())
    hint = "`sponsio skill install` to register"
    return CheckResult(
        "Agent Skill",
        "skip",
        (
            f"not installed — {hint}"
            if any_dir
            else f"not installed (no Cursor/Claude/Codex skills dir found) — {hint}"
        ),
    )


def check_guard_smoke() -> CheckResult:
    """Build a real guard, run a fake tool cycle, verify it traced.

    This is the end-to-end wiring proof: if this check passes, the
    user's machine can import sponsio, construct a ``BaseGuard``,
    observe a tool call, and evaluate a contract.  If any piece is
    miswired (shadowed install, broken NL parser, missing dep) this
    is where we find out.
    """
    try:
        from sponsio.integrations.base import BaseGuard
    except Exception as e:
        return CheckResult("Guard smoke-test", "fail", f"import: {e}")

    # Sponsio prints the A/G contract banner at guard init time *always*
    # (so operators can't accidentally run silent).  That banner is
    # noise inside the doctor report — redirect stderr just for the
    # smoke-cycle.  Any real errors still surface via the except blocks.
    buf = io.StringIO()
    try:
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            guard = BaseGuard(
                agent_id="doctor",
                contracts=["tool `ping` must precede `pong`"],
                verbose=False,
            )
            guard.guard_before("ping", {})
            guard.guard_after("ping", "pong")
    except Exception as e:
        return CheckResult(
            "Guard smoke-test",
            "fail",
            f"{type(e).__name__}: {e}",
        )

    # Did auto-tag fire?
    writes = [e for e in guard._monitor.trace.events if e.event_type == "data_write"]
    if not writes:
        return CheckResult(
            "Guard smoke-test",
            "warn",
            "contract wired, but no data_write event recorded (auto-tag may be disabled)",
        )
    if writes[0].contains != ["ping"]:
        return CheckResult(
            "Guard smoke-test",
            "warn",
            f"contract wired, but contains={writes[0].contains!r} (expected ['ping'])",
        )
    return CheckResult(
        "Guard smoke-test",
        "ok",
        "contract wires up, auto-tag emits contains=['ping']",
    )


# ---------------------------------------------------------------------------
# Runner / printer
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Host hook wiring
# ---------------------------------------------------------------------------

CLAUDE_CODE_ON_FAILURE_MIN = (2, 1, 295)
"""First Claude Code release that honours ``onFailure`` on a hook."""


def _claude_code_version() -> tuple[int, int, int] | None:
    import shutil
    import subprocess

    exe = shutil.which("claude")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--version"], capture_output=True, text=True, timeout=5
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", out or "")
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def _sponsio_hook_commands(host: str) -> list[tuple[Path, str]]:
    """``(config file, command)`` for every Sponsio hook ``host`` runs,
    from the user config and the current project's."""
    from sponsio.integrations import hosts
    from sponsio.integrations.hosts import is_sponsio_hook_command

    try:
        spec = hosts.get(host)
    except KeyError:
        return []
    paths = [spec.config_path_user]
    if spec.config_path_project is not None:
        paths.append(Path.cwd() / spec.config_path_project)
    found: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        hooks = data.get("hooks") if isinstance(data, dict) else None
        if not isinstance(hooks, dict):
            continue
        for entries in hooks.values():
            for entry in entries if isinstance(entries, list) else []:
                if not isinstance(entry, dict):
                    continue
                inner = (
                    entry.get("hooks")
                    if isinstance(entry.get("hooks"), list)
                    else [entry]
                )
                for h in inner:
                    cmd = h.get("command") if isinstance(h, dict) else None
                    if (
                        isinstance(cmd, str)
                        and is_sponsio_hook_command(cmd, host)
                        and cmd not in seen
                    ):
                        seen.add(cmd)
                        found.append((path, cmd))
    return found


def _executable(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def _command_resolves(argv0: str) -> bool:
    import shutil

    return _executable(argv0) if os.sep in argv0 else shutil.which(argv0) is not None


def _check_shim_command(cmd: str) -> tuple[list[str], list[str], bool]:
    """``(blocking problems, warnings, daemon answers)`` for one shim
    hook command."""
    import shlex

    from sponsio.daemon.client import daemon_is_running
    from sponsio.integrations.hosts import socket_path_problem

    fails: list[str] = []
    warns: list[str] = []
    try:
        tokens = shlex.split(cmd)
    except ValueError as e:
        return [f"unparseable hook command ({e})"], [], False
    interp = tokens[0] if tokens else ""
    if not _executable(interp):
        fails.append(f"interpreter {interp} no longer exists (a rebuilt venv?)")
    shim = next((t for t in tokens if t.endswith("sponsio_shim.py")), "")
    if not shim or not os.path.isfile(shim):
        fails.append(f"shim {shim or '(none)'} is missing")

    def opt(name: str) -> str | None:
        return tokens[tokens.index(name) + 1] if name in tokens[:-1] else None

    sock = opt("--socket") or str(Path.home() / ".sponsio" / "sponsio.sock")
    too_long = socket_path_problem(sock)
    if too_long:
        fails.append(too_long)
    up = daemon_is_running(Path(sock), timeout_s=0.3)
    starter = opt("--sponsio")
    if starter:
        argv0 = shlex.split(starter)[0] if starter.strip() else ""
        starter_ok = bool(argv0) and _command_resolves(argv0)
    else:
        starter_ok = _executable(interp)
    if not up:
        if starter_ok:
            warns.append(f"no daemon at {sock}; the next hook will start one")
        else:
            fails.append(
                f"no daemon at {sock}, and the hook cannot start one "
                f"({starter or interp} not found)"
            )
    return fails, warns, up


def check_hook_wiring() -> CheckResult:
    """Every Sponsio hook a host runs, and whether it can actually run.

    A Claude Code ``PreToolUse`` hook carries ``onFailure: "block"`` and
    the shim denies when it cannot reach a daemon, so a hook pointing at
    something that no longer works (an interpreter removed with its
    venv, a socket in a deleted directory) does not fail open: it denies
    every tool call, including the ones the agent would use to fix it.
    This check names the cause and the fix, to run from a terminal.
    """
    fails: list[str] = []
    warns: list[str] = []
    oks: list[str] = []
    for host in ("claude-code", "cursor"):
        commands = _sponsio_hook_commands(host)
        if not commands:
            continue
        host_fails: list[str] = []
        host_warns: list[str] = []
        daemon_up = False
        for _path, cmd in commands:
            from sponsio.integrations.hosts import is_shim_command

            if is_shim_command(cmd):
                f, w, up = _check_shim_command(cmd)
                host_fails += f
                host_warns += w
                daemon_up = daemon_up or up
            else:
                host_warns.append(
                    "a hook runs the legacy entry point; "
                    f"`sponsio host install {host}` moves it onto the shim"
                )
        host_fails = list(dict.fromkeys(host_fails))
        host_warns = list(dict.fromkeys(host_warns))
        if host_fails:
            fails.append(
                f"{host}: " + "; ".join(host_fails) + ". Every tool call is "
                f"denied until fixed. From your terminal: "
                f"`sponsio host install {host}` to rewrite the hook, or "
                f"`sponsio host uninstall {host}` to remove it"
            )
        elif host_warns:
            warns.append(f"{host}: " + "; ".join(host_warns))
        else:
            oks.append(
                f"{host}: {len(commands)} hook(s)"
                + (", daemon answering" if daemon_up else "")
            )

    conf = _openclaw_plugin_config()
    if conf is not None:
        path, data = conf
        starter = data.get("sponsio") if isinstance(data, dict) else None
        if (
            isinstance(starter, list)
            and starter
            and not _command_resolves(str(starter[0]))
        ):
            warns.append(
                f"openclaw: {path} starts the daemon with {starter[0]}, which "
                "no longer exists; re-run `sponsio host install openclaw`"
            )
        else:
            oks.append("openclaw: plugin config present")

    if fails:
        return CheckResult("Hook wiring", "fail", " | ".join(fails + warns))
    if warns:
        return CheckResult("Hook wiring", "warn", " | ".join(warns + oks))
    if oks:
        return CheckResult("Hook wiring", "ok", "; ".join(oks))
    return CheckResult("Hook wiring", "skip", "no Sponsio host hooks installed")


def _hooks_through_daemon() -> bool:
    from sponsio.integrations.hosts import is_shim_command
    from sponsio.tier import _merged_managed, cursor_hooks_path, managed_settings_paths

    for host in ("claude-code", "cursor"):
        if any(is_shim_command(cmd) for _p, cmd in _sponsio_hook_commands(host)):
            return True
    # A system install wires the hooks in the hosts' managed settings.
    merged, _read = _merged_managed(managed_settings_paths())
    if "sponsio_shim" in json.dumps(merged.get("hooks", {})):
        return True
    cursor = cursor_hooks_path()
    try:
        if cursor is not None and "sponsio_shim" in cursor.read_text():
            return True
    except OSError:
        pass
    return _openclaw_plugin_config() is not None


TIER_NAMES = {
    0: "below Tier 1",
    1: "Tier 1 (dev)",
    2: "Tier 2 (team)",
    3: "Tier 3 (enterprise)",
}


def check_tier() -> CheckResult:
    """The enforcement tier, and what the next one needs (sponsio.tier)."""
    from sponsio.tier import assess_this_machine

    report = assess_this_machine(_hooks_through_daemon())
    name = TIER_NAMES[report.tier]
    if report.degraded:
        name += (
            " (degraded: " + "; ".join(g.name.lower() for g in report.degraded) + ")"
        )
    nxt = report.tier + 1
    missing = report.missing(nxt) if nxt <= 3 else []
    detail = name
    if missing:
        detail += f"; Tier {nxt} needs: " + "; ".join(m.name.lower() for m in missing)
    detail += " (`sponsio doctor --tier` for each guarantee)"
    return CheckResult("Enforcement tier", "ok" if report.tier >= 1 else "warn", detail)


def print_tier_report() -> int:
    """Each guarantee, pass or fail, with the fix. Returns the tier."""
    from sponsio.tier import assess_this_machine

    report = assess_this_machine(_hooks_through_daemon())
    click.echo()
    label = TIER_NAMES[report.tier] + (" (degraded)" if report.degraded else "")
    click.echo(click.style(f"Enforcement: {label}", bold=True))
    for t in (1, 2, 3):
        click.echo()
        click.echo(click.style(f"  Tier {t}", bold=True))
        for g in (x for x in report.guarantees if x.tier == t):
            if g.ok:
                icon = click.style("✓", fg="green")
            elif g.required:
                icon = click.style("✗", fg="red")
            else:
                icon = click.style("!", fg="yellow")
            click.echo(f"    {icon} {g.name}: {g.detail}")
            if not g.ok and g.fix:
                click.echo(f"        fix: {g.fix}")
    for note in report.notes:
        click.echo()
        click.echo(f"  {note}")
    click.echo()
    return report.tier


def _openclaw_plugin_config() -> tuple[Path, Any] | None:
    try:
        from sponsio.integrations.openclaw_install import (
            PLUGIN_CONFIG,
            _extension_target,
        )

        path = _extension_target() / PLUGIN_CONFIG
        return path, json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, ImportError):
        return None


def check_claude_code_version() -> CheckResult:
    """Whether Claude Code honours the ``onFailure: "block"`` the hook
    entries carry. Older releases ignore it: a hook that cannot start
    then lets the tool run, and the shim's own deadline (deny with exit
    2) is the only remaining layer."""
    version = _claude_code_version()
    if version is None:
        return CheckResult("Claude Code", "skip", "claude not found on PATH")
    shown = ".".join(map(str, version))
    need = ".".join(map(str, CLAUDE_CODE_ON_FAILURE_MIN))
    if version >= CLAUDE_CODE_ON_FAILURE_MIN:
        return CheckResult("Claude Code", "ok", f"{shown} (honours onFailure)")
    if not _sponsio_hook_commands("claude-code"):
        return CheckResult("Claude Code", "ok", f"{shown} (no Sponsio hook installed)")
    return CheckResult(
        "Claude Code",
        "warn",
        f"{shown} predates {need}: the hooks' onFailure: block is ignored, so a "
        f"hook that cannot start lets the tool run; only the shim's own deadline "
        f"(deny, exit 2) applies. Upgrade Claude Code to {need} or later",
    )


def _next_step(results: list[CheckResult]) -> str:
    """Pick the single most useful next command for the user.

    Priority: fix fails → add credentials → run a real scan → ship.
    """
    by_name = {r.name: r for r in results}

    if any(r.status == "fail" for r in results):
        fail = next(r for r in results if r.status == "fail")
        return f"Fix: {fail.name} — {fail.detail}"

    if by_name.get("LLM credentials", CheckResult("", "ok")).status == "warn":
        return (
            "Set GEMINI_API_KEY (free 1500 req/day at https://aistudio.google.com) "
            "then run ``sponsio scan <path> --llm``"
        )

    scan = by_name.get("Project scan")
    if scan and scan.status == "ok":
        return "Ready.  Next: ``sponsio scan <path> --out sponsio.yaml``"

    return "Ready.  Try ``sponsio demo`` to see Sponsio in action."


def check_cloud() -> CheckResult:
    """Say what the SDK will do on this machine, before an agent run does it.

    The point of this check is that cloud behaviour is implicit: a guard with
    ``config="sponsio://..."`` checks out at construction without being asked.
    A user should be able to find out what that will do from the terminal,
    not by reading a stack trace later.

    No key is ``skip``, not ``fail``. Running fully local is the default
    mode, not a broken setup.
    """
    from sponsio.cloud.client import NO_ADDRESS, CloudClient, CloudError

    client = CloudClient()
    if not client.configured:
        return CheckResult(
            "Cloud",
            "skip",
            "no API key — enforcement runs fully local (set SPONSIO_API_KEY "
            "or run `sponsio login` to use a hosted rulebook)",
        )

    if not client.url:
        return CheckResult(
            "Cloud",
            "warn",
            f"{NO_ADDRESS} — `sponsio://` configs will fall back to a cached or "
            f"local rulebook",
        )

    try:
        identity = client.whoami()
    except CloudError as exc:
        if exc.status in (401, 403):
            return CheckResult(
                "Cloud",
                "fail",
                f"key rejected by {client.url} — `sponsio://` configs will fall "
                f"back to a cached or local rulebook",
            )
        return CheckResult(
            "Cloud",
            "warn",
            f"{client.url} unreachable ({exc}) — `sponsio://` configs will fall "
            f"back to a cached or local rulebook",
        )

    tenant = (identity.get("tenant") or {}).get("name") or "?"
    projects = identity.get("projects") or []
    agents = identity.get("agents_with_rulebooks") or []
    detail = f"{client.url} · {tenant}"
    if projects:
        detail += " · projects: " + ", ".join(projects)
    # The field counts books, not published ones: an agent whose every
    # version is an unreviewed draft is in it. Saying "published" here would
    # green-tick rules nobody has looked at, and push creates a draft too.
    detail += (
        " · rulebooks for: " + ", ".join(agents)
        if agents
        else " · no rulebook yet (a first push uploads one as a draft)"
    )
    return CheckResult("Cloud", "ok", detail)


def run_doctor(path: Path, *, with_llm: bool = False) -> tuple[list[CheckResult], int]:
    """Run all checks against ``path`` and return ``(results, exit_code)``.

    ``with_llm`` adds a real (network-touching) LLM ping at the end —
    opt-in because most ``doctor`` invocations should be runnable on
    a plane in <1s.

    Exit code is non-zero iff any check reports ``fail`` (warnings
    don't fail the command — they're advisory).
    """
    checks: list[Callable[[], CheckResult]] = [
        check_python,
        check_sponsio_import,
        check_optional_sdks,
        check_llm_credentials,
        check_mode,
        lambda: check_sponsio_yaml(path),
        lambda: check_project_scan(path),
        check_guard_smoke,
        check_hook_wiring,
        check_claude_code_version,
        check_tier,
        check_cloud,
        # Skill check last: it's informational ("the Agent Skill
        # feature is optional"), so it should never distract from
        # hard failures above.
        check_skill_installed,
    ]

    if with_llm:
        # The ping needs the resolved extractor section so a YAML
        # provider/key configuration is honoured.  Resolved lazily
        # (and silently — failure to load YAML already surfaces in
        # ``check_sponsio_yaml`` above; we don't want to double-fail).
        def _ping() -> CheckResult:
            section = None
            yaml_path = _resolve_yaml_path(path)
            if yaml_path is not None:
                try:
                    from sponsio.config import load_config

                    section = load_config(yaml_path).extractor
                except Exception:
                    section = None
            return check_llm_ping(section)

        checks.append(_ping)

    results: list[CheckResult] = []
    for fn in checks:
        try:
            results.append(fn())
        except Exception as e:  # defensive — a check must never raise
            name = getattr(fn, "__name__", "check")
            results.append(CheckResult(name, "fail", f"uncaught: {e!r}"))

    exit_code = 1 if any(r.status == "fail" for r in results) else 0
    return results, exit_code


def report_to_dict(results: list[CheckResult], exit_code: int) -> dict:
    """Serialise a doctor run for machine consumption.

    Used by ``--json`` so IDE plugins, CI pre-flight gates, fleet
    dashboards, and remote-support workflows can ingest the same
    truth that the human-readable report shows.

    The schema is deliberately flat and stable:

    - ``checks[].{name,status,detail}`` — one entry per check, in
      the order they ran.  ``status`` is one of ``ok|warn|fail|skip``.
    - ``summary.{ok,warn,fail,skip}`` — counts, so consumers can
      build a single badge without re-iterating.
    - ``exit_code`` — mirror of the process exit, surfaced in the
      payload so dashboards can colour without parsing argv.
    - ``next_step`` — human-readable string; intentionally NOT
      machine-actionable (consumers should look at ``checks`` for
      that).  Included so a "show me the report" UI doesn't have
      to re-implement the prioritisation heuristic.
    - ``schema_version`` — bump on breaking shape changes; kept at
      ``1`` until then so consumers can pin.
    """
    summary = {"ok": 0, "warn": 0, "fail": 0, "skip": 0}
    for r in results:
        summary[r.status] += 1
    return {
        "schema_version": 1,
        "exit_code": exit_code,
        "summary": summary,
        "next_step": _next_step(results),
        "checks": [
            {
                "name": r.name,
                "status": r.status,
                "detail": r.detail,
            }
            for r in results
        ],
    }


def print_report(results: list[CheckResult]) -> None:
    """Render the report to the terminal."""
    click.echo()
    click.echo(click.style("sponsio doctor", bold=True))
    click.echo()

    name_width = max((len(r.name) for r in results), default=0)
    for r in results:
        icon = click.style(r.icon, fg=r.color, bold=True)
        name = click.style(r.name.ljust(name_width), bold=False)
        click.echo(f"  {icon} {name}  {r.detail}")

    click.echo()
    fails = sum(1 for r in results if r.status == "fail")
    warns = sum(1 for r in results if r.status == "warn")
    if fails:
        click.secho(
            f"  {fails} check(s) failed, {warns} warning(s)",
            fg="red",
            bold=True,
        )
    elif warns:
        click.secho(
            f"  All core checks passed ({warns} warning(s))",
            fg="yellow",
        )
    else:
        click.secho("  All checks passed", fg="green", bold=True)

    click.echo()
    click.echo(f"  {_next_step(results)}")
    click.echo()

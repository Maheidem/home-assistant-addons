#!/usr/bin/env python3
"""Render Pi Agent's configuration from the add-on options (/data/options.json).

Called by run.sh on every start. Writes the generated files and prints `export NAME=value`
lines on stdout for run.sh to eval; all log output goes to stderr.

Ownership model:
  - models.json, pi-permissions.jsonc, /etc/pi-web/defaults.json, defaults in settings.json
      -> regenerated each start
  - <agent dir>/mcp-manager/config.json -> merged each start: only the connection keys of our three
    servers are rewritten; the choices made in the Web UI (enabledServers, exposure, toolExposure)
    and any servers the user added stay; legacy entries in <agent dir>/mcp.json are migrated once
  - AGENTS.md, skills, pi-web/projects.json, packages the user installed -> seeded once, never overwritten
  - /config/models.override.json, /config/pi-permissions.override.json
      -> optional, deep-merged over the generated files

Structure adapted from Robson Felix's Claude Code add-on (MIT).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import sys
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NotRequired, TypedDict

# Anything json.loads can return. Pi's config files are free-form, so we do not model them further.
Json = Any


class BuiltinKey(TypedDict):
    """One `builtin_api_keys` entry: a key for a provider Pi already knows (e.g. MISTRAL_API_KEY)."""

    env_var: str
    api_key: str


class CustomProvider(TypedDict):
    """One `custom_providers` entry: any OpenAI-compatible endpoint."""

    name: str
    base_url: str
    api_key: str
    models: NotRequired[list[str | None]]


# Result of probing <base_url>/models: (model ids, HTTP status as text or "000", start of the body).
Discovery = tuple[list[str], str, str]
Discoverer = Callable[[str, str], Discovery]

# Paths come from environment variables so tests (and dev/run-local.sh) can point at a scratch tree.
OPTIONS = Path(os.environ.get("OPTIONS_FILE", "/data/options.json"))
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
CONFIG_DIR = Path(os.environ.get("CONFIG_DIR", "/config"))
SEED_DIR = Path(os.environ.get("PI_SEED_DIR", "/opt/pi-seed"))
DEFAULTS_DIR = Path(os.environ.get("DEFAULTS_DIR", "/opt/defaults"))
ROOT_HOME = Path(os.environ.get("ROOT_HOME", "/root"))
PPS_DIR = Path(os.environ.get("PPS_DIR", "/opt/pps"))
PI_WEB_DEFAULTS_FILE = Path(os.environ.get("PI_WEB_DEFAULTS_FILE", "/etc/pi-web/defaults.json"))

# Extensions bundled in the image; re-synced from the seed when their version changes.
PINNED_PACKAGES = ["pi-permission-system"]
# Bundled in older versions, not any more: pi-mcp-adapter until 0.2.1 (Pi has MCP built in),
# rpiv-web-tools until 0.2.3 (the Firecrawl MCP server replaces it) and its dependency rpiv-config.
# Removed from an upgraded install.
LEGACY_PACKAGES = ["pi-mcp-adapter", "@juicesharp/rpiv-web-tools", "@juicesharp/rpiv-config"]

# MCP server names (keys in <agent dir>/mcp-manager/config.json). The Supervisor token is never written:
# the wrapper hass-mcp-run reads it from the environment. The ha-mcp URL holds a secret path, so it is a
# literal `url` (Pi does not expand variables there); the file is mode 0600 and protected from the agent.
HASS_MCP_SERVER = "homeassistant"  # small fallback set (hass-mcp, runs in this container)
HA_MCP_SERVER = "ha"  # main set (ha-mcp, in the user's own Home Assistant MCP Server app; tools ha_*)
# Web search and page reading: the owner's Firecrawl MCP server, by URL, with OAuth. Pi stores the
# tokens in <agent dir>/mcp-auth.json (not written by us; protected from the agent).
FIRECRAWL_MCP_SERVER = "firecrawl"
MANAGED_MCP_SERVERS = (HASS_MCP_SERVER, HA_MCP_SERVER, FIRECRAWL_MCP_SERVER)

# Never readable by the agent when restrict_sensitive_files is on, and never writable at all.
PROTECTED_PATHS = [
    "*secrets.yaml*",
    "/homeassistant/.storage/*",
    "/homeassistant/.cloud/*",
    "/homeassistant/.git/*",
    "/ssl/*",
    "/backup/*",
    "*.key",
    "*.pem",
    "/data/options.json",
    "/data/pi-agent/auth.json",
    "/data/pi-agent/mcp.json",
    "/data/pi-agent/mcp-manager/*",
    "/data/pi-agent/mcp-auth*",  # OAuth tokens, and the lock files mcp-auth-refresh-* of the refresh
    "/proc/*/environ",
    "/addon_configs/*/secrets*",
    "*.env",
    "*credentials*",
]


class Fatal(Exception):
    """Configuration problem that must stop the add-on (fail closed)."""


def log(level: str, msg: str) -> None:
    """Log lines go to stderr: stdout is reserved for the `export` lines run.sh evals."""
    print(f"[{level}] {msg}", file=sys.stderr, flush=True)


def info(msg: str) -> None:
    log("INFO", msg)


def warn(msg: str) -> None:
    log("WARN", msg)


PROBLEMS: list[str] = []  # every error line; pi-start shows them when the terminal opens


def err(msg: str) -> None:
    PROBLEMS.append(msg)
    log("ERROR", msg)


# --- small helpers -----------------------------------------------------------------------------


def read_json(path: str | Path, default: Json = None) -> Json:
    """Parsed JSON, or `default` if the file is missing or not valid JSON."""
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path: str | Path, data: Json, mode: int | None = None) -> None:
    """Write via a temp file + rename so a crash never leaves a half-written config behind."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    # Create the file with its final mode so secrets are never readable, even briefly.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode if mode is not None else 0o666)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(data, indent=2) + "\n")
    if mode is not None:
        os.chmod(tmp, mode)  # the umask may have narrowed it further; make it exact
    os.replace(tmp, path)


def deep_merge(base: Json, extra: Json) -> Json:
    """Recursive object merge; anything that is not an object in `extra` replaces the value."""
    if isinstance(base, dict) and isinstance(extra, dict):
        out = dict(base)
        for k, v in extra.items():
            out[k] = deep_merge(base[k], v) if k in base else v
        return out
    return extra


def merge_override(data: dict[str, Json], path: str | Path, what: str) -> dict[str, Json]:
    """Merge the user's optional override file over generated config. A broken file is ignored, not fatal."""
    path = Path(path)
    if not path.is_file():
        return data
    extra = read_json(path)
    if not isinstance(extra, dict):
        err(f"{path} is not a valid JSON object; ignoring it")
        return data
    info(f"Merged {path} into the {what}")
    merged: dict[str, Json] = deep_merge(data, extra)
    return merged


def _under_symlinked_dir(dst: Path, target: Path) -> bool:
    """True if a directory between `dst` (exclusive) and `target` is a symlink in the destination tree.
    Copying through it would write outside `dst`, so such entries are skipped."""
    ancestors = [q for q in target.relative_to(dst).parents if q != Path(".")]
    return any((dst / q).is_symlink() for q in ancestors)


def copy_no_clobber(src: str | Path, dst: str | Path) -> None:
    """Like `cp -an`: copy what is missing, never overwrite."""
    src, dst = Path(src), Path(dst)
    for p in sorted(src.rglob("*")):
        target = dst / p.relative_to(src)
        if (target.is_symlink() and p.is_dir() and not p.is_symlink()) or _under_symlinked_dir(dst, target):
            continue
        if p.is_dir() and not p.is_symlink():
            target.mkdir(parents=True, exist_ok=True)
        elif not target.exists() and not target.is_symlink():
            target.parent.mkdir(parents=True, exist_ok=True)
            if p.is_symlink():
                os.symlink(os.readlink(p), target)
            else:
                shutil.copy2(p, target)


def copy_overwrite(src: str | Path, dst: str | Path) -> None:
    """Like `cp -a`: copy everything, replacing same-named files and symlinks (shutil.copytree cannot)."""
    src, dst = Path(src), Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for p in sorted(src.rglob("*")):
        target = dst / p.relative_to(src)
        if (target.is_symlink() and p.is_dir() and not p.is_symlink()) or _under_symlinked_dir(dst, target):
            continue
        if p.is_dir() and not p.is_symlink():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink() or target.is_file():
            target.unlink()
        if p.is_symlink():
            os.symlink(os.readlink(p), target)
        else:
            shutil.copy2(p, target)


def package_version(root: str | Path, pkg: str) -> str | None:
    """Installed version of an npm package under <root>/npm, or None if absent."""
    data = read_json(Path(root) / "npm" / "node_modules" / pkg / "package.json", {})
    version = data.get("version") if isinstance(data, dict) else None
    return version if isinstance(version, str) else None


# --- seeding -----------------------------------------------------------------------------------


def seed_agent_dir(agent_dir: Path) -> None:
    """Make /data/pi-agent ready: copy the image's seed in, sync pinned extensions, add default AGENTS.md/skills."""
    agent_dir.mkdir(parents=True, exist_ok=True)
    if SEED_DIR.is_dir():
        copy_no_clobber(SEED_DIR, agent_dir)

    # Extensions are copied once, then re-synced only when the image ships a different version.
    # (Never overwrite on every start: the user may have installed packages of their own.)
    need_sync = False
    for pkg in PINNED_PACKAGES:
        seed_version = package_version(SEED_DIR, pkg)
        if seed_version is None:
            err(f"{pkg} missing from the image ({SEED_DIR}/npm/node_modules/{pkg})")
            if pkg == "pi-permission-system":
                raise Fatal("the permission extension is missing from the image")
            continue
        if seed_version != package_version(agent_dir, pkg):
            need_sync = True
            info(f"{pkg} will be updated to {seed_version}")
    if need_sync:
        try:
            copy_overwrite(SEED_DIR / "npm", agent_dir / "npm")
        except OSError as e:
            raise Fatal(f"could not update the bundled extensions: {e}") from e
    # Upgrade: packages that the image no longer ships go away (the adapter before 0.2.2, rpiv-web-tools before 0.2.4),
    # and so does the tool cache of the adapter.
    for legacy in LEGACY_PACKAGES:
        shutil.rmtree(agent_dir / "npm/node_modules" / legacy, ignore_errors=True)
        if legacy.startswith("@"):  # scoped: drop the scope folder when it is now empty
            with contextlib.suppress(OSError):
                (agent_dir / "npm/node_modules" / legacy).parent.rmdir()
    (agent_dir / "mcp-cache.json").unlink(missing_ok=True)
    # Fail closed: without the permission extension the safety model does not exist.
    if not (agent_dir / "npm/node_modules/pi-permission-system").is_dir():
        raise Fatal("permission extension is not installed; refusing to start without it")

    # User-owned files: seeded once, never overwritten.
    if not (agent_dir / "AGENTS.md").exists():
        shutil.copy2(DEFAULTS_DIR / "AGENTS.md", agent_dir / "AGENTS.md")
    (agent_dir / "skills").mkdir(exist_ok=True)
    if (DEFAULTS_DIR / "skills").is_dir():
        copy_no_clobber(DEFAULTS_DIR / "skills", agent_dir / "skills")


# --- providers ---------------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: urllib would forward the Authorization header to the new host."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def discover_models(base_url: str, api_key: str) -> Discovery:
    """Ask <base_url>/models. Returns (ids, code, start of the response body)."""
    url = base_url.rstrip("/") + "/models"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}"})
    code, body = "000", ""  # "000" = no HTTP response at all
    try:
        with _OPENER.open(req, timeout=15) as resp:
            code, body = str(resp.status), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        code, body = str(e.code), e.read().decode("utf-8", "replace")
    except Exception as e:  # connection refused, DNS, timeout, bad URL ...
        body = str(e)
    ids = []
    if code == "200":
        with contextlib.suppress(ValueError, AttributeError):  # not JSON, or not the shape we expect
            ids = [m["id"] for m in json.loads(body).get("data", []) if isinstance(m, dict) and m.get("id")]
    return ids, code, " ".join(body.split())[:200]


def build_models(opts: dict[str, Json], discover: Discoverer = discover_models) -> dict[str, Json]:
    """models.json content from custom_providers. API keys are never written into it:
    Pi resolves them at use time by running the `!jq ...` command against the options file."""
    providers: dict[str, Json] = {}
    for i, c in enumerate(opts.get("custom_providers") or []):
        name, base_url = c["name"], c["base_url"]
        ids = [m for m in (c.get("models") or []) if m]  # skip null/empty entries from the options form
        if not ids:  # no models listed: ask the endpoint
            ids, code, body = discover(base_url, c["api_key"])
            if not ids:
                warn(f"{name}: could not list models from {base_url.rstrip('/')}/models (HTTP {code}): {body}")
        ids = list(dict.fromkeys(ids))  # drop duplicates, keep the order given
        providers[name] = {
            "baseUrl": base_url,
            "api": "openai-completions",
            "apiKey": f"!jq -r '.custom_providers[{i}].api_key' {OPTIONS}",
            # Generic OpenAI-compatible servers reject several OpenAI-only request fields.
            "compat": {
                "supportsDeveloperRole": False,
                "supportsReasoningEffort": False,
                "supportsUsageInStreaming": False,
                "maxTokensField": "max_tokens",
            },
            "models": [{"id": m} for m in ids],
        }
        info(f"Custom provider: {name} ({len(ids)} models)")
        if not ids:
            err(
                f"{name} has no models, so Pi will say 'No models available'. Add a model id under "
                "custom_providers -> models in the add-on options (copy it from the provider's dashboard), "
                "then restart."
            )
    return {"providers": providers}


# --- permission policy -------------------------------------------------------------------------


# Read-only tool names. Everything else asks. Pi's built-in MCP registers each tool as
# `mcp__<server>__<tool>`; a call from the model or from a codemode script runs through the tool pipeline
# under that name and is matched by the `tools` rules.
MCP_READ_TOOLS = {
    HASS_MCP_SERVER: ["get_*", "list_*", "search_*", "domain_summary*", "system_overview"],
    HA_MCP_SERVER: ["ha_get_*", "ha_search*", "ha_list_*", "ha_config_get_*", "ha_config_list_*", "ha_eval_template"],
    # Only the read tools by exact name. crawl, batch_scrape, extract, cancel_job, inference_update and
    # inference_test ask.
    FIRECRAWL_MCP_SERVER: [
        f"firecrawl_{t}"
        for t in (
            "search",
            "scrape",
            "map",
            "similarity_search",
            "crawl_status",
            "batch_status",
            "health",
            "inference_config",
        )
    ],
}


# Shell commands that run without a question. The matcher tests the WHOLE command text and `*` also matches
# `;`, `&&`, `|`, `>` and `$(...)`, so a pattern with `*` is only safe together with BASH_OPERATORS below.
# Only commands that cannot write or run other programs. Left out on purpose: cat, head, tail, grep, rg
# (a glob or quote can hide a protected file name from the deny rules), find (-delete, -exec),
# git branch with arguments (-D), and git log/diff/show with arguments (--output=FILE writes a file).
BASH_READ_ONLY = [
    "pwd",
    "ls *",
    "wc *",
    "git status *",
    "git branch",
    "git log",
    "git log --oneline",
    "git diff",
    "git diff --stat",
    "git show",
]
# A command that holds one of these chains or redirects (or runs a substitution): it asks again, even when
# an allow rule above matches. `*;*` also matches `;` inside quotes: that asks too, which is safe.
BASH_OPERATORS = [";", "&", "|", ">", "<", "`", "$", "\n"]


def build_policy(restrict: bool, agent_dir: Path) -> dict[str, Json]:
    """pi-permission-system policy. The LAST matching rule wins, so broad rules come first and
    denies come last (dict insertion order is preserved in the JSON file).
    Reads are free inside the mapped folders; writes, edits and bash ask first. Bash patterns match
    the whole command string, so denies there are a speed bump, not a sandbox."""
    agent = str(agent_dir)
    # Files that control or could disable enforcement: never writable by the agent.
    control_files = [
        f"{agent}/pi-permissions.jsonc",
        f"{agent}/settings.json",
        f"{agent}/models.json",
        f"{agent}/mcp.json",
        f"{agent}/mcp-manager/*",
        f"{agent}/extensions/*",
        f"{agent}/npm/*",
        f"{DATA_DIR}/pi-web/config.json",
        "/etc/pi-web/*",
        "/opt/pps/*",
        "/config/*override*",
        "*/.pi/*",
        "/data/options.json",
    ]
    never_writable = PROTECTED_PATHS + control_files + ["/opt/*", "/usr/*", "/etc/*", "/root/.bash*", "/root/.profile"]

    tools: dict[str, str] = {
        "read": "allow",
        "grep": "allow",
        "find": "allow",
        "ls": "allow",
        "write": "ask",
        "edit": "ask",
        # The script itself is not read-only; each MCP call it makes is checked on its own (rules below).
        "codemode": "ask",
    }
    for server, patterns in MCP_READ_TOOLS.items():
        tools.update({f"mcp__{server}__{p}": "allow" for p in patterns})
    if restrict:  # path-scoped denies come after the broad "allow" so they win
        for p in PROTECTED_PATHS:
            for tool in ("read", "grep", "find"):
                tools[f"{tool}:{p}"] = "deny"
    for p in never_writable:
        for tool in ("write", "edit"):
            tools[f"{tool}:{p}"] = "deny"

    # Order matters (last match wins): ask for everything, then the read-only allows, then the operator
    # asks that take those allows back, then the denies, which nothing above can override.
    bash: dict[str, str] = {"*": "ask"}
    bash.update({c: "allow" for c in BASH_READ_ONLY})
    bash.update({f"*{c}*": "ask" for c in BASH_OPERATORS})
    bash.update(
        {
            "sudo *": "deny",
            "rm -rf /*": "deny",
            "rm -rf /": "deny",
            "*pi-permissions.jsonc*": "deny",
            "*.pi/*": "deny",
        }
    )
    if restrict:
        bash.update(
            {
                "*secrets.yaml*": "deny",
                "*/.storage/*": "deny",
                "*/.cloud/*": "deny",
                "*/data/options.json*": "deny",
                "*/pi-agent/mcp.json*": "deny",
                "*/pi-agent/mcp-manager*": "deny",
                "*/pi-agent/mcp-auth*": "deny",
                "*/proc/*/environ*": "deny",
            }
        )

    special: dict[str, str] = {"doom_loop": "deny", "external_directory": "ask"}
    for d in ("/homeassistant", "/config", "/share", "/media", "/data/backups"):
        special[f"external_directory:{d}/*"] = "allow"
    # Other add-ons' configs often hold credentials: reading them asks first.
    special["external_directory:/addon_configs/*"] = "ask"
    special["external_directory:/ssl/*"] = "ask"
    special["external_directory:/backup/*"] = "ask"
    special["external_directory:/tmp/*"] = "allow"
    special["external_directory:/data/pi-agent/skills/*"] = "allow"
    special["external_directory:/data/pi-agent/AGENTS.md"] = "allow"
    # Paths outside the working directory that must stay unreachable even if someone approves a prompt.
    for p in sorted({p for p in (PROTECTED_PATHS if restrict else []) + control_files if p.startswith("/")}):
        special[f"external_directory:{p}"] = "deny"

    return {
        "defaultPolicy": {"tools": "ask", "bash": "ask", "skills": "allow", "special": "ask"},
        "tools": tools,
        "bash": bash,
        "skills": {"*": "allow"},
        "special": special,
    }


# --- settings.json -----------------------------------------------------------------------------


def drop_entry(settings: dict[str, Json], key: str, entry: str) -> None:
    """Remove one exact entry from a list setting; drop the key when the list becomes empty."""
    if key not in settings:
        return
    rest = [e for e in settings[key] if e != entry] if isinstance(settings[key], list) else settings[key]
    if rest:
        settings[key] = rest
    else:
        del settings[key]


def package_source(entry: Json) -> str:
    """Source string of a `packages` entry, which Pi allows as a string or as {"source": ...}."""
    source = entry.get("source") if isinstance(entry, dict) else entry
    return source if isinstance(source, str) else ""


def update_settings(path: str | Path, provider: str, model: str) -> None:
    """Merge our defaults into Pi's settings.json and keep everything else Pi wrote."""
    settings = read_json(path, None)
    if not isinstance(settings, dict):
        if Path(path).exists():
            warn(f"{path} was not valid JSON; starting a fresh one")
        settings = {}
    for key, value in (("defaultProvider", provider), ("defaultModel", model)):
        if value:
            settings[key] = value
        else:
            settings.pop(key, None)
    # 0.2.1 switched Pi's built-in MCP off and forced codemode. Undo exactly those two entries.
    drop_entry(settings, "extensions", "-builtin:mcp")
    drop_entry(settings, "defaultTools", "+codemode")
    # The bundled extensions must always be installed at the pinned versions, even for an old settings.json.
    # Packages: keep the user's own, but replace any stale pin of ours with the version in the image.
    seed = read_json(SEED_DIR / "settings.json", {})
    if seed.get("packages"):
        stale = tuple(f"npm:{p}" for p in PINNED_PACKAGES + LEGACY_PACKAGES)
        kept = [p for p in settings.get("packages") or [] if not package_source(p).startswith(stale)]
        # Object-form entries ({"source": ...}) are kept as written; only plain strings can be de-duplicated.
        strings = sorted({p for p in kept if isinstance(p, str)} | set(seed["packages"]))
        settings["packages"] = strings + [p for p in kept if not isinstance(p, str)]
    write_json(path, settings)


# --- MCP servers -------------------------------------------------------------------------------


# Keys that say how to reach a server. They are rebuilt at each start. Every other key of an entry
# (exposure, toolExposure, description, timeout, ...) belongs to the user and is kept.
# `enabled` is forbidden inside mcp-manager server definitions (toggles live in top-level `enabledServers`).
# `oauth` is one of the connection keys: it says how to sign in, and the tokens live in mcp-auth.json.
MCP_CONNECTION_KEYS = ("command", "args", "env", "cwd", "url", "headers", "type", "oauth")


def build_mcp_servers(ha_mcp_url: str, firecrawl_mcp_url: str, backup_dir: Path) -> dict[str, Json]:
    """Connection keys of our servers. The Supervisor token is not here: the wrapper hass-mcp-run
    takes it from the environment. An empty URL leaves its server out. Firecrawl signs in by OAuth with a
    dynamic client registration; the exposure of its tools is the owner's choice in the UI."""
    servers: dict[str, Json] = {
        # Dashboard tools save a backup before every change; /root is ephemeral, /data is not.
        HASS_MCP_SERVER: {"command": "hass-mcp-run", "env": {"HASS_MCP_BACKUP_DIR": str(backup_dir)}}
    }
    if ha_mcp_url:
        servers[HA_MCP_SERVER] = {"url": ha_mcp_url}
    if firecrawl_mcp_url:
        servers[FIRECRAWL_MCP_SERVER] = {"url": firecrawl_mcp_url, "oauth": {"clientRegistration": "dcr"}}
    return servers


def _migrate_legacy_mcp_json(legacy_path: Path) -> tuple[dict[str, bool], dict[str, dict[str, Json]]]:
    """Pop our managed servers out of legacy <agent dir>/mcp.json so Pi-native MCP does not override
    pi-mcp-manager toggles. Returns (legacy_enabled, legacy_kept) for migrated servers."""
    legacy_enabled: dict[str, bool] = {}
    legacy_kept: dict[str, dict[str, Json]] = {}
    if not legacy_path.is_file():
        return legacy_enabled, legacy_kept
    legacy = read_json(legacy_path, None)
    if not (isinstance(legacy, dict) and isinstance(legacy.get("mcpServers"), dict)):
        return legacy_enabled, legacy_kept
    legacy_servers: dict[str, Json] = legacy["mcpServers"]
    changed = False
    for name in MANAGED_MCP_SERVERS:
        if name not in legacy_servers:
            continue
        old = legacy_servers.pop(name)
        changed = True
        if isinstance(old, dict):
            enabled_val = old.get("enabled", True)
            legacy_enabled[name] = enabled_val if isinstance(enabled_val, bool) else bool(enabled_val)
            legacy_kept[name] = {k: v for k, v in old.items() if k not in MCP_CONNECTION_KEYS and k != "enabled"}
    if changed:
        write_json(legacy_path, legacy, mode=0o600)
        info(f"Migrated managed MCP servers out of {legacy_path}")
    return legacy_enabled, legacy_kept


def sync_mcp_configs(agent_dir: Path, ours: dict[str, Json]) -> None:
    """Sync our managed MCP servers into <agent dir>/mcp-manager/config.json and migrate any legacy
    entries out of <agent dir>/mcp.json. User-added servers and Web UI toggle states are preserved."""
    legacy_enabled, legacy_kept = _migrate_legacy_mcp_json(agent_dir / "mcp.json")

    config_path = agent_dir / "mcp-manager" / "config.json"
    current = read_json(config_path, None)
    valid = (
        isinstance(current, dict)
        and isinstance(current.get("servers", {}), dict)
        and isinstance(current.get("enabledServers", []), list)
    )
    if config_path.exists() and not valid:
        warn(f"{config_path} is not a valid MCP file; it is kept as {config_path.name}.bad and a new one is written")
        os.replace(config_path, config_path.with_name(config_path.name + ".bad"))
        current = None
    data: dict[str, Json] = current or {}
    servers: dict[str, Json] = dict(data.get("servers") or {})
    enabled_list: list[str] = [s for s in (data.get("enabledServers") or []) if isinstance(s, str)]

    for name in MANAGED_MCP_SERVERS:
        if name not in ours:
            servers.pop(name, None)
            enabled_list = [s for s in enabled_list if s != name]
            continue
        existed = name in servers
        old = servers.get(name)
        kept = (
            {k: v for k, v in old.items() if k not in MCP_CONNECTION_KEYS and k != "enabled"}
            if isinstance(old, dict)
            else {}
        )
        if not existed and name in legacy_kept:
            kept = {**legacy_kept[name], **kept}
        servers[name] = {**ours[name], **kept}
        if not existed and legacy_enabled.get(name, True) and name not in enabled_list:
            enabled_list.append(name)

    enabled_list = list(dict.fromkeys(enabled_list))
    write_json(config_path, {"servers": servers, "enabledServers": enabled_list}, mode=0o600)


# --- pi-web ------------------------------------------------------------------------------------


def build_pi_web_defaults(theme: str) -> dict[str, Json]:
    """Server-side defaults for @jmfederico/pi-web written on every start."""
    theme_id = "themes:pi-web-light" if theme == "light" else "themes:pi-web-dark"
    return {
        "installationName": "Home Assistant",
        "defaultTheme": {"themeId": theme_id, "auto": False},
        "pathAccess": {
            "allowedPaths": ["/homeassistant", "/config", "/share", "/media"],
        },
    }


def seed_pi_web_projects(pi_web_dir: Path, workdir: str) -> None:
    """Seed <pi_web_dir>/projects.json with the default working directory if not already present."""
    projects_path = pi_web_dir / "projects.json"
    normalized = workdir.rstrip("/") or "/"
    current = read_json(projects_path, None)
    valid = isinstance(current, dict) and isinstance(current.get("projects"), list)
    if projects_path.exists() and not valid:
        warn(
            f"{projects_path} is not a valid projects file; "
            f"it is kept as {projects_path.name}.bad and a new one is written"
        )
        os.replace(projects_path, projects_path.with_name(projects_path.name + ".bad"))
        current = None
    projects: list[Json] = list(current["projects"]) if current is not None else []
    if any(isinstance(p, dict) and p.get("path") == normalized for p in projects):
        return
    name = "Home Assistant" if normalized == "/homeassistant" else (Path(normalized).name or normalized)
    projects.append(
        {
            "id": str(uuid.uuid4()),
            "name": name,
            "path": normalized,
            "createdAt": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        }
    )
    write_json(projects_path, {"projects": projects})


# --- main --------------------------------------------------------------------------------------


def usable_builtin_keys(opts: dict[str, Json]) -> list[BuiltinKey]:
    """`builtin_api_keys` entries that have both a name and a key (the options form allows empty ones)."""
    return [e for e in opts.get("builtin_api_keys") or [] if e.get("env_var") and e.get("api_key")]


def opt(opts: dict[str, Json], key: str, default: Json = "") -> Json:
    """Option value, treating a missing key and an explicit null the same (HA may send either)."""
    value = opts.get(key)
    return default if value is None else value


def main() -> None:
    """Render everything and print the exports. Raises Fatal for problems that must stop the add-on."""
    opts = read_json(OPTIONS)
    if not isinstance(opts, dict):
        raise Fatal(f"cannot read {OPTIONS}")

    provider = str(opt(opts, "default_provider"))
    model = str(opt(opts, "default_model"))
    enable_mcp = bool(opt(opts, "enable_mcp", True))
    restrict = bool(opt(opts, "restrict_sensitive_files", True))

    agent_dir = DATA_DIR / "pi-agent"
    exports: dict[str, str] = {"PI_CODING_AGENT_DIR": str(agent_dir)}

    seed_agent_dir(agent_dir)

    # Keys for Pi's built-in providers, e.g. MISTRAL_API_KEY (see Pi's providers.md).
    builtin = usable_builtin_keys(opts)
    for entry in builtin:
        name, key = entry["env_var"], entry["api_key"]
        # The name ends up in a shell `export` line, so it must be a plain identifier.
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise Fatal(f"invalid environment variable name: {name!r}")
        exports[name] = key
        info(f"Built-in provider key set: {name}")

    # models.json: regenerated every start; the user can layer /config/models.override.json on top.
    models = merge_override(build_models(opts), CONFIG_DIR / "models.override.json", "models.json")
    if not isinstance(models.get("providers"), dict):
        raise Fatal('models.override.json must keep "providers" an object')
    write_json(agent_dir / "models.json", models)

    if provider and provider not in models["providers"] and not builtin:
        warn(f"default_provider '{provider}' is neither a custom provider nor backed by a builtin_api_keys entry")
    if not opts.get("custom_providers") and not builtin:
        err("No provider configured. Add an entry under builtin_api_keys or custom_providers and restart.")

    # settings.json: only our defaults are touched; everything else Pi wrote stays.
    update_settings(agent_dir / "settings.json", provider, model)

    policy = merge_override(
        build_policy(restrict, agent_dir), CONFIG_DIR / "pi-permissions.override.json", "permission policy"
    )
    write_json(agent_dir / "pi-permissions.jsonc", policy)
    info(f"Permission policy written (restrict_sensitive_files={str(restrict).lower()})")

    # The extension's own switches are rewritten every start, outside the agent's data dir.
    write_json(PPS_DIR / "config.json", {"enabled": True, "yoloMode": False})
    exports["PI_PERMISSION_SYSTEM_CONFIG_PATH"] = str(PPS_DIR / "config.json")

    # MCP: @jmfederico/pi-mcp-manager reads <agent dir>/mcp-manager/config.json, where the Web UI saves
    # user toggle states (`enabledServers`) and per-server overrides. Legacy entries in mcp.json are migrated.
    urls = {}
    for key in ("ha_mcp_url", "firecrawl_mcp_url"):
        urls[key] = str(opt(opts, key)).strip()
        if urls[key] and not re.match(r"https?://[^\s/]+", urls[key]):
            warn(f"{key} must start with http:// or https://; that server is not configured")
            urls[key] = ""
    servers = (
        build_mcp_servers(urls["ha_mcp_url"], urls["firecrawl_mcp_url"], DATA_DIR / "dashboard-backups")
        if enable_mcp
        else {}
    )
    sync_mcp_configs(agent_dir, servers)
    mcp_servers = list(servers)
    info(f"MCP servers: {', '.join(mcp_servers)}" if mcp_servers else "MCP disabled")

    ROOT_HOME.mkdir(parents=True, exist_ok=True)
    (ROOT_HOME / ".pi-agent-problems").write_text("".join(f"  [!] {p}\n" for p in PROBLEMS))

    theme = str(opt(opts, "terminal_theme", "dark"))
    workdir = str(opt(opts, "working_directory", "/homeassistant"))

    # @jmfederico/pi-web state, defaults, and initial workspace project.
    pi_web_dir = DATA_DIR / "pi-web"
    pi_web_dir.mkdir(parents=True, exist_ok=True)
    write_json(PI_WEB_DEFAULTS_FILE, build_pi_web_defaults(theme))
    seed_pi_web_projects(pi_web_dir, workdir)

    # Values run.sh needs for the UI / pi-web.
    exports["PI_UI_FONT_SIZE"] = str(opt(opts, "terminal_font_size", 14))
    exports["PI_UI_THEME"] = theme
    exports["PI_UI_SESSION_PERSIST"] = str(bool(opt(opts, "session_persistence", True))).lower()
    exports["PI_UI_WORKDIR"] = workdir
    exports["PI_WEB_DATA_DIR"] = str(pi_web_dir)
    exports["PI_WEB_CONFIG"] = str(pi_web_dir / "config.json")
    exports["PI_WEB_DEFAULTS_CONFIG"] = str(PI_WEB_DEFAULTS_FILE)
    exports["PI_WEB_SESSIOND_SOCKET"] = str(pi_web_dir / "sessiond.sock")
    exports["PI_WEB_HOST"] = "127.0.0.1"
    exports["PI_WEB_PORT"] = "8504"
    exports["PI_WEB_HOST_ACCESS"] = '{"mode":"any"}'
    exports["XDG_CONFIG_HOME"] = str(DATA_DIR / "config")

    # Values are shell-quoted: API keys may contain quotes, $ or backslashes.
    for name, value in exports.items():
        print(f"export {name}={shlex.quote(value)}")


if __name__ == "__main__":
    try:
        main()
    except Fatal as e:
        err(str(e))
        sys.exit(1)

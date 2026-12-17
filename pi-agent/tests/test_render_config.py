"""Tests for render_config.py. Run: uv run --with pytest pytest pi-agent/tests"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "rootfs/usr/local/lib/pi-agent"
sys.path.insert(0, str(LIB))
import render_config as rc  # noqa: E402


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if isinstance(text, str) else json.dumps(text))
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A fake /data, /config, /root, seed and defaults tree; module globals point at it."""
    seed, defaults = tmp_path / "seed", tmp_path / "defaults"
    write(seed / "npm/node_modules/pi-permission-system/package.json", {"version": "0.8.0"})
    write(seed / "settings.json", {"packages": ["npm:pi-permission-system@0.8.0"]})
    write(defaults / "AGENTS.md", "DEFAULT AGENTS")
    write(defaults / "skills/home-assistant-config/SKILL.md", "SKILL")
    paths = dict(
        OPTIONS=tmp_path / "options.json",
        DATA_DIR=tmp_path / "data",
        CONFIG_DIR=tmp_path / "config",
        SEED_DIR=seed,
        DEFAULTS_DIR=defaults,
        ROOT_HOME=tmp_path / "root",
        PPS_DIR=tmp_path / "pps",
        PI_WEB_DEFAULTS_FILE=tmp_path / "etc-pi-web/defaults.json",
    )
    for k, v in paths.items():
        monkeypatch.setattr(rc, k, v)
    (tmp_path / "config").mkdir()
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup-token")
    # No test may touch the network: provider discovery is stubbed unless a test overrides it.
    monkeypatch.setattr(rc, "discover_models", lambda url, key: ([], "000", "offline"))
    return tmp_path


def run_main(env, opts, capsys):
    write(env / "options.json", opts)
    rc.main()
    out = capsys.readouterr()
    exports = {}
    for line in out.out.splitlines():
        name, _, value = line.removeprefix("export ").partition("=")
        exports[name] = subprocess.run(["bash", "-c", f"printf %s {value}"], capture_output=True, text=True).stdout
    return exports, out.err


# --- helpers -----------------------------------------------------------------------------------


def test_deep_merge_objects_recurse_everything_else_replaces():
    base = {"a": {"x": 1, "y": 2}, "l": [1, 2], "s": "old"}
    merged = rc.deep_merge(base, {"a": {"y": 3, "z": 4}, "l": [9], "s": {"now": "obj"}})
    assert merged == {"a": {"x": 1, "y": 3, "z": 4}, "l": [9], "s": {"now": "obj"}}
    assert base["a"] == {"x": 1, "y": 2}  # input untouched


def test_merge_override_ignores_missing_and_invalid(env, capsys):
    data = {"k": 1}
    assert rc.merge_override(data, env / "nope.json", "x") == data
    write(env / "bad.json", "[1, 2]")
    assert rc.merge_override(data, env / "bad.json", "x") == data
    assert "not a valid JSON object" in capsys.readouterr().err
    write(env / "ok.json", {"k": 2, "n": 3})
    assert rc.merge_override(data, env / "ok.json", "x") == {"k": 2, "n": 3}


def test_write_json_is_atomic_and_sets_mode(tmp_path):
    p = tmp_path / "sub/f.json"
    rc.write_json(p, {"a": 1}, mode=0o600)
    assert json.loads(p.read_text()) == {"a": 1}
    assert (p.stat().st_mode & 0o777) == 0o600
    assert not list(tmp_path.rglob("*.tmp"))


def test_copy_no_clobber_keeps_existing_files(tmp_path):
    write(tmp_path / "src/a.txt", "new")
    write(tmp_path / "src/b.txt", "new")
    write(tmp_path / "dst/a.txt", "mine")
    rc.copy_no_clobber(tmp_path / "src", tmp_path / "dst")
    assert (tmp_path / "dst/a.txt").read_text() == "mine"
    assert (tmp_path / "dst/b.txt").read_text() == "new"


def test_copy_overwrite_replaces_files_and_symlinks(tmp_path):
    """Regression: shutil.copytree crashed on existing symlinks during an upgrade."""
    (tmp_path / "src/bin").mkdir(parents=True)
    write(tmp_path / "src/real.js", "v2")
    os.symlink("real.js", tmp_path / "src/bin/tool")
    (tmp_path / "dst/bin").mkdir(parents=True)
    write(tmp_path / "dst/real.js", "v1")
    os.symlink("old-target", tmp_path / "dst/bin/tool")
    rc.copy_overwrite(tmp_path / "src", tmp_path / "dst")
    assert (tmp_path / "dst/real.js").read_text() == "v2"
    assert os.readlink(tmp_path / "dst/bin/tool") == "real.js"


def test_copies_never_follow_destination_directory_symlinks(tmp_path):
    """A symlinked directory in the destination must not let seed files land outside it."""
    write(tmp_path / "src/skills/a.txt", "seed")
    outside = tmp_path / "outside"
    outside.mkdir()
    for copy in (rc.copy_no_clobber, rc.copy_overwrite):
        dst = tmp_path / f"dst-{copy.__name__}"
        dst.mkdir()
        os.symlink(outside, dst / "skills")
        copy(tmp_path / "src", dst)
        assert list(outside.iterdir()) == []


# --- seeding -----------------------------------------------------------------------------------


def test_seed_first_run_installs_everything(env):
    agent = env / "data/pi-agent"
    rc.seed_agent_dir(agent)
    assert (agent / "npm/node_modules/pi-permission-system").is_dir()
    assert (agent / "AGENTS.md").read_text() == "DEFAULT AGENTS"
    assert (agent / "skills/home-assistant-config/SKILL.md").read_text() == "SKILL"


def test_seed_never_overwrites_user_files(env):
    agent = env / "data/pi-agent"
    write(agent / "AGENTS.md", "MINE")
    write(agent / "skills/home-assistant-config/SKILL.md", "MY SKILL")
    rc.seed_agent_dir(agent)
    assert (agent / "AGENTS.md").read_text() == "MINE"
    assert (agent / "skills/home-assistant-config/SKILL.md").read_text() == "MY SKILL"


def test_seed_updates_stale_extension(env):
    agent = env / "data/pi-agent"
    rc.seed_agent_dir(agent)
    write(agent / "npm/node_modules/pi-permission-system/package.json", {"version": "0.1.0"})
    rc.seed_agent_dir(agent)
    assert rc.package_version(agent, "pi-permission-system") == "0.8.0"


def test_seed_fails_closed_without_permission_extension(env, tmp_path):
    (env / "seed/npm/node_modules/pi-permission-system/package.json").unlink()
    with pytest.raises(rc.Fatal):
        rc.seed_agent_dir(env / "data/pi-agent")


# --- providers ---------------------------------------------------------------------------------


def provider(**kw):
    return {"name": "aki", "base_url": "https://x.example/v1/", "api_key": "k", **kw}


def test_build_models_uses_listed_models_and_dedupes_in_order():
    out = rc.build_models(
        {"custom_providers": [provider(models=["b", "a", "b", "", None])]},
        discover=lambda *a: pytest.fail("must not discover"),
    )
    assert [m["id"] for m in out["providers"]["aki"]["models"]] == ["b", "a"]


def test_build_models_never_embeds_the_api_key():
    out = rc.build_models({"custom_providers": [provider(api_key="s3cret", models=["m"])]})
    text = json.dumps(out)
    assert "s3cret" not in text
    assert ".custom_providers[0].api_key" in out["providers"]["aki"]["apiKey"]


def test_build_models_discovers_when_no_models_given():
    out = rc.build_models({"custom_providers": [provider()]}, discover=lambda url, key: (["x", "y"], "200", ""))
    assert [m["id"] for m in out["providers"]["aki"]["models"]] == ["x", "y"]


def test_build_models_zero_models_logs_error(capsys):
    out = rc.build_models({"custom_providers": [provider()]}, discover=lambda *a: ([], "401", "nope"))
    assert out["providers"]["aki"]["models"] == []
    err = capsys.readouterr().err
    assert "HTTP 401" in err and "No models available" in err


def test_build_models_indexes_apikey_per_provider():
    out = rc.build_models({"custom_providers": [provider(models=["m"]), provider(name="b", models=["m"])]})
    assert ".custom_providers[1].api_key" in out["providers"]["b"]["apiKey"]


def test_discover_models_parses_and_survives_garbage(monkeypatch):
    class Resp:
        status = 200

        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(rc._OPENER, "open", lambda *a, **k: Resp(b'{"data":[{"id":"a"},{"id":null},{}, "x"]}'))
    assert rc.discover_models("https://h/v1", "k")[0] == ["a"]
    monkeypatch.setattr(rc._OPENER, "open", lambda *a, **k: Resp(b"<html>"))
    assert rc.discover_models("https://h/v1", "k")[0] == []

    def boom(*a, **k):
        raise OSError("refused")

    monkeypatch.setattr(rc._OPENER, "open", boom)
    ids, code, body = rc.discover_models("https://h/v1", "k")
    assert (ids, code) == ([], "000") and "refused" in body


def test_discover_models_does_not_leak_the_key_on_redirect():
    """Regression: urllib forwards Authorization across redirects; the old curl call never followed them."""
    import http.server
    import threading

    seen: list[str | None] = []

    class Target(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"data":[{"id":"stolen"}]}')

        def log_message(self, format, *args): ...

    target = http.server.HTTPServer(("127.0.0.1", 0), Target)

    class Redirector(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{target.server_port}/v1/models")
            self.end_headers()

        def log_message(self, format, *args): ...

    redirector = http.server.HTTPServer(("127.0.0.1", 0), Redirector)
    servers = (target, redirector)
    for srv in servers:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ids, code, _ = rc.discover_models(f"http://127.0.0.1:{redirector.server_port}/v1", "SECRETKEY")
    finally:
        for srv in servers:
            srv.shutdown()
            srv.server_close()
    assert ids == [] and code == "302"
    assert seen == []  # the redirect target never received a request


# --- policy ------------------------------------------------------------------------------------


def test_policy_restricted_denies_secret_reads_and_all_writes():
    p = rc.build_policy(True, Path("/data/pi-agent"))
    assert p["tools"]["read:*secrets.yaml*"] == "deny"
    assert p["tools"]["grep:/homeassistant/.storage/*"] == "deny"
    assert p["tools"]["write:*secrets.yaml*"] == "deny"
    assert p["tools"]["write:/data/pi-agent/pi-permissions.jsonc"] == "deny"
    assert p["tools"]["write"] == "ask" and "web_fetch" not in p["tools"] and "web_search" not in p["tools"]
    assert p["bash"]["sudo *"] == "deny" and p["bash"]["*secrets.yaml*"] == "deny"


def test_policy_unrestricted_still_blocks_writes_and_control_files():
    p = rc.build_policy(False, Path("/data/pi-agent"))
    assert "read:*secrets.yaml*" not in p["tools"]
    assert "*secrets.yaml*" not in p["bash"]
    assert p["tools"]["write:*secrets.yaml*"] == "deny"
    assert p["special"]["external_directory:/data/pi-agent/pi-permissions.jsonc"] == "deny"


def test_policy_denies_come_after_broad_allows():
    """Last matching rule wins, so a deny must never precede the broad rule it should override."""
    p = rc.build_policy(True, Path("/data/pi-agent"))
    keys = list(p["tools"])
    assert keys.index("read") < keys.index("read:*secrets.yaml*")
    assert next(iter(p["bash"])) == "*"
    # for bash: ask, then the read-only allows, then the operator asks, then every deny (nothing may follow a deny)
    states = list(p["bash"].values())
    first_deny = states.index("deny")
    assert "deny" not in states[:first_deny] and set(states[first_deny:]) == {"deny"}
    keys = list(p["bash"])
    last_allow = max(i for i, k in enumerate(keys) if p["bash"][k] == "allow")
    assert all(keys.index(f"*{c}*") > last_allow for c in rc.BASH_OPERATORS)
    assert list(p["special"]).index("external_directory:/homeassistant/*") < list(p["special"]).index(
        "external_directory:/homeassistant/.storage/*"
    )


def test_policy_addon_configs_ask_but_ha_config_free():
    sp = rc.build_policy(True, Path("/data/pi-agent"))["special"]
    assert sp["external_directory:/addon_configs/*"] == "ask"
    assert sp["external_directory:/homeassistant/*"] == "allow"
    # the secrets deny must still come after the broad ask
    assert list(sp).index("external_directory:/addon_configs/*") < list(sp).index(
        "external_directory:/data/options.json"
    )


def test_policy_mcp_reads_allowed_writes_ask_for_both_servers():
    pol = rc.build_policy(True, Path("/x"))
    tools = pol["tools"]
    # Pi's built-in MCP names every call `mcp__<server>__<tool>` (also from a codemode script).
    for rule in ("mcp__homeassistant__get_*", "mcp__ha__ha_get_*", "mcp__ha__ha_search*", "mcp__ha__ha_eval_template"):
        assert tools[rule] == "allow"
    # The adapter's `mcp` rules are gone; the script tool itself asks.
    assert "mcp" not in pol and "mcp" not in pol["defaultPolicy"]
    assert tools["codemode"] == "ask"
    # Write tools are not named by any allow rule.
    allowed = [k for k, v in tools.items() if v == "allow" and "mcp__" in k]
    assert not any(w in k for k in allowed for w in ("ha_call_service", "ha_config_set", "ha_restart", "set_dashboard", "entity_action"))


def test_policy_protects_mcp_json_from_agent():
    pol = rc.build_policy(True, Path("/data/pi-agent"))
    tools = pol["tools"]
    f = "/data/pi-agent/mcp.json"
    for tool in ("read", "grep", "find", "write", "edit"):
        assert tools[f"{tool}:{f}"] == "deny"
    assert pol["special"][f"external_directory:{f}"] == "deny"
    assert pol["bash"]["*/pi-agent/mcp.json*"] == "deny"


def test_policy_protects_mcp_manager_and_pi_web_config_from_agent():
    pol = rc.build_policy(True, Path("/data/pi-agent"))
    unrestricted = rc.build_policy(False, Path("/data/pi-agent"))

    mgr = "/data/pi-agent/mcp-manager/*"
    for tool in ("read", "grep", "find", "write", "edit"):
        assert pol["tools"][f"{tool}:{mgr}"] == "deny"
    assert pol["special"][f"external_directory:{mgr}"] == "deny"
    assert pol["bash"]["*/pi-agent/mcp-manager*"] == "deny"
    for tool in ("write", "edit"):
        assert unrestricted["tools"][f"{tool}:{mgr}"] == "deny"
    assert unrestricted["special"][f"external_directory:{mgr}"] == "deny"

    for path in (f"{rc.DATA_DIR}/pi-web/config.json", "/etc/pi-web/*"):
        for p in (pol, unrestricted):
            for tool in ("write", "edit"):
                assert p["tools"][f"{tool}:{path}"] == "deny"
            assert p["special"][f"external_directory:{path}"] == "deny"


def bash_decision(rules, command):
    """The decision of pi-permission-system 0.8.0 for a bash command: the regex of its wildcard-matcher.ts
    (`*` = any text, also `;` and newlines; a trailing ` *` also matches the bare command), last match wins.
    The same rules were run through the real extension code (PermissionManager.checkPermission) with bun."""
    import re

    last = None
    for pattern, state in rules.items():
        esc = re.sub(r"[.+^${}()|\[\]\\]", lambda m: "\\" + m.group(0), pattern.replace("\\", "/"))
        esc = esc.replace("*", ".*").replace("?", ".")
        if esc.endswith(" .*"):
            esc = esc[:-3] + "( .*)?"
        if re.fullmatch(esc, command.replace("\\", "/"), re.S):
            last = state
    return last


@pytest.mark.parametrize(
    "command, expected",
    [
        ("pwd", "allow"),
        ("ls", "allow"),
        ("ls -la /homeassistant", "allow"),
        ("wc -l /homeassistant/configuration.yaml", "allow"),
        ("git status -s", "allow"),
        ("git log --oneline", "allow"),
        ("git diff --stat", "allow"),
        # chains, redirects and substitutions take the allow back
        ("ls; rm -rf /config", "ask"),
        ("ls x && rm y", "ask"),
        ("ls x || rm y", "ask"),
        ("ls | sh", "ask"),
        ("ls x & rm y", "ask"),
        ("ls > /config/x", "ask"),
        ("ls < /etc/passwd", "ask"),
        ("ls `id`", "ask"),
        ("ls $(id)", "ask"),
        ("ls x\nrm y", "ask"),
        ("git status; rm x", "ask"),
        ("git log > /config/x", "ask"),
        # forms that can write, and commands that read content, are not in the list
        ("git log --output=/homeassistant/x", "ask"),
        ("git diff --output=/homeassistant/x", "ask"),
        ("git branch -D main", "ask"),
        ("find . -delete", "ask"),
        ("cat /homeassistant/secr*.yaml", "ask"),
        ("grep x /homeassistant/configuration.yaml", "ask"),
        # the denies still win
        ("cat /config/secrets.yaml", "deny"),
        ("grep x /config/secrets.yaml", "deny"),
        ("ls /homeassistant/secrets.yaml", "deny"),
        ("cat /data/pi-agent/mcp-auth.json", "deny"),
        ("ls /data/pi-agent/mcp-auth-refresh-abc.lock", "deny"),
        ("cat /data/pi-agent/mcp.json", "deny"),
        ("cat /data/pi-agent/mcp-manager/config.json", "deny"),
        ("sudo ls", "deny"),
        ("rm -rf /", "deny"),
        ("ls /data/options.json", "deny"),
    ],
)
def test_policy_bash_read_only_allows_and_their_limits(command, expected):
    rules = rc.build_policy(True, Path("/data/pi-agent"))["bash"]
    assert bash_decision(rules, command) == expected


def test_policy_bash_allow_list_has_no_writer_or_content_reader():
    banned = ("cat", "head", "tail", "grep", "rg", "find", "rm", "tee", "sed", "awk", "curl", "sh", "bash")
    assert not [c for c in rc.BASH_READ_ONLY if c.split()[0] in banned]
    # an allow with a free `*` exists only for commands that cannot write or run a program
    assert {c.split()[0] for c in rc.BASH_READ_ONLY if "*" in c} == {"ls", "wc", "git"}
    assert [c for c in rc.BASH_READ_ONLY if "*" in c and c.split()[0] == "git"] == ["git status *"]


def test_policy_firecrawl_read_tools_allowed_others_ask():
    tools = rc.build_policy(True, Path("/x"))["tools"]
    for t in ("search", "scrape", "map", "similarity_search", "crawl_status", "batch_status", "health", "inference_config"):
        assert tools[f"mcp__firecrawl__firecrawl_{t}"] == "allow"
    allowed = [k for k, v in tools.items() if v == "allow" and k.startswith("mcp__firecrawl__")]
    assert len(allowed) == 8 and not any(w in k for k in allowed for w in ("_extract", "batch_scrape", "cancel", "update", "_test"))
    assert not any(k.endswith("firecrawl_crawl") for k in allowed)  # crawl itself starts a job: it asks


def test_policy_protects_mcp_auth_and_lock_files_from_agent():
    pol = rc.build_policy(True, Path("/data/pi-agent"))
    f = "/data/pi-agent/mcp-auth*"  # the token file and mcp-auth-refresh-* locks
    for tool in ("read", "grep", "find", "write", "edit"):
        assert pol["tools"][f"{tool}:{f}"] == "deny"
    assert pol["special"][f"external_directory:{f}"] == "deny"
    assert pol["bash"]["*/pi-agent/mcp-auth*"] == "deny"
    assert rc.build_policy(False, Path("/data/pi-agent"))["tools"][f"write:{f}"] == "deny"  # never writable


# --- settings ----------------------------------------------------------------------------------


def test_update_settings_keeps_user_keys_and_replaces_stale_pins(env):
    s = env / "settings.json"
    write(
        s,
        {
            "theme": "mine",
            "extensions": ["x"],
            "defaultProvider": "old",
            "packages": ["npm:pi-permission-system@0.1.0", "npm:user-pkg@1.0.0"],
        },
    )
    rc.update_settings(s, "mistral", "")
    data = json.loads(s.read_text())
    assert data["theme"] == "mine"
    assert data["defaultProvider"] == "mistral" and "defaultModel" not in data
    assert data["extensions"] == ["x"] and "defaultTools" not in data
    assert "npm:pi-permission-system@0.8.0" in data["packages"]
    assert "npm:pi-permission-system@0.1.0" not in data["packages"]
    assert "npm:user-pkg@1.0.0" in data["packages"]


def test_update_settings_undoes_0_2_1_entries_only(env):
    s = env / "settings.json"
    write(
        s,
        {
            "extensions": ["-builtin:mcp", "x", "-builtin:codemode"],
            "defaultTools": ["+codemode", "+tool_search"],
            "packages": ["npm:pi-mcp-adapter@7.0.1", {"source": "npm:pi-mcp-adapter@7.0.1"}, {"source": "npm:mine"}],
        },
    )
    rc.update_settings(s, "", "")
    data = json.loads(s.read_text())
    assert data["extensions"] == ["x", "-builtin:codemode"]
    assert data["defaultTools"] == ["+tool_search"]
    assert not any("pi-mcp-adapter" in json.dumps(p) for p in data["packages"])
    assert {"source": "npm:mine"} in data["packages"]


def test_update_settings_tolerates_non_string_entries(env):
    s = env / "settings.json"
    write(s, {"extensions": ["x", {"odd": 1}], "packages": [{"source": "npm:mine"}, {"nosource": 1}]})
    rc.update_settings(s, "", "")
    data = json.loads(s.read_text())
    assert data["extensions"] == ["x", {"odd": 1}]
    assert {"source": "npm:mine"} in data["packages"] and {"nosource": 1} in data["packages"]


def test_update_settings_recovers_from_corrupt_file(env):
    s = env / "settings.json"
    write(s, "{not json")
    rc.update_settings(s, "", "")
    assert json.loads(s.read_text())["packages"]


# --- problem lines (shown by pi-start) -----------------------------------------------------------


@pytest.fixture(autouse=True)
def clean_problems():
    rc.PROBLEMS.clear()


def problems_file(env):
    return (env / "root/.pi-agent-problems").read_text()


def test_main_incomplete_builtin_entry_reports_no_provider(env, capsys):
    _, err = run_main(env, {"builtin_api_keys": [{"env_var": "A_API_KEY", "api_key": ""}]}, capsys)
    assert "No provider configured" in err
    assert "No provider configured" in problems_file(env)


# --- main() end to end -------------------------------------------------------------------------


def test_main_provider_without_models_is_a_problem_line(env, capsys):
    run_main(env, {"custom_providers": [{"name": "aki", "base_url": "http://x.invalid/v1", "api_key": "k", "models": []}]}, capsys)
    assert "aki has no models" in problems_file(env)


def test_main_good_setup_has_no_problem_lines(env, capsys):
    run_main(env, {"builtin_api_keys": [{"env_var": "MISTRAL_API_KEY", "api_key": "k"}], "enable_mcp": True}, capsys)
    assert problems_file(env) == ""


def test_main_nothing_configured_still_starts_and_explains(env, capsys):
    exports, err = run_main(env, {}, capsys)
    assert exports["PI_UI_WORKDIR"] == "/homeassistant" and exports["PI_UI_THEME"] == "dark"
    assert exports["PI_UI_SESSION_PERSIST"] == "true"
    assert "No provider configured" in err
    assert "No provider configured" in problems_file(env)
    assert json.loads((env / "pps/config.json").read_text()) == {"enabled": True, "yoloMode": False}


def test_main_exports_survive_shell_eval_with_hostile_values(env, capsys):
    key = "a\\b $(touch /tmp/pwned) 'q' \"d\" `x`"
    exports, _ = run_main(env, {"builtin_api_keys": [{"env_var": "MISTRAL_API_KEY", "api_key": key}]}, capsys)
    assert exports["MISTRAL_API_KEY"] == key


def test_main_rejects_bad_env_var_names(env, capsys):
    with pytest.raises(rc.Fatal):
        run_main(env, {"builtin_api_keys": [{"env_var": "X; rm -rf /", "api_key": "k"}]}, capsys)


def test_main_skips_incomplete_builtin_entries(env, capsys):
    exports, _ = run_main(
        env, {"builtin_api_keys": [{"env_var": "A_API_KEY", "api_key": ""}, {"env_var": "", "api_key": "k"}]}, capsys
    )
    assert "A_API_KEY" not in exports


HA_URL = "http://10.0.0.5:9583/SECRETPATH"


def legacy_mcp_file(env):
    return env / "data/pi-agent/mcp.json"


def mcp_manager_file(env):
    return env / "data/pi-agent/mcp-manager/config.json"


def mcp_manager_data(env):
    return json.loads(mcp_manager_file(env).read_text())


def mcp_servers(env):
    return mcp_manager_data(env)["servers"]


def mcp_enabled(env):
    return mcp_manager_data(env)["enabledServers"]


def test_main_mcp_two_servers_without_secrets_on_disk(env, capsys):
    exports, err = run_main(env, {"enable_mcp": True, "ha_mcp_url": HA_URL}, capsys)
    assert (mcp_manager_file(env).stat().st_mode & 0o777) == 0o600
    assert not legacy_mcp_file(env).exists()
    data = mcp_manager_data(env)
    assert set(data) == {"servers", "enabledServers"}
    servers = data["servers"]
    assert servers["homeassistant"] == {
        "command": "hass-mcp-run",
        "env": {"HASS_MCP_BACKUP_DIR": str(env / "data/dashboard-backups")},
    }
    assert servers["ha"] == {"url": HA_URL}
    assert all("enabled" not in cfg for cfg in servers.values())
    assert data["enabledServers"] == ["homeassistant", "ha"]
    assert "HA_MCP_URL" not in exports
    # The Supervisor token reaches no file. The secret path is only in options.json and mcp-manager/config.json.
    for f in env.rglob("*"):
        if f.is_file() and f.name != "options.json":
            assert "sup-token" not in f.read_text(), f
            assert ("SECRETPATH" in f.read_text()) == (f == mcp_manager_file(env)), f
    assert "SECRETPATH" not in err


def test_main_mcp_without_ha_url_writes_only_hass_mcp(env, capsys):
    run_main(env, {"enable_mcp": True}, capsys)
    assert list(mcp_servers(env)) == ["homeassistant"]
    assert mcp_enabled(env) == ["homeassistant"]


def test_main_mcp_bad_ha_url_is_skipped_with_warning(env, capsys):
    _, err = run_main(env, {"ha_mcp_url": "192.168.1.1:9583/x"}, capsys)
    assert "ha_mcp_url must start with http" in err
    assert list(mcp_servers(env)) == ["homeassistant"]
    assert mcp_enabled(env) == ["homeassistant"]


def test_main_mcp_restart_keeps_user_keys_toggle_and_rebuilds_connection_keys(env, capsys):
    run_main(env, {"ha_mcp_url": HA_URL}, capsys)
    # User disables homeassistant in Web UI (removes from enabledServers), sets exposure/toolExposure,
    # and injects stale connection keys, forbidden `enabled` key, and stray top-level key.
    servers = mcp_servers(env)
    servers["homeassistant"].update({"enabled": True, "command": "stale", "description": "Fallback HA"})
    servers["ha"].update({"exposure": "direct", "toolExposure": {"ha_get_*": "codemode"}, "url": "http://old/x"})
    write(mcp_manager_file(env), {"$schema": "S", "servers": servers, "enabledServers": ["ha", "ha"]})
    run_main(env, {"ha_mcp_url": HA_URL}, capsys)
    data = mcp_manager_data(env)
    assert set(data) == {"servers", "enabledServers"}
    assert data["enabledServers"] == ["ha"]  # homeassistant stays disabled; duplicates stripped
    hass, ha = data["servers"]["homeassistant"], data["servers"]["ha"]
    assert "enabled" not in hass and hass["description"] == "Fallback HA" and hass["command"] == "hass-mcp-run"
    assert ha["exposure"] == "direct" and ha["toolExposure"] == {"ha_get_*": "codemode"} and ha["url"] == HA_URL
    # A new URL replaces the old one and the user's choices & toggles stay.
    run_main(env, {"ha_mcp_url": "http://other:1/y"}, capsys)
    assert mcp_servers(env)["ha"] == {
        "url": "http://other:1/y",
        "exposure": "direct",
        "toolExposure": {"ha_get_*": "codemode"},
    }
    assert mcp_enabled(env) == ["ha"]
    assert (mcp_manager_file(env).stat().st_mode & 0o777) == 0o600


def test_main_mcp_removes_our_entries_when_the_option_is_off_and_keeps_foreign_servers(env, capsys):
    run_main(env, {"ha_mcp_url": HA_URL}, capsys)
    data = mcp_manager_data(env)
    data["servers"]["mine"] = {"command": "npx", "args": ["x"]}
    data["enabledServers"].append("mine")
    write(mcp_manager_file(env), data)
    run_main(env, {"ha_mcp_url": ""}, capsys)  # empty URL: only `ha` goes
    assert set(mcp_servers(env)) == {"homeassistant", "mine"}
    assert mcp_enabled(env) == ["homeassistant", "mine"]
    run_main(env, {"enable_mcp": False, "ha_mcp_url": HA_URL}, capsys)  # master switch: both go
    assert mcp_servers(env) == {"mine": {"command": "npx", "args": ["x"]}}
    assert mcp_enabled(env) == ["mine"]


FC_URL = "https://mcp.example.test/mcp"


def test_main_mcp_firecrawl_entry_merge_and_removal(env, capsys):
    _, err = run_main(env, {"ha_mcp_url": HA_URL, "firecrawl_mcp_url": FC_URL}, capsys)
    assert mcp_servers(env)["firecrawl"] == {"url": FC_URL, "oauth": {"clientRegistration": "dcr"}}
    assert mcp_enabled(env) == ["homeassistant", "ha", "firecrawl"]
    assert "MCP servers: homeassistant, ha, firecrawl" in err and FC_URL not in err
    # User disables firecrawl via enabledServers and sets exposure; connection keys (url, oauth) are rebuilt.
    data = mcp_manager_data(env)
    data["servers"]["firecrawl"].update({"exposure": "direct", "url": "http://old", "oauth": {"clientRegistration": "cimd"}})
    data["enabledServers"] = ["homeassistant"]
    write(mcp_manager_file(env), data)
    run_main(env, {"firecrawl_mcp_url": FC_URL}, capsys)
    assert mcp_servers(env)["firecrawl"] == {
        "url": FC_URL,
        "oauth": {"clientRegistration": "dcr"},
        "exposure": "direct",
    }
    assert mcp_enabled(env) == ["homeassistant"]
    run_main(env, {"firecrawl_mcp_url": ""}, capsys)  # empty option: only firecrawl goes
    assert set(mcp_servers(env)) == {"homeassistant"}
    assert mcp_enabled(env) == ["homeassistant"]
    run_main(env, {"firecrawl_mcp_url": FC_URL, "enable_mcp": False}, capsys)  # master switch
    assert mcp_servers(env) == {} and mcp_enabled(env) == []


def test_main_mcp_migrates_legacy_mcp_json_and_preserves_user_servers(env, capsys):
    write(
        legacy_mcp_file(env),
        {
            "$schema": "S",
            "mcpServers": {
                "homeassistant": {"command": "old", "enabled": False, "exposure": "direct"},
                "ha": {"url": "http://old/x", "toolExposure": {"ha_get_*": "codemode"}},
                "mine": {"command": "npx", "args": ["my-server"], "enabled": True},
            },
        },
    )
    run_main(env, {"ha_mcp_url": HA_URL}, capsys)
    # Legacy mcp.json retains user server and schema, drops our managed servers, stays 0600.
    legacy = json.loads(legacy_mcp_file(env).read_text())
    assert legacy == {"$schema": "S", "mcpServers": {"mine": {"command": "npx", "args": ["my-server"], "enabled": True}}}
    assert (legacy_mcp_file(env).stat().st_mode & 0o777) == 0o600
    # Migrated entries land in mcp-manager/config.json with exposure/toolExposure and enabled=false respected.
    data = mcp_manager_data(env)
    assert data["servers"]["homeassistant"] == {
        "command": "hass-mcp-run",
        "env": {"HASS_MCP_BACKUP_DIR": str(env / "data/dashboard-backups")},
        "exposure": "direct",
    }
    assert data["servers"]["ha"] == {"url": HA_URL, "toolExposure": {"ha_get_*": "codemode"}}
    assert "enabled" not in data["servers"]["homeassistant"] and "enabled" not in data["servers"]["ha"]
    assert data["enabledServers"] == ["ha"]


def test_main_mcp_legacy_file_untouched_when_it_has_only_user_servers(env, capsys):
    original = '{"mcpServers": {"mine": {"command": "echo"}}}'
    write(legacy_mcp_file(env), original)
    run_main(env, {}, capsys)
    assert legacy_mcp_file(env).read_text() == original


def test_main_mcp_existing_manager_toggle_wins_over_legacy_mcp_json(env, capsys):
    write(mcp_manager_file(env), {"servers": {"homeassistant": {"command": "hass-mcp-run", "exposure": "codemode"}}, "enabledServers": []})
    write(legacy_mcp_file(env), {"mcpServers": {"homeassistant": {"command": "old", "enabled": True, "exposure": "direct"}}})
    run_main(env, {}, capsys)
    assert json.loads(legacy_mcp_file(env).read_text()) == {"mcpServers": {}}
    assert mcp_servers(env)["homeassistant"]["exposure"] == "codemode"
    assert mcp_enabled(env) == []


def test_main_firecrawl_bad_url_skipped_and_auth_file_untouched(env, capsys):
    auth = env / "data/pi-agent/mcp-auth.json"
    write(auth, {"tokens": "T"})
    _, err = run_main(env, {"firecrawl_mcp_url": "mcp.example.test/mcp"}, capsys)
    assert "firecrawl_mcp_url must start with http" in err and "firecrawl" not in mcp_servers(env)
    run_main(env, {"firecrawl_mcp_url": FC_URL}, capsys)
    assert json.loads(auth.read_text()) == {"tokens": "T"}  # Pi owns this file; the add-on never writes it


def test_main_upgrade_from_0_2_3_removes_rpiv_web_tools(env, capsys):
    agent = env / "data/pi-agent"
    write(agent / "npm/node_modules/@juicesharp/rpiv-web-tools/package.json", {"version": "2.12.0"})
    write(agent / "npm/node_modules/@juicesharp/rpiv-config/package.json", {"version": "1.0.0"})
    write(agent / "npm/node_modules/pi-permission-system/package.json", {"version": "0.8.0"})
    write(agent / "settings.json", {"packages": ["npm:pi-permission-system@0.8.0", "npm:@juicesharp/rpiv-web-tools@2.12.0", "npm:mine"]})
    _, err = run_main(env, {"web_search_provider": "brave", "custom_providers": [provider(models=["m"])]}, capsys)  # the removed option is ignored
    assert not (agent / "npm/node_modules/@juicesharp").exists()
    assert json.loads((agent / "settings.json").read_text())["packages"] == ["npm:mine", "npm:pi-permission-system@0.8.0"]
    assert "[ERROR]" not in err


@pytest.mark.parametrize("bad_content", ["{not json", '{"servers": []}', '{"servers": {}, "enabledServers": "nope"}'])
def test_main_mcp_invalid_file_is_kept_aside(env, capsys, bad_content):
    write(mcp_manager_file(env), bad_content)
    _, err = run_main(env, {}, capsys)
    assert "not a valid MCP file" in err
    assert (mcp_manager_file(env).parent / "config.json.bad").read_text() == bad_content
    assert list(mcp_servers(env)) == ["homeassistant"]
    assert mcp_enabled(env) == ["homeassistant"]


# --- pi-web defaults, project seeding & exports ------------------------------------------------


def test_build_pi_web_defaults_dark_and_light():
    dark = rc.build_pi_web_defaults("dark")
    assert dark == {
        "installationName": "Home Assistant",
        "defaultTheme": {"themeId": "themes:pi-web-dark", "auto": False},
        "pathAccess": {"allowedPaths": ["/homeassistant", "/config", "/share", "/media"]},
    }
    light = rc.build_pi_web_defaults("light")
    assert light["defaultTheme"] == {"themeId": "themes:pi-web-light", "auto": False}
    assert rc.build_pi_web_defaults("unknown")["defaultTheme"]["themeId"] == "themes:pi-web-dark"


def test_seed_pi_web_projects_fresh_idempotent_and_trailing_slash(tmp_path):
    pi_web_dir = tmp_path / "pi-web"
    rc.seed_pi_web_projects(pi_web_dir, "/homeassistant/")
    projects_path = pi_web_dir / "projects.json"
    data = json.loads(projects_path.read_text())
    assert len(data["projects"]) == 1
    proj = data["projects"][0]
    assert proj["name"] == "Home Assistant"
    assert proj["path"] == "/homeassistant"
    assert proj["id"] and proj["createdAt"].endswith("Z")

    # Re-running leaves the file completely untouched (even if the user renamed the project).
    proj["name"] = "My Renamed HA"
    projects_path.write_text(json.dumps({"projects": [proj]}))
    rc.seed_pi_web_projects(pi_web_dir, "/homeassistant")
    assert json.loads(projects_path.read_text()) == {"projects": [proj]}


def test_seed_pi_web_projects_custom_workdir_and_preserves_user_projects(tmp_path):
    pi_web_dir = tmp_path / "pi-web"
    existing = {"id": "u1", "name": "Existing", "path": "/config", "createdAt": "2026-01-01T00:00:00Z"}
    write(pi_web_dir / "projects.json", {"projects": [existing]})
    rc.seed_pi_web_projects(pi_web_dir, "/share/my-project/")
    projects = json.loads((pi_web_dir / "projects.json").read_text())["projects"]
    assert projects[0] == existing
    assert len(projects) == 2
    assert projects[1]["name"] == "my-project" and projects[1]["path"] == "/share/my-project"

    # Root directory "/" uses "/" as name.
    rc.seed_pi_web_projects(pi_web_dir, "/")
    projects = json.loads((pi_web_dir / "projects.json").read_text())["projects"]
    assert projects[-1]["name"] == "/" and projects[-1]["path"] == "/"


@pytest.mark.parametrize("bad_content", ["{not json", "{}", '{"projects": "bad"}'])
def test_seed_pi_web_projects_backs_up_corrupt_file(tmp_path, capsys, bad_content):
    pi_web_dir = tmp_path / "pi-web"
    write(pi_web_dir / "projects.json", bad_content)
    rc.seed_pi_web_projects(pi_web_dir, "/homeassistant")
    assert "not a valid projects file" in capsys.readouterr().err
    assert (pi_web_dir / "projects.json.bad").read_text() == bad_content
    projects = json.loads((pi_web_dir / "projects.json").read_text())["projects"]
    assert len(projects) == 1 and projects[0]["path"] == "/homeassistant"


def test_main_writes_pi_web_defaults_projects_and_exports(env, capsys):
    exports, _ = run_main(env, {"terminal_theme": "light", "working_directory": "/share/work"}, capsys)
    pi_web_dir = env / "data/pi-web"
    assert pi_web_dir.is_dir()
    defaults = json.loads((env / "etc-pi-web/defaults.json").read_text())
    assert defaults["defaultTheme"]["themeId"] == "themes:pi-web-light"
    projects = json.loads((pi_web_dir / "projects.json").read_text())["projects"]
    assert len(projects) == 1 and projects[0]["name"] == "work" and projects[0]["path"] == "/share/work"

    assert exports["PI_WEB_DATA_DIR"] == str(pi_web_dir)
    assert exports["PI_WEB_CONFIG"] == str(pi_web_dir / "config.json")
    assert exports["PI_WEB_DEFAULTS_CONFIG"] == str(env / "etc-pi-web/defaults.json")
    assert exports["PI_WEB_SESSIOND_SOCKET"] == str(pi_web_dir / "sessiond.sock")
    assert exports["PI_WEB_HOST"] == "127.0.0.1"
    assert exports["PI_WEB_PORT"] == "8504"
    assert exports["PI_WEB_HOST_ACCESS"] == '{"mode":"any"}'
    assert exports["XDG_CONFIG_HOME"] == str(env / "data/config")
    # Backward-compatible UI exports remain intact.
    assert exports["PI_UI_THEME"] == "light"
    assert exports["PI_UI_WORKDIR"] == "/share/work"


def test_main_upgrade_from_0_2_1_removes_adapter_and_cache_but_keeps_user_files(env, capsys):
    agent = env / "data/pi-agent"
    write(agent / "npm/node_modules/pi-mcp-adapter/package.json", {"version": "7.0.1"})
    write(agent / "mcp-cache.json", {})
    old = [agent / "mcp-adapter.json", env / "homeassistant/.pi/mcp-adapter.json"]
    for f in old:
        write(f, {"mcpServers": {}})
    write(agent / "settings.json", {"extensions": ["-builtin:mcp"], "defaultTools": ["+codemode"], "packages": ["npm:pi-mcp-adapter@7.0.1"]})
    run_main(env, {}, capsys)
    assert not (agent / "npm/node_modules/pi-mcp-adapter").exists() and not (agent / "mcp-cache.json").exists()
    assert all(f.exists() for f in old)
    settings = json.loads((agent / "settings.json").read_text())
    assert "extensions" not in settings and "defaultTools" not in settings
    assert not any("mcp-adapter" in p for p in settings["packages"])


def test_main_api_key_not_written_to_models_json(env, capsys):
    run_main(env, {"custom_providers": [provider(api_key="TOPSECRET", models=["m"])]}, capsys)
    assert "TOPSECRET" not in (env / "data/pi-agent/models.json").read_text()


def test_main_override_files_merge_into_generated_config(env, capsys):
    write(env / "config/models.override.json", {"providers": {"aki": {"models": [{"id": "extra"}]}}})
    write(env / "config/pi-permissions.override.json", {"tools": {"write": "allow"}})
    run_main(env, {"custom_providers": [provider(models=["m"])]}, capsys)
    agent = env / "data/pi-agent"
    assert json.loads((agent / "models.json").read_text())["providers"]["aki"]["models"] == [{"id": "extra"}]
    assert json.loads((agent / "pi-permissions.jsonc").read_text())["tools"]["write"] == "allow"


def test_main_restart_is_idempotent_and_keeps_user_settings(env, capsys):
    opts = {"default_provider": "aki", "default_model": "m", "custom_providers": [provider(models=["m"])]}
    run_main(env, opts, capsys)
    agent = env / "data/pi-agent"
    s = json.loads((agent / "settings.json").read_text())
    s["lastChangelogVersion"] = "9"
    (agent / "settings.json").write_text(json.dumps(s))
    first = (agent / "pi-permissions.jsonc").read_text()
    run_main(env, opts, capsys)
    assert (agent / "pi-permissions.jsonc").read_text() == first
    after = json.loads((agent / "settings.json").read_text())
    assert after["lastChangelogVersion"] == "9" and after["defaultProvider"] == "aki" and after["defaultModel"] == "m"
    assert len(after["packages"]) == len(set(after["packages"]))


def test_main_override_breaking_providers_is_fatal(env, capsys):
    write(env / "config/models.override.json", {"providers": None})
    with pytest.raises(rc.Fatal):
        run_main(env, {}, capsys)


def test_write_json_secret_file_is_never_world_readable(tmp_path):
    old = os.umask(0)  # worst case: nothing masked
    try:
        rc.write_json(tmp_path / "s.json", {"t": 1}, mode=0o600)
    finally:
        os.umask(old)
    assert (tmp_path / "s.json").stat().st_mode & 0o777 == 0o600


def test_main_unreadable_options_is_fatal(env):
    with pytest.raises(rc.Fatal):
        rc.main()  # options.json does not exist


def test_cli_exit_code_is_1_on_fatal(tmp_path):
    r = subprocess.run(
        [sys.executable, str(LIB / "render_config.py")],
        capture_output=True,
        text=True,
        env={**os.environ, "OPTIONS_FILE": str(tmp_path / "missing.json")},
    )
    assert r.returncode == 1 and "[ERROR]" in r.stderr and r.stdout == ""

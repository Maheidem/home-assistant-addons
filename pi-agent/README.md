# Pi Agent for Home Assistant

> This add-on is a fork of [pi-agent](https://github.com/yannick-vinkesteijn/ha-addons/tree/main/pi-agent) (0.1.2) by Yannick Vinkesteijn, MIT licence. See `LICENSE` in this folder.
> This fork runs Pi 1.10.0 with the native Web UI (`@jmfederico/pi-web`) and builds the image on the device.

The [Pi](https://pi.dev) coding agent with a native responsive Web UI (`@jmfederico/pi-web`) in the Home Assistant sidebar. It works on desktop, tablet, and the Home Assistant Companion App on mobile via Ingress. Use any token-based model (Mistral, AKI.IO, any OpenAI-compatible endpoint) to read, explain and fix your HA config. Home Assistant tools come through two MCP servers: `ha-mcp` (main) and `hass-mcp` (small fallback), plus optional web search through your own Firecrawl MCP server.

## Quick start
1. Add this repository to the add-on store: `https://github.com/Maheidem/home-assistant-addons`, then install **Pi Agent**.
2. In **Configuration**, add a provider (below), then start the add-on.
3. Open **Pi Agent** in the sidebar. The native Web UI opens with `/homeassistant` (your `working_directory`) automatically pre-registered as a project. Pick a model and thinking level, or start chatting right away.

## Web UI and sessions
- **Native responsive UI:** Powered by `@jmfederico/pi-web`, served behind Home Assistant Ingress. Works cleanly on desktop browsers, tablets, and the Home Assistant Companion App on mobile—no terminal emulation needed.
- **Persistent background sessions:** The background session daemon (`pi-web-sessiond`) keeps sessions alive across browser disconnects and devices. Start a task on your desktop and check or continue it from your phone; closing the panel does not stop Pi.
- **Pre-registered project:** Your configured `working_directory` (`/homeassistant` by default) is automatically registered as a project on startup.
- **Interactive permission cards:** Writes, edits, and ask-first shell or MCP calls present interactive `pi-permission-system` cards directly in the chat with **Allow Once**, **Allow Always**, **Reject**, and **Reject with Reason**. Unattended sessions pause at the first permission card until you respond.
- **Workspace tools:** Built-in file explorer, Git diffs, Git worktrees, and a live model and thinking-level selector.
- **Extensions and plugins:** Manage Pi packages and extensions in **Settings → Pi packages**, and Web UI plugins in **Settings → Plugins**.
- **Integrated Terminal tab:** Open the **Terminal** tab for a full shell inside the add-on (`ha-safe-write`, `ha-reload`, `ha core logs`, `pi` CLI, `pi mcp login`, etc.).
- **Options compatibility:** `terminal_theme` sets the default dark or light theme for the Web UI (you can also switch it live in **Settings**). `session_persistence` and `terminal_font_size` are kept as legacy options for seamless upgrades—the session daemon always keeps sessions running in the background.
- **Session storage:** Sessions hold what you and Pi wrote, including Home Assistant data. They live in `/data/pi-agent/sessions/` (included in add-on backups).

## Providers
```yaml
# A provider Pi already knows (Mistral, OpenAI, Groq, OpenRouter, ...): its API key variable
builtin_api_keys:
  - env_var: MISTRAL_API_KEY
    api_key: "..."

# Anything OpenAI-compatible. Leave models empty to fetch the list from <base_url>/models.
custom_providers:
  - name: aki
    base_url: https://aki.io/openai/v1
    api_key: "..."
    models: []

default_provider: aki      # optional
default_model: ""          # optional
```
`models.json` and the default provider/model are regenerated on every start; keys are never written into it.
`AGENTS.md`, skills and installed packages are seeded once and are yours to edit (`/data/pi-agent`).
To replace your `AGENTS.md` and the `home-assistant-config` skill with the newer defaults of an update, run in the add-on terminal
(it keeps your old files as `*~`): `cp -b /opt/defaults/AGENTS.md /data/pi-agent/AGENTS.md && cp -b /opt/defaults/skills/home-assistant-config/SKILL.md /data/pi-agent/skills/home-assistant-config/SKILL.md`
Extra provider settings can go in `/config/models.override.json` (merged over the generated file).

## Home Assistant MCP servers
`enable_mcp` (default on) is the master switch for all MCP servers. It gives the agent two Home Assistant MCP servers (the Firecrawl server has its own section below):

| Server name | Tools | Source | Option |
|---|---|---|---|
| `ha` | `ha_*` (main set) | Your Home Assistant MCP Server app (ha-mcp), by Streamable HTTP | `ha_mcp_url` |
| `homeassistant` | entities, services, history, dashboards | hass-mcp 0.6.3, runs in this add-on | none |

- `ha_mcp_url`: install and start the **Home Assistant MCP Server** app first. Copy its URL, with the secret path, from the app's Log tab:
  `http://<home assistant IP>:9583/<secret_path>`. Empty means the `ha` server is not added.
- **Clickable MCP toggles:** Managed servers (`homeassistant`, `ha`, `firecrawl`) are written to `/data/pi-agent/mcp-manager/config.json` (mode `0600`) so you can toggle any server on or off with clickable switches in the Web UI **MCP** tab. On upgrade from earlier versions, existing add-on entries are automatically migrated from `mcp.json`, while any user-added servers in `mcp.json` remain intact.
- At each start the add-on updates only the connection settings of its managed servers (`command` and `env`, or `url` and `oauth`) and removes an entry when its option is off. Your enabled/disabled toggles, exposure choices, and custom servers are preserved across restarts.
- Secrets: `/data/pi-agent/mcp-manager/config.json` holds the `ha_mcp_url` value as a literal `url`. The file has mode `0600` and is protected from agent reads and writes. The add-on options already hold the same value, so the file stays in backups along with your toggles and settings. The Supervisor token is in no file: the wrapper `hass-mcp-run` reads it from the environment.
- Code mode is the default way Pi reaches MCP tools: the model calls the `codemode` tool and a script calls `tools.mcp__<server>__<tool>`. You can change a server's exposure (`codemode`, `direct`, `deferred`, `hidden`) in **Settings → MCP** or via `/mcp` in the CLI.
- Read-only tools run without a question. All other tools ask first via an interactive permission card, including when a `codemode` script calls them. The `codemode` tool itself asks once per script.
- hass-mcp saves a copy of a dashboard before each change in `/data/dashboard-backups`.

## Safety: it asks first
An agent with access can destroy things: delete files, break your config, or send data to your model provider. So:
- **Reads** inside the mapped folders are free. **Writes, edits and shell commands ask first** using interactive `pi-permission-system` cards (*Allow Once / Allow Always / Reject / Reject with Reason*).
- **Protected:** `secrets.yaml`, `.storage/`, `.cloud/`, `.git/`, `ssl/`, `/backup`, key files and the add-on options can't be read or written
  (`restrict_sensitive_files`, on by default). The policy and extension files are never writable.
- **Config edits** go through `ha-safe-write` (backup, HA config check, rollback), then `ha-reload`. Undo with `ha-restore`.
  These are per-file copies in `/data/backups`, **not HA backups**; make a real one before big changes.
- Reading other add-ons' configs (`/addon_configs`) asks first. No `full_access`, Docker or manager role; ingress only.

It's a speed bump, not a sandbox: bash rules match the command text so tricks get around them, `grep`/`find` on a directory
can still read protected files inside it, and symlinks aren't resolved.

## Firecrawl MCP (web search)
The agent has no web search of its own. It uses your Firecrawl MCP server (tools `firecrawl_*`). Before 0.2.4 the extension `rpiv-web-tools` and the option `web_search_provider` did this. Both are gone. The Supervisor drops the old option from your stored options and writes a warning in its log. No action is needed.

1. Set the option `firecrawl_mcp_url` to the address of your Firecrawl MCP server (`https://<host>/mcp`) and restart the add-on. It needs `enable_mcp`. Empty means the `firecrawl` server is not added. The start log then says `MCP servers: homeassistant, ha, firecrawl`.
2. Sign in once using either **Settings → MCP** in the Web UI or the integrated **Terminal** tab (`pi mcp login firecrawl`):
   - Open the sign-in address on any device and complete authentication.
   - If the browser redirects to `http://127.0.0.1:<port>/callback?code=...` and shows an error (normal when signing in from another device), copy that full callback URL from the browser bar and paste it back into the sign-in prompt or terminal.
3. Check status and toggle `firecrawl` on or off in the Web UI **MCP** tab (or run `/mcp` in the CLI). `needs sign-in` means there is no valid token—sign in again via **Settings → MCP** or `pi mcp login firecrawl`.
- The tokens are in `/data/pi-agent/mcp-auth.json` (mode `0600`, in the add-on backup). Pi refreshes them by itself. The agent cannot read or write this file or its lock files `mcp-auth-refresh-*`. `pi mcp logout firecrawl` deletes the tokens.
- The Firecrawl server ends a sign-in after 7 days (168 hours). That limit is on the server. When it expires, sign in again via **Settings → MCP** or the integrated **Terminal** tab.
- Read tools run without a question: `firecrawl_search`, `_scrape`, `_map`, `_similarity_search`, `_crawl_status`, `_batch_status`, `_health`, `_inference_config`. These ask first: `firecrawl_crawl`, `_batch_scrape`, `_extract`, `_cancel_job`, `_inference_update`, `_inference_test`.
- Choose how Pi exposes the tools in **Settings → MCP** (or `/mcp`). The add-on does not overwrite your choice.
- Page contents are untrusted. A page can carry text that tries to give the agent orders.
- Not verified here: the real sign-in with a real server. Do it once by hand after the update.

## Your own permission rules
The add-on writes `/data/pi-agent/pi-permissions.jsonc` at each start. Put your own rules in `/config/pi-permissions.override.json` (in Home Assistant: `/addon_configs/<slug>/pi-permissions.override.json`, for this add-on `/addon_configs/bc0f56d7_pi_agent/`). The add-on merges it over the generated policy at each start. Restart after a change.

- The **last matching rule wins**. A new key goes after all keys of the add-on, also after its deny rules. A rule of yours can therefore take back a deny. Allow narrow things only.
- A bash pattern matches the **whole command text**, and `*` also matches `;`, `&&`, `|`, `>` and `$(...)`. If you allow `ls *`, the text `ls x; rm -rf y` matches too, and so does `ls x > /homeassistant/file`. The add-on's own allow rules have extra `ask` rules for these characters. Your rules do not. Prefer exact commands without `*`, or add a later rule of `"ask"` for `*;*`, `*&*`, `*|*`, `*>*`, `*<*`, `*$*`.
- `Allow Always` in the permission menu lasts one session and covers the exact command only.
- By default these commands run without a question: `pwd`, `ls`, `wc`, `git status` (with arguments, but not with `; & | > < $` or a backtick or a new line), and exactly `git branch`, `git log`, `git log --oneline`, `git diff`, `git diff --stat`, `git show`. `cat`, `head`, `tail`, `grep` and `find` ask: use Pi's own `read` and `grep` tools for reading files.

```json
{
  "bash": {
    "git log -n 20": "allow",
    "systemctl status *": "ask"
  },
  "tools": {
    "mcp__myserver__*": "allow",
    "read:/share/*.md": "allow"
  }
}
```
The first block is a bash pattern (exact command, and one with `*`). `mcp__<server>__*` in `tools` covers a whole MCP server. `read:<path pattern>` covers a path. Do not use `mcp__firecrawl__*` as an allow: it takes back the ask-first rule of the crawl and extract tools.

## Tips
- **Integrated Terminal tab:** Use the built-in **Terminal** tab whenever you want to run shell tools (`ha-safe-write`, `ha-reload`, `ha core logs`, `pi` CLI) without leaving the Web UI.
- **Mobile and touch:** Because the Web UI is native HTML rather than a terminal emulator, normal touch scrolling and text selection work out of the box in desktop browsers and the Home Assistant Companion App.
- **Try it locally:** `./dev/run-local.sh --mock-ha` (Docker; state in `~/pi-test`).

## Credits
Inspired by [Robson Felix's Claude Code add-on](https://github.com/robsonfelix/robsonfelix-hass-addons/tree/main/claudecode) (MIT),
which I use myself; a few pieces are adapted from it (see `LICENSE`). I also looked at
[magnusoverli's OpenCode add-on](https://github.com/magnusoverli/opencode) (Unlicense); its approach to validated config writes
shaped this one (ideas only). Uses [@jmfederico/pi-web](https://www.npmjs.com/package/@jmfederico/pi-web) (MIT) and [pi-permission-system](https://github.com/MasuRii/pi-permission-system) (MIT).

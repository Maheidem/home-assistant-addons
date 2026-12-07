# Pi Agent for Home Assistant

> This add-on is a fork of [pi-agent](https://github.com/yannick-vinkesteijn/ha-addons/tree/main/pi-agent) (0.1.2) by Yannick Vinkesteijn, MIT licence. See `LICENSE` in this folder.
> This fork runs Pi 1.8.0 and builds the image on the device.

The [Pi](https://pi.dev) coding agent in a Home Assistant sidebar terminal. Use any token-based model (Mistral, AKI.IO,
any OpenAI-compatible endpoint) to read, explain and fix your HA config. Home Assistant tools through two MCP servers: ha-mcp (main) and hass-mcp (small fallback).

## Quick start
1. Add this repository to the add-on store: `https://github.com/Maheidem/home-assistant-addons`, then install **Pi Agent**.
2. In **Configuration**, add a provider (below), then start the add-on.
3. Open **Pi Agent** in the sidebar and type `pi`. The terminal shows what is configured and what is missing.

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
`enable_mcp` (default on) is the master switch. It gives the agent two MCP servers:

| Server name | Tools | Source | Option |
|---|---|---|---|
| `ha` | `ha_*` (main set) | Your Home Assistant MCP Server app (ha-mcp), by Streamable HTTP | `ha_mcp_url` |
| `homeassistant` | entities, services, history, dashboards | hass-mcp 0.6.3, runs in this add-on | none |

- `ha_mcp_url`: install and start the **Home Assistant MCP Server** app first. Copy its URL, with the secret path, from the app's Log tab:
  `http://<home assistant IP>:9583/<secret_path>`. Empty means the `ha` server is not added.
- Pi 1.8.0 has MCP built in (no extension). Pi reads the servers from `/data/pi-agent/mcp.json`. At each start the add-on updates only the connection of its two servers there (`command` and `env`, or `url`). It removes an entry when its option is off. It keeps every other key, and every server you add yourself.
- Secrets: `/data/pi-agent/mcp.json` holds the `ha_mcp_url` value as a literal `url`, because Pi does not expand variables there. The file has mode 0600. The agent cannot read or write it. The add-on options already hold the same value, so the file stays in backups. Your choices live in the same file, so they stay too. The Supervisor token is in no file: the wrapper `hass-mcp-run` reads it from the environment.
- Disable a server: in Pi type `/mcp`, select the server, select **Disable**. Select **Enable** to turn it on again. Pi saves `"enabled": false` for the server in `mcp.json`. Use **Disable**, not **Disable in this project**: the project choice goes to a file in your working directory.
- Code mode is the default way Pi reaches MCP tools: the model calls the `codemode` tool and a script calls `tools.mcp__<server>__<tool>`. To set it: `/mcp`, select the server, select **Exposure**, select `codemode`. Pi saves other values (`direct`, `deferred`, `hidden`) as `"exposure"` in `mcp.json`. `codemode` is the default, so Pi removes the key. Pi turns the `codemode` tool on by itself.
- Read-only tools run without a question. All other tools ask first, also when a `codemode` script calls them. The `codemode` tool itself asks once per script.
- hass-mcp saves a copy of a dashboard before each change in `/data/dashboard-backups`.

## Safety: it asks first
An agent with access can destroy things: delete files, break your config, or send data to your model provider. So:
- **Reads** inside the mapped folders are free. **Writes, edits and shell commands ask first.**
- **Protected:** `secrets.yaml`, `.storage/`, `.cloud/`, `.git/`, `ssl/`, `/backup`, key files and the add-on options can't be read or written
  (`restrict_sensitive_files`, on by default). The policy and extension files are never writable.
- **Config edits** go through `ha-safe-write` (backup, HA config check, rollback), then `ha-reload`. Undo with `ha-restore`.
  These are per-file copies in `/data/backups`, **not HA backups**; make a real one before big changes.
- Reading other add-ons' configs (`/addon_configs`) asks first. No `full_access`, Docker or manager role; ingress only.

It's a speed bump, not a sandbox: bash rules match the command text so tricks get around them, `grep`/`find` on a directory
can still read protected files inside it, and symlinks aren't resolved.

## Web search
Set `web_search_provider` (e.g. `brave`) and add its key as a `builtin_api_keys` entry (`BRAVE_SEARCH_API_KEY`).
Searching is allowed; **fetching a URL always asks**, so read the full URL before approving.

## Tips
- Touch scroll: on a phone, swipe with one finger up or down in the terminal. The add-on turns the swipe into mouse-wheel input (script `touch-scroll.js`, added to the page by nginx). It scrolls tmux and Pi, or the plain shell buffer. A finger move down shows older text. It has no momentum. A tap, a long press and a pinch zoom work as before. It does nothing with a mouse.
- Copying text: Pi captures the mouse, so hold **Shift** (**Option** on macOS) while you drag to select, then copy with Ctrl/Cmd+C.
- Try it locally: `./dev/run-local.sh --mock-ha` (Docker; state in `~/pi-test`).

## Credits
Inspired by [Robson Felix's Claude Code add-on](https://github.com/robsonfelix/robsonfelix-hass-addons/tree/main/claudecode) (MIT),
which I use myself; a few pieces are adapted from it (see `LICENSE`). I also looked at
[magnusoverli's OpenCode add-on](https://github.com/magnusoverli/opencode) (Unlicense); its approach to validated config writes
shaped this one (ideas only). Uses [pi-permission-system](https://github.com/MasuRii/pi-permission-system) (MIT).

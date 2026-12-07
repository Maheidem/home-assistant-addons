# Pi Agent for Home Assistant

> This add-on is a fork of [pi-agent](https://github.com/yannick-vinkesteijn/ha-addons/tree/main/pi-agent) (0.1.2) by Yannick Vinkesteijn, MIT licence. See `LICENSE` in this folder.
> This fork runs Pi 1.8.0 and builds the image on the device.

The [Pi](https://pi.dev) coding agent in a Home Assistant sidebar terminal. Use any token-based model (Mistral, AKI.IO,
any OpenAI-compatible endpoint) to read, explain and fix your HA config. Home Assistant tools through two MCP servers: ha-mcp (main) and hass-mcp (small fallback). Web search through your own Firecrawl MCP server (optional).

## Quick start
1. Add this repository to the add-on store: `https://github.com/Maheidem/home-assistant-addons`, then install **Pi Agent**.
2. In **Configuration**, add a provider (below), then start the add-on.
3. Open **Pi Agent** in the sidebar. The terminal opens in Pi, in your last session. It shows no status text. If something stops Pi from working (no provider, a provider without models, a bad override file), it prints an error line first.

## Terminal and sessions
- Pi starts by itself when the app starts, also when nobody opens the terminal. With **session_persistence** on (default), the app holds Pi in a tmux session. The terminal attaches to it.
- Pi runs in the back end of the app. The terminal page is a window on it. Every device that opens the page sees and types into the same session. A task that you start on one device continues on another. When you close the page, Pi does not stop.
- Pi continues the last session of the working directory (`pi -c`). With no earlier session it starts a new one. A start makes no model call.
- If the last session stopped in the middle of work (the app was restarted or updated; the last entry is a user message, a tool call, a tool result or a model error), Pi gets one message to carry on. Pi checks the real state first and does not repeat finished actions. When the last session ended clean, Pi waits and makes no model call. The message is sent at most one time for each app start. The text is in `/usr/local/lib/pi-agent/resume-message.txt`.
- Unattended, Pi stops at the first permission question and waits for you. It does not approve or reject by itself.
- A shell: leave Pi (`/quit` or Ctrl+D). The terminal then shows a normal shell. In tmux a second window is a shell too: Ctrl+B then C. To start Pi again, type `pi-start`.
- With **session_persistence** off there is no tmux: Pi starts when the terminal opens, and each connection starts its own Pi.
- Sessions hold what you and Pi wrote, also Home Assistant data. They are in `/data/pi-agent/sessions/` (included in the app backups). They are not deleted. To delete old ones, use `pi -r` (picker) or delete the files.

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
- Pi 1.8.0 has MCP built in (no extension). Pi reads the servers from `/data/pi-agent/mcp.json`. At each start the add-on updates only the connection of its servers there (`command` and `env`, or `url` and `oauth`). It removes an entry when its option is off. It keeps every other key, and every server you add yourself.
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

## Firecrawl MCP (web search)
The agent has no web search of its own. It uses your Firecrawl MCP server (tools `firecrawl_*`). Before 0.2.4 the extension `rpiv-web-tools` and the option `web_search_provider` did this. Both are gone. The Supervisor drops the old option from your stored options and writes a warning in its log. No action is needed.

1. Set the option `firecrawl_mcp_url` to the address of your Firecrawl MCP server (`https://<host>/mcp`) and restart the add-on. It needs `enable_mcp`. Empty means the `firecrawl` server is not added. The start log then says `MCP servers: homeassistant, ha, firecrawl`.
2. Sign in once. In the add-on terminal run: `pi mcp login firecrawl`
   - Pi prints an address. Open it on any device and sign in.
   - The browser then goes to `http://127.0.0.1:<port>/callback?code=...` and shows an error. This is normal: the callback address exists only on the device of the browser.
   - Copy that full address from the browser bar. Paste it into the terminal and press Enter.
3. Check: start `pi`, type `/mcp`. The server `firecrawl` shows as connected with its tools. `needs sign-in` means that there is no valid token: run the login command again (or select the server and choose **Sign in**).
- The tokens are in `/data/pi-agent/mcp-auth.json` (mode 0600, in the add-on backup). Pi refreshes them by itself. The agent cannot read or write this file or its lock files `mcp-auth-refresh-*`. `pi mcp logout firecrawl` deletes the tokens.
- The Firecrawl server ends a sign-in after 7 days (168 hours). That limit is on the server. Then `/mcp` shows `needs sign-in` again: run the login command again.
- Read tools run without a question: `firecrawl_search`, `_scrape`, `_map`, `_similarity_search`, `_crawl_status`, `_batch_status`, `_health`, `_inference_config`. These ask first: `firecrawl_crawl`, `_batch_scrape`, `_extract`, `_cancel_job`, `_inference_update`, `_inference_test`.
- Choose how Pi shows the tools in `/mcp` (select the server, **Exposure**). The add-on does not set it.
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
- Touch scroll: on a phone, swipe with one finger up or down in the terminal. The add-on turns the swipe into mouse-wheel input (script `touch-scroll.js`, added to the page by nginx). It scrolls tmux and Pi, or the plain shell buffer. A finger move down shows older text. It has no momentum. A tap, a long press and a pinch zoom work as before. It does nothing with a mouse.
- Copying text: Pi captures the mouse, so hold **Shift** (**Option** on macOS) while you drag to select, then copy with Ctrl/Cmd+C.
- Try it locally: `./dev/run-local.sh --mock-ha` (Docker; state in `~/pi-test`).

## Credits
Inspired by [Robson Felix's Claude Code add-on](https://github.com/robsonfelix/robsonfelix-hass-addons/tree/main/claudecode) (MIT),
which I use myself; a few pieces are adapted from it (see `LICENSE`). I also looked at
[magnusoverli's OpenCode add-on](https://github.com/magnusoverli/opencode) (Unlicense); its approach to validated config writes
shaped this one (ideas only). Uses [pi-permission-system](https://github.com/MasuRii/pi-permission-system) (MIT).

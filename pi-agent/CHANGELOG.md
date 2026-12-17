# Changelog

## 0.3.0
- Native Web UI (`@jmfederico/pi-web`) replaces `ttyd` + `tmux` terminal emulation, with a responsive desktop, tablet, and mobile layout served behind Home Assistant Ingress.
- Pi updated from `1.8.0` to `1.10.0`. The container base image switches to Debian Bookworm with Node 22 so `node-pty` (integrated web terminal) uses prebuilt binaries with zero C++ compilation.
- Clickable MCP server toggles for `homeassistant`, `ha`, and `firecrawl` in the Web UI **MCP** tab (`/data/pi-agent/mcp-manager/config.json`, mode `0600`). On upgrade, existing add-on entries are automatically migrated from `mcp.json` while user-added servers in `mcp.json` stay intact.
- Automatic pre-registration of `working_directory` (`/homeassistant`) as a default project in PI WEB.
- Interactive permission cards for `pi-permission-system` (*Allow Once / Allow Always / Reject / Reject with Reason*), web management of Pi packages (**Settings → Pi packages**) and plugins (**Settings → Plugins**), OAuth login (**Settings → MCP**), file explorer, Git diffs, worktrees, model/thinking selector, and an integrated **Terminal** tab.
- Existing add-on options remain backward-compatible (`session_persistence` and `terminal_font_size` are retained as legacy options; `terminal_theme` sets the default dark/light Web UI theme).

## 0.2.6
- The terminal opens in Pi, in the last session of the working directory (`pi -c`). The status banner is gone. You see no text before Pi. Exception: a real problem (no provider, a provider without models, a bad override file) prints an error line first.
- Pi starts when the app starts (with `session_persistence` on), also when nobody opens the terminal. The terminal attaches to the running Pi. With the option off, Pi starts when the terminal opens.
- If the last session stopped in the middle of work, Pi gets one message at the app start to carry on. This includes an update of the app: after an update, Pi can carry on by itself. When the last session ended clean, Pi waits and makes no model call. Unattended, Pi waits at the first permission question.
- A shell: leave Pi with `/quit` or Ctrl+D. A new tmux window (Ctrl+B, C) is a shell too. `pi-start` starts Pi again. Use a shell for `pi mcp list` and `pi mcp login firecrawl`.
- The start log of the app (`MCP servers: ...`) is the same as before.
- A session that ended with a model error (for example, the model server was down) counts as cut. A session that you stopped with Escape does not count as cut: Pi makes no call.
- Pi runs in the back end of the app. Every device that opens the terminal page uses the same session, and closing the page does not stop Pi.

## 0.2.5
- The default `AGENTS.md` is rewritten and shorter. One table names the MCP servers `ha`, `homeassistant` and `firecrawl`. It lists the paths, the rules for Home Assistant changes and the permissions.
- The log commands (`ha core logs`) and the `logger:` example move from `AGENTS.md` to the skill `home-assistant-config`.
- An existing install keeps its own `AGENTS.md`. To use the new default, run the `cp -b` command of the README section "Providers". The skill file needs the same command.

## 0.2.4
- Web search: the extension `rpiv-web-tools` (tools `web_search`, `web_fetch`) and the option `web_search_provider` are removed. On upgrade the add-on removes the package entry from `settings.json` and the package folder in `/data/pi-agent/npm` at the next start. The Supervisor drops the old option from your stored options (it logs a warning "Option 'web_search_provider' does not exist in the schema"); the start is not affected.
- New option `firecrawl_mcp_url` (optional, no default): the address of your Firecrawl MCP server. When it is set and `enable_mcp` is on, the add-on adds the MCP server `firecrawl` to `/data/pi-agent/mcp.json` (`url` and `oauth: {"clientRegistration": "dcr"}`), by the same merge rules as `homeassistant` and `ha`: it rebuilds `url` and `oauth` and keeps your choices (`enabled`, `exposure`). It removes the entry when the option is empty. The start log line `MCP servers:` names it.
- Sign-in: the server uses OAuth. After the first start run `pi mcp login firecrawl` in the terminal, open the printed address, sign in, and paste the address of the failed `http://127.0.0.1:<port>/callback?...` page back into the terminal. The server ends the sign-in after 7 days; then `/mcp` shows `needs sign-in` and you run the command again. Pi keeps the tokens in `/data/pi-agent/mcp-auth.json`.
- Permission policy: the read tools `firecrawl_search`, `_scrape`, `_map`, `_similarity_search`, `_crawl_status`, `_batch_status`, `_health`, `_inference_config` run without a question. All other `firecrawl_*` tools ask. The agent cannot read or write `mcp-auth.json` and its lock files `mcp-auth-refresh-*` (like `mcp.json`); Pi itself can.
- Permission policy: a short list of read-only shell commands runs without a question: `pwd`, `ls`, `wc`, `git status`, and exactly `git branch`, `git log`, `git log --oneline`, `git diff`, `git diff --stat`, `git show`. The extension matches a bash rule against the whole command text, and `*` also matches `;`, `&&`, `|`, `>` and `$(...)`. So a rule with `*` is followed by `ask` rules for `; & | > < $`, a backtick and a new line, and the denies come after all of them. `cat`, `head`, `tail`, `grep` and `find` still ask (a glob such as `secr*.yaml` hides a protected file from the deny rules; `find` has `-delete`).
- README: new sections "Firecrawl MCP (web search)" and "Your own permission rules".
- The default `AGENTS.md` names the Firecrawl tools. An update does not refresh it: run the `cp -b` command of the README section "Providers" once.

## 0.2.3
- Touch scroll: a one-finger vertical swipe now scrolls the terminal in the Home Assistant app on a phone (Android WebView). xterm.js reacts to wheel events only, and a swipe gives touch events. The new script `touch-scroll.js` turns a swipe into wheel events. Then tmux and Pi get wheel reports, and plain bash scrolls its own buffer.
- nginx adds one relative `<script src="pi-touch-scroll.js">` tag to the ttyd page (`sub_filter`) and serves the script. The tmux settings, the alternate screen and the Pi TUI mode are unchanged.
- The script does nothing on a device without touch. A tap, a long press, a two-finger pinch and a horizontal move are not changed.

## 0.2.2
- pi-mcp-adapter is removed. Pi 1.8.0 has MCP built in, and the add-on uses it. `/mcp` is now Pi's own panel (see the README section "Home Assistant MCP servers").
- Pi reads the servers from `/data/pi-agent/mcp.json`. At each start the add-on updates only the connection of `homeassistant` and `ha` there, and removes them when `enable_mcp` is off (`ha` also when `ha_mcp_url` is empty). Your choices (enabled, exposure) and servers you add stay. The file holds the `ha_mcp_url` value as a literal `url` (mode 0600, the agent cannot read it). The Supervisor token is in no file: the new wrapper `hass-mcp-run` reads it from the environment.
- `/root/.config/mcp/mcp.json` is no longer written. The add-on no longer sets `-builtin:mcp` and `+codemode`. On upgrade it removes exactly these two entries and the adapter package from `settings.json`, and it deletes the adapter folder and `/data/pi-agent/mcp-cache.json`.
- Upgrade note: the adapter files `/data/pi-agent/mcp-adapter.json` and `/homeassistant/.pi/mcp-adapter.json` stay where they are and nothing reads them. Your old adapter choices (disabled server, direct tools) do not carry over: set them again in `/mcp`. Delete the two files if you want.
- Permission policy: the `mcp` rules of the adapter are gone. The read-only rules for `mcp__<server>__<tool>` stay. `codemode` asks. `/data/pi-agent/mcp.json` is protected like the other secret files.

## 0.2.1
- hass-mcp updated from 0.2.0 to 0.6.3. It adds dashboard, history range and statistics tools. It runs on a Python 3.13 that uv installs.
- New option `ha_mcp_url`: adds the `ha` MCP server (ha-mcp, tools `ha_*`) from your Home Assistant MCP Server app, by Streamable HTTP. `enable_mcp` stays the master switch for both servers.
- pi-mcp-adapter updated from 5.1.0 to 7.0.1. Pi's `codemode` can now call the MCP tools. `+codemode` is added to `defaultTools`.
- The MCP file `/root/.config/mcp/mcp.json` now holds `${SUPERVISOR_TOKEN}` and `${HA_MCP_URL}` references, not the token. No token or secret URL is stored. Choices you make in `/mcp` (disabled servers, direct tools) are saved by the adapter in `<working directory>/.pi/mcp-adapter.json` and `/data/pi-agent/mcp-adapter.json`, and survive a restart.
- Permission policy: read-only tools of both servers run without a question, also when called from codemode. All other MCP tools ask. `mcp.json` and `mcp-adapter.json` are not writable by the agent.
- hass-mcp dashboard backups go to `/data/dashboard-backups`.
- Default `AGENTS.md` and skill: ha-mcp is the main tool set (`ha_get_skill_guide()` first, `ha_*` tools instead of file edits). These files are copied once. To refresh an existing install, see the README.

## 0.2.0
- Fork of pi-agent 0.1.2 from yannick-vinkesteijn/ha-addons (MIT).
- Pi updated from 1.1.0 to 1.8.0.
- Home Assistant builds the image on the device. The prebuilt image setting is removed. `build.yaml` sets the Alpine 3.23 base image for each architecture.

## 0.1.2
- Home Assistant now pulls the prebuilt multi-arch image from ghcr.io instead of building it on your device (much faster install and update).
- Copying text works: Pi captures the mouse, so hold Shift (Option on macOS) while dragging, then Ctrl/Cmd+C. The terminal now forces selection on Option+drag on macOS.
- README: the AKI.IO example uses the correct base URL (`https://aki.io/openai/v1`).

## 0.1.1
- Reading other add-ons' configs (`/addon_configs`) now asks first, like writing does; they often contain credentials.
- Python tests (pytest), ruff and ty config (`pyproject.toml`), pre-commit hooks, and a CI job that runs them.
- Startup configuration moved from a ~230-line bash script to `render_config.py` (Python); `run.sh` now only starts the services. Generated files are unchanged, except that models keep the order you list them in.
- Install `fd` in the image (Pi no longer downloads it into /data at runtime).
- tmux: enable extended keys with the csi-u format (modified Enter, no more warning).
- Pi's built-in MCP is switched off up front, so the first start has no "extension conflict" warning.
- The terminal opens with a short setup status: what is configured, and what to add if no provider is set or a provider has no models.
- Model discovery now logs the HTTP status and response when it fails; a provider with no models is reported as an error with the fix.

## 0.1.0
- Initial version: Pi in an ingress web terminal; any provider via built-in API keys or custom OpenAI-compatible endpoints; hass-mcp via pi-mcp-adapter.
- Permission policy (pi-permission-system), `ha-safe-write` / `ha-reload` / `ha-restore`, nginx in front of ttyd.

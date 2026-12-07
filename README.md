# AI coding agents for Home Assistant

This repository ships three independent Home Assistant add-ons, each wrapping a different open-source AI coding agent:

| Add-on | What it wraps | Primary surface | Ingress port |
|---|---|---|---|
| **[Claude Terminal](claude-terminal/)** | Anthropic's Claude Code CLI | Web terminal (ttyd + tmux) | 7681 |
| **[OpenCode](opencode-terminal/)** | [OpenCode](https://opencode.ai) by Anomaly | `opencode web` (HTTP UI) | 7682 |
| **[Pi Agent](pi-agent/)** | [Pi](https://pi.dev) coding agent | Web terminal (ttyd + tmux, behind nginx) | 7681 |

They are fully independent — separate containers, separate state, separate config. Install any of them.

Claude Terminal is an enhanced fork of [heytcass/home-assistant-addons](https://github.com/heytcass/home-assistant-addons). OpenCode is a fresh add-on built in 2026-04. Pi Agent is a fork of [pi-agent](https://github.com/yannick-vinkesteijn/ha-addons/tree/main/pi-agent) by Yannick Vinkesteijn (MIT).

## Installation

1. **Settings → Add-ons → Add-on Store**
2. **⋮ menu → Repositories**
3. Add `https://github.com/Maheidem/home-assistant-addons`
4. Install **Claude Terminal**, **OpenCode** or **Pi Agent** (or any mix), start it, click **OPEN WEB UI**.

### First run

- **Claude Terminal**: type `claude` in the web terminal, follow OAuth prompts.
- **OpenCode**: open the Configuration tab, paste provider API keys, start the add-on, open the web UI.
- **Pi Agent**: add a provider in the Configuration tab, start the add-on, open it in the sidebar. Pi is already running.

## Add-on docs

- Claude Terminal: [README](claude-terminal/README.md) · [DOCS](claude-terminal/DOCS.md) · [CHANGELOG](claude-terminal/CHANGELOG.md)
- OpenCode: [README](opencode-terminal/README.md) · [DOCS](opencode-terminal/DOCS.md) · [CHANGELOG](opencode-terminal/CHANGELOG.md)
- Pi Agent: [README](pi-agent/README.md) · [CHANGELOG](pi-agent/CHANGELOG.md)

## Development

Repo includes a Nix flake (`flake.nix`) with podman, hadolint, and helper aliases for both add-ons:

```bash
nix develop                 # or `direnv allow` once

# Claude Terminal
build-addon                 # podman build
run-addon                   # :7681
lint-dockerfile
test-endpoint

# OpenCode
build-opencode              # podman build
run-opencode                # :7682
lint-opencode-dockerfile
test-opencode-endpoint
```

See `DEVELOPMENT.md` for the full workflow of both.

## License

MIT — see [LICENSE](LICENSE). Same as the original upstream. `pi-agent/` carries its own [LICENSE](pi-agent/LICENSE) (Yannick Vinkesteijn 2026, Robson Felix 2025).

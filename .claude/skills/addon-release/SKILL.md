---
name: addon-release
description: Release a Home Assistant add-on from this repo (dev, test, commit, publish, update in Home Assistant, verify, roll back). Use when asked to release an add-on, publish pi-agent, bump the add-on version, update the app in Home Assistant, or roll back the add-on.
---

# Release an add-on

Written for `pi-agent`. The test script runs the generic checks (build, start, healthy) for any add-on folder. The pi-agent checks do not cover `claude-terminal` or `opencode-terminal` yet.

## Hard rules

1. Get the owner's OK before every `git push`. Get a new OK before every change to the live Home Assistant. An OK for one release does not cover the next.
2. Work on `main`. Do not make a branch or a PR.
3. Never touch another app. (The old third-party app `eb14473a_pi_agent` was uninstalled on 2026-12-08; `bc0f56d7_pi_agent` is the only Pi Agent app on this Home Assistant.)
4. Make no LLM call in tests. Use a dummy API key. In pi, a slash command that does not exist goes to the model as a prompt, so type only known commands.
5. Keep secrets out of files, commits and reports. Secrets are the oMLX key, the secret path in `ha_mcp_url`, the owner's Firecrawl address (`firecrawl_mcp_url`: write "<owner's Firecrawl MCP address>") and the tokens in `mcp-auth.json`. `ha_get_app` prints option values in plain text. Never quote them.
6. Do not update the app in Home Assistant without a backup of the app made in the same release. If the backup call fails, stop and tell the owner.
7. The release is done only when all three are true: the app runs the new version in Home Assistant, the log check passes, and the owner did the manual terminal check. If one is missing, say exactly which.

## Known facts

- Repo: `~/Documents/dev/apps/home-assistant-addons`, remote `Maheidem/home-assistant-addons`, branch `main`.
- Add-on folders: `claude-terminal/`, `opencode-terminal/`, `pi-agent/`.
- pi-agent slug in Home Assistant: `bc0f56d7_pi_agent`. The prefix `bc0f56d7_` is the hash of this repo in Home Assistant.
- Home Assistant VM: `192.168.31.114`, amd64. This Mac is aarch64. SSH: `maheidem@192.168.31.114` (lands in the SSH app; `sudo -n` works).
- Home Assistant sees a new version when `version` in `pi-agent/config.yaml` changes on the pushed `main`. The app has no `image` key, so the Supervisor builds it on the VM at update time.
- State: `/data/pi-agent` in the container; on the VM `/addon_configs/bc0f56d7_pi_agent/` holds `models.override.json` and similar user files.
- Copied once, not refreshed by an update: `AGENTS.md` and the `home-assistant-config` skill in `/data/pi-agent`. Since 2026-12-07 the owner's install keeps its own `AGENTS.md` text in `/config/AGENTS.live.md` (host: `/addon_configs/bc0f56d7_pi_agent/AGENTS.live.md`).
- Tag convention: `pi-agent-v<version>`, for example `pi-agent-v0.2.3`. Existing tags `v2.x` belong to claude-terminal.

## Stages

### 1. Dev
1. Edit `pi-agent/`.
2. Bump `version` in `pi-agent/config.yaml`.
3. Add a `pi-agent/CHANGELOG.md` entry at the top.
4. Update README, `translations/en.yaml` and `tests/` for the change.

### 2. Test
1. Run: `scripts/addon-smoke.sh pi-agent`
2. Expected: every line `PASS`, last line `RESULT: PASS`. It runs the disk check (30 GiB free), the unit tests, then for host arch and amd64: build, start, healthy, and the pi-agent checks. It removes its containers, images and temp folders on exit. It keeps the build cache.
3. If a line says `FAIL`, fix the cause and run again. Do not go on.
4. amd64 needs emulation in Colima. If the amd64 step fails with a message about emulation, tell the owner. Do not change the Colima setup.
5. `ARCHES=amd64 scripts/addon-smoke.sh pi-agent` tests one architecture. Run time: about 12 minutes with a cold build cache, about 45 seconds with a warm one (measured 2026-12-06 on this Mac).

### 3. Commit
1. `git status --short`: only the intended files.
2. `git commit` on `main`. Write the message in ASD-STE100.

### 4. Publish (owner's OK first)
1. Ask the owner for an OK on the commit list.
2. `git push origin main`
3. `git tag pi-agent-v<version> && git push origin pi-agent-v<version>`
4. Check: `git ls-remote origin main` shows the HEAD hash. `git ls-remote origin refs/tags/pi-agent-v<version>` shows the tag.

### 5. Backup (required before every update)
1. Call `ha_manage_backup(scope="snapshot", action="create", include_addons=["bc0f56d7_pi_agent"], name="pi-agent before <version>")`
2. Check: `ha_manage_backup(scope="snapshot", action="list")` shows the name. Its `addons` list holds an entry with `"slug":"bc0f56d7_pi_agent"` and the old version. The create call answers with `backup_id` at once (about 9 seconds, 230 MB). Verified by a live run on 2026-12-07 (id `b9c89245`).
3. Note the `backup_id` for a rollback.
4. A custom backup with only `include_addons` holds no Home Assistant configuration. `ha_manage_backup` uses the default backup password of Home Assistant; it was set on 2026-12-07 and the call needed no input.
5. The backup is a required step. The owner's OK for the release covers it. Do not ask for a separate OK.
6. If the backup call fails, stop. Tell the owner. Do not go to stage 6.

### 6. Update in Home Assistant (owner's OK first)
1. `ha_manage_app(action="check_updates")`. Expected: `bc0f56d7_pi_agent` shows the new version.
2. `ha_manage_app(action="update", slug="bc0f56d7_pi_agent")`. The VM builds the image. This takes minutes.

### 7. Verify
1. `ha_get_app(slug="bc0f56d7_pi_agent")`: state `started`, `version` = new version. Do not quote the options.
2. `ha_get_logs` for the app. Expected lines: `Pi <version>; agent dir: /data/pi-agent`, `MCP servers: homeassistant, ha` (and `, firecrawl` since 0.2.4 when `firecrawl_mcp_url` is set), `Permission policy written`, `Custom provider: ...`. Expected: no `WARNING` or `ERROR` line.
3. Over SSH: `sudo -n ls -la /addon_configs/bc0f56d7_pi_agent/`. Expected: `models.override.json` is still there.

### 8. Owner's manual check
The owner types in the app terminal, in this order:
1. Refresh the active files (`cp -b` keeps old files as `*~`):
   - `AGENTS.md`: only when the release or the owner changed that text. On this install use the live file: `cp -b /config/AGENTS.live.md /data/pi-agent/AGENTS.md`. Never give the owner `cp -b /opt/defaults/AGENTS.md ...`: it replaces his text with the public default. When a release changes the public default `AGENTS.md`, tell the owner what changed. He decides to bring it into his live file.
   - Skill file: only when the release changed it: `cp -b /opt/defaults/skills/home-assistant-config/SKILL.md /data/pi-agent/skills/home-assistant-config/SKILL.md`
2. Since 0.2.6 the terminal opens in Pi, not in a shell. Commands for a shell (`pi --list-models`, `pi mcp list`, `pi mcp login firecrawl`, `cp -b`): leave Pi with `/quit` or Ctrl+D, or open a shell window with Ctrl+B then C. `pi-start` starts Pi again. `pi --list-models`: the real provider and model show.
3. Since 0.2.6 the terminal opens in Pi. Type `/mcp`: `homeassistant` and `ha` show and connect.
   Since 0.2.4: `firecrawl` shows `needs sign-in` until the owner runs `pi mcp login firecrawl` (open the printed address, sign in, paste the failed `127.0.0.1` callback address into the terminal). Then `/mcp` shows it connected with its tools. This sign-in is a manual check: tests use a dummy address and never sign in. The server ends the sign-in after 7 days.
4. Only for a release that changes the terminal page (touch scroll since 0.2.3): on the phone, swipe one finger at the shell prompt and inside `pi` (type `/hotkeys` for a long text). The text must scroll. The Mac proof uses Chromium, not the Android WebView.
Until the owner reports the result, write "manual check not done" in the report.

### 9. Docs to update
1. `~/Documents/dev/CLAUDE.md`: the `home-assistant-addons` line (version, state).
2. `~/Documents/dev/management/home-assistant-management/CLAUDE.md`: the "Pi Agent app" notes.
3. `pi-agent/README.md` and the repo `CLAUDE.md` if the change touches them.

### 10. Cleanup
1. `docker ps -a` and `docker images`: no `addon-smoke-*` item.
2. `ls -d ~/.addon-smoke.*`: no folder.
3. `git status --short`: clean. `find pi-agent -name __pycache__`: no result.

## Rollback

Use way A by default. Use way B when the new version breaks the app data, or when no fix is quick.

### A. Roll forward (always works; not verified by a live run)
1. `git revert <release commit(s)>`.
2. Bump `version` to a new number (a lower or equal number does not show as an update). Add a CHANGELOG entry.
3. Run `scripts/addon-smoke.sh pi-agent`. Commit. Get the owner's OK. Push.
4. Run stages 6 and 7.
Reason: the Supervisor builds from `main`, so the reverted code is what it builds.

### B. Restore the partial backup (not verified by a live run)
1. Get the `backup_id` from `ha_manage_backup(scope="snapshot", action="list")`.
2. Get the owner's OK. Then: `ha_manage_backup(scope="snapshot", action="restore", backup_id="<id>", restore_addons=["bc0f56d7_pi_agent"], restore_database=false)`. Home Assistant restarts.
3. Run stage 7. Expected: the old version.
Source: the Supervisor code on `main` (`supervisor/apps/app.py`, read 2026-12-06, https://raw.githubusercontent.com/home-assistant/supervisor/main/supervisor/apps/app.py). In `backup()`: `if self.need_build: await self.instance.export_image(temp_path.joinpath("image.tar"))`. In `restore()`: if the image does not exist, it calls `import_image` on `image.tar`. If an image of another version exists, it calls `instance.update(version, ...)`. A locally built app (no `image` key) therefore holds its image in the backup. This is code reading only. The VM runs its own Supervisor version. Related open issue about local app source folders in full backups: https://github.com/home-assistant/supervisor/issues/7258. Also the owner's backup excludes `pi-agent/npm/*` (`backup_exclude` in `config.yaml`).
Warning: restore replaces `/data` and `/config` of the app with the backup state. Changes after the backup are lost.

## Traps and fixes

- Full disk stops every shell call (ENOSPC). The script checks `df`. Free space first: `docker builder prune` or remove old images.
- The HA base image sets `UV_EXTRA_INDEX_URL` to a musl wheel index with old packages. The Dockerfile clears it for the hass-mcp install. Keep that.
- Colima can see only folders under `$HOME`, not `/private/tmp`. The script uses `~/.addon-smoke.*`.
- The terminal page gets its touch script from nginx `sub_filter` (needs `proxy_set_header Accept-Encoding ""`). The script tag URL must stay relative: ingress adds a path prefix. A browser on the host can reach nginx only through a test-only extra nginx in the container (the shipped file allows 127.0.0.1 only).
- From the host, nginx answers 403 by design (it allows only 127.0.0.1 and 172.30.32.2). The script curls inside the container.
- `docker exec` does not carry the env that `run.sh` exports. Give `PI_CODING_AGENT_DIR=/data/pi-agent` with `-e`.
- The first three runs (0.2.0 to 0.2.2) made no backup. Stage 5 now requires a backup. Stage 4 requires a tag.
- An update restarts the app. If the owner's last session was cut in the middle of work, Pi carries on by itself at the start (one message, one time for each app start), with nobody at the terminal. Pi waits at the first permission question. Say this in the release report: check before the update that Pi is idle (the last session ended clean), or tell the owner.
- An update does not refresh `AGENTS.md` and the skill. Use the `cp -b` steps in stage 8 (live file for `AGENTS.md`).
- The script checks amd64 emulation before the amd64 build.
- After an update through the tool, the `update.*` entity in Home Assistant can show the old version for some minutes. A click on Update there gives "No update available". Trust `ha_get_app`. Tell the owner in the release report.

## Improve

After each run, fold new lessons into this skill or into `scripts/addon-smoke.sh`.

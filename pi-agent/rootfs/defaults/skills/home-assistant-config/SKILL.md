---
name: home-assistant-config
description: Change Home Assistant configuration (automations, scripts, scenes, helpers, dashboards, entities, YAML files). Use whenever a change to the Home Assistant setup is needed.
---

# Changing Home Assistant configuration

Use the `ha` MCP tools (`ha_*`) first. They validate the change and apply it to the running system.
Use `ha-safe-write` and `ha-reload` only for YAML files that no tool covers.

## With the ha tools
1. **Read the guide.** Call `ha_get_skill_guide()`. Read the reference files it names for your task. Do this before each structural change.
2. **Read the current state.** Use `ha_config_get_automation`, `ha_config_get_script`, `ha_config_get_dashboard`, `ha_get_state` and `ha_search`.
3. **Check the users.** Before a rename, search every automation, script, helper and dashboard that uses the entity.
4. **Make one change** with `ha_config_set_*`, `ha_set_*` or `ha_call_service`. The tool asks the user first.
5. **Validate.** Run `ha_get_system_health(include="config_check,repairs")`. Do not continue until it is clean.
6. **Verify.** Read the entity state, `ha_get_automation_traces` or `ha_get_logs`. Report what you saw, not what you expect.

If the `ha` server is missing, use the `homeassistant` server (hass-mcp). Its dashboard tools save a backup in `/data/dashboard-backups`.

## YAML files that no tool covers
1. **Read** the current file. Never read `secrets.yaml`, `.storage/` or `.cloud/`.
2. **Draft** the full new content. The helper replaces the whole file.
3. **Save** with `ha-safe-write /homeassistant/<file> < draft`.
   - Exit 0: saved, HA Core's check passed. A backup is in `/data/backups/<timestamp>/`.
   - Exit 1: the check failed and the old file is back. Read the errors, fix the draft, retry.
   - Exit 2: refused (outside `/homeassistant`, protected, empty, invalid YAML, or a large shrink). Do not bypass. Use `--allow-shrink` only if the user asked for a big deletion.
4. **Apply** after the user agrees: `ha-reload automation` (or `script`, `scene`, `template`, `core`). A full restart is a separate decision of the user.
5. **Verify** with the entity state or `ha core logs 2>&1 | tail -50`.
6. **Report** three facts: saved, reloaded, load verified. Never say "done" after step 3 alone.

## Undo
- `ha-restore list` shows saved copies of files. `ha-restore apply <timestamp> [file]` restores one, validated.
- These are per-file copies, not Home Assistant backups. Ask the user to make a full backup before large changes.

## Rules
- One change at a time. Verify before the next.
- Use `!secret name`; never write a secret value into a file or a tool call.
- If a tool or helper refuses, tell the user. Do not write around it.

## Read Home Assistant logs
```bash
ha core logs 2>&1 | tail -100
ha core logs 2>&1 | grep -iE "(error|exception)"
tail -100 /homeassistant/home-assistant.log
```
`_LOGGER.debug()` output shows only when the level is set in `configuration.yaml` (save it with `ha-safe-write`):
```yaml
logger:
  default: info
  logs:
    custom_components.YOUR_INTEGRATION: debug
```

# ✦ Marionette

**A dark, immersive control room for the self-evolving stack.** One screen to see and pull
the strings on every system running on this machine — the AI brain ([shed](../shed) +
the Claude Code surface), the token economy (claude-meter, token-watch), the ambient
autonomous agents (seeings, workflow-watcher, shed-inspector, X-bookmarks), the voice &
gesture plane (curby/JARVIS, dictation, Ollama), the desktop HUD (vk-theme, vibewall), and
the infra plumbing underneath.

UI is the headline: the future is interacting with these systems through a screen, not by
hand-editing config files. Marionette turns every knob into a control — *pulling Claude's
strings.*

```bash
./launch.sh              # starts the server + opens http://127.0.0.1:8787
# or
python3 server.py        # then open the URL yourself
```

Pure Python **stdlib** back-end + a **vanilla JS** front-end. No build step. The only
optional extras are `tomli`/`tomli_w` (already present) so it can edit shed's TOML config;
without them, TOML settings simply show read-only.

## What it does

- **Indexes** 20 systems into one registry (`registry.json`): purpose, *how each one
  self-evolves*, every tunable setting, control actions, and log/state paths — grouped into
  7 control-room **segments**.
- **Live status** — polls `launchctl` and log freshness, so each system shows
  running / loaded / stopped and the string board lights up for what's alive.
- **Tune what's real** — toggles, sliders, enums and lists write straight back to the
  actual config file (`.json` *and* `.toml`), with an automatic `.bak`. High-risk changes
  ask first. Of ~197 surfaced settings, **36 are live-editable**; the rest are shown
  read-only because they're code defaults or live in non-writable files.
- **Act** — start/stop daemons, refresh the HUD, tail logs, run tests — all whitelisted.
- **The string board** — an animated hero where a control "hand" pulls glowing strings down
  to each system node; lit strings = live systems.

## The systems it controls

| Segment | Systems |
|---|---|
| **AI Brain** | shed · Claude Code surface |
| **Token Economy** | claude-meter · token-watch |
| **Ambient Intelligence** | seeings · workflow-watcher · shed-inspector · X-bookmarks |
| **Voice & Gesture** | curby (JARVIS) · laptop-dictation · Ollama |
| **Desktop Surface** | vk-theme · vibewall · wallpaper-rotate · Übersicht autostart · display fixups |
| **Project Fleet** | emergency-ai · realm · marionette |
| **Infra Plumbing** | speaker-keepalive · claude-tty-keepalive |

## Architecture

| File | Role |
|---|---|
| `registry.json` | Canonical index of every system + its knobs/actions/paths. |
| `build_registry.py` | Deterministic builder: validates every parsed setting against its real config file, reconciles launchd labels against what's actually installed, adds the infra daemons, emits the segments. Re-run to rebuild. |
| `server.py` | Stdlib control-plane: serves the UI + a JSON API (`/api/registry`, `/api/status`, `/api/logs`, `/api/setting`, `/api/action`). Reads/writes `.json` and `.toml`. |
| `web/` | The dark JARVIS front-end (`index.html`, `app.css`, `app.js`). |

## Safety model

- Binds to `127.0.0.1` only.
- **A setting is only editable if its key already exists in the real config file.** The
  server refuses to *create* a key that isn't on disk — so a derived or hallucinated
  registry key can never pollute a real config. Code-default keys are shown read-only.
- Only `.json` / `.toml` files are writable; every write is backed up to `.bak` first.
- Actions are **whitelisted** — only the `(system, action_id)` pairs in the registry run,
  and only the registry's own command string is executed (never client input). Blocking
  commands (`tail -f`, `open -W`) are rewritten to bounded forms so the server never hangs.
- Medium/high-risk settings and actions require an explicit in-UI confirm.

## How the registry was built

A parallel deep-parse workflow read the real config files, hooks, plists, and source of
every system; `build_registry.py` then validated each finding against ground truth
(catching, e.g., a launchd label that wasn't actually installed and code-default keys not
present in any file). To re-index after changing the stack:

```bash
python3 build_registry.py     # prints a validation + launchd-reconciliation report
```

## Adding a system

Append an entry to the parse source (or directly to `registry.json`) following the existing
shape, then rebuild. The UI renders generically from the registry schema — no front-end
changes needed.

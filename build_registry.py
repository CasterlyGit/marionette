#!/usr/bin/env python3
"""Build the authoritative registry.json from the deep-parse output + ground truth.

This is deterministic and auditable. It:
  1. Loads the workflow's parsed systems (.parse-systems.json).
  2. Validates EVERY setting against its real config file: if the dotted key
     resolves on disk, the setting is `editable` and `current` is the true value;
     otherwise it is shown read-only (visible, but the server will refuse to write
     a non-existent key anyway).
  3. Reconciles launchd labels against what is actually installed.
  4. Appends lightweight cards for the infra/desktop daemons the parse missed.
  5. Emits the 7-segment control-room grouping.

Run:  python3 build_registry.py   → writes registry.json + prints a validation report.
"""
from __future__ import annotations
import json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOME = Path.home()

# --- toml reader (3.11 tomllib, else tomli) --------------------------------
try:
    import tomllib as _toml
    def toml_load(p): return _toml.loads(Path(p).read_text())
except ModuleNotFoundError:
    try:
        import tomli as _toml
        def toml_load(p): return _toml.loads(Path(p).read_text())
    except ModuleNotFoundError:
        def toml_load(p): raise RuntimeError("no toml reader")


def expand(p: str) -> Path:
    return Path(os.path.expanduser(p)) if p else None


def load_any(path: str):
    fp = expand(path)
    if not fp or not fp.exists():
        return None
    try:
        if fp.suffix == ".toml":
            return toml_load(fp)
        if fp.suffix == ".json":
            return json.loads(fp.read_text())
    except Exception:
        return None
    return None


def dotted_get(obj, key):
    cur = obj
    for part in key.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return (False, None)
    return (True, cur)


def installed_labels() -> set:
    out = set()
    la = HOME / "Library/LaunchAgents"
    for f in la.glob("*.plist"):
        out.add(f.stem)
    return out


def stringify(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    return str(v)


# ---------------------------------------------------------------------------
def validate_setting(st, report):
    """Mark editable + refresh current from disk when the key really exists."""
    f = st.get("file", "")
    fp = expand(f) if f else None
    writable_fmt = bool(f) and f.endswith((".json", ".toml"))
    if not writable_fmt or not fp or not fp.exists():
        st["editable"] = False
        st["origin"] = "read-only (" + (f.split("/")[-1] if f else "no file") + ")"
        report["readonly"] += 1
        return st
    data = load_any(f)
    if data is None:
        st["editable"] = False
        st["origin"] = "unreadable"
        report["readonly"] += 1
        return st
    exists, val = dotted_get(data, st["key"])
    if exists:
        st["editable"] = True
        st["current"] = stringify(val)
        st["origin"] = "live:" + fp.name
        report["live"] += 1
    else:
        # key not in the file → a code default; visible but not writable
        st["editable"] = False
        st["origin"] = "default (not in " + fp.name + ")"
        report["default"] += 1
    return st


def main():
    src = json.loads((ROOT / ".parse-systems.json").read_text())
    parsed = src["systems"]
    installed = installed_labels()
    report = {"live": 0, "default": 0, "readonly": 0}

    # reconcile + validate parsed systems
    by_name = {}
    for s in parsed:
        ld = s.get("launchd")
        if ld and ld.get("label"):
            s["launchd_installed"] = ld["label"] in installed
        for st in s.get("settings", []):
            validate_setting(st, report)
        by_name[s["name"]] = s

    # normalize a couple of names/labels we know precisely
    if "twitter-bookmarks-sync" in by_name:
        by_name["twitter-bookmarks-sync"]["name"] = "twitter-bookmarks"
        by_name = {("twitter-bookmarks" if k == "twitter-bookmarks-sync" else k): v
                   for k, v in by_name.items()}

    # ---- token-watch: a real, writable JSON daemon the parse missed --------
    tw_cfg = HOME / ".claude/state/watch-config.json"
    token_watch = {
        "name": "token-watch", "display": "token-watch", "kind": "daemon",
        "root": str(HOME / ".claude/scripts"),
        "purpose": "Every 15 min, reads your token burn and fires soft/hard 5-hour-window warnings; self-tunes its own notify thresholds from your accept/ignore feedback.",
        "self_evolution": "Adjusts notify_five_soft_pct over time based on whether prior warnings were heeded — a closed feedback loop written back to watch-config.json.",
        "config_file": str(tw_cfg),
        "launchd": {"label": "com.casterly.token-watch", "plist_path": str(HOME/"Library/LaunchAgents/com.casterly.token-watch.plist"),
                     "schedule": "every 900s", "status_cmd": "launchctl list | grep com.casterly.token-watch"},
        "launchd_installed": "com.casterly.token-watch" in installed,
        "logs": [str(HOME/".claude/state/token-watch.log"), str(HOME/".claude/state/token-watch.err")],
        "state_files": [str(tw_cfg) + " (self-tuned thresholds)"],
        "status_signal": "launchctl list | grep com.casterly.token-watch",
        "settings": [], "actions": [
            {"id": "start", "label": "Load daemon", "command": "launchctl load ~/Library/LaunchAgents/com.casterly.token-watch.plist", "danger": "low", "description": "Start token-watch."},
            {"id": "stop", "label": "Unload daemon", "command": "launchctl unload ~/Library/LaunchAgents/com.casterly.token-watch.plist", "danger": "medium", "description": "Stop burn-rate warnings."},
            {"id": "tail", "label": "Tail log", "command": "tail -40 ~/.claude/state/token-watch.log", "danger": "low", "description": "Recent token-watch output."},
        ],
    }
    _TW = {
        "lookback_days": ("int", "Days of history used for burn-rate math.", "low", "1", "30"),
        "notify_five_soft_pct": ("float", "5-hour-window % that triggers a soft warning (self-tuned).", "medium", "0", "100"),
        "notify_five_hard_pct": ("float", "5-hour-window % that triggers a hard warning.", "medium", "0", "100"),
        "verdict_down_pct": ("float", "Burn-rate drop % that earns a 'cooling down' verdict.", "low", "-100", "0"),
        "verdict_up_pct": ("float", "Burn-rate rise % that earns a 'heating up' verdict.", "low", "0", "100"),
        "opus_share_threshold": ("float", "Opus share of spend above which to warn.", "low", "0", "1"),
        "throttle_five_soft_hours": ("float", "Min hours between soft warnings.", "low", "0", "24"),
        "throttle_five_hard_hours": ("float", "Min hours between hard warnings.", "low", "0", "24"),
    }
    twd = load_any(str(tw_cfg)) or {}
    for k, (typ, desc, dgr, lo, hi) in _TW.items():
        if k in twd:
            token_watch["settings"].append({"key": k, "file": str(tw_cfg), "type": typ,
                "current": stringify(twd[k]), "description": desc, "danger": dgr,
                "min": lo, "max": hi, "editable": True, "origin": "live:watch-config.json"})
            report["live"] += 1

    # ---- lightweight infra/desktop daemon cards (authoritative plist data) -
    def daemon(name, display, kind, purpose, label, sched, logs, danger_stop="medium", extra_actions=None):
        acts = [
            {"id": "start", "label": "Load daemon", "command": f"launchctl load ~/Library/LaunchAgents/{label}.plist", "danger": "low", "description": f"Start {display}."},
            {"id": "stop", "label": "Unload daemon", "command": f"launchctl unload ~/Library/LaunchAgents/{label}.plist", "danger": danger_stop, "description": f"Stop {display}."},
        ]
        if logs:
            acts.append({"id": "tail", "label": "Tail log", "command": f"tail -40 {logs[0]}", "danger": "low", "description": "Recent output."})
        acts += (extra_actions or [])
        return {"name": name, "display": display, "kind": kind, "root": "", "purpose": purpose,
                "self_evolution": "none", "config_file": "",
                "launchd": {"label": label, "plist_path": str(HOME/f"Library/LaunchAgents/{label}.plist"), "schedule": sched, "status_cmd": f"launchctl list | grep {label}"},
                "launchd_installed": label in installed,
                "logs": logs, "state_files": [], "status_signal": f"launchctl list | grep {label}",
                "settings": [], "actions": acts}

    infra = [
        daemon("claude-meter", "claude-meter", "daemon",
               "Menu-bar live meter of your 5-hour and weekly token quotas with burn-rate.",
               "com.casterly.claude-meter", "RunAtLoad + KeepAlive", ["/tmp/claude-meter.log"], "low"),
        daemon("shed-inspector", "shed-inspector", "daemon",
               "Hourly pass that inspects shed state and surfaces anomalies in proposals/thresholds.",
               "com.casterly.shed-inspector", "hourly (minute 0)", ["/tmp/shed-inspector.out", "/tmp/shed-inspector.err"], "low"),
        daemon("vibewall", "vibewall", "widget",
               "Recomputes and applies an ambient wallpaper every 2 minutes.",
               "com.casterly.vibewall", "every 120s", ["/Users/casterly/Documents/Dev/vibewall/launchd.out.log"], "low",
               [{"id": "open", "label": "Reveal source", "command": "open ~/Documents/Dev/vibewall", "danger": "low", "description": "Open vibewall."}]),
        daemon("wallpaper-rotate", "wallpaper-rotate", "widget",
               "Rotates the vk-theme wallpaper set every 30 minutes.",
               "com.casterly.wallpaper-rotate", "every 1800s", ["/tmp/wallpaper-rotate.log"], "low"),
        daemon("fix-display", "fix-display", "daemon",
               "Re-applies the preferred display configuration at login.",
               "com.casterly.fix-display", "RunAtLoad", ["/tmp/fix-display.log"], "low"),
        daemon("fix-macbook-display", "fix-macbook-display", "daemon",
               "Watches WindowServer prefs and corrects the MacBook panel mode when it changes.",
               "com.casterly.fix-macbook-display", "watch WindowServer prefs", ["/tmp/fix-macbook-display.log"], "low"),
        daemon("speaker-keepalive", "speaker-keepalive", "daemon",
               "Keeps the audio output awake so the first sound is never clipped.",
               "com.casterly.speaker-keepalive", "RunAtLoad + KeepAlive", ["/Users/casterly/.cache/speaker-keepalive.out"], "low"),
        daemon("claude-tty-keepalive", "claude-tty-keepalive", "daemon",
               "Holds a TTY open so long Claude Code sessions are not reaped.",
               "com.casterly.claude-tty-keepalive", "RunAtLoad + KeepAlive", ["/tmp/claude-tty-keepalive.log"], "low"),
        daemon("ubersicht-autostart", "Übersicht autostart", "widget",
               "Relaunches Übersicht (the vk-theme HUD host) whenever it is not running.",
               "com.casterly.ubersicht-autostart", "RunAtLoad + KeepAlive", ["/tmp/ubersicht-autostart.log"], "low",
               [{"id": "refresh", "label": "Refresh HUD", "command": "osascript -e 'tell application \"Übersicht\" to refresh'", "danger": "low", "description": "Reload all widgets."}]),
        daemon("laptop-dictation", "laptop-dictation", "voice-gesture",
               "Keeps the LaptopDictation voice app running for push-to-talk dictation.",
               "com.casterlygit.laptop-dictation", "RunAtLoad + KeepAlive", ["/Users/casterly/Library/Logs/laptop-dictation.out.log"], "medium"),
        daemon("ollama", "Ollama", "daemon",
               "Local LLM inference server (used by curby and local tools).",
               "homebrew.mxcl.ollama", "RunAtLoad + KeepAlive", [], "medium"),
    ]

    # assemble final system list in a sensible order
    order = ["shed", "claude-surface", "claude-meter", "token-watch",
             "seeings", "workflow-watcher", "shed-inspector", "x-bookmarks", "twitter-bookmarks",
             "curby-jarvis", "laptop-dictation", "ollama",
             "vk-theme", "vibewall", "wallpaper-rotate", "ubersicht-autostart",
             "fix-display", "fix-macbook-display", "speaker-keepalive", "claude-tty-keepalive",
             "project-fleet"]
    pool = dict(by_name)
    pool["token-watch"] = token_watch
    for d in infra:
        pool[d["name"]] = d

    systems = [pool[n] for n in order if n in pool]
    # include any parsed leftovers not in order
    for n, s in pool.items():
        if s not in systems:
            systems.append(s)

    segments = [
        {"id": "ai-brain", "title": "AI Brain", "blurb": "the self-tuning layer wrapping every Claude session",
         "system_names": ["shed", "claude-surface"]},
        {"id": "token-economy", "title": "Token Economy", "blurb": "quota rings, burn-rate, when to stop spending",
         "system_names": ["claude-meter", "token-watch"]},
        {"id": "ambient", "title": "Ambient Intelligence", "blurb": "email-triggered autonomous agents",
         "system_names": ["seeings", "workflow-watcher", "shed-inspector", "twitter-bookmarks"]},
        {"id": "voice", "title": "Voice & Gesture", "blurb": "the real-time interaction plane",
         "system_names": ["curby-jarvis", "laptop-dictation", "ollama"]},
        {"id": "desktop", "title": "Desktop Surface", "blurb": "everything on screen that is not a window",
         "system_names": ["vk-theme", "vibewall", "wallpaper-rotate", "ubersicht-autostart", "fix-display", "fix-macbook-display"]},
        {"id": "fleet", "title": "Project Fleet", "blurb": "apps that ship rather than run forever",
         "system_names": ["project-fleet"]},
        {"id": "plumbing", "title": "Infra Plumbing", "blurb": "keepalives whose silent failure breaks other segments",
         "system_names": ["speaker-keepalive", "claude-tty-keepalive"]},
    ]
    # drop names from segments that aren't present
    present = {s["name"] for s in systems}
    for seg in segments:
        seg["system_names"] = [n for n in seg["system_names"] if n in present]

    # sanitize blocking action commands (tail -f / open -W would hang the
    # server's bounded subprocess until timeout)
    for s in systems:
        for a in s.get("actions", []):
            a["command"] = a["command"].replace("tail -f ", "tail -40 ").replace("open -W -a", "open -a")

    out = {"generated": "build_registry.py", "segments": segments, "systems": systems}
    (ROOT / "registry.json").write_text(json.dumps(out, indent=2) + "\n")

    total_settings = sum(len(s.get("settings", [])) for s in systems)
    print(f"systems: {len(systems)}  segments: {len(segments)}  settings: {total_settings}")
    print(f"setting validation → live(editable): {report['live']}  "
          f"default(read-only): {report['default']}  readonly-file: {report['readonly']}")
    print("launchd reconciliation:")
    for s in systems:
        ld = s.get("launchd")
        if ld:
            flag = "OK " if s.get("launchd_installed") else "MISSING"
            print(f"  [{flag}] {s['name']:22} {ld['label']}")


if __name__ == "__main__":
    main()

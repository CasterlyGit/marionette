#!/usr/bin/env python3
"""Marionette — control-plane server for the self-evolving stack.

A dependency-free (stdlib only) local control room. Serves the dark JARVIS UI and
a small JSON API that reads/writes the real config files of shed, the Claude Code
control surface, and every launchd daemon, and runs whitelisted control actions.

  python3 server.py            # http://127.0.0.1:8787
  python3 server.py --port 9000

Safety model:
  * Binds to 127.0.0.1 only.
  * Settings writes are whitelisted to keys declared in registry.json and only
    applied to .json config files. Every write makes a .bak first.
  * Actions are whitelisted: only (system, action_id) pairs declared in the
    registry can run, and the command executed is the one from the registry —
    never anything supplied by the client.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

try:
    import yaml as _yaml
except ModuleNotFoundError:
    _yaml = None

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
REGISTRY_PATH = ROOT / "registry.json"
CASTER_REGISTRY = Path.home() / ".caster" / "registry.yaml"
CASTER_BUS = Path.home() / ".caster" / "bus" / "events.jsonl"

# --- toml read/write (stdlib 3.11+ tomllib for read; tomli/tomli_w fallback) --
try:
    import tomllib as _toml_r
    def _toml_loads(s): return _toml_r.loads(s)
except ModuleNotFoundError:  # py < 3.11
    try:
        import tomli as _toml_r
        def _toml_loads(s): return _toml_r.loads(s)
    except ModuleNotFoundError:
        _toml_loads = None
try:
    import tomli_w as _toml_w
except ModuleNotFoundError:
    _toml_w = None


# ---------------------------------------------------------------- helpers -----
def expand(p: str) -> Path:
    return Path(os.path.expanduser(p))


def load_registry() -> dict:
    if not REGISTRY_PATH.exists():
        return {"generated": "", "segments": [], "systems": []}
    return json.loads(REGISTRY_PATH.read_text())


def dotted_get(obj: dict, key: str):
    """Return (found, value). found=False if any path segment is missing —
    distinguishes a real falsy value (False/0/"") from an absent key."""
    cur = obj
    for part in key.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return (False, None)
    return (True, cur)


def dotted_set(obj: dict, key: str, value):
    parts = key.split(".")
    cur = obj
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = value


def coerce(value, type_: str):
    if type_ == "bool":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on")
    if type_ == "int":
        return int(value)
    if type_ == "float":
        return float(value)
    if type_ == "list":
        if isinstance(value, list):
            return value
        return [v.strip() for v in str(value).split(",") if v.strip()]
    return str(value)


def is_structured_file(path: str) -> bool:
    return bool(path) and path.endswith((".json", ".toml"))


def read_structured(fp: Path):
    """Load a .json or .toml config file into a dict, or None."""
    if not fp or not fp.exists():
        return None
    try:
        if fp.suffix == ".toml":
            return _toml_loads(fp.read_text()) if _toml_loads else None
        return json.loads(fp.read_text())
    except Exception:
        return None


def write_structured(fp: Path, data: dict):
    if fp.suffix == ".toml":
        if not _toml_w:
            raise RuntimeError("tomli_w not available — cannot write toml")
        fp.write_bytes(_toml_w.dumps(data).encode())
    else:
        fp.write_text(json.dumps(data, indent=2) + "\n")


# --------------------------------------------------------------- live state ---
def live_value(setting: dict):
    """Read the current value from disk for structured-config settings."""
    f = setting.get("file") or ""
    if not is_structured_file(f):
        return setting.get("current")
    fp = expand(f)
    data = read_structured(fp)
    if data is None:
        return setting.get("current")
    found, val = dotted_get(data, setting["key"])
    return val if found else setting.get("current")


def launchd_status(label: str) -> dict:
    try:
        out = subprocess.run(
            ["launchctl", "list"], capture_output=True, text=True, timeout=6
        ).stdout
    except Exception:
        return {"state": "unknown", "pid": None}
    for line in out.splitlines():
        if label in line:
            cols = line.split()
            pid = cols[0]
            if pid.isdigit() and int(pid) > 0:
                return {"state": "up", "pid": int(pid)}
            return {"state": "loaded", "pid": None}
    return {"state": "down", "pid": None}


def log_freshness(logs: list[str]) -> dict:
    newest = 0.0
    for lg in logs or []:
        fp = expand(lg)
        if fp.exists():
            newest = max(newest, fp.stat().st_mtime)
    if not newest:
        return {"state": "idle", "age_s": None}
    age = time.time() - newest
    return {"state": "active" if age < 600 else "idle", "age_s": int(age)}


def system_status(sys_: dict) -> dict:
    ld = sys_.get("launchd")
    if ld and ld.get("label"):
        # registry recorded whether the plist is actually installed
        if sys_.get("launchd_installed") is False:
            return {"state": "down", "pid": None, "age_s": None}
        st = launchd_status(ld["label"])
        fresh = log_freshness(sys_.get("logs", []))
        if fresh.get("age_s") is not None:
            st["age_s"] = fresh["age_s"]
        return st
    fresh = log_freshness(sys_.get("logs", []))
    return {"state": fresh["state"], "pid": None, "age_s": fresh.get("age_s")}


def enrich(registry: dict) -> dict:
    for s in registry.get("systems", []):
        s["status"] = system_status(s)
        for st in s.get("settings", []):
            # only refresh the value for keys we trust to be live + editable;
            # read-only/default settings keep the value the builder validated.
            if st.get("editable"):
                st["current"] = live_value(st)
    return registry


# ----------------------------------------------------------------- actions ----
def find_setting(registry, system, key):
    for s in registry["systems"]:
        if s["name"] == system:
            for st in s.get("settings", []):
                if st["key"] == key:
                    return s, st
    return None, None


def find_action(registry, system, action_id):
    for s in registry["systems"]:
        if s["name"] == system:
            for a in s.get("actions", []):
                if a["id"] == action_id:
                    return s, a
    return None, None


def apply_setting(system, key, value) -> dict:
    reg = load_registry()
    s, st = find_setting(reg, system, key)
    if not st:
        return {"ok": False, "error": "unknown setting"}
    if not st.get("editable"):
        return {"ok": False, "error": "read-only setting (value lives in a non-writable file or is a code default)"}
    f = st.get("file", "")
    if not is_structured_file(f):
        return {"ok": False, "error": "setting is not in a writable .json/.toml file"}
    fp = expand(f)
    data = read_structured(fp)
    if data is None:
        return {"ok": False, "error": f"cannot read config: {f}"}
    # Refuse to CREATE a key that does not already exist on disk — a hallucinated
    # or derived registry key must never pollute a real config file.
    found, _ = dotted_get(data, key)
    if not found:
        return {"ok": False, "error": "key not present in the real config file — refusing to create it"}
    shutil.copy2(fp, fp.with_suffix(fp.suffix + ".bak"))
    dotted_set(data, key, coerce(value, st["type"]))
    write_structured(fp, data)
    _, newval = dotted_get(read_structured(fp), key)
    return {"ok": True, "value": newval}


def run_action(system, action_id) -> dict:
    reg = load_registry()
    s, a = find_action(reg, system, action_id)
    if not a:
        return {"ok": False, "error": "unknown action"}
    try:
        proc = subprocess.run(
            a["command"], shell=True, capture_output=True, text=True, timeout=30
        )
        return {
            "ok": proc.returncode == 0,
            "code": proc.returncode,
            "stdout": proc.stdout[-4000:],
            "stderr": proc.stderr[-4000:],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}


def tail_log(system, lines) -> dict:
    reg = load_registry()
    s = next((x for x in reg["systems"] if x["name"] == system), None)
    if not s:
        return {"ok": False, "error": "unknown system"}
    out = {}
    for lg in s.get("logs", []):
        fp = expand(lg)
        if fp.exists():
            try:
                content = fp.read_text(errors="replace").splitlines()[-lines:]
            except Exception as e:  # noqa: BLE001
                content = [f"<error reading log: {e}>"]
            out[lg] = content
    return {"ok": True, "logs": out}


# --------------------------------------------------------- caster organs --------
# Organ role → display category
_ROLE_ORDER = ["brain", "brainstem", "heart", "liver", "ears", "eyes", "immune", "face-deep", "face-ambient", "skin"]

def load_caster_registry() -> dict:
    if not CASTER_REGISTRY.exists():
        return {}
    if _yaml:
        try:
            with open(CASTER_REGISTRY) as f:
                return _yaml.safe_load(f) or {}
        except Exception:
            pass
    # fallback: return empty — yaml unavailable
    return {}


def check_organ_health(health_cmd: str) -> str:
    """Run the health command. Returns 'alive' / 'dead' / 'unknown'."""
    if not health_cmd or health_cmd in ("hooks",):
        return "unknown"
    try:
        r = subprocess.run(
            health_cmd, shell=True, capture_output=True, timeout=4
        )
        return "alive" if r.returncode == 0 else "dead"
    except Exception:
        return "unknown"


def caster_organs_status() -> list:
    """Return list of organ dicts with live health."""
    reg = load_caster_registry()
    organs_raw = reg.get("organs", {})
    result = []
    for name, info in organs_raw.items():
        role = info.get("role", "")
        if role == "retired":
            continue
        health_cmd = info.get("health", "")
        state = check_organ_health(health_cmd)
        result.append({
            "name": name,
            "role": role,
            "repo": info.get("repo", ""),
            "aliases": info.get("aliases", []),
            "state": state,
        })
    # sort by role order
    def _rank(o):
        try:
            return _ROLE_ORDER.index(o["role"])
        except ValueError:
            return 99
    result.sort(key=_rank)
    return result


def caster_bus_tail(n: int = 40) -> list:
    """Return last n events from the bus as dicts."""
    if not CASTER_BUS.exists():
        return []
    try:
        lines = CASTER_BUS.read_text(errors="replace").splitlines()
        tail = lines[-n:]
        events = []
        for line in tail:
            line = line.strip()
            if line:
                try:
                    events.append(json.loads(line))
                except Exception:
                    pass
        return events
    except Exception:
        return []


# ------------------------------------------------------------------- http ------
class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):  # quiet
        pass

    def do_GET(self):
        u = urlparse(self.path)
        path, qs = u.path, parse_qs(u.query)
        if path == "/api/registry":
            return self._send(200, enrich(load_registry()))
        if path == "/api/status":
            reg = load_registry()
            return self._send(200, {s["name"]: system_status(s) for s in reg["systems"]})
        if path == "/api/logs":
            system = (qs.get("system") or [""])[0]
            lines = int((qs.get("lines") or ["120"])[0])
            return self._send(200, tail_log(system, lines))
        if path == "/api/caster/organs":
            return self._send(200, caster_organs_status())
        if path == "/api/caster/bus":
            n = int((qs.get("n") or ["60"])[0])
            return self._send(200, caster_bus_tail(n))
        return self._serve_static(path)

    def do_POST(self):
        u = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except Exception:
            return self._send(400, {"ok": False, "error": "bad json"})
        if u.path == "/api/setting":
            return self._send(200, apply_setting(body.get("system"), body.get("key"), body.get("value")))
        if u.path == "/api/action":
            return self._send(200, run_action(body.get("system"), body.get("action")))
        if u.path == "/api/caster/run":
            intent = (body.get("intent") or "").strip()
            if not intent:
                return self._send(400, {"ok": False, "error": "intent required"})
            try:
                proc = subprocess.run(
                    ["caster", intent],
                    capture_output=True, text=True, timeout=10
                )
                return self._send(200, {
                    "ok": proc.returncode == 0,
                    "stdout": proc.stdout[-2000:],
                    "stderr": proc.stderr[-2000:],
                })
            except FileNotFoundError:
                return self._send(503, {"ok": False, "error": "caster CLI not found"})
            except subprocess.TimeoutExpired:
                return self._send(200, {"ok": True, "stdout": "dispatched (async)", "stderr": ""})
            except Exception as e:
                return self._send(500, {"ok": False, "error": str(e)})
        return self._send(404, {"ok": False, "error": "not found"})

    def _serve_static(self, path):
        # SPA routes: serve index.html for any non-asset path
        rel = "index.html" if path in ("/", "", "/control") else path.lstrip("/")
        # prevent traversal
        target = (WEB / rel).resolve()
        if not str(target).startswith(str(WEB.resolve())) or not target.exists():
            return self._send(404, "not found", "text/plain")
        ctype = {
            ".html": "text/html",
            ".css": "text/css",
            ".js": "application/javascript",
            ".json": "application/json",
            ".svg": "image/svg+xml",
        }.get(target.suffix, "application/octet-stream")
        self._send(200, target.read_bytes(), ctype)


def main():
    port = 8787
    if "--port" in sys.argv:
        port = int(sys.argv[sys.argv.index("--port") + 1])
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print(f"\n  ✦ Marionette control room → {url}\n  (Ctrl-C to stop)\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  bye.")


if __name__ == "__main__":
    main()

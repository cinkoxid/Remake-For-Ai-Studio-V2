# -*- coding: utf-8 -*-
"""
RunPlaywrightCdp.py - Dynamic CDP launcher for @playwright/mcp in Windows Session 0.

Reads Comet's live DevToolsActivePort file (port + /devtools/browser/<guid>) so
@playwright/mcp connects directly to the user's running Comet browser over localhost
TCP/WebSocket even from Windows Session 0 (where --extension cannot cross Session 0
Isolation), and survives Comet restarts when the browser GUID changes.

IMPORTANT: Never writes to stdout (stdout is reserved strictly for MCP JSON-RPC).
"""

import argparse
import os
import shutil
import subprocess
import sys
from typing import List, Optional


def _resolve_cdp_endpoint(port_file: str, fallback: str) -> str:
    candidates: List[str] = []
    if port_file:
        candidates.append(port_file)
    local_app = os.environ.get("LOCALAPPDATA") or ""
    if local_app:
        candidates.append(os.path.join(local_app, "Perplexity", "Comet", "User Data", "DevToolsActivePort"))
    for path in candidates:
        try:
            if path and os.path.isfile(path):
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
                if len(lines) >= 2 and lines[0].isdigit():
                    port = int(lines[0])
                    ws_path = lines[1] if lines[1].startswith("/") else "/" + lines[1]
                    if 1 <= port <= 65535:
                        return f"ws://127.0.0.1:{port}{ws_path}"
        except Exception as exc:
            sys.stderr.write(f"[RunPlaywrightCdp] Warning reading {path}: {exc}\n")
    return fallback


def _resolve_npx() -> str:
    search_dirs = [
        r"C:\Program Files\nodejs",
        os.path.expandvars(r"%APPDATA%\npm"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\nodejs"),
    ]
    cur_path = os.environ.get("PATH") or ""
    full_path = os.pathsep.join([d for d in search_dirs if d and os.path.isdir(d)] + ([cur_path] if cur_path else []))
    for name in ("npx.cmd", "npx"):
        found = shutil.which(name, path=full_path)
        if found:
            return found
    return "npx.cmd" if os.name == "nt" else "npx"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--devtools-port-file", default="")
    parser.add_argument("--fallback", default="http://127.0.0.1:9222")
    parser.add_argument("--cdp-timeout", default="15000")
    args, extra = parser.parse_known_args(argv)

    endpoint = _resolve_cdp_endpoint(args.devtools_port_file, args.fallback)
    npx_bin = _resolve_npx()

    cmd = [
        npx_bin,
        "-y",
        "@playwright/mcp@latest",
        "--cdp-endpoint",
        endpoint,
        "--cdp-timeout",
        str(args.cdp_timeout),
    ] + list(extra)

    env = dict(os.environ)
    nodejs_dir = r"C:\Program Files\nodejs"
    if os.name == "nt" and os.path.isdir(nodejs_dir):
        cur_p = env.get("PATH") or ""
        if nodejs_dir.lower() not in cur_p.lower():
            env["PATH"] = nodejs_dir + os.pathsep + cur_p

    proc = subprocess.Popen(
        cmd,
        stdin=sys.stdin,
        stdout=sys.stdout,
        stderr=sys.stderr,
        env=env,
    )
    try:
        return int(proc.wait())
    except KeyboardInterrupt:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

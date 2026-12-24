"""Build and verify Web/dashboard_v2.html from modular Web/css, Web/partials, and Web/js sources."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(ROOT_DIR, "Web")
SHELL_PATH = os.path.join(WEB_DIR, "partials", "dashboard_v2_shell.html")
CSS_PATH = os.path.join(WEB_DIR, "css", "dashboard_v2.css")
JS_MODULES = [
    os.path.join(WEB_DIR, "js", "v2_core_markdown.js"),
    os.path.join(WEB_DIR, "js", "v2_polling_swarm_direct.js"),
    os.path.join(WEB_DIR, "js", "v2_console_chat.js"),
    os.path.join(WEB_DIR, "js", "v2_swarm_builder.js"),
    os.path.join(WEB_DIR, "js", "v2_swarm_viz_i18n.js"),
]
OUT_PATH = os.path.join(WEB_DIR, "dashboard_v2.html")
EDGE_PATH = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
LIVE_URL = "http://127.0.0.1:8090/"


def read_utf8(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


def build_bundle() -> str:
    shell = read_utf8(SHELL_PATH)
    css = read_utf8(CSS_PATH)
    js_parts = [read_utf8(p) for p in JS_MODULES]
    js_bundle = "\n".join(js_parts)

    if "/* {{INLINE_CSS}} */" not in shell:
        raise ValueError("Missing /* {{INLINE_CSS}} */ placeholder in dashboard_v2_shell.html")
    if "// {{INLINE_JS}}" not in shell:
        raise ValueError("Missing // {{INLINE_JS}} placeholder in dashboard_v2_shell.html")

    html = shell.replace("    /* {{INLINE_CSS}} */\n", css, 1)
    html = html.replace("    // {{INLINE_JS}}\n", js_bundle, 1)

    if "truncated for diff preview" in html:
        raise ValueError("Found 'truncated for diff preview' marker in assembled HTML!")
    if not html.rstrip().endswith("</html>"):
        raise ValueError("Assembled HTML does not end with </html>!")
    open_scripts = len(re.findall(r"<script(?:\s[^>]*)?>", html, re.I))
    close_scripts = len(re.findall(r"</script>", html, re.I))
    if open_scripts != close_scripts:
        raise ValueError(f"Unbalanced <script> tags: {open_scripts} open vs {close_scripts} close")

    tmp_out = OUT_PATH + ".tmp"
    with open(tmp_out, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(html)
    os.replace(tmp_out, OUT_PATH)
    return OUT_PATH


def check_live_url(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def verify_with_edge() -> None:
    if not os.path.exists(EDGE_PATH):
        print(f"WARN: Edge not found at {EDGE_PATH}; skipping headless render check.")
        return

    target_url = LIVE_URL if check_live_url(LIVE_URL) else ("file:///" + OUT_PATH.replace("\\", "/"))
    tmp_dir = tempfile.mkdtemp(prefix="edge_verify_")
    dom_file = os.path.join(tmp_dir, "dom.html")
    err_file = os.path.join(tmp_dir, "err.log")
    try:
        with open(dom_file, "w", encoding="utf-8") as df, open(err_file, "w", encoding="utf-8") as ef:
            proc = subprocess.run(
                [
                    EDGE_PATH,
                    "--headless=new",
                    "--disable-gpu",
                    f"--user-data-dir={tmp_dir}",
                    "--enable-logging=stderr",
                    "--log-level=0",
                    "--dump-dom",
                    "--virtual-time-budget=5000",
                    target_url,
                ],
                stdout=df,
                stderr=ef,
                timeout=30,
                check=False,
            )
        if proc.returncode != 0:
            raise RuntimeError(f"Headless Edge exited with code {proc.returncode}")

        with open(dom_file, "r", encoding="utf-8", errors="replace") as f:
            dom = f.read()
        with open(err_file, "r", encoding="utf-8", errors="replace") as f:
            err = f.read()

        js_errors = [
            line
            for line in err.splitlines()
            if any(k in line.lower() for k in ("uncaught", "syntaxerror", "referenceerror", "typeerror"))
        ]
        if js_errors:
            raise RuntimeError("JavaScript errors detected in headless Edge:\n" + "\n".join(js_errors[:10]))

        if len(dom) < 200_000 or "selectConsoleSession" not in dom:
            raise RuntimeError(f"Rendered DOM appears incomplete/empty (len={len(dom)})")

        print(f"VERIFIED OK: {target_url} | DOM={len(dom)} bytes | JS errors=0")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and verify Web/dashboard_v2.html")
    parser.add_argument("--no-verify", action="store_true", help="Skip headless Edge verification")
    args = parser.parse_args()

    out = build_bundle()
    print(f"Built {out} ({os.path.getsize(out)} bytes)")
    if not args.no_verify:
        verify_with_edge()
    return 0


if __name__ == "__main__":
    sys.exit(main())

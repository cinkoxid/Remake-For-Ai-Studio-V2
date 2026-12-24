# -*- coding: utf-8 -*-
"""
VertexLocalTools.py
Local filesystem exploration and guarded editing tools for Gemini Automatic Function Calling
in PythonVertex Auto-Orchestrator.
"""
from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(BASE_DIR, "Config")
POLICY_PATH = os.path.join(CONFIG_DIR, "local_tools_policy.json")
BACKUP_DIR = os.path.join(CONFIG_DIR, "EditBackups")

DEFAULT_EXCLUDED_PATTERNS: List[str] = [
    "*gcp_vertex_sa.json*",
    "*.env",
    "*.env.*",
    "*.pem",
    "*.key",
    "*id_rsa*",
    "*credentials*.json",
    "*secret*",
    "*\\Windows\\System32\\config\\*",
]


def load_policy() -> Dict[str, Any]:
    """Load local tools exclusion policy from Config/local_tools_policy.json."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    if os.path.exists(POLICY_PATH):
        try:
            with open(POLICY_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return {
                        "excluded_patterns": list(data.get("excluded_patterns") or []),
                        "default_excluded": list(DEFAULT_EXCLUDED_PATTERNS),
                    }
        except Exception:
            pass
    return {
        "excluded_patterns": [],
        "default_excluded": list(DEFAULT_EXCLUDED_PATTERNS),
    }


def save_policy(excluded_patterns: List[str]) -> Dict[str, Any]:
    """Persist user-configured excluded path/glob patterns."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    cleaned = [str(p).strip() for p in (excluded_patterns or []) if str(p).strip()]
    payload = {
        "excluded_patterns": cleaned,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(POLICY_PATH, "w", encoding="utf-8", newline="\r\n") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    return load_policy()


def is_path_excluded(target_path: str) -> Tuple[bool, str]:
    """Check whether a path is blocked by default security or user exclusion rules."""
    norm = os.path.abspath(os.path.expandvars(os.path.expanduser(target_path or "")))
    norm_lower = norm.lower().replace("/", "\\")
    base_lower = os.path.basename(norm_lower)
    policy = load_policy()
    all_patterns = list(DEFAULT_EXCLUDED_PATTERNS) + list(policy.get("excluded_patterns") or [])
    for pat in all_patterns:
        pat_l = str(pat).strip().lower().replace("/", "\\")
        if not pat_l:
            continue
        if fnmatch.fnmatch(norm_lower, pat_l) or fnmatch.fnmatch(base_lower, pat_l):
            return True, f"Access denied by exclusion rule: {pat}"
        if pat_l in norm_lower and ("*" not in pat_l and "?" not in pat_l):
            return True, f"Access denied by exclusion path: {pat}"
    return False, ""


def _read_text_preserve_info(file_path: str) -> Tuple[str, bool, str]:
    """Read file text and return (text, has_utf8_bom, eol_style)."""
    with open(file_path, "rb") as fb:
        raw = fb.read()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    if has_bom:
        text = raw[3:].decode("utf-8", errors="replace")
    else:
        text = raw.decode("utf-8", errors="replace")
    eol = "\r\n" if "\r\n" in text else "\n"
    return text, has_bom, eol


def list_directory(dir_path: str, max_entries: int = 80, respect_exclusions: bool = True) -> str:
    """List files and subdirectories in a local directory with file sizes.

    Args:
        dir_path: Absolute path to the directory to inspect.
        max_entries: Maximum number of entries to return (default 80, max 200).
        respect_exclusions: Whether to enforce exclusion rules (default True).
    """
    try:
        if respect_exclusions:
            excluded, reason = is_path_excluded(dir_path)
            if excluded:
                return f"ERROR: {reason}"
        abs_dir = os.path.abspath(dir_path)
        if not os.path.isdir(abs_dir):
            return f"ERROR: Not a directory: {abs_dir}"
        cap = max(1, min(int(max_entries or 80), 200))
        entries = sorted(os.listdir(abs_dir))
        lines = [f"Directory: {abs_dir} ({len(entries)} total entries)"]
        for name in entries[:cap]:
            full = os.path.join(abs_dir, name)
            if respect_exclusions:
                ex, _ = is_path_excluded(full)
                if ex:
                    lines.append(f"  [EXCLUDED] {name}")
                    continue
            if os.path.isdir(full):
                lines.append(f"  [DIR]  {name}/")
            else:
                try:
                    sz = os.path.getsize(full)
                    lines.append(f"  [FILE] {name} ({sz:,} bytes)")
                except Exception:
                    lines.append(f"  [FILE] {name}")
        if len(entries) > cap:
            lines.append(f"  ... ({len(entries) - cap} more entries omitted)")
        return "\n".join(lines)
    except Exception as exc:
        return f"ERROR listing directory: {exc}"


def inspect_file_outline(file_path: str, respect_exclusions: bool = True) -> str:
    """Inspect file metadata (size, lines, estimated tokens) and structural outline without reading the whole file.

    Args:
        file_path: Absolute path to the file to inspect.
        respect_exclusions: Whether to enforce exclusion rules (default True).
    """
    try:
        if respect_exclusions:
            excluded, reason = is_path_excluded(file_path)
            if excluded:
                return f"ERROR: {reason}"
        abs_path = os.path.abspath(file_path)
        if not os.path.isfile(abs_path):
            return f"ERROR: File not found: {abs_path}"
        size_bytes = os.path.getsize(abs_path)
        text, has_bom, eol = _read_text_preserve_info(abs_path)
        lines = text.splitlines()
        est_tokens = max(1, len(text) // 4)
        ext = os.path.splitext(abs_path)[1].lower()
        header = (
            f"File: {abs_path}\n"
            f"Size: {size_bytes:,} bytes ({size_bytes / 1024:.1f} KB) | Lines: {len(lines)} | "
            f"Est. tokens: ~{est_tokens:,} | BOM: {has_bom} | EOL: {'CRLF' if eol == chr(13)+chr(10) else 'LF'}"
        )
        outline: List[str] = []
        if ext in (".yaml", ".yml") or abs_path.lower().endswith(".pa.yaml"):
            for idx, ln in enumerate(lines, 1):
                stripped = ln.rstrip()
                if not stripped or stripped.lstrip().startswith("#"):
                    continue
                indent = len(ln) - len(ln.lstrip(" "))
                if indent <= 4 and (stripped.endswith(":") or "- Control:" in stripped or "Properties:" in stripped or "Children:" in stripped or "Screens:" in stripped):
                    outline.append(f"L{idx}: {stripped[:140]}")
                if len(outline) >= 120:
                    outline.append("... (outline truncated at 120 items; use search_in_file or read_file_lines)")
                    break
        elif ext == ".py":
            for idx, ln in enumerate(lines, 1):
                s = ln.lstrip()
                if s.startswith("def ") or s.startswith("async def ") or s.startswith("class "):
                    outline.append(f"L{idx}: {ln.rstrip()[:140]}")
                if len(outline) >= 120:
                    break
        elif ext in (".ps1", ".psm1"):
            for idx, ln in enumerate(lines, 1):
                if re.match(r"^\s*function\s+[A-Za-z0-9_-]+", ln, re.IGNORECASE):
                    outline.append(f"L{idx}: {ln.rstrip()[:140]}")
                if len(outline) >= 120:
                    break
        elif ext == ".json":
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    outline.append("Top-level JSON keys: " + ", ".join(list(parsed.keys())[:60]))
                elif isinstance(parsed, list):
                    outline.append(f"Top-level JSON array with {len(parsed)} items")
            except Exception as je:
                outline.append(f"JSON parse note: {je}")

        if not outline:
            preview_head = [f"L{i+1}: {lines[i][:140]}" for i in range(min(25, len(lines)))]
            outline = ["Preview (first 25 lines):"] + preview_head
        return header + "\n\nOutline:\n" + "\n".join(outline)
    except Exception as exc:
        return f"ERROR inspecting file: {exc}"


def search_in_file(file_path: str, pattern: str, max_matches: int = 40, case_sensitive: bool = False, respect_exclusions: bool = True) -> str:
    """Search for a regex or text pattern in a file and return matching lines with line numbers.

    Args:
        file_path: Absolute path to the file to search.
        pattern: Regex pattern (or plain text) to search for.
        max_matches: Maximum matches to return (default 40, max 100).
        case_sensitive: Whether matching is case-sensitive (default False).
        respect_exclusions: Whether to enforce exclusion rules (default True).
    """
    try:
        if respect_exclusions:
            excluded, reason = is_path_excluded(file_path)
            if excluded:
                return f"ERROR: {reason}"
        abs_path = os.path.abspath(file_path)
        if not os.path.isfile(abs_path):
            return f"ERROR: File not found: {abs_path}"
        text, _, _ = _read_text_preserve_info(abs_path)
        lines = text.splitlines()
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            rx = re.compile(pattern, flags)
        except re.error:
            rx = re.compile(re.escape(pattern), flags)
        cap = max(1, min(int(max_matches or 40), 100))
        matches: List[str] = []
        total_hits = 0
        for idx, ln in enumerate(lines, 1):
            if rx.search(ln):
                total_hits += 1
                if len(matches) < cap:
                    matches.append(f"L{idx}: {ln[:220]}")
        if not matches:
            return f"No matches for '{pattern}' in {abs_path} ({len(lines)} lines)."
        out = [f"Matches for '{pattern}' in {abs_path} (showing {len(matches)} of {total_hits} hits):"] + matches
        return "\n".join(out)
    except Exception as exc:
        return f"ERROR searching file: {exc}"


def read_file_lines(file_path: str, start_line: int = 1, end_line: int = 150, respect_exclusions: bool = True) -> str:
    """Read a specific line range from a file (max 250 lines per call).

    Args:
        file_path: Absolute path to the file.
        start_line: 1-based start line number (default 1).
        end_line: 1-based end line number inclusive (default 150).
        respect_exclusions: Whether to enforce exclusion rules (default True).
    """
    try:
        if respect_exclusions:
            excluded, reason = is_path_excluded(file_path)
            if excluded:
                return f"ERROR: {reason}"
        abs_path = os.path.abspath(file_path)
        if not os.path.isfile(abs_path):
            return f"ERROR: File not found: {abs_path}"
        text, _, _ = _read_text_preserve_info(abs_path)
        lines = text.splitlines()
        total = len(lines)
        s = max(1, int(start_line or 1))
        e = min(total, int(end_line or (s + 149)))
        if e - s + 1 > 250:
            e = s + 249
        if s > total:
            return f"File {abs_path} only has {total} lines (requested start_line={s})."
        chunk = [f"L{i}: {lines[i - 1]}" for i in range(s, e + 1)]
        return f"File: {abs_path} (lines {s}-{e} of {total}):\n" + "\n".join(chunk)
    except Exception as exc:
        return f"ERROR reading file lines: {exc}"


def _run_post_edit_validation(file_path: str, text: str) -> Tuple[bool, str]:
    """Run deterministic syntax/AST validation after editing a file."""
    ext = os.path.splitext(file_path)[1].lower()
    lower_path = file_path.lower()
    if ext == ".py":
        try:
            ast.parse(text, filename=file_path)
            return True, "Python AST parse OK"
        except SyntaxError as se:
            return False, f"Python SyntaxError at line {se.lineno}: {se.msg}"
    if ext == ".json":
        try:
            json.loads(text)
            return True, "JSON parse OK"
        except Exception as je:
            return False, f"JSON parse error: {je}"
    if ext in (".ps1", ".psm1", ".psd1"):
        try:
            ps_cmd = (
                f"$errs=$null; [System.Management.Automation.Language.Parser]::ParseFile('{file_path}',[ref]$null,[ref]$errs)|Out-Null; "
                "if($errs.Count -gt 0){ Write-Output ('PS_ERR:' + $errs[0].Message + ' (Line ' + $errs[0].Extent.StartLineNumber + ')'); exit 2 }"
            )
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode != 0:
                msg = (proc.stdout or proc.stderr or "PowerShell parse failed").strip()
                return False, msg
            return True, "PowerShell AST parse OK"
        except Exception as pe:
            return True, f"PowerShell validation skipped ({pe})"
    if lower_path.endswith(".pa.yaml") or ext in (".yaml", ".yml"):
        try:
            import VertexSwarm as vswarm
            gate = vswarm.run_deterministic_ast_gate(text, grounding_files=[file_path])
            blockers = gate.get("critical_blockers") or []
            if blockers:
                return False, "YAML/AST gate blockers: " + "; ".join(str(b) for b in blockers[:5])
            return True, f"YAML/AST gate OK (warnings: {len(gate.get('warnings') or [])})"
        except Exception as ye:
            return True, f"YAML validation note: {ye}"
    return True, "No language-specific validator; saved cleanly"


def edit_file_block(file_path: str, target_text: str, replacement_text: str, respect_exclusions: bool = True) -> str:
    """Replace an exact target text block in a file, preserving BOM/EOL, creating a backup, and running post-edit validation.

    Args:
        file_path: Absolute path to the file to edit.
        target_text: Exact existing substring to replace (must match uniquely).
        replacement_text: New text to replace target_text with.
        respect_exclusions: Whether to enforce exclusion rules (default True).
    """
    try:
        if respect_exclusions:
            excluded, reason = is_path_excluded(file_path)
            if excluded:
                return f"ERROR: {reason}"
        abs_path = os.path.abspath(file_path)
        if not os.path.isfile(abs_path):
            return f"ERROR: File not found: {abs_path}"
        if not target_text:
            return "ERROR: target_text cannot be empty."

        text, has_bom, eol = _read_text_preserve_info(abs_path)
        norm_target = target_text.replace("\r\n", "\n").replace("\n", eol)
        norm_repl = replacement_text.replace("\r\n", "\n").replace("\n", eol)

        count = text.count(norm_target)
        if count == 0:
            return f"ERROR: target_text not found in {abs_path}. Read the exact lines first using read_file_lines."
        if count > 1:
            return f"ERROR: target_text matched {count} times in {abs_path}. Provide more surrounding lines so it is unique."

        os.makedirs(BACKUP_DIR, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        bak_name = f"{os.path.basename(abs_path)}.{ts}.bak"
        bak_path = os.path.join(BACKUP_DIR, bak_name)
        shutil.copy2(abs_path, bak_path)

        new_text = text.replace(norm_target, norm_repl, 1)
        # Preserve .ps1 UTF-8 BOM rule and .pa.yaml UTF-8 No-BOM rule
        ext = os.path.splitext(abs_path)[1].lower()
        write_bom = True if ext in (".ps1", ".psm1", ".psd1") else (False if abs_path.lower().endswith(".pa.yaml") else has_bom)
        raw_out = new_text.encode("utf-8")
        if write_bom:
            raw_out = b"\xef\xbb\xbf" + raw_out
        with open(abs_path, "wb") as fw:
            fw.write(raw_out)

        ok, val_msg = _run_post_edit_validation(abs_path, new_text)
        if not ok:
            # Roll back automatically on syntax error
            shutil.copy2(bak_path, abs_path)
            return f"VALIDATION_FAILED_ROLLED_BACK: {val_msg}. Original file restored from {bak_path}."

        return f"SUCCESS: Updated {abs_path} (backup: {bak_path}). Post-edit validation: {val_msg}"
    except Exception as exc:
        return f"ERROR editing file: {exc}"


def get_local_tools(allow_file_edits: bool = False) -> List[Callable[..., str]]:
    """Return the list of Python functions to pass to Gemini GenerateContentConfig(tools=...)."""
    tools: List[Callable[..., str]] = [
        list_directory,
        inspect_file_outline,
        search_in_file,
        read_file_lines,
    ]
    if allow_file_edits:
        tools.append(edit_file_block)
    return tools


def get_local_tools_for_genai(allow_edits: bool = False) -> List[Callable[..., str]]:
    """Backwards-compatible alias for get_local_tools."""
    return get_local_tools(allow_file_edits=allow_edits)


def extract_paths_from_text(text: str) -> List[str]:
    """Detect Windows/local file paths mentioned in a prompt."""
    if not text:
        return []
    matches = re.findall(r'([A-Za-z]:\\[^\s"\'<>|*?\r\n]+)', text)
    found: List[str] = []
    seen = set()
    for m in matches:
        clean = m.rstrip(".,;:)]}")
        if clean and clean not in seen and os.path.exists(clean):
            seen.add(clean)
            found.append(clean)
    return found

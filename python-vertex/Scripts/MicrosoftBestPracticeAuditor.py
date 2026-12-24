"""
Microsoft Best Practice Code Auditor for PowerShell and YAML
Combines deterministic local static analysis (PSScriptAnalyzer, YAML AST / Power Apps Modern Controls Validator)
with targeted live grounding from the official Microsoft Learn MCP server.
"""

import sys
import os
import json
import re
import time
import shutil
import tempfile
import subprocess
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from MicrosoftLearnMcpClient import get_learn_client, MicrosoftLearnMcpClient


# Severity mappings
SEVERITY_NAMES = {
    0: "Information",
    1: "Warning",
    2: "Error",
    3: "ParseError"
}

DEFAULT_PA_SRC_DIR = r"G:\My Drive\workspace\Folyamatok\Vállalatirányítás\App\src\Src"
DEFAULT_DV_SCHEMA_PATH = r"G:\My Drive\workspace\Folyamatok\Vállalatirányítás\txt\dataverse_full_schema.json"
REPAIR_SYNTAX_SCRIPT = r"C:\Workspace\scripts\Repair-Syntax.ps1"
INVOKE_FXJSON_SCRIPT = r"C:\Workspace\scripts\Invoke-FxJson.ps1"
FULLFLIGHT_SCRIPT = r"C:\Workspace\scripts\Test-CanvasFullFlight.ps1"
FXJSON_TOP_KEYS = {"defs", "protect", "formulas", "remove", "screens", "mounts", "patches", "budgets", "expectedIds", "covers"}


class _DvSchemaCache:
    """Lazy mtime-cached Dataverse table name index backed by dataverse_full_schema.json."""

    _mtime: Optional[float] = None
    _path: Optional[str] = None
    _table_names: set = set()
    _loaded: bool = False

    @classmethod
    def ensure_loaded(cls, schema_path: str = DEFAULT_DV_SCHEMA_PATH) -> bool:
        try:
            if not schema_path or not os.path.isfile(schema_path):
                cls._loaded = False
                cls._table_names = set()
                cls._mtime = None
                cls._path = schema_path
                return False
            mtime = os.path.getmtime(schema_path)
            if cls._loaded and cls._path == schema_path and cls._mtime == mtime:
                return True
            with open(schema_path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            names = set()
            tables = data.get("tables") if isinstance(data, dict) else None
            if isinstance(tables, list):
                for tbl in tables:
                    if not isinstance(tbl, dict):
                        continue
                    for key in (
                        "logical_name",
                        "schema_name",
                        "entity_set_name",
                        "display_name",
                        "powerfx_plural_name",
                        "plural_display_name",
                    ):
                        val = tbl.get(key)
                        if isinstance(val, str) and val.strip():
                            norm = val.strip().strip("'").replace("''", "'").lower()
                            if norm:
                                names.add(norm)
            elif isinstance(tables, dict):
                for k, tbl in tables.items():
                    if isinstance(k, str) and k.strip():
                        names.add(k.strip().strip("'").lower())
                    if isinstance(tbl, dict):
                        for key in ("logical_name", "display_name", "powerfx_plural_name", "plural_display_name"):
                            val = tbl.get(key)
                            if isinstance(val, str) and val.strip():
                                names.add(val.strip().strip("'").replace("''", "'").lower())
            cls._table_names = names
            cls._mtime = mtime
            cls._path = schema_path
            cls._loaded = bool(names)
            return cls._loaded
        except Exception:
            cls._loaded = False
            cls._table_names = set()
            cls._mtime = None
            cls._path = schema_path
            return False

    @classmethod
    def is_loaded(cls) -> bool:
        return cls._loaded

    @classmethod
    def is_dataverse_name(cls, name: str) -> bool:
        norm = (name or "").strip().strip("'").replace("''", "'").lower()
        if not norm:
            return False
        if norm in cls._table_names:
            return True
        return bool(re.match(r'^mc_[a-z0-9_]+$', norm))


class _PowerFxSpanParser:
    """Single-pass O(n) Power Fx masker, balanced-paren call extractor, and source classifier."""

    _MEMORY_PREFIX_RE = re.compile(r'^(?:loc|scp|gbl|col|var)[A-Za-z0-9_]*$', re.IGNORECASE)
    _NF_TABLE_RE = re.compile(r'^nf[A-Z0-9_]+$', re.IGNORECASE)
    _DV_TOKEN_RE = re.compile(r'^@dv\.[A-Za-z0-9_]+$', re.IGNORECASE)
    _WRAPPER_FNS = {
        "sort", "sortbycolumns", "filter", "search", "addcolumns",
        "showcolumns", "dropcolumns", "renamecolumns", "distinct",
        "first", "last", "firstn", "lastn", "coalesce",
    }

    @staticmethod
    def mask(fx: str) -> str:
        """Mask comments and double-quoted string literals while keeping length, newlines,
        single-quoted display names, and interpolated ${...} expressions intact."""
        if not fx:
            return ""
        n = len(fx)
        out = [" "] * n
        i = 0
        interp_brace_stack: List[int] = []

        while i < n:
            ch = fx[i]
            nxt = fx[i + 1] if i + 1 < n else ""

            # Inside an active interpolation expression { ... }
            if interp_brace_stack and ch == "{":
                interp_brace_stack[-1] += 1
                out[i] = "{"
                i += 1
                continue
            if interp_brace_stack and ch == "}":
                interp_brace_stack[-1] -= 1
                out[i] = "}"
                i += 1
                if interp_brace_stack[-1] == 0:
                    interp_brace_stack.pop()
                    # Resume scanning outer interpolated string literal
                    while i < n:
                        sc = fx[i]
                        sn = fx[i + 1] if i + 1 < n else ""
                        if sc == "\n":
                            out[i] = "\n"
                            i += 1
                        elif sc == '"' and sn == '"':
                            i += 2
                        elif sc == '"':
                            i += 1
                            break
                        elif sc == "{" and sn == "{":
                            i += 2
                        elif sc == "{":
                            out[i] = "{"
                            interp_brace_stack.append(1)
                            i += 1
                            break
                        else:
                            i += 1
                continue

            # Line comment //
            if ch == "/" and nxt == "/":
                i += 2
                while i < n and fx[i] != "\n":
                    i += 1
                continue

            # Block comment /* ... */
            if ch == "/" and nxt == "*":
                i += 2
                while i < n:
                    if fx[i] == "\n":
                        out[i] = "\n"
                    if fx[i] == "*" and i + 1 < n and fx[i + 1] == "/":
                        i += 2
                        break
                    i += 1
                continue

            # Interpolated string $"...{expr}..."
            if ch == "$" and nxt == '"':
                i += 2
                while i < n:
                    sc = fx[i]
                    sn = fx[i + 1] if i + 1 < n else ""
                    if sc == "\n":
                        out[i] = "\n"
                        i += 1
                    elif sc == '"' and sn == '"':
                        i += 2
                    elif sc == '"':
                        i += 1
                        break
                    elif sc == "{" and sn == "{":
                        i += 2
                    elif sc == "{":
                        out[i] = "{"
                        interp_brace_stack.append(1)
                        i += 1
                        break
                    else:
                        i += 1
                continue

            # Double-quoted string literal "..."
            if ch == '"':
                i += 1
                while i < n:
                    sc = fx[i]
                    sn = fx[i + 1] if i + 1 < n else ""
                    if sc == "\n":
                        out[i] = "\n"
                        i += 1
                    elif sc == '"' and sn == '"':
                        i += 2
                    elif sc == '"':
                        i += 1
                        break
                    else:
                        i += 1
                continue

            # Single-quoted identifier (preserve!)
            if ch == "'":
                out[i] = "'"
                i += 1
                while i < n:
                    sc = fx[i]
                    sn = fx[i + 1] if i + 1 < n else ""
                    out[i] = sc
                    if sc == "'" and sn == "'":
                        out[i + 1] = sn
                        i += 2
                    elif sc == "'":
                        i += 1
                        break
                    else:
                        i += 1
                continue

            out[i] = ch
            i += 1

        return "".join(out)

    @staticmethod
    def split_balanced_args(text: str, open_paren_idx: int) -> Tuple[int, List[Tuple[int, int, str]]]:
        """Return (close_paren_idx, [(start, end, slice_text), ...]) for the call starting at open_paren_idx."""
        n = len(text)
        p_d = 0
        b_d = 0
        k_d = 0
        in_sq = False
        arg_start = open_paren_idx + 1
        args: List[Tuple[int, int, str]] = []
        i = open_paren_idx
        while i < n:
            ch = text[i]
            if in_sq:
                if ch == "'":
                    if i + 1 < n and text[i + 1] == "'":
                        i += 2
                        continue
                    in_sq = False
                i += 1
                continue
            if ch == "'":
                in_sq = True
                i += 1
                continue
            if ch == "(":
                p_d += 1
            elif ch == ")":
                p_d -= 1
                if p_d == 0:
                    seg = text[arg_start:i]
                    if args or seg.strip():
                        args.append((arg_start, i, seg))
                    return i, args
            elif ch == "{":
                b_d += 1
            elif ch == "}":
                if b_d > 0:
                    b_d -= 1
            elif ch == "[":
                k_d += 1
            elif ch == "]":
                if k_d > 0:
                    k_d -= 1
            elif ch == "," and p_d == 1 and b_d == 0 and k_d == 0:
                args.append((arg_start, i, text[arg_start:i]))
                arg_start = i + 1
            i += 1
        return -1, args

    @classmethod
    def extract_calls(cls, masked: str, func_names: Tuple[str, ...]) -> List[Dict[str, Any]]:
        if not masked:
            return []
        pat = re.compile(r'\b(' + "|".join(re.escape(f) for f in func_names) + r')\s*\(', re.IGNORECASE)
        calls: List[Dict[str, Any]] = []
        for m in pat.finditer(masked):
            open_idx = m.end() - 1
            close_idx, args = cls.split_balanced_args(masked, open_idx)
            if close_idx < 0:
                continue
            calls.append({
                "name": m.group(1),
                "name_lower": m.group(1).lower(),
                "start": m.start(),
                "open_paren": open_idx,
                "end": close_idx,
                "args": args,
            })
        return calls

    @classmethod
    def _strip_outer_parens(cls, s: str) -> str:
        t = (s or "").strip()
        while len(t) >= 2 and t[0] == "(" and t[-1] == ")":
            close_idx, _ = cls.split_balanced_args(t, 0)
            if close_idx == len(t) - 1:
                t = t[1:-1].strip()
            else:
                break
        return t

    @classmethod
    def classify_source(
        cls,
        arg_text: str,
        aliases: Optional[Dict[str, Tuple[str, str]]] = None,
        _depth: int = 0,
    ) -> Tuple[str, str]:
        """Classify a Power Fx table/data-source expression into (source_name, source_kind).
        source_kind is one of: 'DATAVERSE', 'MEMORY', 'UNKNOWN'."""
        if _depth > 6:
            return ("", "UNKNOWN")
        _DvSchemaCache.ensure_loaded()
        t = cls._strip_outer_parens(arg_text)
        if not t:
            return ("", "UNKNOWN")

        # Handle 'As alias' suffix on source expressions
        m_as = re.match(r'^([\s\S]+?)\s+\bAs\s+[A-Za-z_][A-Za-z0-9_]*$', t, re.IGNORECASE)
        if m_as:
            t = m_as.group(1).strip()

        # @dv.<token>
        if cls._DV_TOKEN_RE.match(t):
            return (t, "DATAVERSE")

        # Table(...) or [...] literal table
        if re.match(r'^Table\s*\(', t, re.IGNORECASE) or (t.startswith("[") and t.endswith("]")):
            return ("Table", "MEMORY")

        # Unwrap common tabular functions
        m_fn = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)\s*\(', t)
        if m_fn:
            fn = m_fn.group(1).lower()
            open_idx = m_fn.end() - 1
            close_idx, args = cls.split_balanced_args(t, open_idx)
            if close_idx == len(t) - 1 and args:
                if fn in cls._WRAPPER_FNS:
                    return cls.classify_source(args[0][2], aliases=aliases, _depth=_depth + 1)
                if fn == "if" and len(args) >= 3:
                    kinds = [cls.classify_source(args[k][2], aliases=aliases, _depth=_depth + 1) for k in range(1, len(args), 2)]
                    if len(args) % 2 == 0:
                        kinds.append(cls.classify_source(args[-1][2], aliases=aliases, _depth=_depth + 1))
                    for nm, kd in kinds:
                        if kd == "DATAVERSE":
                            return (nm, "DATAVERSE")
                    for nm, kd in kinds:
                        if kd == "UNKNOWN":
                            return (nm, "UNKNOWN")
                    return kinds[0]
                if fn == "with" and len(args) >= 2:
                    sub_aliases = dict(aliases) if aliases else {}
                    cls._collect_with_aliases(args[0][2], sub_aliases, _depth + 1)
                    return cls.classify_source(args[1][2], aliases=sub_aliases, _depth=_depth + 1)

        # Bare or single-quoted identifier
        m_id = re.match(r"^('(?:[^']|'')+'|[A-Za-z_][A-Za-z0-9_]*)$", t)
        if m_id:
            ident = m_id.group(1)
            norm = ident.strip("'").replace("''", "'").lower()
            if aliases and norm in aliases:
                return aliases[norm]
            if _DvSchemaCache.is_dataverse_name(ident):
                return (ident, "DATAVERSE")
            if cls._MEMORY_PREFIX_RE.match(norm):
                return (ident, "MEMORY")
            if cls._NF_TABLE_RE.match(norm):
                return (ident, "DATAVERSE")
            return (ident, "UNKNOWN")

        # Fallback: check for explicit @dv. reference only if not wrapped in a local variable
        return (t[:40].strip(), "UNKNOWN")

    @classmethod
    def _collect_with_aliases(cls, rec_text: str, aliases: Dict[str, Tuple[str, str]], _depth: int = 0) -> None:
        if _depth > 6:
            return
        t = (rec_text or "").strip()
        fb = t.find("{")
        if fb < 0:
            return
        b_d = p_d = k_d = 0
        in_sq = False
        seg_start = fb + 1
        i = fb
        while i < len(t):
            ch = t[i]
            if in_sq:
                if ch == "'":
                    if i + 1 < len(t) and t[i + 1] == "'":
                        i += 2
                        continue
                    in_sq = False
                i += 1
                continue
            if ch == "'":
                in_sq = True
                i += 1
                continue
            if ch == "{":
                b_d += 1
            elif ch == "}":
                b_d -= 1
                if b_d == 0 and p_d == 0 and k_d == 0:
                    cls._bind_alias_seg(t[seg_start:i], aliases, _depth)
                    break
            elif ch == "(":
                p_d += 1
            elif ch == ")":
                if p_d > 0:
                    p_d -= 1
            elif ch == "[":
                k_d += 1
            elif ch == "]":
                if k_d > 0:
                    k_d -= 1
            elif ch == "," and b_d == 1 and p_d == 0 and k_d == 0:
                cls._bind_alias_seg(t[seg_start:i], aliases, _depth)
                seg_start = i + 1
            i += 1

    @classmethod
    def _bind_alias_seg(cls, seg: str, aliases: Dict[str, Tuple[str, str]], _depth: int) -> None:
        m = re.match(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([\s\S]+)$', seg)
        if not m:
            return
        k = m.group(1).lower()
        val = m.group(2).strip()
        src_name, src_kind = cls.classify_source(val, aliases=aliases, _depth=_depth + 1)
        if src_kind in ("DATAVERSE", "MEMORY"):
            aliases[k] = (src_name, src_kind)

    @classmethod
    def collect_aliases_for_pos(cls, masked: str, target_pos: int) -> Dict[str, Tuple[str, str]]:
        """Collect enclosing With(...) and ForAll(... As alias, ...) bindings active at target_pos."""
        aliases: Dict[str, Tuple[str, str]] = {}
        for call in cls.extract_calls(masked, ("With", "ForAll")):
            if call["start"] >= target_pos or call["end"] < target_pos:
                continue
            args = call["args"]
            if call["name_lower"] == "with" and len(args) >= 2:
                b_start, b_end, _ = args[1]
                if b_start <= target_pos <= b_end:
                    cls._collect_with_aliases(args[0][2], aliases)
            elif call["name_lower"] == "forall" and len(args) >= 2:
                b_start, b_end, _ = args[1]
                if b_start <= target_pos <= b_end:
                    m_as = re.search(r'\bAs\s+([A-Za-z_][A-Za-z0-9_]*)\s*$', args[0][2], re.IGNORECASE)
                    if m_as:
                        src_name, src_kind = cls.classify_source(args[0][2], aliases=aliases)
                        aliases[m_as.group(1).lower()] = (src_name, src_kind)
        return aliases


def _strip_ansi(text: str) -> str:
    return re.sub(r'\x1b\[[0-9;]*m', '', text or '')


def _is_fxjson_object(obj: Any) -> bool:
    return isinstance(obj, dict) and any(k in FXJSON_TOP_KEYS for k in obj.keys())


def _looks_like_fxjson(code_text: str) -> bool:
    s = (code_text or "").strip()
    if not s.startswith("{"):
        return False
    try:
        parsed = json.loads(s)
        return _is_fxjson_object(parsed)
    except Exception:
        hits = sum(1 for k in FXJSON_TOP_KEYS if re.search(rf'"{k}"\s*:', s))
        return hits >= 1 and ("pa.yaml" in s or "formulas" in s or "mounts" in s or "patches" in s or "$defs." in s or "@dv." in s)


def _find_json_key_line(lines: List[str], needle: str, fallback: int = 1) -> int:
    if not needle:
        return fallback
    n = str(needle)
    for i, ln in enumerate(lines, start=1):
        if n in ln:
            return i
    return fallback


def run_repair_syntax_check(
    code_text: str,
    file_path: Optional[str] = None,
    doc_type: str = "Auto",
    src_dir: Optional[str] = None,
    dry_run: bool = True,
    timeout_sec: int = 40,
) -> Dict[str, Any]:
    r"""
    Layer 1 deterministic syntax checker & conservative fixer delegating directly to
    C:\Workspace\scripts\Repair-Syntax.ps1 (single source of truth, zero AI cost).
    Always runs against an isolated temp file so live workspace files are never modified.
    """
    t0 = time.time()
    if not os.path.exists(REPAIR_SYNTAX_SCRIPT):
        return {
            "available": False,
            "ok": False,
            "passed": False,
            "type": doc_type,
            "dry_run": dry_run,
            "exit_code": -1,
            "planned_fixes": [],
            "errors": [f"Repair-Syntax.ps1 not found at {REPAIR_SYNTAX_SCRIPT}"],
            "violations": [],
            "repaired_code": None,
            "raw_output": "",
            "duration_sec": 0.0,
        }

    eff_type = (doc_type or "Auto").strip().upper()
    if eff_type not in ("AUTO", "PS", "JSON", "FXJSON"):
        if eff_type in ("POWERSHELL", "PS1", "PSM1", "PSD1"):
            eff_type = "PS"
        elif eff_type == "FXJSON":
            eff_type = "FXJSON"
        elif eff_type in ("JSON", "JSONC"):
            eff_type = "JSON"
        else:
            eff_type = "Auto"

    if eff_type == "AUTO":
        ext = os.path.splitext(file_path or "")[1].lower()
        if ext in (".ps1", ".psm1", ".psd1"):
            eff_type = "PS"
        elif _looks_like_fxjson(code_text):
            eff_type = "FXJSON"
        elif ext == ".json" or (code_text or "").strip().startswith(("{", "[")):
            eff_type = "JSON"
        else:
            eff_type = "PS"

    suffix = ".ps1" if eff_type == "PS" else ".json"
    eff_src_dir = (src_dir or DEFAULT_PA_SRC_DIR).strip()

    with tempfile.TemporaryDirectory(prefix="pv_repair_") as td:
        tmp_path = os.path.join(td, f"snippet{suffix}")
        enc = "utf-8-sig" if suffix == ".ps1" else "utf-8"
        norm_text = code_text.replace("\r\n", "\n").replace("\r", "\n")
        if suffix == ".ps1":
            norm_text = norm_text.replace("\n", "\r\n")
        with open(tmp_path, "w", encoding=enc, newline="") as f:
            f.write(norm_text)

        env = os.environ.copy()
        env["PV_REPAIR_SCRIPT"] = REPAIR_SYNTAX_SCRIPT
        env["PV_REPAIR_TARGET"] = tmp_path
        env["PV_REPAIR_TYPE"] = eff_type
        env["PV_REPAIR_SRCDIR"] = eff_src_dir
        env["PV_REPAIR_DRYRUN"] = "1" if dry_run else "0"

        ps_cmd = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "$ErrorActionPreference = 'Continue'; "
            "$params = @{ Path = $env:PV_REPAIR_TARGET; Type = $env:PV_REPAIR_TYPE; NoBackup = $true }; "
            "if ($env:PV_REPAIR_DRYRUN -eq '1') { $params['DryRun'] = $true }; "
            "if ($env:PV_REPAIR_TYPE -in @('JSON','FXJSON') -and $env:PV_REPAIR_SRCDIR -and (Test-Path -LiteralPath $env:PV_REPAIR_SRCDIR)) { "
            "$params['SrcDir'] = $env:PV_REPAIR_SRCDIR }; "
            "& $env:PV_REPAIR_SCRIPT @params; "
            "exit $LASTEXITCODE"
        )

        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=timeout_sec,
            )
            raw_out = _strip_ansi((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()
            exit_code = int(proc.returncode)
        except Exception as exc:
            return {
                "available": True,
                "ok": False,
                "passed": False,
                "type": eff_type,
                "dry_run": dry_run,
                "exit_code": -2,
                "planned_fixes": [],
                "errors": [f"Repair-Syntax execution failed: {exc}"],
                "violations": [{
                    "rule_name": "REPAIR_SYNTAX_EXEC_ERROR",
                    "severity": "Error",
                    "line": 1,
                    "column": 1,
                    "message": f"Repair-Syntax.ps1 execution error: {exc}",
                    "suggested_corrections": [],
                }],
                "repaired_code": None,
                "raw_output": str(exc),
                "duration_sec": round(time.time() - t0, 3),
            }

        planned_fixes: List[str] = []
        errors: List[str] = []
        violations: List[Dict[str, Any]] = []

        for raw_ln in raw_out.splitlines():
            s = raw_ln.strip()
            if not s:
                continue
            if s.startswith("[FIX]"):
                msg = s[len("[FIX]"):].strip()
                planned_fixes.append(msg)
                if not (eff_type == "PS" and msg.lower().startswith("added utf-8 bom")):
                    m_line = re.search(r'line\s+(\d+)', msg, re.IGNORECASE)
                    m_col = re.search(r'col\s+(\d+)', msg, re.IGNORECASE)
                    violations.append({
                        "rule_name": "REPAIR_AUTO_FIX_AVAILABLE",
                        "severity": "Warning",
                        "line": int(m_line.group(1)) if m_line else 1,
                        "column": int(m_col.group(1)) if m_col else 1,
                        "message": f"Auto-fixable syntax issue: {msg}",
                        "suggested_corrections": ["Click 'Repair' to apply deterministic fix"],
                    })
                continue

            if s.startswith("- "):
                detail = s[2:].strip()
                errors.append(detail)
                m_tag = re.match(r'^\[([A-Z0-9\-_]+)\]\s*(.*)$', detail)
                m_ps = re.match(r'^Line\s+(\d+),\s*Col\s+(\d+)\s*\[([^\]]+)\]:\s*(.*)$', detail, re.IGNORECASE)
                if m_tag:
                    tag = m_tag.group(1).replace("-", "_")
                    msg = m_tag.group(2).strip()
                    m_line = re.search(r'(?:line|Line)\s+(\d+)', msg)
                    violations.append({
                        "rule_name": f"REPAIR_{tag}",
                        "severity": "Error",
                        "line": int(m_line.group(1)) if m_line else 1,
                        "column": 1,
                        "message": msg,
                        "suggested_corrections": [],
                    })
                elif m_ps:
                    violations.append({
                        "rule_name": f"PS_{m_ps.group(3)}",
                        "severity": "ParseError",
                        "line": int(m_ps.group(1)),
                        "column": int(m_ps.group(2)),
                        "message": m_ps.group(4).strip(),
                        "suggested_corrections": [],
                    })
                else:
                    violations.append({
                        "rule_name": "REPAIR_SYNTAX_ERROR",
                        "severity": "Error",
                        "line": 1,
                        "column": 1,
                        "message": detail,
                        "suggested_corrections": [],
                    })

        repaired_code = None
        if not dry_run and os.path.exists(tmp_path):
            try:
                with open(tmp_path, "r", encoding="utf-8-sig", errors="replace") as f_rep:
                    repaired_code = f_rep.read()
            except Exception:
                repaired_code = None

        has_real_fixes = any(not (eff_type == "PS" and fx.lower().startswith("added utf-8 bom")) for fx in planned_fixes)
        passed = (exit_code == 0 and len(errors) == 0 and not (dry_run and has_real_fixes))

        return {
            "available": True,
            "ok": exit_code == 0 and len(errors) == 0,
            "passed": passed,
            "type": eff_type,
            "dry_run": dry_run,
            "exit_code": exit_code,
            "planned_fixes": planned_fixes,
            "errors": errors,
            "violations": violations,
            "repaired_code": repaired_code,
            "raw_output": raw_out,
            "duration_sec": round(time.time() - t0, 3),
        }


def _collect_fxjson_referenced_files(spec: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """Returns (existing_like_files, new_screen_files) referenced by an FXJSON spec."""
    existing_files: List[str] = []
    new_screens: List[str] = []
    seen = set()

    def _add(fname: Any, is_new: bool = False):
        if not isinstance(fname, str):
            return
        fn = fname.strip()
        if not fn:
            return
        low = fn.lower()
        if is_new:
            if low not in {x.lower() for x in new_screens}:
                new_screens.append(fn)
        else:
            if low not in seen:
                seen.add(low)
                existing_files.append(fn)

    for sec in ("protect", "remove", "mounts", "patches", "budgets"):
        arr = spec.get(sec)
        if isinstance(arr, list):
            for it in arr:
                if isinstance(it, dict):
                    _add(it.get("file"))
    if isinstance(spec.get("screens"), list):
        for it in spec["screens"]:
            if isinstance(it, dict):
                _add(it.get("file"), is_new=True)
    if isinstance(spec.get("formulas"), list) and spec["formulas"]:
        _add("App.pa.yaml")
    return existing_files, new_screens


def run_fxjson_sandbox_deep_check(
    spec_text: str,
    src_dir: Optional[str] = None,
    verify_2x: bool = True,
    timeout_sec: int = 120,
) -> Dict[str, Any]:
    """
    Purely local isolated sandbox Deep Check for FXJSON specs (NO validate_canvas_mcp.py).
    Copies only referenced .pa.yaml files (+ App.pa.yaml / _EditorState.pa.yaml if present)
    into a temporary directory, runs Invoke-FxJson.ps1 then Test-CanvasFullFlight.ps1
    with -SkipPack -SkipRoundtrip -OnlyFiles, cleans up the sandbox, and returns structured results.
    """
    t0 = time.time()
    eff_src = (src_dir or DEFAULT_PA_SRC_DIR).strip()

    try:
        spec = json.loads(spec_text)
    except Exception as exc:
        return {
            "success": True,
            "passed": False,
            "summary": f"Invalid JSON: {exc}",
            "sandbox_files": [],
            "duration_sec": round(time.time() - t0, 3),
            "steps": [{
                "name": "JSON Parse",
                "passed": False,
                "exit_code": 1,
                "duration_sec": round(time.time() - t0, 3),
                "output": str(exc),
            }],
        }

    if not _is_fxjson_object(spec):
        return {
            "success": True,
            "passed": False,
            "summary": "JSON does not contain FXJSON top-level keys (defs/mounts/patches/formulas/screens/remove/protect/budgets).",
            "sandbox_files": [],
            "duration_sec": round(time.time() - t0, 3),
            "steps": [],
        }

    if not os.path.isdir(eff_src):
        return {
            "success": False,
            "passed": False,
            "summary": f"Power Apps SrcDir not found: {eff_src}",
            "sandbox_files": [],
            "duration_sec": round(time.time() - t0, 3),
            "steps": [],
        }

    if not os.path.exists(INVOKE_FXJSON_SCRIPT):
        return {
            "success": False,
            "passed": False,
            "summary": f"Invoke-FxJson.ps1 not found at {INVOKE_FXJSON_SCRIPT}",
            "sandbox_files": [],
            "duration_sec": round(time.time() - t0, 3),
            "steps": [],
        }

    existing_refs, new_screens = _collect_fxjson_referenced_files(spec)
    steps: List[Dict[str, Any]] = []
    copied_files: List[str] = []
    only_files: List[str] = []

    with tempfile.TemporaryDirectory(prefix="pv_fxjson_sbx_") as td:
        sbx_app = os.path.join(td, "App")
        sbx_src_root = os.path.join(sbx_app, "src")
        sbx_src = os.path.join(sbx_src_root, "Src")
        os.makedirs(sbx_src, exist_ok=True)
        spec_path = os.path.join(td, "spec.json")
        with open(spec_path, "w", encoding="utf-8", newline="") as f_spec:
            f_spec.write(spec_text)

        live_map: Dict[str, str] = {}
        for root, dirs, files in os.walk(eff_src):
            dirs[:] = [d for d in dirs if d.lower() != "backups"]
            for fn in files:
                if fn.lower().endswith(".pa.yaml"):
                    live_map[fn.lower()] = os.path.join(root, fn)

        to_copy = list(existing_refs)
        for always_fn in ("App.pa.yaml", "_EditorState.pa.yaml"):
            if always_fn.lower() not in {x.lower() for x in to_copy} and always_fn.lower() in live_map:
                to_copy.append(always_fn)

        missing_refs: List[str] = []
        for fn in to_copy:
            src_fp = live_map.get(fn.lower())
            if not src_fp:
                missing_refs.append(fn)
                continue
            rel = os.path.relpath(src_fp, eff_src)
            dst_fp = os.path.join(sbx_src, rel)
            os.makedirs(os.path.dirname(dst_fp), exist_ok=True)
            shutil.copy2(src_fp, dst_fp)
            copied_files.append(rel)
            if fn.lower() != "_editorstate.pa.yaml":
                only_files.append(os.path.basename(rel))

        for nsf in new_screens:
            only_files.append(os.path.basename(nsf))

        if missing_refs:
            steps.append({
                "name": "Sandbox Copy",
                "passed": False,
                "exit_code": 1,
                "duration_sec": round(time.time() - t0, 3),
                "output": f"Referenced file(s) not found in SrcDir ({eff_src}): {', '.join(missing_refs)}",
            })
            return {
                "success": True,
                "passed": False,
                "summary": f"Missing referenced file(s): {', '.join(missing_refs)}",
                "sandbox_files": copied_files,
                "duration_sec": round(time.time() - t0, 3),
                "steps": steps,
            }

        # Step 1: Invoke-FxJson.ps1 inside sandbox
        t_s1 = time.time()
        env = os.environ.copy()
        env["PV_FX_SCRIPT"] = INVOKE_FXJSON_SCRIPT
        env["PV_FX_SPEC"] = spec_path
        env["PV_FX_SRCDIR"] = sbx_src
        env["PV_FX_VERIFY2X"] = "1" if verify_2x else "0"
        ps_invoke = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "$ErrorActionPreference = 'Continue'; "
            "$p = @{ SpecPath = $env:PV_FX_SPEC; SrcDir = $env:PV_FX_SRCDIR }; "
            "if ($env:PV_FX_VERIFY2X -eq '1') { $p['Verify2x'] = $true }; "
            "try { & $env:PV_FX_SCRIPT @p; $c = if ($null -eq $LASTEXITCODE) { 0 } else { $LASTEXITCODE }; exit $c } "
            "catch { Write-Output ('[EXCEPTION] ' + $_.Exception.Message); exit 1 }"
        )
        try:
            proc1 = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_invoke],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=timeout_sec,
            )
            out1 = _strip_ansi((proc1.stdout or "") + ("\n" + proc1.stderr if proc1.stderr else "")).strip()
            s1_ok = (proc1.returncode == 0 and "[EXCEPTION]" not in out1)
            steps.append({
                "name": f"Invoke-FxJson.ps1 (Sandbox{' + Verify2x' if verify_2x else ''})",
                "passed": s1_ok,
                "exit_code": int(proc1.returncode),
                "duration_sec": round(time.time() - t_s1, 3),
                "output": out1[-12000:] if len(out1) > 12000 else out1,
            })
        except Exception as exc:
            s1_ok = False
            steps.append({
                "name": "Invoke-FxJson.ps1 (Sandbox)",
                "passed": False,
                "exit_code": -2,
                "duration_sec": round(time.time() - t_s1, 3),
                "output": str(exc),
            })

        # Step 2: Test-CanvasFullFlight.ps1 -SkipPack -SkipRoundtrip -OnlyFiles ...
        if s1_ok and os.path.exists(FULLFLIGHT_SCRIPT):
            t_s2 = time.time()
            present_only = []
            for bn in dict.fromkeys(only_files):
                if any(os.path.basename(cf).lower() == bn.lower() for cf in copied_files) or any(
                    os.path.exists(os.path.join(r, bn)) for r, _, _ in os.walk(sbx_src)
                ):
                    present_only.append(bn)

            env2 = os.environ.copy()
            env2["PV_FF_SCRIPT"] = FULLFLIGHT_SCRIPT
            env2["PV_FF_APPDIR"] = sbx_app
            env2["PV_FF_SRCDIR"] = sbx_src
            env2["PV_FF_ONLY"] = json.dumps(present_only)
            ps_ff = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "$ErrorActionPreference = 'Continue'; "
                "$only = @(ConvertFrom-Json $env:PV_FF_ONLY); "
                "$p = @{ AppDir = $env:PV_FF_APPDIR; SrcDir = $env:PV_FF_SRCDIR; SkipPack = $true; SkipRoundtrip = $true }; "
                "if ($only.Count -gt 0) { $p['OnlyFiles'] = $only }; "
                "try { & $env:PV_FF_SCRIPT @p; $c = if ($null -eq $LASTEXITCODE) { 0 } else { $LASTEXITCODE }; exit $c } "
                "catch { Write-Output ('[EXCEPTION] ' + $_.Exception.Message); exit 1 }"
            )
            try:
                proc2 = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_ff],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env2,
                    timeout=timeout_sec,
                )
                out2 = _strip_ansi((proc2.stdout or "") + ("\n" + proc2.stderr if proc2.stderr else "")).strip()
                s2_ok = (proc2.returncode == 0 and "[EXCEPTION]" not in out2)
                steps.append({
                    "name": "Test-CanvasFullFlight.ps1 (-SkipPack -SkipRoundtrip)",
                    "passed": s2_ok,
                    "exit_code": int(proc2.returncode),
                    "duration_sec": round(time.time() - t_s2, 3),
                    "output": out2[-12000:] if len(out2) > 12000 else out2,
                })
            except Exception as exc:
                steps.append({
                    "name": "Test-CanvasFullFlight.ps1 (-SkipPack -SkipRoundtrip)",
                    "passed": False,
                    "exit_code": -2,
                    "duration_sec": round(time.time() - t_s2, 3),
                    "output": str(exc),
                })

    overall_passed = all(st["passed"] for st in steps) and len(steps) > 0
    dur = round(time.time() - t0, 3)
    if overall_passed:
        summary = f"Sandbox Deep Check PASSED ({len(steps)} steps, {len(copied_files)} file(s), {dur}s). Live Src was untouched."
    else:
        failed_names = [st["name"] for st in steps if not st["passed"]]
        summary = f"Sandbox Deep Check FAILED at: {', '.join(failed_names)} ({dur}s). Live Src was untouched."

    return {
        "success": True,
        "passed": overall_passed,
        "summary": summary,
        "sandbox_files": copied_files,
        "duration_sec": dur,
        "steps": steps,
    }


class FxJsonStaticAnalyzer:
    """
    Layer 2 static analyzer for VertexStudio FXJSON specifications (.json) grounded in
    system_prompt.txt (@FXJSON_SPEC), GATE-*, PA2108/PA2109, and Microsoft Power Apps Best Practices.
    Zero AI / Vertex calls; strictly deterministic.
    """

    CLASSIC_NO_ACCLBL = {"btn", "mcbtn", "chk", "classic/button", "classic/checkbox"}
    MODERN_SHORTHANDS = {"mbtn", "mtxt", "minput", "mdrp", "mcmb", "mdte", "mchk", "mtab"}
    FORBIDDEN_MODERN_STYLE = {
        "color", "fill", "bordercolor", "borderthickness",
        "radiustopleft", "radiustopright", "radiusbottomleft", "radiusbottomright",
        "hoverfill", "hovercolor", "pressedfill", "pressedcolor",
    }
    LITERAL_TEXT_PROPS = {"text", "tooltip", "hinttext", "placeholder", "accessiblelabel", "label"}
    MANUAL_BANNED_PROPS = {"fillportions", "alignincontainer", "layoutminwidth", "layoutminheight"}
    FORMULA_NODE_KEYS = {"onSelect", "onChange", "onClear", "items", "vis", "dm", "def", "html", "headHtml", "onBackdrop", "active", "onExtra", "clearDm"}

    @classmethod
    def _is_plain_unquoted_text(cls, val: Any) -> bool:
        if not isinstance(val, str):
            return False
        s = val.strip()
        if not s:
            return False
        if s.startswith(("=", '"', '$"', "'", "$defs.", "@")):
            return False
        if s.lower() in ("true", "false", "blank()"):
            return False
        if re.search(r'[()&+<>]|\.[A-Za-z_]|^(?:nf|fn|loc|gbl|scp|col|var|gal|txt|lbl|btn|drp|cmb|dte|chk|Self|Parent|ThisItem|ThisRecord)\b', s):
            return False
        if re.search(r'\s', s) or re.search(r'[áéíóöőúüűÁÉÍÓÖŐÚÜŰ]', s):
            return True
        return False

    @classmethod
    def _check_powerfx(cls, fx: str, ctx_label: str, line_no: int, out: List[Dict[str, Any]], in_gallery: bool = False, is_onstart: bool = False, is_onvisible: bool = False, is_formula_def: bool = False):
        if not isinstance(fx, str) or not fx.strip():
            return
        if "\t" in fx:
            out.append({"rule_name": "GATE_1a_TabCharacter", "severity": "Error", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Tab character detected in Power Fx expression.", "suggested_corrections": ["Replace tabs with spaces"]})
        if re.search(r'<\s*(?:script|style)\b', fx, re.IGNORECASE):
            out.append({"rule_name": "GATE_1b_ScriptStyleTag", "severity": "Error", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Forbidden <script> or <style> tag in Power Fx / HTML.", "suggested_corrections": ["Remove <script>/<style> and use inline styles"]})
        if re.search(r';\s*;', fx):
            out.append({"rule_name": "GATE_1f_DoubleSemicolon", "severity": "Error", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Double semicolon ';;' detected.", "suggested_corrections": ["Remove redundant ';'"]})
        m_de = re.search(r'\b(DropShadow|AlignInContainer|LayoutDirection|LayoutAlignItems|DisplayMode|NotificationType|FontWeight|Overflow)\.\1\.', fx)
        if m_de:
            out.append({"rule_name": "GATE_1i_DoubleEnumPrefix", "severity": "Error", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Malformed double enum prefix '{m_de.group(0)}'.", "suggested_corrections": [f"Use '{m_de.group(1)}.' once"]})

        if re.search(r'\bmc_[a-z0-9_]*id\s*(?:=|<>)\s*Blank\s*\(\s*\)', fx, re.IGNORECASE):
            out.append({"rule_name": "GATE_FX_GUIDBLANK", "severity": "Error", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Comparing Dataverse GUID column (mc_*Id) to Blank() fails or breaks delegation.", "suggested_corrections": ["Use a System View or server-side Yes/No flag column instead"]})

        masked = _PowerFxSpanParser.mask(fx)

        if re.search(r'\bFilter\s*\([^,;]+,\s*(?:true|false)\s*\)', masked, re.IGNORECASE):
            out.append({"rule_name": "GATE_FX_LITERALPRED", "severity": "Error", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Literal boolean predicate Filter(DS, true/false) is banned.", "suggested_corrections": ["Use CountIf(DS, true) for counts or reference the data source directly"],
                        "rule_origin": "STATIC_PY"})

        if re.search(r'\bText\s*\([^;,"]+,\s*"[^"]*(?:#,##0|0\.0|0\.#)[^"]*[A-Za-zÁÉÍÓÖŐÚÜŰáéíóöőúüű]{2,}', fx):
            out.append({"rule_name": "GATE_FX_TEXTFMT", "severity": "Warning", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Text() numeric format string contains letter units; append units outside the format mask.", "suggested_corrections": ['Text(val, "#,##0") & " unit"'],
                        "rule_origin": "STATIC_PY"})

        if re.search(r'\bText\s*\([^;]+,\s*"(?:#,##0|0)\.##"\s*\)', fx) and not re.search(r'\bMod\s*\([^)]+,\s*1\s*\)\s*=', masked, re.IGNORECASE):
            out.append({"rule_name": "GATE_5c_UnguardedDecimalText", "severity": "Warning", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Text(x, '#,##0.##') without Mod(..., 1) = guard leaves trailing decimal separator in Hungarian locale.", "suggested_corrections": ['If(Mod(x, 1) = 0, Text(x, "#,##0"), Text(x, "#,##0.##"))'],
                        "rule_origin": "STATIC_PY"})

        if is_onstart and re.search(r'\bNavigate\s*\(', masked, re.IGNORECASE):
            out.append({"rule_name": "GATE_5e_NavigateInOnStart", "severity": "Error", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Navigate() is forbidden inside App.OnStart.", "suggested_corrections": ["Use App.StartScreen instead of Navigate() in OnStart"],
                        "rule_origin": "STATIC_PY"})

        dv_calls = _PowerFxSpanParser.extract_calls(masked, ("Search", "Filter", "LookUp", "CountIf", "ForAll", "Remove", "RemoveIf", "StartsWith"))
        forall_spans = [(c["start"], c["end"]) for c in dv_calls if c["name_lower"] == "forall"]
        mem_query_spans: List[Tuple[int, int]] = []

        # Collect memory-table Filter/LookUp/CountIf spans for StartsWith context filtering
        for c in dv_calls:
            if c["name_lower"] in ("filter", "lookup", "countif") and c["args"]:
                aliases = _PowerFxSpanParser.collect_aliases_for_pos(masked, c["start"])
                src_tbl, src_kind = _PowerFxSpanParser.classify_source(c["args"][0][2], aliases=aliases)
                if src_kind == "MEMORY":
                    mem_query_spans.append((c["start"], c["end"]))

        # GATE-5f: Search() on Dataverse
        for c in dv_calls:
            if c["name_lower"] == "search" and c["args"]:
                aliases = _PowerFxSpanParser.collect_aliases_for_pos(masked, c["start"])
                src_tbl, src_kind = _PowerFxSpanParser.classify_source(c["args"][0][2], aliases=aliases)
                if src_kind == "DATAVERSE":
                    out.append({"rule_name": "GATE_5f_DataverseSearch", "severity": "Error", "line": line_no, "column": 1,
                                "message": f"[{ctx_label}] Search() on Dataverse table '{src_tbl}' is non-delegable/banned by GATE-5f.",
                                "suggested_corrections": ["Replace Search() with delegable StartsWith() inside Filter()"],
                                "source_table": src_tbl, "source_kind": src_kind, "rule_origin": "STATIC_PY"})
                elif src_kind == "UNKNOWN":
                    out.append({"rule_name": "GATE_5f_DataverseSearch", "severity": "Information", "line": line_no, "column": 1,
                                "message": f"[{ctx_label}] Search() on unclassified source '{src_tbl}' (if Dataverse, replace with StartsWith()).",
                                "suggested_corrections": ["Verify whether source is a remote Dataverse table"],
                                "source_table": src_tbl, "source_kind": src_kind, "rule_origin": "STATIC_PY"})

        # GATE-5g: Blank()/IsBlank() inside balanced Filter/LookUp/CountIf predicate spans (Dataverse-only!)
        reported_5g = set()
        for c in dv_calls:
            if c["name_lower"] not in ("filter", "lookup", "countif") or len(c["args"]) < 2:
                continue
            aliases = _PowerFxSpanParser.collect_aliases_for_pos(masked, c["start"])
            src_tbl, src_kind = _PowerFxSpanParser.classify_source(c["args"][0][2], aliases=aliases)
            if src_kind == "MEMORY":
                continue
            pred_text = " , ".join(a[2] for a in c["args"][1:])
            has_blank_cmp = bool(
                re.search(r'\b(?:scp|loc|gbl)[A-Za-z0-9_]*\s*(?:=|<>)\s*Blank\s*\(\s*\)', pred_text, re.IGNORECASE)
                or re.search(r'\bIsBlank\s*\(\s*(?:loc|scp|gbl|mc_)[A-Za-z0-9_]*', pred_text, re.IGNORECASE)
            )
            if has_blank_cmp:
                dedup_key = (c["name_lower"], src_tbl.lower(), src_kind)
                if dedup_key in reported_5g:
                    continue
                reported_5g.add(dedup_key)
                if src_kind == "DATAVERSE":
                    out.append({"rule_name": "GATE_5g_BlankInDataverseQuery", "severity": "Error", "line": line_no, "column": 1,
                                "message": f"[{ctx_label}] Blank()/IsBlank() comparison on variable or mc_* column inside {c['name']}({src_tbl}, ...) (GATE-5g delegation hazard).",
                                "suggested_corrections": ["Evaluate IsBlank() outside Filter/LookUp via With() or If()"],
                                "source_table": src_tbl, "source_kind": src_kind, "rule_origin": "STATIC_PY"})
                else:
                    out.append({"rule_name": "GATE_5g_BlankInDataverseQuery", "severity": "Information", "line": line_no, "column": 1,
                                "message": f"[{ctx_label}] Blank()/IsBlank() inside {c['name']}({src_tbl}, ...) on unclassified source (verify if Dataverse table).",
                                "suggested_corrections": ["If Dataverse, evaluate IsBlank() outside Filter/LookUp via With() or If()"],
                                "source_table": src_tbl, "source_kind": src_kind, "rule_origin": "STATIC_PY"})

        # GATE-5h: StartsWith 1st arg (skip inside MEMORY queries)
        for c in dv_calls:
            if c["name_lower"] != "startswith" or not c["args"]:
                continue
            in_mem = any(ms <= c["start"] <= me for ms, me in mem_query_spans)
            if in_mem:
                continue
            first_arg = c["args"][0][2].strip()
            if not re.match(r'^(?:[A-Za-z0-9_]+\.)?mc_[A-Za-z0-9_]+(?:\.mc_[A-Za-z0-9_]+)?$', first_arg):
                out.append({"rule_name": "GATE_5h_StartsWithFirstArg", "severity": "Warning", "line": line_no, "column": 1,
                            "message": f"[{ctx_label}] StartsWith() 1st arg '{first_arg}' should be a Dataverse column (mc_*, mc_*Id.mc_*, or alias.mc_*).",
                            "suggested_corrections": ["Pass a direct mc_* column as the first argument to StartsWith()"],
                            "rule_origin": "STATIC_PY"})

        # PA_Perf_ForAllPatchNPlusOne (balanced span)
        reported_fa_patch = False
        for c in dv_calls:
            if c["name_lower"] in ("remove", "removeif") and c["args"]:
                # PA_Logic_HardDelete (Dataverse-only!)
                aliases = _PowerFxSpanParser.collect_aliases_for_pos(masked, c["start"])
                src_tbl, src_kind = _PowerFxSpanParser.classify_source(c["args"][0][2], aliases=aliases)
                if src_kind == "DATAVERSE":
                    out.append({"rule_name": "PA_Logic_HardDelete", "severity": "Error", "line": line_no, "column": 1,
                                "message": f"[{ctx_label}] Physical {c['name']}() on Dataverse table '{src_tbl}' is banned (GATE-DV).",
                                "suggested_corrections": ["Use soft-delete Patch(Table, Record, {statecode: ... / IsActive: false})"],
                                "source_table": src_tbl, "source_kind": src_kind, "rule_origin": "STATIC_PY"})
                elif src_kind == "UNKNOWN":
                    out.append({"rule_name": "PA_Logic_HardDelete", "severity": "Information", "line": line_no, "column": 1,
                                "message": f"[{ctx_label}] Physical {c['name']}() on unclassified source '{src_tbl}' (banned if Dataverse table).",
                                "suggested_corrections": ["Verify source is a local collection, or replace with soft-delete Patch()"],
                                "source_table": src_tbl, "source_kind": src_kind, "rule_origin": "STATIC_PY"})
            if not reported_fa_patch and c["name_lower"] == "forall" and len(c["args"]) >= 2:
                body_text = c["args"][1][2]
                if re.search(r'\b(?:Patch|Remove|RemoveIf|SubmitForm)\s*\(', body_text, re.IGNORECASE):
                    reported_fa_patch = True
                    out.append({"rule_name": "PA_Perf_ForAllPatchNPlusOne", "severity": "Error", "line": line_no, "column": 1,
                                "message": f"[{ctx_label}] Patch/Remove inside ForAll() causes N+1 sequential calls.",
                                "suggested_corrections": ["Use batch Patch(DataSource, ForAll(...))"],
                                "rule_origin": "STATIC_PY"})

        # PA_Perf_ForAllLookUp (only flag when inner LookUp queries DATAVERSE or UNKNOWN)
        reported_fa_lu = set()
        for c in dv_calls:
            if c["name_lower"] != "lookup" or not c["args"]:
                continue
            if not any(fs < c["start"] < fe for fs, fe in forall_spans):
                continue
            aliases = _PowerFxSpanParser.collect_aliases_for_pos(masked, c["start"])
            src_tbl, src_kind = _PowerFxSpanParser.classify_source(c["args"][0][2], aliases=aliases)
            if src_kind == "MEMORY":
                continue
            dedup_key = (src_tbl.lower(), src_kind)
            if dedup_key in reported_fa_lu:
                continue
            reported_fa_lu.add(dedup_key)
            if src_kind == "DATAVERSE":
                out.append({"rule_name": "PA_Perf_ForAllLookUp", "severity": "Warning", "line": line_no, "column": 1,
                            "message": f"[{ctx_label}] LookUp({src_tbl}, ...) inside ForAll() may trigger N+1 server queries.",
                            "suggested_corrections": ["Pre-fetch lookup table with Concurrent()/ClearCollect or App.Formulas"],
                            "source_table": src_tbl, "source_kind": src_kind, "rule_origin": "STATIC_PY"})
            else:
                out.append({"rule_name": "PA_Perf_ForAllLookUp", "severity": "Information", "line": line_no, "column": 1,
                            "message": f"[{ctx_label}] LookUp({src_tbl}, ...) inside ForAll() targets unclassified source (verify if remote Dataverse table).",
                            "suggested_corrections": ["If Dataverse, pre-fetch into a local memory variable before ForAll()"],
                            "source_table": src_tbl, "source_kind": src_kind, "rule_origin": "STATIC_PY"})

        if in_gallery and re.search(r'\b(?:LookUp|Filter|Refresh)\s*\(', masked, re.IGNORECASE) and not is_formula_def:
            out.append({"rule_name": "PA_Perf_GalleryTemplateLookup", "severity": "Error", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] LookUp/Filter/Refresh inside Gallery template causes per-row N+1 latency.", "suggested_corrections": ["Use AddColumns/pre-loaded collection/Dataverse lookup column"],
                        "rule_origin": "STATIC_PY"})
        if is_onvisible and re.search(r'\bRefresh\s*\(', masked, re.IGNORECASE):
            out.append({"rule_name": "PA_Perf_RefreshAbuse", "severity": "Warning", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Refresh() inside OnVisible forces full data source sync on every navigation.", "suggested_corrections": ["Update local collections from Patch return values instead"],
                        "rule_origin": "STATIC_PY"})
        if re.search(r'\bPatch\s*\(', masked, re.IGNORECASE) and not re.search(r'\b(?:IfError|IsBlankOrError|Errors)\s*\(', masked, re.IGNORECASE):
            out.append({"rule_name": "PA_Logic_PatchWithoutIfError", "severity": "Warning", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Patch() called without IfError()/Errors() handling.", "suggested_corrections": ["Wrap Patch() inside IfError(..., Notify(..., NotificationType.Error))"],
                        "rule_origin": "STATIC_PY"})
        if re.search(r'\bCountRows\s*\(\s*(?:@dv\.|\'[A-ZÁÉÍÓÖŐÚÜŰ])', fx):
            out.append({"rule_name": "GATE_DV_CountRowsSuggestion", "severity": "Information", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Consider CountIf(DS, true) instead of CountRows(DS) for Dataverse server-side counts.", "suggested_corrections": ["Replace CountRows(DS) with CountIf(DS, true)"]})
        if re.search(r'https?://[a-zA-Z0-9\-\.]+\.(?:sharepoint\.com|crm\d*\.dynamics\.com|azurewebsites\.net)', fx, re.IGNORECASE):
            out.append({"rule_name": "PA_Maintainability_HardcodedUrl", "severity": "Information", "line": line_no, "column": 1,
                        "message": f"[{ctx_label}] Hardcoded environment URL detected; use Environment Variables for ALM portability.", "suggested_corrections": ["Move URL to Dataverse Environment Variable or App.Formulas"]})

    @classmethod
    def _check_tx_obj(cls, tx_obj: Dict[str, Any], ctx_label: str, line_no: int, out: List[Dict[str, Any]]):
        steps = tx_obj.get("steps")
        if not isinstance(steps, list):
            return
        for idx, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            do_expr = str(step.get("do") or "")
            if re.search(r'^\s*Patch\s*\(', do_expr, re.IGNORECASE):
                out.append({"rule_name": "FXJSON_TX_BarePatch", "severity": "Error", "line": line_no, "column": 1,
                            "message": f"[{ctx_label}.steps[{idx}].do] Bare Patch() does not return Boolean; wrap as !IsBlank(Patch(...).<pk>).",
                            "suggested_corrections": ["!IsBlank(Patch(...).mc_id)"]})
            cls._check_powerfx(do_expr, f"{ctx_label}.steps[{idx}].do", line_no, out)
            rbs = step.get("rollback")
            if isinstance(rbs, list):
                for r_idx, rb in enumerate(rbs):
                    rb_s = str(rb or "")
                    if re.search(r'^\s*Patch\s*\(', rb_s, re.IGNORECASE):
                        out.append({"rule_name": "FXJSON_TX_BarePatch", "severity": "Error", "line": line_no, "column": 1,
                                    "message": f"[{ctx_label}.steps[{idx}].rollback[{r_idx}]] Bare Patch() inside rollback must return Boolean.",
                                    "suggested_corrections": ["!IsBlank(Patch(...).mc_id)"]})
                    cls._check_powerfx(rb_s, f"{ctx_label}.steps[{idx}].rollback[{r_idx}]", line_no, out)

    @classmethod
    def _check_node(cls, node: Any, lines: List[str], seen_names: Dict[str, str], out: List[Dict[str, Any]],
                    parent_kind: str = "", in_gallery: bool = False, in_modal_body: bool = False, file_label: str = ""):
        if not isinstance(node, dict):
            return
        k_raw = str(node.get("k") or "").strip()
        k = k_raw.lower()
        name = str(node.get("n") or "").strip()
        ln = _find_json_key_line(lines, f'"{name}"', 1) if name else 1
        ctx = f"{file_label}:{name or k_raw or 'node'}"

        if not k_raw:
            out.append({"rule_name": "FXJSON_MissingNodeKind", "severity": "Error", "line": ln, "column": 1,
                        "message": f"[{ctx}] Node is missing required 'k' (control kind/shorthand).", "suggested_corrections": []})
        if name:
            if name in seen_names:
                out.append({"rule_name": "GATE_DUPCTRL", "severity": "Error", "line": ln, "column": 1,
                            "message": f"[{ctx}] Duplicate control name '{name}' (already defined in {seen_names[name]}).",
                            "suggested_corrections": ["Ensure globally unique control names with screen suffix"]})
            else:
                seen_names[name] = file_label or "spec"

        p_dict = node.get("p") if isinstance(node.get("p"), dict) else {}
        l_dict = node.get("l") if isinstance(node.get("l"), dict) else {}

        base_k = k.split("@")[0]
        if base_k in cls.CLASSIC_NO_ACCLBL:
            if "acc" in node or any(pk.lower() == "accessiblelabel" for pk in p_dict) or any(lk.lower() == "accessiblelabel" for lk in l_dict):
                out.append({"rule_name": "PA2108_ForbiddenAccessibleLabel", "severity": "Error", "line": ln, "column": 1,
                            "message": f"[{ctx}] Control kind '{k_raw}' forbids AccessibleLabel (PA2108).",
                            "suggested_corrections": ["Remove AccessibleLabel / 'acc' property"]})

        if base_k in cls.MODERN_SHORTHANDS:
            for pk in list(p_dict.keys()) + list(l_dict.keys()):
                if pk.lower() in cls.FORBIDDEN_MODERN_STYLE:
                    out.append({"rule_name": "PA2108_ForbiddenModernStyleProperty", "severity": "Error", "line": ln, "column": 1,
                                "message": f"[{ctx}] Modern control '{k_raw}' forbids classic styling property '{pk}' (PA2108).",
                                "suggested_corrections": ["Use BasePaletteColor or Appearance/FontWeight instead"]})
            if base_k in ("mdrp", "mdte") and ("tip" in node or any(pk.lower() == "tooltip" for pk in list(p_dict.keys()) + list(l_dict.keys()))):
                out.append({"rule_name": "PA2108_ForbiddenModernTooltip", "severity": "Error", "line": ln, "column": 1,
                            "message": f"[{ctx}] Control '{k_raw}' forbids Tooltip (PA2108).", "suggested_corrections": ["Remove Tooltip / 'tip'"]})
            if base_k == "mtab":
                for pk in list(p_dict.keys()) + list(l_dict.keys()):
                    if pk.lower() in ("underline", "tablistalignment"):
                        out.append({"rule_name": "PA2108_ForbiddenTabListProp", "severity": "Error", "line": ln, "column": 1,
                                    "message": f"[{ctx}] ModernTabList forbids '{pk}' (PA2108).", "suggested_corrections": [f"Remove '{pk}'"]})

        if base_k in ("mcinput", "clrdrp") and ("vis" in node or (base_k == "clrdrp" and "fp" in node) or p_dict):
            out.append({"rule_name": "FXJSON_UnsupportedShorthandKey", "severity": "Error", "line": ln, "column": 1,
                        "message": f"[{ctx}] Shorthand '{k_raw}' forbids 'vis'/'fp'/custom 'p' (wrap in 'fbox' or use 'txt'/'drp').",
                        "suggested_corrections": ["Wrap in 'fbox' or switch to primitive shorthand"]})
        if base_k == "dispatch" and (p_dict or l_dict):
            out.append({"rule_name": "FXJSON_UnsupportedShorthandKey", "severity": "Error", "line": ln, "column": 1,
                        "message": f"[{ctx}] Shorthand 'dispatch' only allows 'onSelect'; custom 'p'/'l' throws.",
                        "suggested_corrections": ["Remove custom 'p'/'l' from dispatch"]})

        if parent_kind in ("man", "con"):
            for pk in p_dict.keys():
                if pk.lower() in cls.MANUAL_BANNED_PROPS:
                    out.append({"rule_name": "PA2109_ManualLayoutBannedProp", "severity": "Error", "line": ln, "column": 1,
                                "message": f"[{ctx}] Child inside ManualLayout forbids '{pk}' (PA2109).",
                                "suggested_corrections": [f"Remove '{pk}' from ManualLayout child"]})
            if base_k == "html":
                out.append({"rule_name": "PA2109_UseHtmlRawInManual", "severity": "Error", "line": ln, "column": 1,
                            "message": f"[{ctx}] Use 'htmlraw' instead of 'html' inside ManualLayout ('man'/'con').",
                            "suggested_corrections": ['Change "k": "html" to "k": "htmlraw"']})

        if in_modal_body:
            if node.get("fp") != 0:
                out.append({"rule_name": "QACHK_9_ModalBodyChildFp", "severity": "Warning", "line": ln, "column": 1,
                            "message": f"[{ctx}] Child inside modal 'bodyCh' (scrollable) should explicitly set 'fp': 0.",
                            "suggested_corrections": ['Add "fp": 0']})
            if "h" not in node and "Height" not in p_dict:
                out.append({"rule_name": "QACHK_9_ModalBodyChildHeight", "severity": "Warning", "line": ln, "column": 1,
                            "message": f"[{ctx}] Child inside modal 'bodyCh' should define an explicit bounded 'h'.",
                            "suggested_corrections": ['Add explicit "h" (e.g. 42)']})

        is_gal = (base_k == "gal" or "gallery" in base_k)
        if is_gal and in_gallery:
            out.append({"rule_name": "PA_Perf_NestedGallery", "severity": "Error", "line": ln, "column": 1,
                        "message": f"[{ctx}] Nested Gallery detected inside another Gallery.",
                        "suggested_corrections": ["Replace inner gallery with HtmlViewer or detail pane"]})

        for pk, pv in p_dict.items():
            if isinstance(pv, dict):
                if "tx" in pv and isinstance(pv["tx"], dict):
                    cls._check_tx_obj(pv["tx"], f"{ctx}.p.{pk}.tx", ln, out)
                elif "steps" in pv:
                    cls._check_tx_obj(pv, f"{ctx}.p.{pk}", ln, out)
                continue
            if pk.lower() in cls.LITERAL_TEXT_PROPS and cls._is_plain_unquoted_text(pv):
                out.append({"rule_name": "FXJSON_PlainTextInFormulaMap", "severity": "Error", "line": ln, "column": 1,
                            "message": f"[{ctx}.p.{pk}] Plain unquoted text '{pv[:40]}' in 'p' will fail compilation; move it to 'l'.",
                            "suggested_corrections": [f'Move "{pk}" to "l": {{"{pk}": "{pv[:30]}"}}']})
            elif isinstance(pv, str):
                cls._check_powerfx(pv, f"{ctx}.p.{pk}", ln, out, in_gallery=in_gallery)

        for fk in cls.FORMULA_NODE_KEYS:
            if fk in node:
                fv = node[fk]
                if isinstance(fv, dict):
                    if "tx" in fv and isinstance(fv["tx"], dict):
                        cls._check_tx_obj(fv["tx"], f"{ctx}.{fk}.tx", ln, out)
                    elif "steps" in fv:
                        cls._check_tx_obj(fv, f"{ctx}.{fk}", ln, out)
                elif isinstance(fv, str):
                    cls._check_powerfx(fv, f"{ctx}.{fk}", ln, out, in_gallery=in_gallery)

        if isinstance(node.get("ch"), list):
            for ch in node["ch"]:
                cls._check_node(ch, lines, seen_names, out, parent_kind=base_k, in_gallery=(in_gallery or is_gal),
                                in_modal_body=False, file_label=file_label)
        if base_k == "modal":
            for body_ch in (node.get("bodyCh") or []):
                cls._check_node(body_ch, lines, seen_names, out, parent_kind="v", in_gallery=False,
                                in_modal_body=True, file_label=file_label)
            for foot_ch in (node.get("footCh") or []):
                cls._check_node(foot_ch, lines, seen_names, out, parent_kind="h", in_gallery=False,
                                in_modal_body=False, file_label=file_label)

    @classmethod
    def analyze_fxjson(cls, json_text: str, file_path: Optional[str] = None) -> List[Dict[str, Any]]:
        violations: List[Dict[str, Any]] = []
        lines = json_text.splitlines()
        try:
            spec = json.loads(json_text)
        except json.JSONDecodeError as exc:
            violations.append({
                "rule_name": "JSON_SyntaxError",
                "severity": "ParseError",
                "line": exc.lineno or 1,
                "column": exc.colno or 1,
                "message": f"Invalid JSON: {exc.msg}",
                "suggested_corrections": ["Run Repair-Syntax.ps1 to fix structural JSON syntax"],
            })
            return violations

        if not _is_fxjson_object(spec):
            return violations

        defs = spec.get("defs")
        if isinstance(defs, dict):
            for dk, dv in defs.items():
                ln = _find_json_key_line(lines, f'"{dk}"', 1)
                if isinstance(dv, dict):
                    cls._check_tx_obj(dv, f"defs.{dk}", ln, violations)
                elif isinstance(dv, str):
                    if dv.rstrip().endswith(";"):
                        violations.append({
                            "rule_name": "FXJSON_DefTrailingSemicolon",
                            "severity": "Information",
                            "line": ln,
                            "column": 1,
                            "message": f"[defs.{dk}] Macro ends with trailing ';' (stripped on expansion; avoid trailing ';' in reusable macros).",
                            "suggested_corrections": ["Remove trailing ';' from macro definition"],
                        })
                    cls._check_powerfx(dv, f"defs.{dk}", ln, violations)

        formulas = spec.get("formulas")
        if isinstance(formulas, list):
            for i, fm in enumerate(formulas):
                if not isinstance(fm, dict):
                    continue
                sec = str(fm.get("section") or f"formulas[{i}]")
                ln = _find_json_key_line(lines, sec, 1)
                code = str(fm.get("code") or "")
                cls._check_powerfx(code, f"formulas:{sec}", ln, violations, is_formula_def=True)
                verify_syms = fm.get("verify")
                if isinstance(verify_syms, list):
                    for sym in verify_syms:
                        if isinstance(sym, str) and sym.strip():
                            if not re.search(rf'(?m)^{re.escape(sym.strip())}\b', code):
                                violations.append({
                                    "rule_name": "FXJSON_FormulaVerifyCol0",
                                    "severity": "Warning",
                                    "line": ln,
                                    "column": 1,
                                    "message": f"[formulas:{sec}] Symbol '{sym}' listed in 'verify' does not start at column 0 of its own line in 'code'.",
                                    "suggested_corrections": [f"Place '{sym}' at column 0 after a newline in formulas.code"],
                                })

        seen_names: Dict[str, str] = {}

        if isinstance(spec.get("screens"), list):
            for scr in spec["screens"]:
                if not isinstance(scr, dict):
                    continue
                sfile = str(scr.get("file") or scr.get("name") or "screen")
                sp = scr.get("p") if isinstance(scr.get("p"), dict) else {}
                for pk, pv in sp.items():
                    if isinstance(pv, str):
                        cls._check_powerfx(pv, f"{sfile}.p.{pk}", _find_json_key_line(lines, sfile, 1), violations, is_onvisible=(pk == "OnVisible"))
                for ch in (scr.get("ch") or []):
                    cls._check_node(ch, lines, seen_names, violations, parent_kind="screen", file_label=sfile)

        if isinstance(spec.get("mounts"), list):
            for mnt in spec["mounts"]:
                if not isinstance(mnt, dict):
                    continue
                mfile = str(mnt.get("file") or "mount")
                for ch in (mnt.get("nodes") or []):
                    cls._check_node(ch, lines, seen_names, violations, parent_kind="", file_label=mfile)

        if isinstance(spec.get("patches"), list):
            for pt in spec["patches"]:
                if not isinstance(pt, dict):
                    continue
                pfile = str(pt.get("file") or "patch")
                is_app_file = pfile.lower() == "app.pa.yaml"
                for idx, op in enumerate(pt.get("ops") or []):
                    if not isinstance(op, dict):
                        continue
                    tgt = str(op.get("target") or "")
                    ln = _find_json_key_line(lines, tgt, 1) if tgt else 1
                    prop = str(op.get("prop") or "")
                    is_literal = bool(op.get("literal"))
                    is_onstart = (is_app_file or tgt.lower() in ("app", "@app")) and prop.lower() == "onstart"
                    is_onvisible = prop.lower() == "onvisible"
                    ctx = f"{pfile}:{tgt}.{prop or 'props'}"

                    if tgt and prop.lower() == "accessiblelabel" and re.match(r'^(?:btn|chk|mcbtn)', tgt, re.IGNORECASE):
                        violations.append({
                            "rule_name": "PA2108_ForbiddenAccessibleLabel",
                            "severity": "Warning",
                            "line": ln,
                            "column": 1,
                            "message": f"[{ctx}] Target '{tgt}' looks like a classic Button/CheckBox; verify it is not PA2108-banned AccessibleLabel.",
                            "suggested_corrections": ["Confirm control type allows AccessibleLabel"],
                        })

                    if "old" in op and "new" in op and not op.get("guard"):
                        violations.append({
                            "rule_name": "FXJSON_PatchMissingGuard",
                            "severity": "Information",
                            "line": ln,
                            "column": 1,
                            "message": f"[{ctx}] Delta patch (old/new) has no 'guard' substring; adding a unique guard makes it idempotent for -Verify2x.",
                            "suggested_corrections": ['Add "guard": "<unique substring from new>"'],
                        })

                    if "val" in op and not is_literal:
                        val = op.get("val")
                        if isinstance(val, dict) and ("tx" in val or "steps" in val):
                            cls._check_tx_obj(val.get("tx") if isinstance(val.get("tx"), dict) else val, ctx, ln, violations)
                        elif isinstance(val, str):
                            if prop.lower() in cls.LITERAL_TEXT_PROPS and cls._is_plain_unquoted_text(val):
                                violations.append({
                                    "rule_name": "FXJSON_PlainTextInFormulaMap",
                                    "severity": "Error",
                                    "line": ln,
                                    "column": 1,
                                    "message": f"[{ctx}] Plain unquoted text without 'literal': true will fail compilation.",
                                    "suggested_corrections": ['Add "literal": true'],
                                })
                            else:
                                cls._check_powerfx(val, ctx, ln, violations, is_onstart=is_onstart, is_onvisible=is_onvisible)
                    if "new" in op and isinstance(op["new"], str) and not is_literal:
                        cls._check_powerfx(op["new"], ctx, ln, violations, is_onstart=is_onstart, is_onvisible=is_onvisible)
                    if isinstance(op.get("props"), dict):
                        for pk, pv in op["props"].items():
                            if isinstance(pv, str):
                                cls._check_powerfx(pv, f"{pfile}:{tgt}.{pk}", ln, violations,
                                                   is_onstart=(is_app_file and pk.lower() == "onstart"),
                                                   is_onvisible=(pk.lower() == "onvisible"))

        if isinstance(spec.get("budgets"), list):
            for b in spec["budgets"]:
                if not isinstance(b, dict):
                    continue
                bf = str(b.get("file") or "budget")
                ln = _find_json_key_line(lines, bf, 1)
                if isinstance(b.get("maxKB"), (int, float)) and b["maxKB"] > 512:
                    violations.append({"rule_name": "FXJSON_BudgetOverCap", "severity": "Warning", "line": ln, "column": 1,
                                       "message": f"[budgets:{bf}] maxKB={b['maxKB']} exceeds FullFlight hard cap (512 KB).",
                                       "suggested_corrections": ['Set "maxKB": 512']})
                if isinstance(b.get("maxControls"), (int, float)) and b["maxControls"] > 260:
                    violations.append({"rule_name": "FXJSON_BudgetOverCap", "severity": "Warning", "line": ln, "column": 1,
                                       "message": f"[budgets:{bf}] maxControls={b['maxControls']} exceeds FullFlight hard cap (260).",
                                       "suggested_corrections": ['Set "maxControls": 260']})

        return violations


class PowerShellStaticAnalyzer:
    """Invokes local PSScriptAnalyzer to extract deterministic code violations."""

    @staticmethod
    def is_available() -> bool:
        try:
            res = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Get-Module -ListAvailable PSScriptAnalyzer"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=5
            )
            return "PSScriptAnalyzer" in res.stdout
        except Exception:
            return False

    @staticmethod
    def analyze_script(script_text: str, script_path: Optional[str] = None) -> List[Dict[str, Any]]:
        escaped_script = script_text.replace("'", "''")
        ps_code = f"""
$content = @'
{script_text}
'@
Invoke-ScriptAnalyzer -ScriptDefinition $content |
    Select-Object RuleName, Severity, Line, Column, Message, SuggestedCorrections |
    ConvertTo-Json -Depth 4 -Compress
"""
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_code],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=25
            )
            stdout = proc.stdout.strip()
            if not stdout:
                return []
            parsed = json.loads(stdout)
            if isinstance(parsed, dict):
                parsed = [parsed]

            normalized = []
            for item in parsed:
                sev_raw = item.get("Severity")
                sev_label = SEVERITY_NAMES.get(sev_raw, str(sev_raw)) if isinstance(sev_raw, int) else str(sev_raw)
                normalized.append({
                    "rule_name": item.get("RuleName"),
                    "severity": sev_label,
                    "line": item.get("Line"),
                    "column": item.get("Column"),
                    "message": item.get("Message"),
                    "suggested_corrections": item.get("SuggestedCorrections") or []
                })
            return normalized
        except Exception as e:
            return [{
                "rule_name": "AnalyzerExecutionFailure",
                "severity": "Warning",
                "line": 1,
                "column": 1,
                "message": f"PSScriptAnalyzer local execution error: {e}",
                "suggested_corrections": []
            }]


class YamlStaticAnalyzer:
    """Static checks for Power Apps modern canvas YAML (.pa.yaml/.fx.yaml) and Azure DevOps YAML."""

    # Power Apps Modern controls that strictly forbid classic styling properties (PA2108)
    MODERN_CONTROLS = {
        "Button", "Text", "TextInput", "ComboBox", "Checkbox", "CheckBox", "RadioGroup",
        "Radio", "Badge", "Spinner", "TabList", "Link", "ProgressBar", "Slider", "Toggle",
        "DatePicker", "Dropdown", "SpinButton", "Avatar", "Header", "Form", "Table"
    }

    FORBIDDEN_MODERN_PROPERTIES = {
        "Color", "Fill", "BorderColor", "BorderThickness", "RadiusTopLeft",
        "RadiusTopRight", "RadiusBottomLeft", "RadiusBottomRight",
        "HoverFill", "HoverColor", "PressedFill", "PressedColor"
    }

    INTERACTIVE_CONTROLS = {
        "Button", "Classic/Button", "TextInput", "Classic/TextInput", "ComboBox",
        "Classic/ComboBox", "Classic/Icon", "Icon", "Dropdown", "Classic/Dropdown",
        "DatePicker", "Classic/DatePicker", "Toggle", "CheckBox", "Checkbox"
    }

    @staticmethod
    def analyze_yaml(yaml_text: str, file_path: Optional[str] = None) -> List[Dict[str, Any]]:
        violations: List[Dict[str, Any]] = []
        lines = yaml_text.splitlines()

        is_powerapps_yaml = any(
            k in yaml_text
            for k in (
                "App As", "Screen As", "Container As", "Control As", "Component As",
                "Control:", "Screens:", "Properties:", "Children:", "GroupContainer@"
            )
        )

        if is_powerapps_yaml:
            # Track control stack for both modern (.pa.yaml) and classic (.fx.yaml)
            # Stack entries: (indent, ctrl_name, ctrl_type, is_modern, is_gallery, is_group_container, has_autolayout, has_accessible_label, start_line)
            ctrl_stack: List[Dict[str, Any]] = []
            control_count = 0
            in_properties_indent: Optional[int] = None
            current_prop_name: Optional[str] = None
            current_prop_line: int = 0
            current_prop_buf: List[str] = []
            current_prop_indent: int = -1

            def _flush_property():
                nonlocal current_prop_name, current_prop_buf, current_prop_line
                if not current_prop_name or not current_prop_buf:
                    current_prop_name = None
                    current_prop_buf = []
                    return
                prop_text = "\n".join(current_prop_buf)
                p_name = current_prop_name
                p_line = current_prop_line
                active_ctrl = ctrl_stack[-1] if ctrl_stack else None
                in_gallery = any(c["is_gallery"] for c in ctrl_stack[:-1]) if len(ctrl_stack) > 1 else False

                masked_prop = _PowerFxSpanParser.mask(prop_text)
                prop_calls = _PowerFxSpanParser.extract_calls(masked_prop, ("Filter", "LookUp", "CountIf", "ForAll", "Remove", "RemoveIf", "Search"))
                prop_forall_spans = [(c["start"], c["end"]) for c in prop_calls if c["name_lower"] == "forall"]

                # 1. ForAll + Patch / Remove N+1 anti-pattern
                for c in prop_calls:
                    if c["name_lower"] == "forall" and len(c["args"]) >= 2:
                        if re.search(r'\b(?:Patch|Remove|RemoveIf|SubmitForm)\s*\(', c["args"][1][2], re.IGNORECASE):
                            violations.append({
                                "rule_name": "PA_Perf_ForAllPatchNPlusOne",
                                "severity": "Error",
                                "line": p_line,
                                "column": 1,
                                "message": f"Property '{p_name}' executes Patch/Remove inside ForAll(), causing N+1 sequential network calls. Use batch Patch(DataSource, ForAll(...)) instead.",
                                "suggested_corrections": ["Refactor to batch Patch(DataSource, ForAll(Collection, {...}))"],
                                "rule_origin": "STATIC_PY",
                            })
                            break

                # 2. ForAll + LookUp N+1 anti-pattern (skip local MEMORY lookups!)
                seen_yaml_fa_lu = set()
                for c in prop_calls:
                    if c["name_lower"] != "lookup" or not c["args"]:
                        continue
                    if not any(fs < c["start"] < fe for fs, fe in prop_forall_spans):
                        continue
                    aliases = _PowerFxSpanParser.collect_aliases_for_pos(masked_prop, c["start"])
                    src_tbl, src_kind = _PowerFxSpanParser.classify_source(c["args"][0][2], aliases=aliases)
                    if src_kind == "MEMORY":
                        continue
                    dk = (src_tbl.lower(), src_kind)
                    if dk in seen_yaml_fa_lu:
                        continue
                    seen_yaml_fa_lu.add(dk)
                    violations.append({
                        "rule_name": "PA_Perf_ForAllLookUp",
                        "severity": "Warning" if src_kind == "DATAVERSE" else "Information",
                        "line": p_line,
                        "column": 1,
                        "message": f"Property '{p_name}' runs LookUp({src_tbl}, ...) inside ForAll(). " + (
                            "This queries a remote Dataverse source and triggers N sequential server calls; pre-fetch into a local collection or App.Formulas."
                            if src_kind == "DATAVERSE"
                            else "Source is unclassified; if remote, pre-fetch into a local collection or App.Formulas."
                        ),
                        "suggested_corrections": ["Pre-load lookup table via ClearCollect/Concurrent or App.Formulas before ForAll"],
                        "source_table": src_tbl,
                        "source_kind": src_kind,
                        "rule_origin": "STATIC_PY",
                    })

                # 3. Non-delegable query patterns inside Filter / LookUp (skip MEMORY sources!)
                for c in prop_calls:
                    if c["name_lower"] not in ("filter", "lookup") or len(c["args"]) < 2:
                        continue
                    aliases = _PowerFxSpanParser.collect_aliases_for_pos(masked_prop, c["start"])
                    src_tbl, src_kind = _PowerFxSpanParser.classify_source(c["args"][0][2], aliases=aliases)
                    if src_kind == "MEMORY":
                        continue
                    pred_text = " , ".join(a[2] for a in c["args"][1:])
                    non_del_hits = []
                    if re.search(r'\s+in\s+', pred_text, re.IGNORECASE):
                        non_del_hits.append("'in' operator")
                    for fn in ("IsBlank", "Len", "Lower", "Upper", "Left", "Right", "Mid", "DateDiff", "AddColumns", "First"):
                        if re.search(rf'\b{fn}\s*\(', pred_text, re.IGNORECASE):
                            non_del_hits.append(f"{fn}()")
                    if non_del_hits:
                        violations.append({
                            "rule_name": "PA_Perf_NonDelegableQuery",
                            "severity": "Warning" if src_kind == "DATAVERSE" else "Information",
                            "line": p_line,
                            "column": 1,
                            "message": f"Property '{p_name}' contains potentially non-delegable patterns ({', '.join(dict.fromkeys(non_del_hits))}) inside {c['name']}({src_tbl}, ...), capping results at Data Row Limit (500/2000).",
                            "suggested_corrections": ["Use delegable operators (=, StartsWith, >, <) or pre-filter with With()"],
                            "source_table": src_tbl,
                            "source_kind": src_kind,
                            "rule_origin": "STATIC_PY",
                        })

                # 4. Sequential data loads without Concurrent() in OnStart / OnVisible
                if p_name in ("OnStart", "OnVisible"):
                    load_calls = re.findall(r'\b(?:ClearCollect|Refresh)\s*\(', prop_text, re.IGNORECASE)
                    if len(load_calls) >= 3 and not re.search(r'\bConcurrent\s*\(', prop_text, re.IGNORECASE):
                        violations.append({
                            "rule_name": "PA_Perf_SequentialLoadsWithoutConcurrent",
                            "severity": "Warning",
                            "line": p_line,
                            "column": 1,
                            "message": f"'{p_name}' performs {len(load_calls)} sequential ClearCollect/Refresh calls without Concurrent(), increasing screen/app load latency.",
                            "suggested_corrections": ["Wrap independent ClearCollect/Set calls inside Concurrent(...) or migrate read-only data to App.Formulas"]
                        })

                # 5. Heavy App.OnStart vs App.Formulas
                if p_name == "OnStart":
                    set_calls = re.findall(r'\b(?:Set|ClearCollect)\s*\(', prop_text, re.IGNORECASE)
                    if len(set_calls) >= 5:
                        violations.append({
                            "rule_name": "PA_Perf_HeavyOnStart",
                            "severity": "Warning",
                            "line": p_line,
                            "column": 1,
                            "message": f"App.OnStart contains {len(set_calls)} Set/ClearCollect initializations. Microsoft recommends migrating immutable/declarative logic to App.Formulas (Named Formulas) for faster startup.",
                            "suggested_corrections": ["Move declarative globals and lookup tables from App.OnStart to App.Formulas"]
                        })

                # 6. LookUp / Filter inside Gallery template control
                if in_gallery and p_name in ("Text", "Items", "Default", "DefaultSelectedItems", "Visible", "Fill", "Color"):
                    if re.search(r'\b(?:LookUp|Filter|Refresh)\s*\(', prop_text, re.IGNORECASE):
                        violations.append({
                            "rule_name": "PA_Perf_GalleryTemplateLookup",
                            "severity": "Error",
                            "line": p_line,
                            "column": 1,
                            "message": f"Control '{active_ctrl['name'] if active_ctrl else 'unknown'}' inside a Gallery calls LookUp/Filter/Refresh in '{p_name}'. This executes per visible row and causes severe N+1 latency.",
                            "suggested_corrections": ["Use AddColumns/View/pre-loaded collection or Dataverse polymorphic lookup instead of per-row LookUp"]
                        })

                # 7. Patch / SubmitForm without IfError / Errors error handling
                if re.search(r'\b(?:Patch|SubmitForm)\s*\(', prop_text, re.IGNORECASE):
                    if not re.search(r'\b(?:IfError|IsBlankOrError|Errors)\s*\(', prop_text, re.IGNORECASE):
                        violations.append({
                            "rule_name": "PA_Logic_PatchWithoutIfError",
                            "severity": "Warning",
                            "line": p_line,
                            "column": 1,
                            "message": f"Property '{p_name}' invokes Patch/SubmitForm without IfError() or Errors() handling. Failed writes can silently corrupt UI state or navigate away on failure.",
                            "suggested_corrections": ["Wrap Patch/SubmitForm in IfError(..., Notify(..., NotificationType.Error))"]
                        })

                # 8. Physical Remove / RemoveIf (Hard Delete risk — skip MEMORY collections!)
                for c in prop_calls:
                    if c["name_lower"] in ("remove", "removeif") and c["args"]:
                        aliases = _PowerFxSpanParser.collect_aliases_for_pos(masked_prop, c["start"])
                        src_tbl, src_kind = _PowerFxSpanParser.classify_source(c["args"][0][2], aliases=aliases)
                        if src_kind == "MEMORY":
                            continue
                        violations.append({
                            "rule_name": "PA_Logic_HardDelete",
                            "severity": "Warning" if src_kind == "DATAVERSE" else "Information",
                            "line": p_line,
                            "column": 1,
                            "message": f"Property '{p_name}' uses physical {c['name']}({src_tbl}, ...). For enterprise auditability & referential integrity, prefer soft-delete (Patch with Is_Active: false / statecode).",
                            "suggested_corrections": ["Replace Remove/RemoveIf with soft-delete Patch(Table, Record, {Is_Active: false})"],
                            "source_table": src_tbl,
                            "source_kind": src_kind,
                            "rule_origin": "STATIC_PY",
                        })

                # 9. Refresh() inside OnVisible
                if p_name == "OnVisible" and re.search(r'\bRefresh\s*\(', prop_text, re.IGNORECASE):
                    violations.append({
                        "rule_name": "PA_Perf_RefreshAbuse",
                        "severity": "Warning",
                        "line": p_line,
                        "column": 1,
                        "message": f"Screen OnVisible calls Refresh(), forcing full data source re-sync on every navigation. Prefer targeted updates or cached collections.",
                        "suggested_corrections": ["Remove unnecessary Refresh() in OnVisible and update local collections from Patch return value"]
                    })

                # 10. Hardcoded environment URL or GUID
                if re.search(r'https?://[a-zA-Z0-9\-\.]+\.(?:sharepoint\.com|crm\d*\.dynamics\.com|azurewebsites\.net)', prop_text, re.IGNORECASE):
                    violations.append({
                        "rule_name": "PA_Maintainability_HardcodedUrl",
                        "severity": "Information",
                        "line": p_line,
                        "column": 1,
                        "message": f"Property '{p_name}' contains a hardcoded environment URL. Use Environment Variables or a central configuration table for ALM portability.",
                        "suggested_corrections": ["Externalize environment URL into Dataverse Environment Variable or App.Formulas config"]
                    })

                current_prop_name = None
                current_prop_buf = []

            def _pop_closed_controls(cur_indent: int):
                while ctrl_stack and cur_indent <= ctrl_stack[-1]["indent"]:
                    popped = ctrl_stack.pop()
                    if popped["is_group_container"] and not popped["has_autolayout"]:
                        violations.append({
                            "rule_name": "PA2109_GroupContainerMissingAutoLayout",
                            "severity": "Error",
                            "line": popped["start_line"],
                            "column": popped["indent"] + 1,
                            "message": f"GroupContainer '{popped['name']}' is missing 'Variant: AutoLayout'. Canvas modern layout requires AutoLayout variant on GroupContainer.",
                            "suggested_corrections": ["Add 'Variant: AutoLayout' under GroupContainer control definition"]
                        })
                    if popped["type"] in YamlStaticAnalyzer.INTERACTIVE_CONTROLS and not popped["has_accessible_label"]:
                        violations.append({
                            "rule_name": "PA_A11y_MissingAccessibleLabel",
                            "severity": "Information",
                            "line": popped["start_line"],
                            "column": popped["indent"] + 1,
                            "message": f"Interactive control '{popped['name']}' ({popped['type']}) has no AccessibleLabel property defined.",
                            "suggested_corrections": [f"Add AccessibleLabel: =\"{popped['name']}\" for screen-reader accessibility"]
                        })

            for idx, line in enumerate(lines, start=1):
                if not line.strip() or line.strip().startswith("#"):
                    if current_prop_name is not None:
                        current_prop_buf.append(line)
                    continue

                lead_ws = line[:len(line) - len(line.lstrip(" \t"))]
                if "\t" in lead_ws:
                    violations.append({
                        "rule_name": "PA1001_TabIndentation",
                        "severity": "Error",
                        "line": idx,
                        "column": lead_ws.find("\t") + 1,
                        "message": "Tab character found in YAML indentation. Power Apps YAML parser strictly requires spaces.",
                        "suggested_corrections": ["Replace leading tab characters with 2 spaces"]
                    })

                indent = len(line) - len(line.lstrip(" "))
                stripped = line.strip()

                # Continue multi-line property scalar if deeper indented
                if current_prop_name is not None:
                    if indent > current_prop_indent:
                        current_prop_buf.append(stripped)
                        continue
                    else:
                        _flush_property()

                # Detect classic control declaration: "MyModernBtn As Button:"
                match_classic = re.match(r'^([\w\-]+)\s+As\s+([\w\-\./]+)(?:\.[\w\-]+)?\s*:', stripped)
                if match_classic:
                    _pop_closed_controls(indent)
                    c_name = match_classic.group(1)
                    c_type = match_classic.group(2)
                    control_count += 1
                    is_mod = c_type in YamlStaticAnalyzer.MODERN_CONTROLS and not c_type.startswith("Classic/")
                    is_gal = "gallery" in c_type.lower()
                    is_gc = "groupcontainer" in c_type.lower()
                    if is_gal and any(c["is_gallery"] for c in ctrl_stack):
                        violations.append({
                            "rule_name": "PA_Perf_NestedGallery",
                            "severity": "Error",
                            "line": idx,
                            "column": indent + 1,
                            "message": f"Nested Gallery '{c_name}' detected inside another Gallery. Nested galleries severely degrade performance and DOM memory.",
                            "suggested_corrections": ["Flatten data structure or replace inner gallery with Flexible Height HTML/Container or detail pane"]
                        })
                    ctrl_stack.append({
                        "indent": indent, "name": c_name, "type": c_type,
                        "is_modern": is_mod, "is_gallery": is_gal,
                        "is_group_container": is_gc, "has_autolayout": "autolayout" in stripped.lower(),
                        "has_accessible_label": False, "start_line": idx
                    })
                    continue

                # Detect modern .pa.yaml child control item: "- MyBtn:"
                match_pa_item = re.match(r'^-\s+([\w\-]+)\s*:', stripped)
                if match_pa_item:
                    _pop_closed_controls(indent)
                    c_name = match_pa_item.group(1)
                    control_count += 1
                    ctrl_stack.append({
                        "indent": indent, "name": c_name, "type": "Unknown",
                        "is_modern": False, "is_gallery": False,
                        "is_group_container": False, "has_autolayout": False,
                        "has_accessible_label": False, "start_line": idx
                    })
                    in_properties_indent = None
                    continue

                # Detect modern .pa.yaml "Control: user@example.com" or "Control: user@example.com"
                match_pa_ctrl = re.match(r'^Control\s*:\s*([A-Za-z0-9_/\-]+)(?:@[\d\.]+)?', stripped)
                if match_pa_ctrl and ctrl_stack:
                    c_type = match_pa_ctrl.group(1)
                    top = ctrl_stack[-1]
                    top["type"] = c_type
                    top["is_modern"] = (c_type in YamlStaticAnalyzer.MODERN_CONTROLS) and not c_type.startswith("Classic/")
                    top["is_gallery"] = "gallery" in c_type.lower()
                    top["is_group_container"] = "groupcontainer" in c_type.lower()
                    if top["is_gallery"] and any(c["is_gallery"] for c in ctrl_stack[:-1]):
                        violations.append({
                            "rule_name": "PA_Perf_NestedGallery",
                            "severity": "Error",
                            "line": idx,
                            "column": indent + 1,
                            "message": f"Nested Gallery '{top['name']}' detected inside another Gallery. Nested galleries severely degrade performance and DOM memory.",
                            "suggested_corrections": ["Flatten data structure or replace inner gallery with Flexible Height layout or master-detail pattern"]
                        })
                    continue

                # Detect Variant: AutoLayout on GroupContainer
                if re.match(r'^Variant\s*:\s*AutoLayout', stripped, re.IGNORECASE) and ctrl_stack:
                    ctrl_stack[-1]["has_autolayout"] = True
                    continue

                if stripped == "Properties:":
                    in_properties_indent = indent
                    continue

                if stripped == "Children:":
                    in_properties_indent = None
                    continue

                # Property line
                prop_match = re.match(r'^([A-Za-z0-9_]+)\s*:\s*(.*)$', stripped)
                if prop_match:
                    prop_name = prop_match.group(1)
                    prop_val = prop_match.group(2).strip()
                    active_ctrl = ctrl_stack[-1] if ctrl_stack else None

                    if prop_name == "AccessibleLabel" and active_ctrl:
                        active_ctrl["has_accessible_label"] = True

                    # Rule PA2108: Modern Control Forbidden Styling Property Check
                    if active_ctrl and active_ctrl["is_modern"] and prop_name in YamlStaticAnalyzer.FORBIDDEN_MODERN_PROPERTIES:
                        violations.append({
                            "rule_name": "PA2108_ForbiddenModernStyleProperty",
                            "severity": "Error",
                            "line": idx,
                            "column": indent + 1,
                            "message": f"Modern control '{active_ctrl['name']}' (type: {active_ctrl['type']}) has forbidden property '{prop_name}'. Modern Fluent v9 controls must be styled via Modern Themes, not explicit Color/Fill/Radius properties.",
                            "suggested_corrections": [f"Remove '{prop_name}' property and rely on App Theme or BasePaletteColor"]
                        })

                    # Rule PA1001: Event/Items formula without leading '='
                    if prop_name in ("OnSelect", "OnChange", "OnVisible", "OnHidden", "OnStart", "Items") and prop_val:
                        if prop_val not in ("|-", ">-", "|", ">") and not prop_val.startswith("="):
                            violations.append({
                                "rule_name": "PA1001_MissingFormulaPrefix",
                                "severity": "Error",
                                "line": idx,
                                "column": indent + 1,
                                "message": f"Formula property '{prop_name}' is missing leading '=' prefix required by Power Apps YAML parser.",
                                "suggested_corrections": [f"Prefix value with '=' (e.g., {prop_name}: ={prop_val[:40]})"]
                            })

                    # Structural YAML mapping keys with empty value (e.g., "Screens:", "scrInvoiceApproval:") are NOT property scalars
                    if prop_val in ("|-", ">-", "|", ">"):
                        current_prop_name = prop_name
                        current_prop_line = idx
                        current_prop_indent = indent
                        current_prop_buf = []
                    elif prop_val:
                        current_prop_name = prop_name
                        current_prop_line = idx
                        current_prop_indent = indent
                        current_prop_buf = [prop_val]
                        _flush_property()

            _flush_property()
            _pop_closed_controls(-1)

            if control_count > 100:
                violations.append({
                    "rule_name": "PA_Perf_ControlCountHigh",
                    "severity": "Warning",
                    "line": 1,
                    "column": 1,
                    "message": f"Detected {control_count} controls in a single YAML file. Microsoft recommends keeping controls per screen low (<100) and using galleries/components to avoid slow HTML DOM rendering.",
                    "suggested_corrections": ["Refactor repeated UI elements into a Gallery or Reusable Canvas Component"]
                })

        # Azure Pipelines YAML Best Practice Checks
        if "steps:" in yaml_text or "trigger:" in yaml_text or "pool:" in yaml_text:
            for idx, line in enumerate(lines, start=1):
                stripped = line.strip()
                # Deprecated PowerShell task version
                if "task: PowerShell@1" in stripped:
                    violations.append({
                        "rule_name": "AzurePipelines_DeprecatedTaskVersion",
                        "severity": "Warning",
                        "line": idx,
                        "column": line.find("PowerShell@1") + 1,
                        "message": "PowerShell@1 task is deprecated. Use modern PowerShell@2 with targetType and errorActionPreference support.",
                        "suggested_corrections": ["Replace 'task: PowerShell@1' with 'task: PowerShell@2'"]
                    })
                # Script injection risk: direct $(...) inside inline script
                if re.search(r'\$\([a-zA-Z0-9_\.]+\)', stripped) and ("script:" in stripped or "powershell:" in stripped):
                    violations.append({
                        "rule_name": "AzurePipelines_ScriptInjectionRisk",
                        "severity": "Warning",
                        "line": idx,
                        "column": 1,
                        "message": f"Direct macro expansion '$()' inside script block creates script injection risk. Pass variable through 'env:' mapping instead.",
                        "suggested_corrections": ["Use env: mapping and reference as $env:VARIABLE_NAME"]
                    })

        return violations


class MicrosoftBestPracticeAuditor:
    """Orchestrates hybrid auditing combining static analysis with Microsoft Learn MCP grounding."""

    def __init__(self, mcp_client: Optional[MicrosoftLearnMcpClient] = None):
        self.client = mcp_client or get_learn_client()

    def audit_code(
        self,
        code_text: str,
        file_path: Optional[str] = None,
        language: Optional[str] = None,
        enrich_with_mcp: bool = True,
        src_dir: Optional[str] = None,
        include_repair_syntax: bool = True,
    ) -> Dict[str, Any]:
        """
        Executes Layer 1 (Repair-Syntax.ps1 -DryRun), Layer 2 static analysis (PSSA / YAML / FXJSON),
        and optional Layer 3 free Microsoft Learn MCP grounding (zero Vertex AI cost).
        """
        detected_lang = (language or "").strip().lower() or self._detect_language(code_text, file_path)
        if detected_lang == "json" and _looks_like_fxjson(code_text):
            detected_lang = "fxjson"
        violations: List[Dict[str, Any]] = []
        repair_res: Optional[Dict[str, Any]] = None

        t0 = time.time()

        if detected_lang in ("powershell", "ps1", "psm1"):
            violations = PowerShellStaticAnalyzer.analyze_script(code_text, file_path)
            if include_repair_syntax:
                repair_res = run_repair_syntax_check(code_text, file_path=file_path, doc_type="PS", src_dir=src_dir, dry_run=True)
        elif detected_lang in ("fxjson", "json"):
            violations = FxJsonStaticAnalyzer.analyze_fxjson(code_text, file_path)
            if include_repair_syntax:
                r_type = "FXJSON" if detected_lang == "fxjson" else "JSON"
                repair_res = run_repair_syntax_check(code_text, file_path=file_path, doc_type=r_type, src_dir=src_dir, dry_run=True)
        elif detected_lang in ("yaml", "yml", "payaml", "fxyaml"):
            violations = YamlStaticAnalyzer.analyze_yaml(code_text, file_path)
        else:
            if _looks_like_fxjson(code_text):
                detected_lang = "fxjson"
                violations = FxJsonStaticAnalyzer.analyze_fxjson(code_text, file_path)
                if include_repair_syntax:
                    repair_res = run_repair_syntax_check(code_text, file_path=file_path, doc_type="FXJSON", src_dir=src_dir, dry_run=True)
            elif "Invoke-" in code_text or "Get-" in code_text or "$ErrorActionPreference" in code_text:
                detected_lang = "powershell"
                violations = PowerShellStaticAnalyzer.analyze_script(code_text, file_path)
                if include_repair_syntax:
                    repair_res = run_repair_syntax_check(code_text, file_path=file_path, doc_type="PS", src_dir=src_dir, dry_run=True)
            else:
                detected_lang = "payaml"
                violations = YamlStaticAnalyzer.analyze_yaml(code_text, file_path)

        if repair_res and repair_res.get("violations"):
            existing_keys = {(v.get("rule_name"), v.get("line"), (v.get("message") or "")[:60]) for v in violations}
            for rv in repair_res["violations"]:
                if rv.get("severity") == "ParseError" and any(v.get("severity") == "ParseError" and v.get("line") == rv.get("line") for v in violations):
                    continue
                if rv.get("rule_name") == "REPAIR_JSON_ERROR" and any(v.get("rule_name") == "JSON_SyntaxError" for v in violations):
                    continue
                key = (rv.get("rule_name"), rv.get("line"), (rv.get("message") or "")[:60])
                if key not in existing_keys:
                    violations.insert(0, rv)
                    existing_keys.add(key)

        analysis_duration = round(time.time() - t0, 3)

        # Tier 2: Enrich unique violations with official Learn documentation
        rule_guidance = {}
        if enrich_with_mcp and violations:
            unique_rules = list(dict.fromkeys(v.get("rule_name") for v in violations if v.get("rule_name")))
            for r in unique_rules:
                try:
                    search_q = self._rule_to_mcp_query(r)

                    learn_res = self.client.search_docs(search_q, token_budget=1000)
                    parsed_docs = learn_res.get("parsed") or {}
                    top_items = parsed_docs.get("results", []) if isinstance(parsed_docs, dict) else []
                    
                    doc_summary = ""
                    doc_link = ""
                    if top_items:
                        first = top_items[0]
                        doc_summary = first.get("content", "")[:500] + ("..." if len(first.get("content", "")) > 500 else "")
                        doc_link = first.get("contentUrl", "")

                    # Code sample if available
                    code_sample = ""
                    if detected_lang in ("powershell", "ps1"):
                        sample_res = self.client.search_code_samples(f"{r} correct pattern", language="powershell", token_budget=800)
                        sample_parsed = sample_res.get("parsed") or {}
                        samples = sample_parsed.get("results", []) if isinstance(sample_parsed, dict) else []
                        if samples:
                            code_sample = samples[0].get("codeSnippet", "")

                    rule_guidance[r] = {
                        "rule_name": r,
                        "official_guidance": doc_summary,
                        "reference_url": doc_link,
                        "verified_code_sample": code_sample
                    }
                except Exception as mcp_err:
                    rule_guidance[r] = {
                        "rule_name": r,
                        "official_guidance": f"Unable to fetch live Learn docs: {mcp_err}",
                        "reference_url": "https://learn.microsoft.com"
                    }

        error_cnt = sum(1 for v in violations if v.get("severity") in ("Error", "ParseError"))
        warn_cnt = sum(1 for v in violations if v.get("severity") == "Warning")
        info_cnt = sum(1 for v in violations if v.get("severity") == "Information")

        return {
            "file_path": file_path,
            "language": detected_lang,
            "total_violations": len(violations),
            "error_count": error_cnt,
            "warning_count": warn_cnt,
            "info_count": info_cnt,
            "violations": violations,
            "rule_guidance": rule_guidance,
            "repair_syntax": repair_res,
            "analysis_duration_sec": analysis_duration
        }

    @staticmethod
    def _rule_to_mcp_query(rule_name: str) -> str:
        mapping = {
            "PA2108_ForbiddenModernStyleProperty": "Power Apps modern controls themes styling properties YAML PA2108",
            "PA2109_GroupContainerMissingAutoLayout": "Power Apps canvas responsive auto layout container GroupContainer YAML",
            "PA1001_MissingFormulaPrefix": "Power Apps canvas source code YAML format Power Fx formula syntax",
            "PA1001_TabIndentation": "Power Apps canvas source code YAML format syntax rules",
            "PA_Perf_ForAllPatchNPlusOne": "Power Apps canvas performance Patch ForAll batch update avoid N+1",
            "PA_Perf_ForAllLookUp": "Power Apps canvas performance ForAll LookUp avoid N+1 queries",
            "PA_Perf_NonDelegableQuery": "Power Apps delegation overview delegable functions Filter LookUp SharePoint Dataverse SQL",
            "PA_Perf_SequentialLoadsWithoutConcurrent": "Power Apps Concurrent function parallel data loading OnStart OnVisible performance",
            "PA_Perf_HeavyOnStart": "Power Apps App.Formulas named formulas vs App.OnStart performance",
            "PA_Perf_NestedGallery": "Power Apps canvas performance avoid nested galleries control limit",
            "PA_Perf_GalleryTemplateLookup": "Power Apps canvas performance gallery LookUp avoid N+1 data calls",
            "PA_Perf_ControlCountHigh": "Power Apps canvas performance limit total number of controls per screen",
            "PA_Perf_RefreshAbuse": "Power Apps canvas performance avoid unnecessary Refresh function",
            "PA_Logic_PatchWithoutIfError": "Power Apps IfError IsBlankOrError Patch error handling formula",
            "PA_Logic_HardDelete": "Power Apps Dataverse SQL soft delete Patch statecode vs Remove",
            "PA_A11y_MissingAccessibleLabel": "Power Apps canvas app accessibility AccessibleLabel screen reader",
            "PA_Maintainability_HardcodedUrl": "Power Platform environment variables canvas apps ALM best practices",
            "PA2108_ForbiddenAccessibleLabel": "Power Apps classic button checkbox AccessibleLabel PA2108",
            "PA2108_ForbiddenModernTooltip": "Power Apps modern controls Dropdown DatePicker properties",
            "PA2108_ForbiddenTabListProp": "Power Apps modern TabList control properties",
            "PA2109_ManualLayoutBannedProp": "Power Apps container responsive AutoLayout ManualLayout properties",
            "PA2109_UseHtmlRawInManual": "Power Apps HtmlViewer control container layout sizing",
            "GATE_FX_GUIDBLANK": "Power Apps Dataverse Filter GUID Blank delegation",
            "GATE_FX_LITERALPRED": "Power Apps Filter function delegation CountIf Dataverse",
            "GATE_FX_TEXTFMT": "Power Apps Text function numeric formatting locale",
            "GATE_5c_UnguardedDecimalText": "Power Apps Text function decimal format locale",
            "GATE_5e_NavigateInOnStart": "Power Apps App.StartScreen vs Navigate in OnStart",
            "GATE_5f_DataverseSearch": "Power Apps Dataverse delegation StartsWith vs Search",
            "GATE_5g_BlankInDataverseQuery": "Power Apps Dataverse Filter IsBlank delegation",
            "GATE_5h_StartsWithFirstArg": "Power Apps StartsWith function delegation Dataverse",
            "GATE_DV_CountRowsSuggestion": "Power Apps CountRows CountIf Dataverse delegation",
            "FXJSON_TX_BarePatch": "Power Apps Patch function return value IfError",
        }
        if rule_name in mapping:
            return mapping[rule_name]
        if rule_name.startswith(("PA", "GATE_", "FXJSON_", "QACHK_", "REPAIR_FX")):
            return f"Power Apps Power Fx {rule_name} best practices"
        if rule_name.startswith("JSON_") or rule_name.startswith("REPAIR_JSON"):
            return "JSON syntax specification formatting best practices"
        return f"PSScriptAnalyzer rule {rule_name} PowerShell best practice"

    def build_pa_swarm_mcp_grounding(
        self,
        files_to_audit: List[Dict[str, str]],
        user_goal: str = "",
        max_queries: int = 8
    ) -> Dict[str, Any]:
        """
        Runs Tier 1 deterministic static audit across all uploaded YAML/PS1 files
        and fires parallel targeted Microsoft Learn MCP queries for every detected
        violation category + core Power Apps performance/delegation/YAML standards + user focus.
        Returns structured findings, MCP sources, and a ready-to-inject XML grounding block.
        """
        from concurrent.futures import ThreadPoolExecutor, as_completed

        t0 = time.time()
        all_file_reports: List[Dict[str, Any]] = []
        unique_rules: List[str] = []
        total_errors = 0
        total_warnings = 0
        total_infos = 0

        for f_item in files_to_audit:
            fname = f_item.get("name") or f_item.get("path") or "inline.pa.yaml"
            content = f_item.get("content") or ""
            if not content.strip():
                continue
            lang = self._detect_language(content, fname)
            res = self.audit_code(content, file_path=fname, language=lang, enrich_with_mcp=False)
            all_file_reports.append(res)
            total_errors += res.get("error_count", 0)
            total_warnings += res.get("warning_count", 0)
            total_infos += res.get("info_count", 0)
            for v in res.get("violations", []):
                rn = v.get("rule_name")
                if rn and rn not in unique_rules:
                    unique_rules.append(rn)

        # Build targeted MCP query list (core Power Apps pillars + detected violation rules + user custom focus)
        mcp_queries: List[Tuple[str, str]] = [
            ("Core: Canvas Performance & Optimization", "Power Apps canvas app performance optimization tips common issues"),
            ("Core: Delegation & Data Sources", "Power Apps delegation overview delegable functions data row limit"),
            ("Core: Modern Controls & YAML Schema", "Power Apps canvas source code YAML format modern controls App.Formulas"),
        ]

        for r in unique_rules:
            mcp_queries.append((f"Rule: {r}", self._rule_to_mcp_query(r)))

        # If user specified custom criteria in prompt, add a targeted query
        clean_goal = re.sub(r'\s+', ' ', (user_goal or "").strip())
        if len(clean_goal) >= 15:
            # Extract key technical terms if present or query directly
            mcp_queries.append(("User Focus Criteria", f"Power Apps Power Fx best practices {clean_goal[:160]}"))

        # Deduplicate and cap queries
        seen_q = set()
        final_queries: List[Tuple[str, str]] = []
        for label, q in mcp_queries:
            q_norm = q.lower().strip()
            if q_norm not in seen_q:
                seen_q.add(q_norm)
                final_queries.append((label, q))
            if len(final_queries) >= max_queries:
                break

        mcp_docs: List[Dict[str, Any]] = []
        mcp_errors: List[str] = []

        def _fetch_one(label_q: Tuple[str, str]) -> Dict[str, Any]:
            lbl, query_str = label_q
            res = self.client.search_docs(query_str, token_budget=1500)
            parsed = res.get("parsed") or {}
            items = parsed.get("results", []) if isinstance(parsed, dict) else []
            top_entries = []
            for it in items[:2]:
                top_entries.append({
                    "title": it.get("title", ""),
                    "url": it.get("contentUrl", ""),
                    "excerpt": (it.get("content", "") or "")[:900],
                })
            return {
                "topic": lbl,
                "query": query_str,
                "hits": top_entries,
            }

        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {pool.submit(_fetch_one, lq): lq for lq in final_queries}
            for fut in as_completed(futs):
                lq = futs[fut]
                try:
                    mcp_docs.append(fut.result())
                except Exception as e:
                    mcp_errors.append(f"{lq[0]}: {e}")

        # Build structured Static Findings text block
        static_lines = [
            "<tier1_deterministic_static_audit>",
            f"Files scanned: {len(all_file_reports)} | Errors (P0/P1): {total_errors} | Warnings (P1/P2): {total_warnings} | Info (P3): {total_infos}",
        ]
        for rep in all_file_reports:
            static_lines.append(f"\n--- File: {rep.get('file_path')} ({rep.get('language')}) — {rep.get('total_violations')} findings ---")
            if not rep.get("violations"):
                static_lines.append("  No deterministic static violations detected.")
            for v in rep.get("violations", []):
                static_lines.append(
                    f"  - [{v.get('severity')}] {v.get('rule_name')} (Line {v.get('line')}): {v.get('message')}"
                )
        static_lines.append("</tier1_deterministic_static_audit>")
        static_xml = "\n".join(static_lines)

        # Build structured Microsoft Learn MCP Grounding XML block
        mcp_lines = [
            "<microsoft_learn_mcp_grounding source=\"https://learn.microsoft.com/api/mcp\">",
            f"Live MCP queries executed: {len(mcp_docs)} (errors: {len(mcp_errors)})",
        ]
        source_urls: List[Dict[str, str]] = []
        seen_urls = set()
        for doc_group in mcp_docs:
            mcp_lines.append(f"\n### Topic: {doc_group['topic']} (Query: `{doc_group['query']}`)")
            for h in doc_group.get("hits", []):
                title = h.get("title") or "Microsoft Learn"
                url = h.get("url") or ""
                excerpt = h.get("excerpt") or ""
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    source_urls.append({"title": title, "url": url})
                mcp_lines.append(f"- **[{title}]({url})**\n  {excerpt}")
        mcp_lines.append("</microsoft_learn_mcp_grounding>")
        mcp_xml = "\n".join(mcp_lines)

        return {
            "elapsed_sec": round(time.time() - t0, 2),
            "files_scanned": len(all_file_reports),
            "total_errors": total_errors,
            "total_warnings": total_warnings,
            "total_infos": total_infos,
            "unique_rules": unique_rules,
            "file_reports": all_file_reports,
            "mcp_queries_count": len(mcp_docs),
            "mcp_errors": mcp_errors,
            "mcp_sources": source_urls,
            "static_xml": static_xml,
            "mcp_xml": mcp_xml,
        }

    @staticmethod
    def _index_single_file_neutral(content: str, fname: str, lang: str) -> Dict[str, Any]:
        """
        Neutral AST / structural indexer with ZERO speculative severity claims or anchoring bias.
        Extracts strictly mechanical YAML parse facts, control inventory (exact type@version & Variant),
        observed data-source/connector signals, and formula hotspot coordinates (Control.Property @ Line N).
        """
        lines = content.splitlines()
        mechanical_errors: List[Dict[str, Any]] = []
        control_type_counts: Dict[str, int] = {}
        formula_hotspots: List[str] = []
        observed_connectors: List[str] = []
        observed_tables: List[str] = []
        total_controls = 0

        is_pa_yaml = lang in ("payaml", "fxyaml", "yaml") and any(
            k in content
            for k in ("Control:", "Screens:", "Properties:", "Children:", " As Screen:", " As Button:", "GroupContainer@")
        )

        # Observe factual connector/data-source signals (strictly descriptive, no verdict)
        if re.search(r'\b(?:mc_|cr[0-9a-f]{3,5}_)[a-zA-Z0-9_]+\b', content):
            observed_connectors.append("Dataverse (custom logical/prefix columns detected, e.g. mc_*/cr*_)")
        if re.search(r'\b(?:statecode|statuscode|Dataverse|Choices\s*\(|Relate\s*\(|Unrelate\s*\()', content):
            if not any("Dataverse" in x for x in observed_connectors):
                observed_connectors.append("Dataverse (Relate/Unrelate/Choices/statecode patterns detected)")
        if re.search(r'\b(?:SharePointIntegration|Office365Users|Office365Outlook)\b', content):
            for conn in ("SharePointIntegration", "Office365Users", "Office365Outlook"):
                if re.search(rf'\b{conn}\b', content):
                    observed_connectors.append(f"Connector: {conn}")
        if re.search(r'\b[A-Za-z0-9_]+\.Run\s*\(', content):
            flows = sorted(set(re.findall(r'\b([A-Za-z0-9_]+)\.Run\s*\(', content)))[:10]
            observed_connectors.append(f"Power Automate Flows: {', '.join(flows)}")
        if re.search(r'sharepoint\.com', content, re.IGNORECASE):
            observed_connectors.append("SharePoint URL reference detected")
        if re.search(r'\bdbo\.|SQL\b', content):
            observed_connectors.append("SQL reference detected")

        if is_pa_yaml:
            ctrl_stack: List[Dict[str, Any]] = []
            current_prop_name: Optional[str] = None
            current_prop_line = 0
            current_prop_indent = -1
            current_prop_buf: List[str] = []

            fx_markers = (
                "Filter", "LookUp", "Search", "Switch", "ForAll", "Patch", "UpdateIf",
                "Remove", "RemoveIf", "Relate", "Unrelate", "SubmitForm", "With",
                "Concurrent", "IfError", "Errors", "Refresh", "ClearCollect", "Collect",
                "UpdateContext", "Set", "Navigate", "Reset", "SortByColumns",
            )
            fx_marker_re = re.compile(r'\b(' + '|'.join(fx_markers) + r')\s*\(', re.IGNORECASE)
            in_op_re = re.compile(r'\s+in\s+', re.IGNORECASE)

            def _flush_neutral_prop():
                nonlocal current_prop_name, current_prop_buf
                if not current_prop_name or not current_prop_buf:
                    current_prop_name = None
                    current_prop_buf = []
                    return
                prop_text = "\n".join(current_prop_buf)
                p_name = current_prop_name
                p_line = current_prop_line
                ctrl_nm = ctrl_stack[-1]["name"] if ctrl_stack else "Root"
                hits = list(dict.fromkeys(m.group(1) for m in fx_marker_re.finditer(prop_text)))
                if in_op_re.search(prop_text) and any(h.lower() in ("filter", "lookup", "switch") for h in hits):
                    hits.append("in-operator")
                if hits and (p_name in ("Items", "OnSelect", "OnChange", "OnVisible", "OnHidden", "OnStart", "Formulas", "Default", "DefaultSelectedItems", "DisplayMode", "Visible") or len(prop_text) > 120):
                    if len(formula_hotspots) < 80:
                        formula_hotspots.append(
                            f"{ctrl_nm}.{p_name} @ Line {p_line} ({len(current_prop_buf)} lines) [uses: {', '.join(hits[:12])}]"
                        )
                current_prop_name = None
                current_prop_buf = []

            def _pop_neutral_ctrls(cur_indent: int):
                while ctrl_stack and cur_indent <= ctrl_stack[-1]["indent"]:
                    popped = ctrl_stack.pop()
                    ctype = popped["type"] or "Unknown"
                    if popped.get("variant"):
                        ctype = f"{ctype} [Variant={popped['variant']}]"
                    control_type_counts[ctype] = control_type_counts.get(ctype, 0) + 1

            for idx, line in enumerate(lines, start=1):
                if not line.strip() or line.strip().startswith("#"):
                    if current_prop_name is not None:
                        current_prop_buf.append(line)
                    continue

                lead_ws = line[:len(line) - len(line.lstrip(" \t"))]
                if "\t" in lead_ws:
                    mechanical_errors.append({
                        "code": "YAML_TAB_INDENT",
                        "line": idx,
                        "message": "Leading tab character in YAML indentation (guaranteed YAML parse error)."
                    })

                indent = len(line) - len(line.lstrip(" "))
                stripped = line.strip()

                if current_prop_name is not None:
                    if indent > current_prop_indent:
                        current_prop_buf.append(stripped)
                        continue
                    else:
                        _flush_neutral_prop()

                m_classic = re.match(r'^([\w\-]+)\s+As\s+([\w\-\./]+)(?:\.([\w\-]+))?\s*:', stripped)
                if m_classic:
                    _pop_neutral_ctrls(indent)
                    total_controls += 1
                    ctrl_stack.append({
                        "indent": indent,
                        "name": m_classic.group(1),
                        "type": m_classic.group(2),
                        "variant": m_classic.group(3) or "",
                    })
                    continue

                m_pa_item = re.match(r'^-\s+([\w\-]+)\s*:', stripped)
                if m_pa_item:
                    _pop_neutral_ctrls(indent)
                    total_controls += 1
                    ctrl_stack.append({
                        "indent": indent,
                        "name": m_pa_item.group(1),
                        "type": "Unknown",
                        "variant": "",
                    })
                    continue

                m_pa_ctrl = re.match(r'^Control\s*:\s*([A-Za-z0-9_/\-\.@]+)', stripped)
                if m_pa_ctrl and ctrl_stack:
                    ctrl_stack[-1]["type"] = m_pa_ctrl.group(1)
                    continue

                m_variant = re.match(r'^Variant\s*:\s*([A-Za-z0-9_\-]+)', stripped)
                if m_variant and ctrl_stack:
                    ctrl_stack[-1]["variant"] = m_variant.group(1)
                    continue

                if stripped in ("Properties:", "Children:"):
                    continue

                m_prop = re.match(r'^([A-Za-z0-9_]+)\s*:\s*(.*)$', stripped)
                if m_prop:
                    p_name = m_prop.group(1)
                    p_val = m_prop.group(2).strip()
                    if p_name in ("OnSelect", "OnChange", "OnVisible", "OnHidden", "OnStart", "Items") and p_val:
                        if p_val not in ("|-", ">-", "|", ">") and not p_val.startswith("="):
                            mechanical_errors.append({
                                "code": "YAML_MISSING_EQ_PREFIX",
                                "line": idx,
                                "message": f"Single-line formula property '{p_name}' lacks leading '=' prefix."
                            })
                    if p_val in ("|-", ">-", "|", ">"):
                        current_prop_name = p_name
                        current_prop_line = idx
                        current_prop_indent = indent
                        current_prop_buf = []
                    elif p_val:
                        current_prop_name = p_name
                        current_prop_line = idx
                        current_prop_indent = indent
                        current_prop_buf = [p_val]
                        _flush_neutral_prop()

            _flush_neutral_prop()
            _pop_neutral_ctrls(-1)

        elif lang in ("powershell", "ps1", "psm1"):
            # For PowerShell, check mechanical syntax parse errors only (no noisy heuristic opinions)
            ps_check = PowerShellStaticAnalyzer.analyze_script(content, fname)
            for v in ps_check:
                if v.get("severity") == "ParseError":
                    mechanical_errors.append({
                        "code": v.get("rule_name") or "PS_PARSE_ERROR",
                        "line": v.get("line") or 1,
                        "message": v.get("message") or "",
                    })

        return {
            "file_path": fname,
            "language": lang,
            "line_count": len(lines),
            "total_controls": total_controls,
            "control_type_counts": control_type_counts,
            "observed_connectors": observed_connectors,
            "observed_tables": observed_tables,
            "formula_hotspots": formula_hotspots,
            "mechanical_errors": mechanical_errors,
        }

    def build_neutral_ast_index(self, files_to_audit: List[Dict[str, str]]) -> Dict[str, Any]:
        """
        Phase 1 Neutral Structural / AST Indexer for Agentic MCP Auditing.
        Produces strictly factual, non-judgmental structural metadata (control inventory,
        exact types/versions/variants, observed data-source signals, formula coordinate map,
        and guaranteed mechanical syntax errors only) with ZERO noisy regex severity guesses
        and ZERO blind static RAG pre-fetch.
        """
        t0 = time.time()
        file_indices: List[Dict[str, Any]] = []
        total_mechanical_errors = 0
        total_controls_all = 0

        for f_item in files_to_audit:
            fname = f_item.get("name") or f_item.get("path") or "inline.pa.yaml"
            content = f_item.get("content") or ""
            if not content.strip():
                continue
            lang = self._detect_language(content, fname)
            idx_rep = self._index_single_file_neutral(content, fname, lang)
            file_indices.append(idx_rep)
            total_mechanical_errors += len(idx_rep.get("mechanical_errors", []))
            total_controls_all += idx_rep.get("total_controls", 0)

        xml_lines = [
            "<neutral_structural_index>",
            f"Files indexed: {len(file_indices)} | Total controls: {total_controls_all} | Mechanical parse errors: {total_mechanical_errors}",
            "NOTE: This index is strictly descriptive (factual AST coordinates and types). It makes NO claims about delegation, best practices, or styling rules; verify every platform rule live via Microsoft Learn MCP tools.",
        ]
        for rep in file_indices:
            xml_lines.append(
                f"\n--- File: {rep['file_path']} (lang={rep['language']}, lines={rep['line_count']}, controls={rep['total_controls']}) ---"
            )
            if rep["observed_connectors"]:
                xml_lines.append("  Observed data-source / connector signals: " + " | ".join(rep["observed_connectors"]))
            if rep["control_type_counts"]:
                top_ctrls = sorted(rep["control_type_counts"].items(), key=lambda kv: (-kv[1], kv[0]))
                xml_lines.append("  Control inventory (Type@Version [Variant]: count):")
                for ct, cnt in top_ctrls:
                    xml_lines.append(f"    - {ct}: {cnt}")
            if rep["mechanical_errors"]:
                xml_lines.append("  Mechanical syntax errors (100% deterministic):")
                for me in rep["mechanical_errors"][:30]:
                    xml_lines.append(f"    - [{me['code']}] Line {me['line']}: {me['message']}")
            if rep["formula_hotspots"]:
                xml_lines.append("  Formula hotspot coordinate map (neutral, no verdict):")
                for hs in rep["formula_hotspots"]:
                    xml_lines.append(f"    - {hs}")
        xml_lines.append("</neutral_structural_index>")

        return {
            "elapsed_sec": round(time.time() - t0, 3),
            "files_scanned": len(file_indices),
            "total_controls": total_controls_all,
            "total_mechanical_errors": total_mechanical_errors,
            "file_indices": file_indices,
            "index_xml": "\n".join(xml_lines),
        }

    def generate_markdown_report(self, audit_result: Dict[str, Any]) -> str:
        """Formats the audit findings into a clean, professional Markdown report."""
        fp = audit_result.get("file_path") or "Uploaded Code Snippet"
        lang = audit_result.get("language", "generic").upper()
        total = audit_result.get("total_violations", 0)
        errs = audit_result.get("error_count", 0)
        warns = audit_result.get("warning_count", 0)
        infos = audit_result.get("info_count", 0)

        lines = [
            f"# Microsoft Best Practice Audit Report",
            f"**Target:** `{fp}` | **Language:** {lang} | **Duration:** {audit_result.get('analysis_duration_sec', 0)}s",
            "",
            "## Compliance Summary",
            f"- **Total Findings:** {total}",
            f"- **Errors (P0/P1):** {errs}",
            f"- **Warnings (P2):** {warns}",
            f"- **Informational (P3):** {infos}",
        ]
        rs = audit_result.get("repair_syntax")
        if isinstance(rs, dict) and rs.get("available"):
            rs_state = "PASS" if rs.get("passed") else ("FIXABLE" if rs.get("ok") else "FAIL")
            lines.append(f"- **Repair-Syntax.ps1 ({rs.get('type')}):** `{rs_state}` ({len(rs.get('planned_fixes') or [])} planned fix(es), {len(rs.get('errors') or [])} error(s), {rs.get('duration_sec', 0)}s)")
        lines.append("")

        if total == 0:
            lines.append("`PASS`: No best-practice violations detected! The code conforms to official Microsoft standards.")
            return "\n".join(lines)

        lines.append("## Detailed Findings & Microsoft Learn Grounding\n")

        guidance = audit_result.get("rule_guidance", {})
        for idx, v in enumerate(audit_result.get("violations", []), start=1):
            rule = v.get("rule_name")
            sev = v.get("severity")
            line = v.get("line")
            col = v.get("column")
            msg = v.get("message")
            badge = "CRITICAL" if sev in ("Error", "ParseError") else ("WARNING" if sev == "Warning" else "INFO")

            lines.append(f"### {idx}. [{badge}] `{rule}` (Line {line}, Col {col})")
            lines.append(f"**Diagnostic:** {msg}")

            if v.get("suggested_corrections"):
                lines.append(f"**Quick Fix:** `{v.get('suggested_corrections')[0]}`")

            rule_info = guidance.get(rule)
            if rule_info:
                if rule_info.get("reference_url"):
                    lines.append(f"**Official Microsoft Reference:** [{rule_info.get('reference_url')}]({rule_info.get('reference_url')})")
                if rule_info.get("official_guidance"):
                    lines.append(f"> **Microsoft Learn Guidance:** {rule_info.get('official_guidance')[:300]}...")
                if rule_info.get("verified_code_sample"):
                    lines.append("```powershell\n# Microsoft Verified Pattern\n" + rule_info.get("verified_code_sample")[:250] + "\n```")

            lines.append("")

        return "\n".join(lines)

    def _detect_language(self, code_text: str, file_path: Optional[str]) -> str:
        if file_path:
            ext = os.path.splitext(file_path)[1].lower()
            if ext in (".ps1", ".psm1", ".psd1"):
                return "powershell"
            if ext == ".json":
                return "fxjson" if _looks_like_fxjson(code_text) else "json"
            if ".pa.yaml" in file_path.lower():
                return "payaml"
            if ".fx.yaml" in file_path.lower():
                return "fxyaml"
            if ext in (".yaml", ".yml"):
                return "yaml"

        if _looks_like_fxjson(code_text):
            return "fxjson"
        if (code_text or "").strip().startswith(("{", "[")) and '"' in code_text:
            try:
                json.loads(code_text)
                return "json"
            except Exception:
                pass
        if "As Button:" in code_text or "As Screen:" in code_text or "App As" in code_text or "Control:" in code_text:
            return "payaml"
        if "Invoke-Expression" in code_text or "Write-Host" in code_text or "Get-ChildItem" in code_text or "$PSScriptRoot" in code_text:
            return "powershell"
        if "steps:" in code_text or "task:" in code_text:
            return "yaml"

        return "powershell"


_auditor_instance: Optional[MicrosoftBestPracticeAuditor] = None


def get_auditor() -> MicrosoftBestPracticeAuditor:
    global _auditor_instance
    if _auditor_instance is None:
        _auditor_instance = MicrosoftBestPracticeAuditor()
    return _auditor_instance


if __name__ == "__main__":
    print("Testing Microsoft Best Practice Auditor (Hybrid Architecture)...")
    auditor = get_auditor()

    # Test sample PowerShell with common anti-patterns
    sample_ps1 = """
param($Path)
$items = Get-ChildItem -Path $Path
Write-Host "Found items: $items"
Invoke-Expression "cmd.exe /c echo $items"
try {
    $data = Import-Csv "invalid.csv"
} catch {
}
"""
    print("\n--- Auditing PowerShell Sample ---")
    res_ps = auditor.audit_code(sample_ps1, file_path="sample_bad_script.ps1")
    report_ps = auditor.generate_markdown_report(res_ps)
    print(report_ps)

    # Test sample Power Apps Modern YAML with PA2108 violation
    sample_yaml = """
App As Appinfo:
Screen1 As Screen:
    ButtonSubmit As Button:
        Color: RGBA(255, 255, 255, 1)
        Fill: RGBA(0, 120, 212, 1)
        RadiusTopLeft: 8
        Text: "Submit Order"
"""
    print("\n--- Auditing Power Apps Modern YAML Sample ---")
    res_yaml = auditor.audit_code(sample_yaml, file_path="Screen1.pa.yaml")
    report_yaml = auditor.generate_markdown_report(res_yaml)
    print(report_yaml)

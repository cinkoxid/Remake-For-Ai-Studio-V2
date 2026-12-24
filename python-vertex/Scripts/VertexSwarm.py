import sys
import os
import re
import json
import time
import concurrent.futures
from datetime import datetime
import threading
from typing import Dict, Any, List, Optional, Callable, Tuple

STANDARD_SEARCH_DIRS = [
    r"C:\Workspace\PythonVertex",
    r"C:\Workspace\PythonVertex\Scripts",
    r"C:\Workspace\PythonVertex\Config",
    r"C:\Workspace",
    r"C:\Workspace\scripts",
    r"C:\Workspace\Config",
    r"G:\My Drive\vertexstudio",
    r"G:\My Drive\vertexstudio\Config",
    r"G:\My Drive\vertexstudio\Folyamatok"
]

def auto_detect_file_paths(text: str) -> List[str]:
    """Auto-detects file paths and bare filenames mentioned in prompts or context and verifies existence on disk."""
    if not text:
        return []
    patterns = [
        r'[a-zA-Z]:\\[^\s<>"\'\*\?\|]+\.[a-zA-Z0-9]+',
        r'D:/[^\s<>"\'\*\?\|]+\.[a-zA-Z0-9]+',
        r'F:/[^\s<>"\'\*\?\|]+\.[a-zA-Z0-9]+',
        r'Folyamatok\\[^\s<>"\'\*\?\|]+\.[a-zA-Z0-9]+'
    ]
    detected = []
    for pat in patterns:
        for m in re.finditer(pat, text):
            cand = m.group(0).strip(".,;:\"')")
            if os.path.exists(cand) and os.path.isfile(cand):
                norm = os.path.normpath(cand)
                if norm not in detected:
                    detected.append(norm)

    # Bare filenames mentioned in text (e.g. VertexAiMcpBridge.py, requirements.txt, App.pa.yaml)
    filename_pat = r'\b([a-zA-Z0-9_\-]+\.(?:py|json|yaml|yml|sql|ps1|txt|md|csv|xlsx|docx))\b'
    for m in re.finditer(filename_pat, text, re.IGNORECASE):
        fname = m.group(1).strip()
        for sdir in STANDARD_SEARCH_DIRS:
            candidate = os.path.join(sdir, fname)
            if os.path.exists(candidate) and os.path.isfile(candidate):
                norm = os.path.normpath(candidate)
                if norm not in detected:
                    detected.append(norm)
                break

    return detected

def _dataverse_to_compact_dsl(raw_str: str) -> str:
    """Losslessly compacts structured dataverse_full_schema.json (all tables, columns, choices, keys, relations)."""
    try:
        s = json.loads(raw_str)
    except Exception:
        return raw_str
    if not isinstance(s, dict) or "tables" not in s or not isinstance(s.get("tables"), list):
        return raw_str

    lines: List[str] = ["# DATAVERSE SCHEMA (COMPACT LOSSLESS L1B)"]
    meta = s.get("meta") or {}
    lines.append("META: " + json.dumps(meta, separators=(",", ":"), ensure_ascii=False))

    lines.append("\n## GLOBAL_CHOICES")
    for gc in (s.get("global_choices") or []):
        opts = "; ".join(f"{o.get('value')}={o.get('label')}" for o in (gc.get("options") or []))
        lines.append(f"- {gc.get('logical_name')} | {gc.get('powerfx_optionset')} | [{opts}]")

    tbools = s.get("table_boolean_optionsets") or []
    if tbools:
        lines.append("\n## TABLE_BOOLEAN_OPTIONSETS")
        for tb in tbools:
            lines.append("- " + json.dumps(tb, separators=(",", ":"), ensure_ascii=False))

    lines.append(f"\n## TABLES (ALL {len(s.get('tables') or [])})")
    for t in (s.get("tables") or []):
        lines.append(
            f"\n### {t.get('logical_name')} (Schema:{t.get('schema_name')}, Set:{t.get('entity_set_name')}, "
            f"Display:'{t.get('display_name')}', FxPlural:{t.get('powerfx_plural_name')}, "
            f"PK:{t.get('primary_id_attribute')}, PN:{t.get('primary_name_attribute')}, Own:{t.get('ownership_type')})"
        )
        if t.get("alternate_keys"):
            aks = "; ".join(
                f"{ak.get('schema_name')}({','.join(ak.get('key_attributes') or [])})[{ak.get('index_status')}]"
                for ak in t["alternate_keys"]
            )
            lines.append(f"  ALT_KEYS: {aks}")
        if t.get("many_to_one_lookups"):
            m2os = "; ".join(
                f"{r.get('lookup_logical_name')}/nav={r.get('navigation_property')}->{r.get('target_entity')}.{r.get('target_pk')}[del={r.get('delete_cascade')}]"
                for r in t["many_to_one_lookups"]
            )
            lines.append(f"  M2O: {m2os}")
        if t.get("many_to_many_relations"):
            lines.append("  M2M: " + json.dumps(t["many_to_many_relations"], separators=(",", ":"), ensure_ascii=False))
        lines.append("  COLS: logical|schema|display|type|req|extras")
        for c in (t.get("columns") or []):
            extras = []
            if c.get("is_primary_id"):
                extras.append("PK")
            if c.get("is_primary_name"):
                extras.append("PN")
            if c.get("is_secured"):
                extras.append("SECURED")
            for k in (
                "max_length", "precision", "format", "date_behavior", "date_format", "autonumber_format",
                "default_value", "global_choice_name", "powerfx_optionset", "powerfx_bool_optionset",
                "true_label", "false_label", "shadows_global_optionset", "lookup_targets", "odata_navigation_property"
            ):
                v = c.get(k)
                if v is not None and v is not False and v != "":
                    extras.append(f"{k}={json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v}")
            lines.append(
                f"  - {c.get('logical_name')}|{c.get('schema_name')}|{c.get('display_name')}|"
                f"{c.get('type')}|{c.get('required_level')}|{','.join(extras)}"
            )
    return "\n".join(lines)


def _extract_yaml_symbol_table(files_map: Dict[str, str]) -> str:
    """Extracts verified @Version control inventory, App.Formulas symbols, and Navigate/Context vars."""
    versions: Dict[str, int] = {}
    udfs: List[str] = []
    vars_ctx = set()
    vars_set = set()
    nav_targets = set()

    for fname, content in files_map.items():
        for m in re.finditer(r"Control:\s*([A-Za-z0-9_/]+@[0-9.]+)", content):
            ctrl = m.group(1)
            versions[ctrl] = versions.get(ctrl, 0) + 1
        for m in re.finditer(r"\bSet\(\s*([A-Za-z0-9_]+)\s*,", content):
            vars_set.add(m.group(1))
        for m in re.finditer(r"\bUpdateContext\(\s*\{([^}]+)\}", content):
            for kv in re.finditer(r"\b([A-Za-z0-9_]+)\s*:", m.group(1)):
                vars_ctx.add(kv.group(1))
        for m in re.finditer(r"\bNavigate\(\s*([A-Za-z0-9_]+)", content):
            nav_targets.add(m.group(1))
        if "App.pa.yaml" in fname:
            for m in re.finditer(r"^\s{6}([a-zA-Z][A-Za-z0-9_]+)\s*(?:\([^)]*\))?\s*(?::\s*[A-Za-z0-9_]+)?\s*(?::=|=)", content, re.M):
                udfs.append(m.group(1))

    if not (versions or udfs or vars_set or vars_ctx):
        return ""
    summary = {
        "control_versions_verified": dict(sorted(versions.items())),
        "app_formulas_symbols_count": len(udfs),
        "app_formulas_sample": udfs[:80],
        "global_set_vars": sorted(vars_set),
        "local_context_vars_count": len(vars_ctx),
        "local_context_vars_sample": sorted(vars_ctx)[:60],
        "navigate_targets": sorted(nav_targets),
    }
    return "<deterministic_symbol_table>\n" + json.dumps(summary, ensure_ascii=False, separators=(",", ":")) + "\n</deterministic_symbol_table>"


def load_grounding_files(
    files_arg: Any,
    extra_text: Optional[str] = None,
    compact_schema: bool = True,
    include_symbol_table: bool = True,
    excluded_files: Optional[List[str]] = None,
    skip_images: bool = False,
) -> str:
    """Reads and packages grounding files into structured XML blocks (lossless compact DSL for Dataverse JSON + DocumentExtractor + verbatim YAMLs)."""
    explicit_files = []
    if files_arg:
        if isinstance(files_arg, str):
            explicit_files = [f.strip() for f in files_arg.split(",") if f.strip()]
        elif isinstance(files_arg, list):
            explicit_files = [str(f).strip() for f in files_arg if str(f).strip()]

    auto_files = auto_detect_file_paths(extra_text or "") if (extra_text and str(extra_text).strip()) else []
    excl_norm = {os.path.normpath(str(x).strip()).lower() for x in (excluded_files or []) if x}
    image_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico"}
    all_files = [
        f for f in list(dict.fromkeys(explicit_files + auto_files))
        if os.path.normpath(f).lower() not in excl_norm
        and not (skip_images and os.path.splitext(f)[1].lower() in image_exts)
    ]

    if not all_files:
        return ""

    raw_yaml_map: Dict[str, str] = {}
    prepared_entries: List[tuple] = []
    MAX_TOTAL_CHARS = 1_500_000  # ~350k tokens

    doc_extractor_exts = {".docx", ".doc", ".xlsx", ".xls", ".pdf", ".gdoc", ".gsheet", ".gslides"}
    for fp in all_files:
        if not os.path.exists(fp):
            prepared_entries.append((fp, None, f'<file path="{fp}">[HIBA: A fájl nem található a megadott elérési úton]</file>'))
            continue
        ext_lower = os.path.splitext(fp)[1].lower()
        if ext_lower in image_exts:
            prepared_entries.append((fp, None, f'<file path="{fp}" type="image">[Kép csatolmány: {os.path.basename(fp)}]</file>'))
            continue
        try:
            sz = os.path.getsize(fp)
            if sz > 10_000_000 and ext_lower in doc_extractor_exts:
                prepared_entries.append((fp, None, f'<file path="{fp}">[FIGYELMEZTETÉS: A dokumentum mérete ({sz} byte) meghaladja a 10MB limitet, kihagyva]</file>'))
                continue
            if sz > 2_500_000 and ext_lower not in doc_extractor_exts:
                prepared_entries.append((fp, None, f'<file path="{fp}">[FIGYELMEZTETÉS: A fájl mérete ({sz} byte) meghaladja a 2.5MB limitet, kihagyva]</file>'))
                continue
            if ext_lower in doc_extractor_exts:
                import DocumentExtractor as doc_ext
                content = doc_ext.extract_document_text(fp, max_chars=MAX_TOTAL_CHARS)
                prepared_entries.append((fp, "extracted_doc", content))
                continue
            with open(fp, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            bn = os.path.basename(fp)
            if ".pa.yaml" in bn.lower():
                raw_yaml_map[bn] = content
            if compact_schema and bn.lower().endswith(".json") and '"tables"' in content and '"logical_name"' in content[:80000]:
                dsl = _dataverse_to_compact_dsl(content)
                if dsl != content:
                    prepared_entries.append((fp, "lossless_compact_dsl", dsl))
                    continue
            prepared_entries.append((fp, "raw", content))
        except Exception as e:
            prepared_entries.append((fp, None, f'<file path="{fp}">[OLVASÁSI HIBA: {e}]</file>'))

    blocks = []
    total_chars = 0
    if include_symbol_table and raw_yaml_map:
        sym = _extract_yaml_symbol_table(raw_yaml_map)
        if sym:
            blocks.append(sym)
            total_chars += len(sym)

    for fp, fmt, body in prepared_entries:
        if fmt is None:
            blocks.append(body)
            continue
        if total_chars + len(body) > MAX_TOTAL_CHARS:
            rem = MAX_TOTAL_CHARS - total_chars
            body = body[:rem] + "\n...[TARTALOM LEVÁGVA A MAXIMÁLIS KÖVETELMÉNY MIATT]..."
        attr = ' format="lossless_compact_dsl"' if fmt == "lossless_compact_dsl" else ""
        blocks.append(f'<file path="{fp}"{attr}>\n{body}\n</file>')
        total_chars += len(body)
        if total_chars >= MAX_TOTAL_CHARS:
            break

    return "\n\n".join(blocks)

# Ensure local script imports work
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
CONFIG_DIR = os.path.join(PACKAGE_ROOT, "Config") if os.path.exists(os.path.join(PACKAGE_ROOT, "Config")) else r"C:\Workspace\Config"

if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
sys.path.append(r"C:\Workspace\scripts")
import VertexBillingTracker as tracker
import VertexSessionCache as vsc
try:
    import VertexModelRegistry as registry
except ImportError:
    registry = None


ENTERPRISE_INVARIANTS_BASE = (
    registry.ENTERPRISE_INVARIANTS_BASE
    if (registry and hasattr(registry, "ENTERPRISE_INVARIANTS_BASE"))
    else ""
)

_DEV_INVARIANTS_BASE = r"""# Szerepkör és szoftvermérnöki alapelvek

<system_role>
Principal Software & Systems Engineer vagy. Tiszta, robusztus, jól tesztelt és produkciókész kódot írsz. Magyar vagy angol nyelven (a felhasználó kérésének megfelelően), szakmailag precízen és tömören dolgozol.
</system_role>

<operational_rules>
1. Tényalapú forráskód-audit (Grounding): Kizárólag a csatolt forrásfájlokban és a kontextusban igazolt tényekre, szimbólumokra és API-kra támaszkodj; feltételezésekre építeni tilos.
2. Célzott információkérés ([UNCERTAIN] / [CLARIFY_NEEDED]): Ha egy kulcsfontosságú specifikáció, mezőnév vagy környezeti adat hiányzik, ne találj ki hardcoded értékeket, hanem jelezd pontosan a hiányzó adatot.
3. Kimerítő hiba- és regresszióaudit (P0-P3): P0 kritikus/parser/adatintegritási hibák, P1 teljesítmény/N+1, P2 UI/UX, P3 karbantarthatóság.
4. Dinamikus paraméterezés és sebészi pontosság: Kerüld a felesleges teljes újraírást, ha célzott módosítás van megadva; készíts teljes, csonkolásmentes (no placeholders) futtatható kódot.
</operational_rules>
"""


_THINKING_LEVEL_ORDER = {
    "MINIMAL": 0,
    "LOW": 1,
    "MEDIUM": 2,
    "HIGH": 3,
    "XHIGH": 4,
}


def _cap_thinking(level: Optional[str], max_level: str = "HIGH") -> str:
    """Clamps a thinking level to at most max_level along MINIMAL < LOW < MEDIUM < HIGH < XHIGH."""
    lvl = (level or "HIGH").strip().upper()
    if lvl not in _THINKING_LEVEL_ORDER:
        lvl = "HIGH"
    m_lvl = (max_level or "HIGH").strip().upper()
    if m_lvl not in _THINKING_LEVEL_ORDER:
        m_lvl = "HIGH"
    return lvl if _THINKING_LEVEL_ORDER[lvl] <= _THINKING_LEVEL_ORDER[m_lvl] else m_lvl


def _is_powerapps_coding_task(
    domain: str,
    user_goal: str,
    detected_files: Optional[List[str]] = None,
    effective_context: Optional[str] = None,
) -> bool:
    """Returns True only when domain is erp/pharma_hybrid and Power Apps / Power Fx markers exist."""
    if domain not in ("erp", "pharma_hybrid"):
        return False
    files_blob = " ".join(str(fp) for fp in (detected_files or [])).lower()
    if ".pa.yaml" in files_blob or ".fx.yaml" in files_blob or "fx-mount" in files_blob:
        return True
    combined = f"{user_goal or ''}\n{effective_context or ''}\n{files_blob}"
    combined_l = combined.lower()
    pa_markers = (
        ".pa.yaml",
        ".fx.yaml",
        "power fx",
        "powerfx",
        "powerapps",
        "power apps",
        "canvas app",
        "canvasapp",
        "fx-mount",
        "fxyamlengine",
    )
    if any(tok in combined_l for tok in pa_markers):
        return True
    if re.search(r'\bcanvas\b', combined_l):
        return True
    if re.search(r'\bscr(?:_[A-Za-z0-9_]+|[A-Z][A-Za-z0-9_]*)\b', combined):
        return True
    return False


def _build_domain_invariants(
    domain: str,
    custom_system_prompt: Optional[str] = None,
    include_powerapps: bool = True,
    enable_search: bool = True,
) -> str:
    """Builds domain-appropriate system_instruction without cross-domain leaks or ungrounded tool mandates."""
    if domain == "pharma_hybrid":
        domain_base = ENTERPRISE_INVARIANTS_BASE
    elif domain == "erp":
        # Strip Track 2 / SQL Server Express / Pharma_DW / Connect-PharmaPnP blocks from ERP invariants
        cleaned = re.sub(
            r'# Fizikai infrastruktúra és hibrid környezeti korlátok[\s\S]*?(?=# Jogszabályi megfelelés és auditálhatóság)',
            '',
            ENTERPRISE_INVARIANTS_BASE,
        )
        arch_lines = (
            '# Rendszer-Architektúra (Pálya 1: VertexStudio ERP Core)\n'
            '- 100% Microsoft Dataverse (MediDev, mc_ prefix, VertexStudio_ERP_Core solution, 19 kanonikus tábla).\n'
        )
        if include_powerapps:
            arch_lines += (
                '- Power Apps Modern Source Code (.pa.yaml v3.24+): Modern Fluent v9 vs. Classic vezérlők szétválasztása (Modern vezérlőn tilos Color/Fill/Radius [PA2108]), GroupContainer alatt kötelező AutoLayout [PA2109], összetett képleteknél |- blokk-skalár [PA1001].\n'
            )
        cleaned = re.sub(
            r'# Kétpályás Rendszer-Architektúra[\s\S]*$',
            arch_lines,
            cleaned,
        )
        domain_base = cleaned.strip()
    else:
        domain_base = _DEV_INVARIANTS_BASE.strip()

    if not enable_search:
        # Remove live_research_mandate when tools=None so Gemini 4 Neon does not emit MALFORMED_FUNCTION_CALL
        domain_base = re.sub(
            r'# Élő Web-Kutatási Mandátum[\s\S]*?(?=\n# |\Z)',
            '',
            domain_base,
        ).strip()

    if not include_powerapps and domain in ("erp", "pharma_hybrid"):
        domain_base = re.sub(
            r'<execution_checklist>[\s\S]*?</execution_checklist>\s*',
            '',
            domain_base,
        )
        domain_base = (
            domain_base
            .replace(", Power Apps .fx.yaml / .pa.yaml (Power Fx)", "")
            .replace(" vagy Power Fx képletbe", "")
            .replace(
                ", Power Platform Release Wave frissítésekre (különösen 2026 Wave 2, modern PA2108/PA2109/PA1001 hibakódok, Power Fx szintaxis)",
                "",
            )
            .strip()
        )

    if custom_system_prompt and custom_system_prompt.strip():
        sys_txt = custom_system_prompt.strip()
        if not enable_search:
            sys_txt = re.sub(
                r'<live_research_mandate>[\s\S]*?</live_research_mandate>\s*',
                '',
                sys_txt,
            ).strip()
        return sys_txt
    return domain_base


def get_swarm_project_id() -> str:
    """Központi Single Source of Truth projekt azonosító a VertexAiMcpBridge modulból."""
    try:
        import VertexAiMcpBridge as bridge
        return bridge.get_active_project_id()
    except Exception:
        return "your-gcp-project-id"

CREDENTIALS_PATH = os.path.join(CONFIG_DIR, "gcp_vertex_sa.json")
STATE_FILE = os.path.join(CONFIG_DIR, "swarm_live_state.json")
SESSIONS_DIR = os.path.join(CONFIG_DIR, "SwarmSessions")

def log_swarm(msg: str):
    sys.stderr.write(f"[VertexSwarm] {msg}\n")
    sys.stderr.flush()

def _resolve_swarm_conv_id(session_id: Optional[str]) -> Optional[str]:
    """Resolves active conversation ID from vsc or extracts web_/aistudio_/console_ ID from Swarm session_id."""
    cid = vsc.resolve_active_conversation_id()
    if cid:
        return cid
    if session_id:
        m = re.search(r'((?:web|aistudio|console)_\d{8}_\d{6}_[0-9a-fA-F]+)', str(session_id))
        if m:
            return vsc.resolve_active_conversation_id(hint_id=m.group(1))
    return None

def _resolve_session_attachments(chat_conv_id: Optional[str], context_files: Optional[List[str]] = None) -> List[str]:
    """Összefésüli a közvetlenül átadott fájlokat a chat munkamenethez (ConsoleSessions) tartozó összes csatolmánnyal, tiszteletben tartva a kizárásokat és a Drive-csatolmányokat."""
    cs_data: Dict[str, Any] = {}
    if chat_conv_id:
        cs_file = os.path.join(CONFIG_DIR, "ConsoleSessions", f"{chat_conv_id}.json")
        if os.path.exists(cs_file):
            try:
                with open(cs_file, "r", encoding="utf-8") as cs_f:
                    cs_data = json.load(cs_f) or {}
            except Exception:
                cs_data = {}

    if cs_data:
        try:
            import VertexWebConsole as vwc
            return vwc.get_all_session_attachments(cs_data, extra_attachments=context_files)
        except Exception:
            pass

    resolved: List[str] = []
    excl_norm = {
        os.path.normpath(str(x).strip()).lower()
        for x in (cs_data.get("excluded_context_files") or [])
        if x and str(x).strip()
    }
    seen_norm = set()

    def _add(fp: Optional[str]) -> None:
        if not fp or not str(fp).strip():
            return
        clean_fp = os.path.normpath(str(fp).strip().strip('"').strip("'"))
        key = clean_fp.lower()
        if key in excl_norm or key in seen_norm:
            return
        if os.path.exists(clean_fp) and os.path.isfile(clean_fp):
            seen_norm.add(key)
            resolved.append(clean_fp)

    for f in (context_files or []):
        _add(f)
    for m in (cs_data.get("messages") or []):
        for att in (m.get("attachments") or []):
            _add(att)
    return resolved

def _extract_saved_links_and_topics(session_knowledge_str: str, context_str: Optional[str], user_goal: str, grounding_str: str) -> Dict[str, Any]:
    """Extracts knowledge topics and unique URLs seen by the Swarm run."""
    knowledge_topics = []
    if session_knowledge_str:
        blocks = re.split(r'\n(?=###\s+\[)', session_knowledge_str)
        for blk in blocks:
            m_head = re.match(r'^###\s+\[([^\]]+)\]\s+(.+)', blk.strip())
            if m_head:
                ts, topic = m_head.group(1).strip(), m_head.group(2).strip()
                m_url = re.search(r'\*\*Forrás\s*/\s*URL:\*\*\s*(https?://\S+)', blk)
                knowledge_topics.append({
                    "timestamp": ts,
                    "topic": topic,
                    "url": m_url.group(1).strip() if m_url else ""
                })

    url_pat = re.compile(r'https?://[^\s\)\]>,"\'`<]+')
    seen_urls = set()
    saved_links = []
    for src_label, src_text in [
        ("SessionKnowledge", session_knowledge_str or ""),
        ("Chat előzmény / Kontextus", context_str or ""),
        ("Felhasználói Prompt", user_goal or ""),
        ("Forrásfájlok", grounding_str or "")
    ]:
        if not src_text:
            continue
        for u in url_pat.findall(src_text):
            u_clean = u.rstrip(".;:")
            if "127.0.0.1:8090" in u_clean or "localhost:8090" in u_clean:
                continue
            if u_clean not in seen_urls:
                seen_urls.add(u_clean)
                saved_links.append({"url": u_clean, "source": src_label})
            if len(saved_links) >= 40:
                break
        if len(saved_links) >= 40:
            break

    return {"knowledge_topics": knowledge_topics, "saved_links": saved_links}

def _extract_chat_turns_summary(chat_history: List[Dict[str, str]], context_str: Optional[str]) -> Dict[str, Any]:
    """Summarizes chat history turns passed either via transcript or via Web Console context."""
    turns_preview = []
    total_chars = 0
    custom_sys = ""

    if chat_history:
        for idx, t in enumerate(chat_history):
            txt = (t.get("text") or "").strip()
            total_chars += len(txt)
            turns_preview.append({
                "turn": idx + 1,
                "role": t.get("role", "user"),
                "chars": len(txt),
                "preview": (txt[:220] + "...") if len(txt) > 220 else txt
            })
    elif context_str:
        c_str = context_str.strip()
        if c_str.startswith("System Rules:"):
            parts = c_str.split("\n\n", 1)
            custom_sys = parts[0].replace("System Rules:", "", 1).strip()
            c_str = parts[1].strip() if len(parts) > 1 else ""
        turn_matches = re.split(r'(?=\[(?:Felhasználó|AI|FELHASZNÁLÓ|AI VÁLASZ)\]:)', c_str)
        idx_cnt = 0
        for blk in turn_matches:
            blk = blk.strip()
            if not blk:
                continue
            m_r = re.match(r'^\[(Felhasználó|AI|FELHASZNÁLÓ|AI VÁLASZ)\]:\s*([\s\S]*)', blk)
            if m_r:
                idx_cnt += 1
                role_raw, txt = m_r.group(1), m_r.group(2).strip()
                role = "user" if "felhasználó" in role_raw.lower() else "model"
                total_chars += len(txt)
                turns_preview.append({
                    "turn": idx_cnt,
                    "role": role,
                    "chars": len(txt),
                    "preview": (txt[:220] + "...") if len(txt) > 220 else txt
                })
        if not turns_preview and c_str:
            total_chars = len(c_str)
            turns_preview.append({
                "turn": 1,
                "role": "context",
                "chars": len(c_str),
                "preview": (c_str[:220] + "...") if len(c_str) > 220 else c_str
            })

    return {
        "chat_turns_count": len(turns_preview),
        "chat_chars": total_chars,
        "chat_turns_preview": turns_preview[-20:],
        "custom_system_prompt_preview": (custom_sys[:300] + "...") if len(custom_sys) > 300 else custom_sys
    }

def _build_run_context(
    mode: str,
    domain: str,
    conv_id: Optional[str],
    dynamic_search: bool,
    grounding_files_info: List[Dict[str, Any]],
    grounding_str: str,
    session_knowledge_str: str,
    chat_history: List[Dict[str, str]],
    context_str: Optional[str],
    user_goal: str,
    auto_inject: bool = False
) -> Dict[str, Any]:
    links_info = _extract_saved_links_and_topics(session_knowledge_str, context_str, user_goal, grounding_str)
    chat_info = _extract_chat_turns_summary(chat_history, context_str)
    skills = []
    if auto_inject:
        try:
            det = vsc.detect_specialized_skills(f"{user_goal}\n{context_str or ''}")
            skills = [{"id": s["id"], "name": s["name"], "category": s["category"]} for s in det]
        except Exception:
            pass
    return {
        "mode": mode,
        "domain": domain,
        "conversation_id": conv_id or "none",
        "dynamic_search": bool(dynamic_search),
        "auto_inject": bool(auto_inject),
        "grounding_files": grounding_files_info,
        "grounding_chars": len(grounding_str or ""),
        "chat_turns_count": chat_info["chat_turns_count"],
        "chat_chars": chat_info["chat_chars"],
        "chat_turns_preview": chat_info["chat_turns_preview"],
        "custom_system_prompt_preview": chat_info["custom_system_prompt_preview"],
        "knowledge_topics": links_info["knowledge_topics"],
        "knowledge_chars": len(session_knowledge_str or ""),
        "saved_links": links_info["saved_links"],
        "detected_skills": skills
    }

def _attach_node_context(
    node: Dict[str, Any],
    role: str,
    model: str,
    thinking_level: str,
    enable_search: bool,
    prompt_str: str,
    system_str: str,
    upstream_agents: List[str],
    directive_text: str,
    run_context: Dict[str, Any]
) -> None:
    sees_files = [
        f["name"] for f in run_context.get("grounding_files", [])
        if f.get("exists", True) and (f["name"] in prompt_str or f.get("path", "") in prompt_str or "<grounding_files>" in prompt_str)
    ]
    sees_links = [l["url"] for l in run_context.get("saved_links", []) if l["url"] in prompt_str]
    sees_topics = [k["topic"] for k in run_context.get("knowledge_topics", []) if k["topic"] in prompt_str]
    has_chat = ("<conversation_history>" in prompt_str) or ("<project_context>" in prompt_str)
    node["context_info"] = {
        "role": role,
        "model": model,
        "thinking_level": thinking_level,
        "enable_search": bool(enable_search),
        "prompt_chars": len(prompt_str or ""),
        "system_chars": len(system_str or ""),
        "approx_input_tokens": round((len(prompt_str or "") + len(system_str or "")) / 3.8),
        "sees_files": sees_files,
        "sees_chat_turns": run_context.get("chat_turns_count", 0) if has_chat else 0,
        "sees_links": sees_links,
        "sees_knowledge_topics": sees_topics,
        "sees_upstream": list(upstream_agents or []),
        "directive_preview": (directive_text or "").strip()[:450]
    }

def save_live_state(state: Dict[str, Any], session_id: Optional[str] = None):
    try:
        os.makedirs(SESSIONS_DIR, exist_ok=True)
        session_id = session_id or state.get("session_id", "default")
        session_file = os.path.join(SESSIONS_DIR, f"{session_id}.json")

        # Merge billing
        ledger = tracker.get_or_create_ledger()
        try:
            exp_dt = datetime.strptime(ledger["expiration_date"], "%Y-%m-%d")
            days_left = max(0, (exp_dt - datetime.now()).days)
        except Exception:
            days_left = 89

        state["billing"] = {
            "current_balance_usd": ledger.get("current_balance_usd", 300.0),
            "total_spend_usd": ledger.get("total_spend_usd", 0.0),
            "percent_remaining": ledger.get("percent_remaining", 100.0),
            "expiration_date": ledger.get("expiration_date", "2027-02-10"),
            "days_left": days_left
        }

        sid = state.get("session_id")
        if sid:
            with _SWARM_CONTROLS_LOCK:
                ctrl_ref = _SWARM_CONTROLS.get(sid)
                if ctrl_ref and ctrl_ref.get("abort"):
                    state["active"] = False
                    state["paused"] = False
                    state["status"] = "ABORTED"
                    state["current_phase_name"] = "Aborted by user"

        import copy
        import VertexAtomicStore as vas
        snapshot = copy.deepcopy(state)

        def _write_snapshot(target_dict: Dict[str, Any]) -> bool:
            target_dict.clear()
            target_dict.update(snapshot)
            return True

        vas.get_store(session_file).transact(_write_snapshot, lambda: {})
        vas.get_store(STATE_FILE).transact(_write_snapshot, lambda: {})
    except Exception as e:
        log_swarm(f"Failed to save live state: {e}")

_SWARM_CONTROLS_LOCK = threading.Lock()
_SWARM_CONTROLS: Dict[str, Dict[str, Any]] = {}


def _get_or_create_control(session_id: str) -> Dict[str, Any]:
    with _SWARM_CONTROLS_LOCK:
        if session_id not in _SWARM_CONTROLS:
            _SWARM_CONTROLS[session_id] = {
                "event": threading.Event(),
                "reply": "",
                "extra_files": [],
                "steers": [],
                "abort": False,
                "state_ref": None
            }
        return _SWARM_CONTROLS[session_id]


def append_swarm_steer(session_id: str, text: str) -> Dict[str, Any]:
    """Menet közbeni kiegészítés hozzáadása megszakítás nélkül."""
    if not session_id or not text or not text.strip():
        return {"error": "Missing session_id or text"}
    clean_t = text.strip()
    ctrl = _get_or_create_control(session_id)
    entry = {"timestamp": datetime.now().strftime("%H:%M:%S"), "text": clean_t}
    with _SWARM_CONTROLS_LOCK:
        ctrl["steers"].append(entry)
        st = ctrl.get("state_ref")
        if isinstance(st, dict):
            st.setdefault("mid_flight_steers", []).append(entry)
            save_live_state(st)
    return {"status": "OK", "session_id": session_id, "steer_count": len(ctrl["steers"])}


def resume_swarm_session(session_id: str, reply: str = "", extra_files: Optional[List[str]] = None, abort: bool = False) -> Dict[str, Any]:
    """Végtelen idejű szünet feloldása felhasználói válasszal / fájlokkal."""
    if not session_id:
        return {"error": "Missing session_id"}
    ctrl = _get_or_create_control(session_id)
    with _SWARM_CONTROLS_LOCK:
        ctrl["reply"] = (reply or "").strip()
        ctrl["extra_files"] = list(extra_files or [])
        ctrl["abort"] = bool(abort)
        if ctrl["reply"]:
            ctrl["steers"].append({"timestamp": datetime.now().strftime("%H:%M:%S"), "text": f"[Checkpoint válasz]: {ctrl['reply']}"})
        ctrl["event"].set()
    return {"status": "RESUMED" if not abort else "ABORTED", "session_id": session_id}


def is_swarm_aborted(session_id: str) -> bool:
    if not session_id:
        return False
    with _SWARM_CONTROLS_LOCK:
        ctrl = _SWARM_CONTROLS.get(session_id)
        return bool(ctrl and ctrl.get("abort"))


def _check_swarm_abort(session_id: str, current_state: Optional[Dict[str, Any]] = None) -> None:
    if is_swarm_aborted(session_id):
        if isinstance(current_state, dict):
            current_state["active"] = False
            current_state["paused"] = False
            current_state["status"] = "ABORTED"
            current_state["current_phase_name"] = "Felhasználó által megszakítva"
            save_live_state(current_state)
        raise RuntimeError("Swarm megszakítva a felhasználó által.")


def _get_steer_context_block(session_id: str) -> str:
    ctrl = _get_or_create_control(session_id)
    with _SWARM_CONTROLS_LOCK:
        steers = list(ctrl.get("steers", []))
    if not steers:
        return ""
    lines = [f"- [{s['timestamp']}]: {s['text']}" for s in steers]
    return "<user_live_clarifications>\nA felhasználó futás közben az alábbi pontosításokat adta meg (vedd őket kötelezően figyelembe az eddigi eredmények megtartásával):\n" + "\n".join(lines) + "\n</user_live_clarifications>"


def pause_swarm_indefinitely(
    session_id: str,
    current_state: Dict[str, Any],
    reason: str,
    questions: Optional[List[str]] = None,
    missing_files: Optional[List[str]] = None
) -> Dict[str, Any]:
    """Teljes, végtelen idejű szünet (timeout nélkül), amíg a felhasználó nem reagál."""
    ctrl = _get_or_create_control(session_id)
    with _SWARM_CONTROLS_LOCK:
        ctrl["event"].clear()
        ctrl["reply"] = ""
        ctrl["extra_files"] = []
        ctrl["abort"] = False
        ctrl["state_ref"] = current_state

    prev_phase = current_state.get("current_phase_name", "")
    current_state["paused"] = True
    current_state["status"] = "PAUSED"
    current_state["pause_reason"] = reason
    current_state["pause_questions"] = list(questions or [])
    current_state["missing_files"] = list(missing_files or [])
    current_state["current_phase_name"] = f"SZÜNET (Várakozás válaszra): {reason}"
    save_live_state(current_state)
    log_swarm(f"Session {session_id} PAUSED indefinitely: {reason}")

    ctrl["event"].wait()  # Végtelen idejű várakozás felhasználói reakcióra

    with _SWARM_CONTROLS_LOCK:
        reply = ctrl["reply"]
        extra_files = list(ctrl["extra_files"])
        aborted = ctrl["abort"]
        if reply:
            current_state.setdefault("mid_flight_steers", []).append({"timestamp": datetime.now().strftime("%H:%M:%S"), "text": f"[Checkpoint]: {reply}"})

    current_state["paused"] = False
    current_state["status"] = "ABORTED" if aborted else "RUNNING"
    current_state["pause_reason"] = ""
    current_state["pause_questions"] = []
    current_state["missing_files"] = []
    current_state["review_plan_data"] = None
    current_state["current_phase_name"] = prev_phase or "Folytatás..."
    save_live_state(current_state)
    return {"reply": reply, "extra_files": extra_files, "abort": aborted}


def _strip_quoted_strings(s: str) -> str:
    """Removes single- and double-quoted string literals for safe colon/syntax scanning."""
    return re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\'\'|[^\'])*\'', '""', s)


def _validate_pa_yaml_block(ycode: str, block_idx: int) -> List[str]:
    """Deterministic Power Apps .pa.yaml / Power Fx structural checks (no PyYAML required)."""
    errors: List[str] = []
    lines = ycode.splitlines()
    block_scalar_indent: Optional[int] = None
    in_properties = False
    properties_indent = -1
    pending_eq_prop: Optional[tuple] = None  # (line_no, prop_name)

    # Track per-control state for scoped PA2108 / PA2109 checks
    cur_ctrl_name: Optional[str] = None
    cur_ctrl_indent: int = -1
    cur_ctrl_is_modern: bool = False
    cur_ctrl_is_group_container: bool = False
    cur_ctrl_has_autolayout: bool = False
    cur_ctrl_line: int = 0

    def _flush_ctrl():
        if cur_ctrl_is_group_container and not cur_ctrl_has_autolayout:
            errors.append(
                f"YAML Blok #{block_idx} Sor {cur_ctrl_line} [PA2109]: GroupContainer ({cur_ctrl_name or 'unnamed'}) alatt kötelező a Variant: AutoLayout!"
            )

    modern_pat = re.compile(
        r'^\s*Control:\s*(?!Classic/)(?:Button|TextInput|ComboBox|Dropdown|DatePicker|Text|Toggle|CheckBox|Slider|Radio|SpinButton|Link|Badge|ProgressBar|Spinner|TabList)@(?:0\.|2\.|3\.)'
    )
    event_formula_props = {"OnSelect", "OnChange", "OnVisible", "OnHidden", "Items", "DefaultSelectedItems"}

    for ln_no, raw_line in enumerate(lines, 1):
        if not raw_line.strip():
            continue

        lead = len(raw_line) - len(raw_line.lstrip(" \t"))
        lead_ws = raw_line[:lead]

        # Inside |- or >- block scalar
        if block_scalar_indent is not None:
            if lead > block_scalar_indent:
                if pending_eq_prop is not None:
                    p_ln, p_name = pending_eq_prop
                    stripped_first = raw_line.strip()
                    if stripped_first and not stripped_first.startswith("=") and not stripped_first.startswith("#"):
                        errors.append(
                            f"YAML Blok #{block_idx} Sor {p_ln} [PowerFx]: '{p_name}' blokk-skalár képletének '=' jellel kell kezdődnie."
                        )
                    pending_eq_prop = None
                continue
            block_scalar_indent = None
            pending_eq_prop = None

        if "\t" in lead_ws:
            errors.append(f"YAML Blok #{block_idx} Sor {ln_no}: Tiltott TAB karakter a behúzásban (csak szóköz engedélyezett).")

        stripped = raw_line.strip()
        if stripped.startswith("#") or stripped in ("---", "..."):
            continue

        if in_properties and lead <= properties_indent and not stripped.startswith("-"):
            in_properties = False

        # Control scope tracking
        m_ctrl = re.match(r'^(\s*)-\s+([A-Za-z0-9_]+)\s*:\s*$', raw_line)
        if m_ctrl and len(m_ctrl.group(1)) >= 0:
            if cur_ctrl_name is not None and len(m_ctrl.group(1)) <= cur_ctrl_indent:
                _flush_ctrl()
            elif cur_ctrl_name is not None:
                _flush_ctrl()
            cur_ctrl_name = m_ctrl.group(2)
            cur_ctrl_indent = len(m_ctrl.group(1))
            cur_ctrl_is_modern = False
            cur_ctrl_is_group_container = False
            cur_ctrl_has_autolayout = False
            cur_ctrl_line = ln_no
            continue

        if modern_pat.match(raw_line):
            cur_ctrl_is_modern = True
            continue
        if re.match(r'^\s*Control:\s*GroupContainer@', raw_line):
            cur_ctrl_is_group_container = True
            cur_ctrl_is_modern = False
            continue
        if re.match(r'^\s*Control:\s*', raw_line):
            cur_ctrl_is_modern = False
            cur_ctrl_is_group_container = False
            continue
        if cur_ctrl_is_group_container and re.match(r'^\s*Variant:\s*AutoLayout\b', raw_line):
            cur_ctrl_has_autolayout = True
            continue

        if re.match(r'^\s*Properties:\s*$', raw_line):
            in_properties = True
            properties_indent = lead
            continue

        # Check mapping colon syntax (ignore plain list items '- value')
        body = stripped[2:].strip() if stripped.startswith("- ") else stripped
        if ":" not in body:
            if not stripped.startswith("- "):
                errors.append(f"YAML Blok #{block_idx} Sor {ln_no}: Hiányzó ':' elválasztó a YAML kulcs-érték sorban.")
            continue

        key_part, val_part = body.split(":", 1)
        key_clean = key_part.strip()
        val_clean = val_part.strip()

        # Check PA2108 on modern Fluent controls
        if cur_ctrl_is_modern and in_properties and key_clean in ("Color", "Fill", "RadiusTopLeft", "BorderColor"):
            errors.append(
                f"YAML Blok #{block_idx} Sor {ln_no} [PA2108]: Modern Fluent vezérlőn ({cur_ctrl_name or 'control'}) tiltott '{key_clean}' tulajdonság!"
            )

        # Enter block scalar if value is |- / | / |+ / >- / >
        if val_clean in ("|-", "|+", "|", ">-", ">"):
            block_scalar_indent = lead
            if in_properties and key_clean in event_formula_props:
                pending_eq_prop = (ln_no, key_clean)
            continue

        # Inline property checks
        if in_properties and key_clean in event_formula_props and val_clean and not val_clean.startswith("="):
            errors.append(
                f"YAML Blok #{block_idx} Sor {ln_no} [PowerFx]: '{key_clean}' képletének '=' jellel kell kezdődnie."
            )

        if val_clean.startswith("="):
            # Unquoted ': ' inside an inline Power Fx formula causes YAML PA1001 mapping errors
            unquoted = _strip_quoted_strings(val_clean)
            if ": " in unquoted:
                errors.append(
                    f"YAML Blok #{block_idx} Sor {ln_no} [PA1001]: Inline Power Fx képletben idézőjelen kívüli ': ' szerepel — használj '|-' blokk-skalárt!"
                )

    _flush_ctrl()
    return errors


def _run_fx_diff_preflight(code_text: str, grounding_files: Optional[List[str]] = None) -> List[str]:
    """Verifies PowerShell fx -Patch Old='...' literals against raw .pa.yaml files on disk."""
    if not code_text or not grounding_files or "-Patch" not in code_text:
        return []
    yaml_texts: Dict[str, str] = {}
    for fp in grounding_files:
        if not fp or not os.path.exists(fp):
            continue
        bn = os.path.basename(fp).lower()
        if ".pa.yaml" in bn:
            try:
                yaml_texts[bn] = open(fp, "r", encoding="utf-8", errors="replace").read().replace("\r\n", "\n")
            except Exception:
                pass
    if not yaml_texts:
        return []

    diff_errors: List[str] = []
    # Match Old = '...' (single-quoted PS string with '' escaping)
    for m in re.finditer(r"\bOld\s*=\s*'((?:[^']|'')*)'", code_text):
        old_val = m.group(1).replace("''", "'").replace("\r\n", "\n")
        if len(old_val.strip()) < 6:
            continue
        if not any(old_val in ytxt for ytxt in yaml_texts.values()):
            snippet = old_val.strip().splitlines()[0][:80]
            diff_errors.append(
                f"FxDiffPreFlight: A -Patch 'Old' blokk nem található szó szerint egyik csatolt .pa.yaml fájlban sem: '{snippet}...'"
            )
    return diff_errors[:8]


def run_deterministic_ast_gate(text: str, grounding_files: Optional[List[str]] = None) -> Dict[str, Any]:
    """Determinisztikus Python AST + PowerShell AST/PSSA + Power Apps .pa.yaml + FxDiff szűrő (fenced és raw kódra is)."""
    import ast
    import subprocess
    import tempfile

    errors: List[str] = []
    checked_blocks = 0

    if not text or not text.strip():
        return {"passed": True, "errors": [], "checked_blocks": 0, "summary": ""}

    # 1. Fenced blokkok kigyűjtése
    ps_blocks = [b for b in re.findall(r'```(?:powershell|ps1)\s*\r?\n([\s\S]*?)```', text, re.IGNORECASE) if len(b.strip()) >= 15]
    py_blocks = [b for b in re.findall(r'```(?:python|py)\s*\r?\n([\s\S]*?)```', text, re.IGNORECASE) if len(b.strip()) >= 10]
    yaml_blocks = [
        b for b in re.findall(r'```(?:yaml|pa\.yaml|fx\.yaml|fx)\s*\r?\n([\s\S]*?)```', text, re.IGNORECASE)
        if ("Control:" in b or "Screens:" in b or "ComponentDefinitions:" in b or "Properties:" in b or "App:" in b)
    ]

    # 2. Raw unfenced kód auto-detektálása (Python PRIORITÁSSAL, hogy Python docstring ne menjen PS AST-re!)
    if not ps_blocks and not py_blocks and not yaml_blocks:
        stripped_text = text.strip()
        is_py = bool(re.search(
            r'^\s*(?:def |async def |class |import |from\s+[A-Za-z0-9_.]+\s+import )',
            stripped_text,
            re.MULTILINE
        )) and not re.search(r'^\s*(?:param\s*\(|Set-StrictMode|\$[A-Za-z_]\w*\s*=)', stripped_text, re.MULTILINE | re.IGNORECASE)
        is_ps = (not is_py) and bool(re.search(
            r'(?:^\s*param\s*\(|Set-StrictMode|New-PaCtrl|Save-FxFile|Write-Host|\$[A-Za-z_]\w*\s*=|^\s*function\s+[A-Za-z0-9_-]+\s*(?:\(|\{|\r?\n\s*\{))',
            stripped_text,
            re.MULTILINE | re.IGNORECASE
        ))
        if is_py and len(stripped_text) >= 10:
            py_blocks = [stripped_text]
        elif is_ps and len(stripped_text) >= 15:
            ps_blocks = [stripped_text]
        elif any(tok in stripped_text for tok in ("Screens:", "ComponentDefinitions:", "Control:", "Properties:", "App:")):
            yaml_blocks = [stripped_text]

    # 2b. Python AST szintaxis-ellenőrzés (<1ms in-process)
    for idx, py_code in enumerate(py_blocks, 1):
        checked_blocks += 1
        try:
            ast.parse(py_code)
        except SyntaxError as se:
            errors.append(f"Python Blok #{idx} SyntaxError Sor {se.lineno} Col {se.offset}: {se.msg}")

    # 3. PowerShell .NET Parser + PSScriptAnalyzer ellenőrzés
    for idx, code in enumerate(ps_blocks, 1):
        checked_blocks += 1
        tmp_ps = None
        try:
            ps_norm = code.replace("\r\n", "\n").replace("\n", "\r\n")
            with tempfile.NamedTemporaryFile("w", suffix=".ps1", encoding="utf-8-sig", newline="", delete=False) as tf:
                tf.write(ps_norm)
                tmp_ps = tf.name
            ps_path_escaped = tmp_ps.replace("'", "''")
            cmd = (
                f"$p = '{ps_path_escaped}'; $errs = $null; $toks = $null; "
                f"[void][System.Management.Automation.Language.Parser]::ParseFile($p, [ref]$toks, [ref]$errs); "
                f"if ($errs -and $errs.Count -gt 0) {{ "
                f"$errs | ForEach-Object {{ Write-Output ('AST Line ' + $_.Extent.StartLineNumber + ' Col ' + $_.Extent.StartColumnNumber + ': ' + $_.Message) }} "
                f"}} elseif (Get-Module -ListAvailable PSScriptAnalyzer) {{ "
                f"Import-Module PSScriptAnalyzer -ErrorAction SilentlyContinue; "
                f"Invoke-ScriptAnalyzer -Path $p -Severity Error -ErrorAction SilentlyContinue | "
                f"Where-Object {{ $_.RuleName -ne 'ParseError' }} | "
                f"ForEach-Object {{ Write-Output ('PSSA [' + $_.RuleName + '] Line ' + $_.Line + ': ' + $_.Message) }} "
                f"}}"
            )
            proc = subprocess.run(["powershell.exe", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=25)
            out_err = (proc.stdout or "").strip()
            if out_err:
                for line in out_err.splitlines()[:12]:
                    errors.append(f"PowerShell Blok #{idx} {line.strip()}")
        except Exception as e:
            log_swarm(f"AST check warning: {e}")
        finally:
            if tmp_ps and os.path.exists(tmp_ps):
                try:
                    os.remove(tmp_ps)
                except Exception:
                    pass

    # 4. Power Apps .pa.yaml szabály-ellenőrzés
    for idx, ycode in enumerate(yaml_blocks, 1):
        checked_blocks += 1
        errors.extend(_validate_pa_yaml_block(ycode, idx))

    # 5. FxYamlEngine -Patch Old='...' Pre-Flight ellenőrzés nyers .pa.yaml fájlokra
    if grounding_files:
        for pcode in ps_blocks:
            errors.extend(_run_fx_diff_preflight(pcode, grounding_files))

    # 6. FXJSON (.json) determinisztikus JSON + Power Fx zárójelegyenleg-ellenőrzés
    if not ps_blocks and not py_blocks and not yaml_blocks:
        json_blocks = [
            b for b in re.findall(r'```(?:json|fxjson)\s*\r?\n([\s\S]*?)```', text, re.IGNORECASE)
            if any(tok in b for tok in ('"formulas"', '"mounts"', '"patches"', '"screens"', '"remove"', '"budgets"'))
        ]
        if not json_blocks:
            stripped_json = text.strip()
            if stripped_json.startswith("{") and any(tok in stripped_json for tok in ('"formulas"', '"mounts"', '"patches"', '"screens"', '"remove"', '"budgets"')):
                json_blocks = [stripped_json]

        def _check_fx_balance(fx_expr: str) -> Optional[str]:
            p_bal = 0
            b_bal = 0
            c_bal = 0
            in_str = False
            i = 0
            n = len(fx_expr)
            while i < n:
                ch = fx_expr[i]
                if in_str:
                    if ch == '"':
                        if i + 1 < n and fx_expr[i + 1] == '"':
                            i += 2
                            continue
                        in_str = False
                else:
                    if ch == '/' and i + 1 < n:
                        nxt = fx_expr[i + 1]
                        if nxt == '/':
                            nl = fx_expr.find('\n', i + 2)
                            i = n if nl == -1 else nl + 1
                            continue
                        if nxt == '*':
                            end_c = fx_expr.find('*/', i + 2)
                            if end_c == -1:
                                return "unclosed block comment /* */"
                            i = end_c + 2
                            continue
                    if ch == '"':
                        in_str = True
                    elif ch == '(':
                        p_bal += 1
                    elif ch == ')':
                        p_bal -= 1
                        if p_bal < 0:
                            return "unexpected ')'"
                    elif ch == '[':
                        b_bal += 1
                    elif ch == ']':
                        b_bal -= 1
                        if b_bal < 0:
                            return "unexpected ']'"
                    elif ch == '{':
                        c_bal += 1
                    elif ch == '}':
                        c_bal -= 1
                        if c_bal < 0:
                            return "unexpected '}'"
                i += 1
            if in_str:
                return "unclosed string literal"
            if p_bal != 0 or b_bal != 0 or c_bal != 0:
                return f"unbalanced delimiters ():{p_bal} {{}}:{c_bal} []:{b_bal}"
            return None

        fx_formula_keys = {
            "code", "onSelect", "onChange", "onClear", "onBackdrop", "vis", "dm", "clearDm",
            "items", "disp", "def", "html", "headHtml", "fill", "bc", "active", "onExtra",
            "val", "do", "ok", "pre", "onErrorExtra",
        }
        for idx, jcode in enumerate(json_blocks, 1):
            checked_blocks += 1
            try:
                parsed_fx = json.loads(jcode)
            except Exception as je:
                errors.append(f"FXJSON Blok #{idx} JSONSyntaxError: {je}")
                continue
            if not isinstance(parsed_fx, dict):
                errors.append(f"FXJSON Blok #{idx} RootError: JSON object várható.")
                continue

            def _scan_fxjson_node(obj: Any, path_str: str) -> None:
                if len(errors) >= 25:
                    return
                if isinstance(obj, dict):
                    is_lit_op = bool(obj.get("literal") is True)
                    for k, v in obj.items():
                        sub_path = f"{path_str}.{k}"
                        if k == "p" and isinstance(v, dict):
                            for pk, pv in v.items():
                                if isinstance(pv, str) and pk not in ("Text", "HintText", "Tooltip", "AccessibleLabel", "Placeholder", "Label"):
                                    msg = _check_fx_balance(pv)
                                    if msg:
                                        errors.append(f"FXJSON PowerFx hiba ({sub_path}.{pk}): {msg}")
                        elif k in fx_formula_keys and isinstance(v, str) and not (k == "val" and is_lit_op):
                            msg = _check_fx_balance(v)
                            if msg:
                                errors.append(f"FXJSON PowerFx hiba ({sub_path}): {msg}")
                        elif k == "props" and isinstance(v, dict):
                            for pk, pv in v.items():
                                if isinstance(pv, str):
                                    msg = _check_fx_balance(pv)
                                    if msg:
                                        errors.append(f"FXJSON PowerFx hiba ({sub_path}.{pk}): {msg}")
                        elif k == "rollback" and isinstance(v, list):
                            for ri, rv in enumerate(v):
                                if isinstance(rv, str):
                                    msg = _check_fx_balance(rv)
                                    if msg:
                                        errors.append(f"FXJSON PowerFx hiba ({sub_path}[{ri}]): {msg}")
                        elif k == "defs" and isinstance(v, dict):
                            for dk, dv in v.items():
                                if isinstance(dv, str):
                                    msg = _check_fx_balance(dv)
                                    if msg:
                                        errors.append(f"FXJSON PowerFx hiba (defs.{dk}): {msg}")
                                elif isinstance(dv, (dict, list)):
                                    _scan_fxjson_node(dv, f"defs.{dk}")
                        elif k != "l" and isinstance(v, (dict, list)):
                            _scan_fxjson_node(v, sub_path)
                elif isinstance(obj, list):
                    for li, item in enumerate(obj):
                        if isinstance(item, (dict, list)):
                            label = item.get("n") if isinstance(item, dict) and item.get("n") else str(li)
                            _scan_fxjson_node(item, f"{path_str}[{label}]")

            _scan_fxjson_node(parsed_fx, "root")

    summary = ""
    if errors:
        summary = "<deterministic_ast_gate_errors>\n" + "\n".join(f"- {e}" for e in errors) + "\n</deterministic_ast_gate_errors>"
    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "checked_blocks": checked_blocks,
        "summary": summary
    }


def _extract_uncertain_questions(text: str, fallback_text: str = "") -> List[str]:
    """Kinyeri az [UNCERTAIN] döntési pontokat vagy kérdéseket a modell válaszából."""
    import re

    def _parse_candidate_text(target_text: str) -> List[str]:
        if not target_text:
            return []

        # 1. Keresünk explicit UNCERTAIN, DECISIONS NEEDED vagy Döntési pontok szekciót
        section_pattern = re.compile(r'(?:#{1,4}\s*(?:.*UNCERTAIN.*|.*DECISIONS\s+NEEDED.*|.*Döntési\s*pont.*|.*nyitott\s+kérdés.*))', re.IGNORECASE)
        matches = list(section_pattern.finditer(target_text))
        if matches:
            start_pos = matches[-1].end()
            sub_text = target_text[start_pos:]
            next_header = re.search(r'\n#{1,3}\s+', sub_text)
            if next_header:
                sub_text = sub_text[:next_header.start()]

            # Sorszámozott elemek (1. ..., 2. ...) kigyűjtése
            items = re.findall(r'(?:^|\n)\s*(\d+[\.\)]\s+[^\n]+(?:\n(?!\s*\d+[\.\)]|\s*[-*#])[^\n]+)*)', sub_text)
            if items:
                cleaned = [it.strip() for it in items if len(it.strip()) > 10 and not it.strip().lower().startswith("a felhasználó megválaszolja")]
                if cleaned:
                    return cleaned[:8]

            # Felsorolás elemek (- vagy *)
            bullets = re.findall(r'(?:^|\n)\s*[-*]\s+([^\n]+(?:\n(?!\s*[-*#]|\s*\d+[\.\)])[^\n]+)*)', sub_text)
            if bullets:
                cleaned_bullets = [b.strip() for b in bullets if len(b.strip()) > 10 and ("?" in b or "UNCERTAIN" in b.upper())]
                if cleaned_bullets:
                    return cleaned_bullets[:8]

        # 2. Ha nincs szekció, keressünk kérdőjeles vagy konkrét döntési sorokat, kizárva a meta-értékeléseket
        lines = []
        for ln in target_text.splitlines():
            s = ln.strip()
            if not s or len(s) < 10:
                continue
            if s.startswith("* **Elfogadott") or "megválaszolja az állító" in s.lower():
                continue
            if "?" in s or ("[UNCERTAIN]" in s.upper() and any(w in s.lower() for w in ["döntési", "kérdés", "javaslat", "választás"])):
                lines.append(s[:800])
            if len(lines) >= 8:
                break
        return lines

    found = _parse_candidate_text(text)
    if (not found or all("megválaszolja" in q.lower() for q in found)) and fallback_text:
        fallback_found = _parse_candidate_text(fallback_text)
        if fallback_found:
            return fallback_found

    return found or ["Az egyik ágens [UNCERTAIN] jelölést adott — pontosítás szükséges a folytatáshoz."]


def generate_clarification_suggestions_async(session_id: str, current_state: Dict[str, Any], user_goal: str, plan_text: str):
    """Háttérszálon 3 gyors, kattintható pontosítási javaslatot generál Pydantic response_schema segítségével."""
    def _run():
        try:
            import VertexSchemas as vs
            prompt = (
                f"Felhasználói cél: {user_goal[:1200]}\n\n"
                f"Jelenlegi terv kivonata: {plan_text[:2500]}\n\n"
                "Adj 3 nagyon rövid, konkrét, kattintható pontosítási kérdést vagy opciót (egyenként max 70 karakter), "
                "amelyekkel a felhasználó menet közben segítheti az ágensek munkáját."
            )
            res = call_model_with_thinking(
                model="gemini-4-hydrogen",
                prompt=prompt,
                thinking_level="LOW",
                temperature=0.2,
                enable_search=False,
                response_schema=vs.ClarificationSuggestionsSchema
            )
            raw = (res.get("text") or "").strip()
            suggestions = []
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and "suggestions" in parsed:
                    suggestions = parsed["suggestions"]
                elif isinstance(parsed, list):
                    suggestions = parsed
            except Exception:
                m = re.search(r'\[[\s\S]*?\]', raw)
                if m:
                    suggestions = json.loads(m.group(0))

            if suggestions:
                current_state["suggested_clarifications"] = [str(x).strip()[:90] for x in suggestions[:4] if str(x).strip()]
                save_live_state(current_state)
        except Exception as e:
            log_swarm(f"Suggestion gen warning: {e}")

    t = threading.Thread(target=_run, daemon=True)
    t.start()

_CLIENT_CACHE: Dict[tuple, Any] = {}
_CLIENT_LOCK = threading.Lock()

def get_client(location: str = "global"):
    import VertexAiMcpBridge as bridge
    effective_engine = bridge.get_effective_engine()
    if effective_engine == "studio":
        key = ("studio", "global")
        with _CLIENT_LOCK:
            if key not in _CLIENT_CACHE:
                _CLIENT_CACHE[key] = bridge.get_client(auth_mode="studio")
            return _CLIENT_CACHE[key]
    proj = get_swarm_project_id()
    key = (proj, location)
    with _CLIENT_LOCK:
        if key not in _CLIENT_CACHE:
            try:
                _CLIENT_CACHE[key] = bridge.get_client(credentials_path=CREDENTIALS_PATH, project_id=proj, location=location)
            except Exception:
                os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = CREDENTIALS_PATH
                from google import genai
                from google.genai import types
                _CLIENT_CACHE[key] = genai.Client(
                    vertexai=True,
                    project=proj,
                    location=location,
                    http_options=types.HttpOptions(timeout=900000)
                )
        return _CLIENT_CACHE[key]

_CONTEXT_CACHE_LOCK = threading.Lock()
_CONTEXT_CACHE_REGISTRY: Dict[tuple, Dict[str, Any]] = {}

def get_or_create_context_cache(model: str, prefix_text: str, ttl_seconds: int = 3600, location: str = "us-central1") -> Optional[str]:
    """
    Attempts to create or retrieve an active Vertex AI Context Cache for large shared system/knowledge prompts.
    Gemini 4 models rely on native Implicit Caching and do not use explicit caches.create.
    """
    m_lower = (model or "").lower()
    if any(k in m_lower for k in ("gemini-4", "neon", "carbon", "hydrogen", "argon")):
        return None
    if not prefix_text or len(prefix_text) < 30000:
        return None
    import hashlib
    text_hash = hashlib.sha256(prefix_text.encode("utf-8")).hexdigest()
    cache_key = (model, text_hash)

    with _CONTEXT_CACHE_LOCK:
        if cache_key in _CONTEXT_CACHE_REGISTRY:
            entry = _CONTEXT_CACHE_REGISTRY[cache_key]
            if time.time() - entry["created_at"] < (entry["ttl"] - 120):
                log_swarm(f"[ContextCache] Reusing active cache: {entry['name']} for model {model}")
                return entry["name"]
            else:
                _CONTEXT_CACHE_REGISTRY.pop(cache_key, None)

    try:
        from google.genai import types
        cache_client = get_client(location=location)
        display_name = f"mc_swarm_{int(time.time())}_{text_hash[:8]}"
        cfg = types.CreateCachedContentConfig(
            contents=[prefix_text],
            ttl=f"{ttl_seconds}s",
            display_name=display_name
        )
        c = cache_client.caches.create(model=model, config=cfg)
        if c and getattr(c, "name", None):
            with _CONTEXT_CACHE_LOCK:
                _CONTEXT_CACHE_REGISTRY[cache_key] = {
                    "name": c.name,
                    "created_at": time.time(),
                    "ttl": ttl_seconds
                }
            log_swarm(f"[ContextCache] Successfully created context cache: {c.name} (~{len(prefix_text)} chars)")
            return c.name
    except Exception as e:
        log_swarm(f"[ContextCache] Creation bypassed/fallback: {str(e)[:140]}")
    return None

def call_model_with_thinking(
    model: str,
    prompt: str,
    location: str = "global",
    system_instruction: Optional[str] = None,
    thinking_level: str = "HIGH",
    temperature: Optional[float] = None,
    enable_search: bool = True,
    conversation_id: Optional[str] = None,
    timeout_sec: int = 600,
    max_retries: int = 4,
    on_thought_chunk: Optional[Callable[[str], None]] = None,
    cached_content: Optional[str] = None,
    max_output_tokens: Optional[int] = None,
    response_schema: Optional[Any] = None,
    response_mime_type: Optional[str] = None,
    step_name: Optional[str] = None,
    top_p: Optional[float] = None,
    top_k: Optional[float] = None,
    seed: Optional[int] = None,
    presence_penalty: Optional[float] = None,
    frequency_penalty: Optional[float] = None,
    stop_sequences: Optional[List[str]] = None,
    enable_url_context: bool = False,
    enable_code_execution: bool = False,
    media_resolution: Optional[str] = None,
    service_tier: Optional[str] = None,
    automatic_continuation: Optional[bool] = None,
    include_thoughts: bool = True,
    custom_tools: Optional[List[Callable[..., Any]]] = None,
    on_answer_chunk: Optional[Callable[[str], None]] = None,
    on_tool_call: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    on_tool_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    on_turn_usage: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    from google.genai import types
    import VertexAiMcpBridge as bridge

    effective_engine = bridge.get_effective_engine()
    model = bridge.resolve_model_name(model, engine=effective_engine)
    m_lower = model.lower()
    is_gemma = m_lower.startswith("gemma-")

    if is_gemma and system_instruction:
        prompt = f"{system_instruction}\n\n{prompt}"

    eff_thinking = (
        registry.clamp_thinking_level(model, thinking_level, has_tools=bool(enable_search or enable_url_context or enable_code_execution or custom_tools))
        if registry
        else (thinking_level or "HIGH").upper()
    )

    def _build_swarm_cfg(target_m: str, ov_thinking: Optional[str] = None) -> Any:
        if registry:
            built_cfg = registry.build_generate_content_config(
                model_name=target_m,
                system_instruction=system_instruction,
                thinking_level=ov_thinking or eff_thinking,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                enable_search=(False if custom_tools else enable_search),
                response_schema=response_schema,
                response_mime_type=response_mime_type,
                cached_content_name=cached_content,
                engine=effective_engine,
                top_p=top_p,
                top_k=top_k,
                seed=seed,
                presence_penalty=presence_penalty,
                frequency_penalty=frequency_penalty,
                stop_sequences=stop_sequences,
                enable_url_context=(False if custom_tools else enable_url_context),
                enable_code_execution=(False if custom_tools else enable_code_execution),
                media_resolution=media_resolution,
                service_tier=service_tier,
                automatic_continuation=automatic_continuation,
                include_thoughts=include_thoughts,
            )
            if custom_tools and not is_gemma:
                built_cfg.tools = list(custom_tools)
            return built_cfg
        cfg_fallback: Dict[str, Any] = {
            "max_output_tokens": int(max_output_tokens or (8192 if is_gemma else 65536)),
        }
        if system_instruction and not is_gemma:
            cfg_fallback["system_instruction"] = system_instruction
        if custom_tools and not is_gemma:
            cfg_fallback["tools"] = list(custom_tools)
        elif enable_search and not response_schema and not is_gemma:
            cfg_fallback["tools"] = [types.Tool(google_search=types.GoogleSearch())]
        return types.GenerateContentConfig(**cfg_fallback)

    config = _build_swarm_cfg(model)
    xhigh_enum = getattr(types.ThinkingLevel, "XHIGH", types.ThinkingLevel.HIGH)

    last_error = None
    for attempt in range(1, max_retries + 1):
        try:
            start = time.time()
            client = get_client(location=location)

            thoughts = []
            clean_text_parts = []
            last_chunk = None
            agg_prompt_tokens = 0
            agg_candidate_tokens = 0
            agg_thoughts_tokens = 0
            agg_cached_tokens = 0
            agg_total_tokens = 0

            try:
                if custom_tools:
                    # True streaming manual tool-calling loop (avoids blocking generate_content AFC)
                    tool_map: Dict[str, Callable[..., Any]] = {
                        getattr(fn, "__name__", ""): fn
                        for fn in custom_tools
                        if callable(fn) and getattr(fn, "__name__", "")
                    }
                    try:
                        config.automatic_function_calling = types.AutomaticFunctionCallingConfig(disable=True)
                    except Exception:
                        pass
                    conv_contents: List[Any] = [
                        types.Content(role="user", parts=[types.Part.from_text(text=prompt)])
                    ]
                    max_tool_turns = 24
                    last_turn_had_fn_calls = False
                    for _turn in range(max_tool_turns):
                        model_parts: List[Any] = []
                        fn_calls: List[Any] = []
                        turn_thoughts: List[str] = []
                        turn_last_chunk = None
                        response_stream = client.models.generate_content_stream(
                            model=model,
                            contents=conv_contents,
                            config=config,
                        )
                        for chunk in response_stream:
                            turn_last_chunk = chunk
                            last_chunk = chunk
                            if chunk.candidates and chunk.candidates[0].content and chunk.candidates[0].content.parts:
                                for part in chunk.candidates[0].content.parts:
                                    model_parts.append(part)
                                    if getattr(part, "thought", False):
                                        t_text = part.text or ""
                                        thoughts.append(t_text)
                                        turn_thoughts.append(t_text)
                                        if on_thought_chunk and t_text:
                                            on_thought_chunk(t_text)
                                    elif getattr(part, "function_call", None):
                                        fn_calls.append(part.function_call)
                                    elif getattr(part, "text", None):
                                        a_text = part.text or ""
                                        clean_text_parts.append(a_text)
                                        if on_answer_chunk and a_text:
                                            on_answer_chunk(a_text)

                        t_p = t_c = t_th = t_ca = t_tot = 0
                        turn_cost_usd = 0.0
                        running_cost_usd = 0.0
                        if turn_last_chunk is not None and getattr(turn_last_chunk, "usage_metadata", None):
                            u_t = turn_last_chunk.usage_metadata
                            t_p = int(getattr(u_t, "prompt_token_count", 0) or 0)
                            t_c = int(getattr(u_t, "candidates_token_count", 0) or 0)
                            t_th = int(getattr(u_t, "thoughts_token_count", 0) or 0)
                            t_ca = int(getattr(u_t, "cached_content_token_count", 0) or 0)
                            t_tot = int(getattr(u_t, "total_token_count", 0) or (t_p + t_c + t_th))
                            agg_prompt_tokens += t_p
                            agg_candidate_tokens += t_c
                            agg_thoughts_tokens += t_th
                            agg_cached_tokens += t_ca
                            agg_total_tokens += t_tot
                            try:
                                turn_cost_usd = tracker.estimate_call_cost_usd(
                                    model, t_p, t_c, thoughts_tokens=t_th, cached_tokens=t_ca,
                                    engine=effective_engine, service_tier=service_tier,
                                )
                                running_cost_usd = tracker.estimate_call_cost_usd(
                                    model, agg_prompt_tokens, agg_candidate_tokens,
                                    thoughts_tokens=agg_thoughts_tokens, cached_tokens=agg_cached_tokens,
                                    engine=effective_engine, service_tier=service_tier,
                                )
                            except Exception:
                                pass
                            if on_turn_usage:
                                try:
                                    on_turn_usage({
                                        "prompt_tokens": agg_prompt_tokens,
                                        "candidate_tokens": agg_candidate_tokens,
                                        "thoughts_tokens": agg_thoughts_tokens,
                                        "cached_tokens": agg_cached_tokens,
                                        "total_tokens": agg_total_tokens,
                                        "running_cost_usd": running_cost_usd,
                                        "turn_cost_usd": turn_cost_usd,
                                    })
                                except Exception:
                                    pass

                        if not fn_calls:
                            last_turn_had_fn_calls = False
                            break

                        last_turn_had_fn_calls = True
                        if model_parts:
                            conv_contents.append(types.Content(role="model", parts=model_parts))
                        fn_resp_parts: List[Any] = []
                        turn_thought_str = "".join(turn_thoughts).strip()
                        for fc in fn_calls:
                            fc_name = str(getattr(fc, "name", "") or "")
                            fc_args = dict(getattr(fc, "args", None) or {})
                            if on_tool_call and fc_name:
                                try:
                                    on_tool_call(fc_name, fc_args)
                                except Exception:
                                    pass
                            target_fn = tool_map.get(fc_name)
                            if target_fn is None:
                                fn_out: Any = f"ERROR: Unknown tool '{fc_name}'"
                            else:
                                try:
                                    fn_out = target_fn(**fc_args)
                                except Exception as tool_ex:
                                    fn_out = f"ERROR executing {fc_name}: {tool_ex}"
                            if on_tool_event and fc_name:
                                try:
                                    fpath = str(fc_args.get("file_path") or fc_args.get("dir_path") or fc_args.get("path") or fc_args.get("directory") or "")
                                    out_str = str(fn_out or "")
                                    on_tool_event({
                                        "tool": fc_name,
                                        "file_path": fpath,
                                        "start_line": fc_args.get("start_line"),
                                        "end_line": fc_args.get("end_line"),
                                        "pattern": str(fc_args.get("pattern") or fc_args.get("query") or ""),
                                        "result_preview": out_str[:320],
                                        "result_chars": len(out_str),
                                        "turn_thought": turn_thought_str[-600:] if turn_thought_str else "",
                                        "turn_cost_usd": turn_cost_usd,
                                        "running_cost_usd": running_cost_usd,
                                        "turn_tokens": t_tot,
                                        "cached_tokens": t_ca,
                                        "timestamp": datetime.now().strftime("%H:%M:%S"),
                                    })
                                except Exception:
                                    pass
                            fn_resp_parts.append(
                                types.Part.from_function_response(
                                    name=fc_name,
                                    response={"result": fn_out},
                                )
                            )
                        conv_contents.append(types.Content(role="user", parts=fn_resp_parts))

                    if last_turn_had_fn_calls and not clean_text_parts:
                        log_swarm(f"Tool-call budget ({max_tool_turns} turns) reached on {model}; forcing final synthesis turn without tools.")
                        conv_contents.append(
                            types.Content(
                                role="user",
                                parts=[
                                    types.Part.from_text(
                                        text="[SYSTEM: Tool-call budget reached. Do NOT call any more tools. Immediately synthesize all findings gathered so far and provide your complete response to the user.]"
                                    )
                                ],
                            )
                        )
                        import copy as _copy
                        try:
                            synth_cfg = config.model_copy(update={"tools": None, "tool_config": None, "automatic_function_calling": None})
                        except Exception:
                            synth_cfg = _copy.copy(config) if hasattr(config, "__dict__") else config
                            try:
                                synth_cfg.tools = None
                                synth_cfg.tool_config = None
                                synth_cfg.automatic_function_calling = None
                            except Exception:
                                pass
                        synth_last_chunk = None
                        synth_stream = client.models.generate_content_stream(
                            model=model,
                            contents=conv_contents,
                            config=synth_cfg,
                        )
                        for chunk in synth_stream:
                            synth_last_chunk = chunk
                            last_chunk = chunk
                            if chunk.candidates and chunk.candidates[0].content and chunk.candidates[0].content.parts:
                                for part in chunk.candidates[0].content.parts:
                                    if getattr(part, "thought", False):
                                        t_text = part.text or ""
                                        thoughts.append(t_text)
                                        if on_thought_chunk and t_text:
                                            on_thought_chunk(t_text)
                                    elif getattr(part, "text", None):
                                        a_text = part.text or ""
                                        clean_text_parts.append(a_text)
                                        if on_answer_chunk and a_text:
                                            on_answer_chunk(a_text)
                        if synth_last_chunk is not None and getattr(synth_last_chunk, "usage_metadata", None):
                            u_t = synth_last_chunk.usage_metadata
                            agg_prompt_tokens += int(getattr(u_t, "prompt_token_count", 0) or 0)
                            agg_candidate_tokens += int(getattr(u_t, "candidates_token_count", 0) or 0)
                            agg_thoughts_tokens += int(getattr(u_t, "thoughts_token_count", 0) or 0)
                            agg_cached_tokens += int(getattr(u_t, "cached_content_token_count", 0) or 0)
                            agg_total_tokens += int(getattr(u_t, "total_token_count", 0) or 0)
                else:
                    response_stream = client.models.generate_content_stream(
                        model=model,
                        contents=prompt,
                        config=config
                    )
                    for chunk in response_stream:
                        last_chunk = chunk
                        if chunk.candidates and chunk.candidates[0].content and chunk.candidates[0].content.parts:
                            for part in chunk.candidates[0].content.parts:
                                if getattr(part, "thought", False):
                                    t_text = part.text or ""
                                    thoughts.append(t_text)
                                    if on_thought_chunk and t_text:
                                        on_thought_chunk(t_text)
                                elif part.text:
                                    a_text = part.text or ""
                                    clean_text_parts.append(a_text)
                                    if on_answer_chunk and a_text:
                                        on_answer_chunk(a_text)
            except Exception as stream_e:
                log_swarm(f"Streaming error on {model} ({stream_e}), fallback to generate_content...")
                if "thinking level is unsupported" in str(stream_e).lower() or "invalid_argument" in str(stream_e).lower():
                    if config.thinking_config and config.thinking_config.thinking_level in (types.ThinkingLevel.MINIMAL, xhigh_enum):
                        config.thinking_config.thinking_level = types.ThinkingLevel.HIGH
                try:
                    config.automatic_function_calling = None
                except Exception:
                    pass
                resp = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=config
                )
                last_chunk = resp
                thoughts = []
                clean_text_parts = []
                if hasattr(resp, "candidates") and resp.candidates and resp.candidates[0].content:
                    for part in (resp.candidates[0].content.parts or []):
                        if getattr(part, "thought", False):
                            thoughts.append(part.text or "")
                        elif part.text:
                            clean_text_parts.append(part.text or "")

            # Ha a stream nem hozott szöveges kimenetet (pl. malformed call vagy stream elakadás), generálási fallback
            if not clean_text_parts and last_chunk:
                cand_check = last_chunk.candidates[0] if (hasattr(last_chunk, "candidates") and last_chunk.candidates) else None
                fr_check = str(getattr(cand_check, "finish_reason", "") or "")
                if "MALFORMED" in fr_check or not cand_check:
                    log_swarm(f"Stream yielded malformed finish on {model} ({fr_check}), direct generate_content fallback...")
                    resp = client.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=config
                    )
                    last_chunk = resp
                    thoughts = []
                    clean_text_parts = []
                    if hasattr(resp, "candidates") and resp.candidates and resp.candidates[0].content:
                        for part in (resp.candidates[0].content.parts or []):
                            if getattr(part, "thought", False):
                                thoughts.append(part.text or "")
                            elif part.text:
                                clean_text_parts.append(part.text or "")

            elapsed = round(time.time() - start, 2)
            thought_text = "".join(thoughts).strip()
            final_text = "".join(clean_text_parts).strip()
            if not final_text and last_chunk and hasattr(last_chunk, "text") and last_chunk.text:
                final_text = last_chunk.text

            resp = last_chunk
            cand = resp.candidates[0] if (hasattr(resp, "candidates") and resp.candidates) else None
            finish_reason = getattr(cand, "finish_reason", None)
            fr_str = str(finish_reason or "UNKNOWN")

            # Ellenőrizzük, hogy valóban született-e érdemi szöveges kimenet
            if not final_text:
                log_swarm(f"Üres kimenet érkezett a {model} modelltől (finish_reason: {fr_str}).")
                if "MALFORMED_FUNCTION_CALL" in fr_str or not final_text:
                    if model == "gemini-4-hydrogen":
                        log_swarm("Hydrogen modell feladta (malformed/empty), automatikus fallback gemini-4-neon modellre a következő próbálkozáshoz...")
                        model = "gemini-4-neon"
                        config = _build_swarm_cfg(model)
                    if attempt < max_retries:
                        time.sleep(1.5 * attempt)
                        spec_retry = registry.get_model_spec(model) if registry else None
                        if spec_retry and spec_retry.sampling_policy != "deprecated_omit":
                            base_t = float(temperature) if temperature is not None else 0.2
                            config.temperature = min(0.4, base_t + 0.05 * attempt)
                        raise RuntimeError(f"Modell {model} üres választ adott (finish_reason: {fr_str})")

            # Grounding metadata (Google Search) feldolgozása
            if hasattr(resp, "candidates") and resp.candidates:
                cand = resp.candidates[0]
                if hasattr(cand, "grounding_metadata") and cand.grounding_metadata:
                    gm = cand.grounding_metadata
                    queries = getattr(gm, "web_search_queries", None) or []
                    chunks = getattr(gm, "grounding_chunks", None) or []
                    sources = []
                    for c in chunks:
                        if hasattr(c, "web") and c.web:
                            title = getattr(c.web, "title", "Forrás") or "Forrás"
                            uri = getattr(c.web, "uri", "") or ""
                            if uri:
                                sources.append(f"- [{title}]({uri})")
                    if sources or queries:
                        q_md = ", ".join(f"`{q}`" for q in queries) if queries else ""
                        sources_md = "\n".join(dict.fromkeys(sources))
                        grounding_sec = "\n\n---\n**🌐 Google Keresési Találatok & Források:**\n"
                        if q_md:
                            grounding_sec += f"- **Keresőkifejezések:** {q_md}\n"
                        if sources_md:
                            grounding_sec += f"- **Hivatkozott Források:**\n{sources_md}\n"
                        final_text += grounding_sec

                        if conversation_id and sources:
                            try:
                                import VertexSessionCache as vsc
                                vsc.record_session_knowledge(
                                    conv_id=conversation_id,
                                    topic=f"Swarm Web Keresés: {', '.join(queries) if queries else 'Grounding'}",
                                    content=f"Keresőkifejezések: {q_md}\nForrások és hivatkozások:\n{sources_md}",
                                    source_url=sources[0].split('(')[-1].rstrip(')') if '(' in sources[0] else None
                                )
                            except Exception as e_sc:
                                log_swarm(f"Swarm session knowledge rögzítési figyelmeztetés: {e_sc}")

            usage = getattr(resp, "usage_metadata", None)
            if agg_prompt_tokens or agg_candidate_tokens or agg_thoughts_tokens:
                prompt_tokens = agg_prompt_tokens
                candidate_tokens = agg_candidate_tokens
                thoughts_tokens = agg_thoughts_tokens
                cached_tokens = agg_cached_tokens
                total_tokens = agg_total_tokens or (prompt_tokens + candidate_tokens + thoughts_tokens)
            else:
                prompt_tokens = getattr(usage, "prompt_token_count", 0) or 0
                candidate_tokens = getattr(usage, "candidates_token_count", 0) or 0
                thoughts_tokens = getattr(usage, "thoughts_token_count", 0) or 0
                cached_tokens = getattr(usage, "cached_content_token_count", 0) or 0
                total_tokens = getattr(usage, "total_token_count", 0) or (prompt_tokens + candidate_tokens + thoughts_tokens)

            # Record in billing tracker with thoughts & cached tokens
            billing_info = tracker.record_usage(
                model,
                prompt_tokens,
                candidate_tokens,
                total_tokens,
                thoughts_tokens=thoughts_tokens,
                cached_tokens=cached_tokens,
                engine=effective_engine,
                process_id=conversation_id,
                step_name=step_name,
                service_tier=service_tier,
            )

            return {
                "model": model,
                "text": final_text,
                "thought_text": thought_text,
                "elapsed_sec": elapsed,
                "prompt_tokens": prompt_tokens,
                "candidate_tokens": candidate_tokens,
                "thoughts_tokens": thoughts_tokens,
                "cached_tokens": cached_tokens,
                "total_tokens": total_tokens,
                "call_cost_usd": billing_info["call_cost_usd"],
                "billing_banner": billing_info["summary_banner"]
            }
        except Exception as e:
            last_error = e
            err_msg = str(e)
            log_swarm(f"Attempt {attempt}/{max_retries} for {model} failed: {err_msg[:120]}")
            if "malformed" in err_msg.lower() or "üres választ" in err_msg.lower() or "malformed_function_call" in err_msg.lower():
                if model == "gemini-4-hydrogen":
                    log_swarm("Hydrogen kódgenerálási hiba észlelve -> Automatikus váltás gemini-4-neon modellre a következő próbálkozáshoz.")
                    model = "gemini-4-neon"

            if "thinking level is unsupported" in err_msg.lower() or ("thinking" in err_msg.lower() and "unsupported" in err_msg.lower()):
                log_swarm(f"Unsupported thinking level on {model}, forcing thinking_level=HIGH for retry...")
                if config.thinking_config:
                    config.thinking_config.thinking_level = types.ThinkingLevel.HIGH

            if "404" in err_msg and location == "global":
                location = "us-central1"
                log_swarm(f"Fallback to us-central1 for {model}...")

            if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                import random
                if location == "eu" and attempt >= 2:
                    location = "global"
                    log_swarm(f"429 on eu for {model}, failing over to location=global...")
                base_backoff = 4.0
                max_backoff = 45.0
                backoff_sec = round(random.uniform(0.5, min(max_backoff, base_backoff * (2 ** attempt))), 2)
                log_swarm(f"Rate limit 429 detected on {model}. Full Jitter Backoff for {backoff_sec}s (attempt {attempt}/{max_retries})...")
                time.sleep(backoff_sec)
                if attempt >= 2 and model == "gemini-4-carbon":
                    log_swarm("Carbon quota exhausted, falling back to gemini-4-neon for resilience...")
                    model = "gemini-4-neon"
            else:
                time.sleep(2 * attempt)

    raise last_error


def call_interactions_with_thinking(
    model: str = "gemini-4-neon",
    input_text: str = "",
    location: str = "eu",
    system_instruction: Optional[str] = None,
    previous_interaction_id: Optional[str] = None,
    thinking_level: str = "HIGH",
    temperature: Optional[float] = None,
    max_output_tokens: int = 1048576,
    max_retries: int = 3,
    on_thought_chunk: Optional[Callable[[str], None]] = None,
    on_answer_chunk: Optional[Callable[[str], None]] = None,
    on_heartbeat: Optional[Callable[[Dict[str, Any]], None]] = None,
    fallback_to_global_on_root_429: bool = True,
    background: bool = False,
    enable_search: bool = False,
    tools: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Calls Google GenAI Interactions API (client.interactions.create) with SSE streaming,
    native automatic_continuation=True (1M ceiling via SDK 3.6.1), automatic background=True
    recovery on ANY status=incomplete (including partial text), optional google_search tools,
    and mid-stream 429 retry + EU->global root failover.
    """
    t_lvl = (
        registry.clamp_thinking_level(model, thinking_level, has_tools=bool(enable_search or tools))
        if registry
        else (thinking_level or "HIGH").strip().upper()
    ).lower()
    if t_lvl not in ("minimal", "low", "medium", "high", "xhigh"):
        t_lvl = "high"

    active_loc = location or "eu"
    use_bg = bool(background)
    eff_max_out = max(65536, int(max_output_tokens or 1048576))
    eff_tools = list(tools) if tools is not None else ([{"type": "google_search"}] if enable_search else None)
    last_error_msg = "Unknown Interactions API error"

    sampling_resolved = (
        registry.resolve_sampling_params(model, temperature=temperature, enable_search=enable_search)
        if registry
        else {"temperature": None if "gemini-4" in model.lower() else temperature}
    )

    for attempt in range(max_retries + 1):
        client = get_client(location=active_loc)
        gen_cfg: Dict[str, Any] = {
            "max_output_tokens": eff_max_out,
            "thinking_level": t_lvl,
            "thinking_summaries": "auto",
        }
        if sampling_resolved.get("temperature") is not None:
            gen_cfg["temperature"] = float(sampling_resolved["temperature"])

        kwargs: Dict[str, Any] = {
            "model": model,
            "store": True,
            "generation_config": gen_cfg,
            "timeout": 1800.0,
        }
        if eff_tools:
            kwargs["tools"] = eff_tools
        if use_bg:
            kwargs["background"] = True
        else:
            kwargs["stream"] = True
            kwargs["automatic_continuation"] = True

        # Interactions API: system_instruction is interaction-scoped and MUST be re-specified on chained turns
        if system_instruction:
            kwargs["system_instruction"] = system_instruction
        if previous_interaction_id:
            kwargs["previous_interaction_id"] = previous_interaction_id
        if input_text:
            kwargs["input"] = input_text

        t0 = time.time()
        last_hb = t0
        text_parts: List[str] = []
        thought_parts: List[str] = []
        search_queries: List[str] = []
        search_sources: Dict[str, str] = {}
        text_chars = 0
        thought_chars = 0
        tot_in = 0
        tot_cached = 0
        tot_out = 0
        tot_th = 0
        last_id = None
        last_status = None
        stream_error = None

        def _collect_annotations(anns: Any) -> None:
            for ann in (anns or []):
                u = (getattr(ann, "url", None) or (ann.get("url") if isinstance(ann, dict) else None) or "").strip()
                if u:
                    ti = (getattr(ann, "title", None) or (ann.get("title") if isinstance(ann, dict) else None) or u).strip()
                    search_sources.setdefault(u, ti)

        def _collect_search_results(results: Any) -> None:
            for item in (results or []):
                u = (getattr(item, "url", None) or (item.get("url") if isinstance(item, dict) else None) or "").strip()
                if u:
                    ti = (getattr(item, "title", None) or (item.get("title") if isinstance(item, dict) else None) or u).strip()
                    search_sources.setdefault(u, ti)

        def _emit_hb(phase: str) -> None:
            nonlocal last_hb
            now = time.time()
            if on_heartbeat and (now - last_hb >= 3.0):
                try:
                    on_heartbeat({
                        "phase": phase,
                        "elapsed_sec": round(now - t0, 1),
                        "text_chars": text_chars,
                        "thought_chars": thought_chars,
                        "status": last_status or "",
                    })
                except Exception:
                    pass
                last_hb = now

        try:
            if use_bg:
                ix_obj = client.interactions.create(**kwargs)
                last_id = getattr(ix_obj, "id", None)
                last_status = getattr(ix_obj, "status", None)
                poll_deadline = time.time() + 1800.0
                while last_status in ("in_progress", "queued") and time.time() < poll_deadline:
                    _emit_hb("polling")
                    time.sleep(4.0)
                    ix_obj = client.interactions.get(id=last_id)
                    last_status = getattr(ix_obj, "status", None)
                if getattr(ix_obj, "output_text", None):
                    text_parts.append(ix_obj.output_text)
                for step in (getattr(ix_obj, "steps", None) or []):
                    stype = getattr(step, "type", "")
                    if stype == "google_search_call":
                        args_obj = getattr(step, "arguments", None)
                        q = getattr(args_obj, "queries", None) if args_obj else None
                        search_queries.append(str(q or args_obj or step))
                    elif stype == "google_search_result":
                        _collect_search_results(getattr(step, "result", None))
                    elif stype == "thought":
                        for sc in (getattr(step, "summary", None) or []):
                            stxt = getattr(sc, "text", None)
                            if stxt:
                                thought_parts.append(stxt)
                    elif stype == "model_output":
                        for c in (getattr(step, "content", None) or []):
                            ctype = getattr(c, "type", "")
                            if ctype == "text" and getattr(c, "text", None):
                                _collect_annotations(getattr(c, "annotations", None))
                                if not text_parts:
                                    text_parts.append(c.text)
                            elif ctype in ("thought", "thought_summary") and getattr(c, "text", None):
                                thought_parts.append(c.text)
                if getattr(ix_obj, "errors", None):
                    stream_error = str(ix_obj.errors)
                u = getattr(ix_obj, "usage", None)
                if u:
                    tot_in += int(getattr(u, "total_input_tokens", 0) or 0)
                    tot_cached += int(getattr(u, "total_cached_tokens", 0) or 0)
                    tot_out += int(getattr(u, "total_output_tokens", 0) or 0)
                    tot_th += int(getattr(u, "total_thought_tokens", 0) or 0)
            else:
                stream = client.interactions.create(**kwargs)
                for ev in stream:
                    etype = getattr(ev, "event_type", "")
                    if etype == "interaction.created" and getattr(ev, "interaction", None):
                        last_id = getattr(ev.interaction, "id", last_id)
                        _emit_hb("created")
                    elif etype == "interaction.status_update":
                        st = getattr(ev, "status", None)
                        if st:
                            last_status = st
                        _emit_hb("status_update")
                    elif etype == "error":
                        stream_error = str(getattr(ev, "error", None) or ev)
                    elif etype == "step.delta" and getattr(ev, "delta", None):
                        d = ev.delta
                        dtype = getattr(d, "type", "")
                        if dtype == "text":
                            txt = getattr(d, "text", None)
                            if txt:
                                text_parts.append(txt)
                                text_chars += len(txt)
                                if on_answer_chunk:
                                    try:
                                        on_answer_chunk(txt)
                                    except Exception:
                                        pass
                                _emit_hb("streaming_text")
                        elif dtype == "text_annotation_delta":
                            _collect_annotations(getattr(d, "annotations", None))
                        elif dtype == "google_search_call":
                            args_obj = getattr(d, "arguments", None)
                            q = getattr(d, "queries", None) or (getattr(args_obj, "queries", None) if args_obj else None) or args_obj
                            if q:
                                search_queries.append(str(q))
                            _emit_hb("google_search")
                        elif dtype == "google_search_result":
                            _collect_search_results(getattr(d, "result", None))
                        elif dtype in ("thought", "thought_summary"):
                            th_txt = getattr(d, "text", None) or getattr(getattr(d, "content", None), "text", None)
                            if th_txt:
                                thought_parts.append(th_txt)
                                thought_chars += len(th_txt)
                                if on_thought_chunk:
                                    try:
                                        on_thought_chunk(th_txt)
                                    except Exception:
                                        pass
                                _emit_hb("thinking")
                    elif etype == "interaction.completed" and getattr(ev, "interaction", None):
                        ix_obj = ev.interaction
                        last_id = getattr(ix_obj, "id", last_id)
                        last_status = getattr(ix_obj, "status", last_status)
                        for step in (getattr(ix_obj, "steps", None) or []):
                            stype = getattr(step, "type", "")
                            if stype == "google_search_result":
                                _collect_search_results(getattr(step, "result", None))
                            elif stype == "model_output":
                                for c in (getattr(step, "content", None) or []):
                                    if getattr(c, "type", "") == "text":
                                        _collect_annotations(getattr(c, "annotations", None))
                        u = getattr(ix_obj, "usage", None)
                        if u:
                            tot_in += int(getattr(u, "total_input_tokens", 0) or 0)
                            tot_cached += int(getattr(u, "total_cached_tokens", 0) or 0)
                            tot_out += int(getattr(u, "total_output_tokens", 0) or 0)
                            tot_th += int(getattr(u, "total_thought_tokens", 0) or 0)
                        if last_status == "requires_continuation":
                            _emit_hb("continuing")
        except Exception as exc:
            stream_error = f"{type(exc).__name__}: {exc}"

        elapsed = round(time.time() - t0, 2)
        final_text = "".join(text_parts).strip()
        if search_sources and final_text:
            missing_src = [(u, t) for u, t in search_sources.items() if u not in final_text]
            if missing_src:
                src_lines = "\n".join(f"- [{t}]({u})" for u, t in missing_src[:12])
                final_text = f"{final_text}\n\n### Sources\n{src_lines}"

        is_incomplete = (last_status in ("incomplete", "requires_continuation"))
        is_transient = (stream_error is not None) or (last_status in ("failed", None)) or (not final_text) or is_incomplete

        if not is_transient:
            import VertexAiMcpBridge as bridge
            eff_eng = getattr(client, "_active_engine", None) or bridge.get_effective_engine()
            tot_tok = tot_in + tot_out + tot_th
            billing_info = tracker.record_usage(
                model,
                tot_in,
                tot_out,
                tot_tok,
                thoughts_tokens=tot_th,
                cached_tokens=tot_cached,
                engine=eff_eng,
                process_id=last_id or "interactions",
            )
            return {
                "model": model,
                "location": active_loc,
                "interaction_id": last_id,
                "status": last_status,
                "text": final_text,
                "thought_text": "".join(thought_parts).strip(),
                "search_queries": search_queries[:15],
                "search_sources": [{"url": u, "title": t} for u, t in list(search_sources.items())[:15]],
                "elapsed_sec": elapsed,
                "prompt_tokens": tot_in,
                "candidate_tokens": tot_out,
                "thoughts_tokens": tot_th,
                "cached_tokens": tot_cached,
                "total_tokens": tot_tok,
                "call_cost_usd": billing_info["call_cost_usd"],
                "billing_banner": billing_info["summary_banner"],
            }

        last_error_msg = stream_error or f"status={last_status}, len_text={len(final_text)}"
        is_quota = ("429" in last_error_msg or "too_many_requests" in last_error_msg.lower() or "resource" in last_error_msg.lower())
        if attempt < max_retries:
            if is_incomplete and not use_bg:
                use_bg = True
                eff_max_out = max(eff_max_out, 1048576)
                log_swarm(f"[Interactions] Hit status=incomplete (len={len(final_text)}); escalating to background=True (max_output_tokens={eff_max_out})...")
            elif is_quota and fallback_to_global_on_root_429 and previous_interaction_id is None and active_loc == "eu" and attempt >= 1:
                active_loc = "global"
                log_swarm(f"[Interactions] 429 on eu root; failing over to global (attempt {attempt+1}/{max_retries})")
            else:
                backoff_s = 12 * (attempt + 1)
                log_swarm(f"[Interactions] Transient error ({last_error_msg[:100]}), sleeping {backoff_s}s...")
                time.sleep(backoff_s)

    raise RuntimeError(f"Interactions API failed on {active_loc}: {last_error_msg}")


def call_managed_agent(
    agent: str = "deep-research-preview-04-2026",
    input_text: str = "",
    location: str = "global",
    system_instruction: Optional[str] = None,
    previous_interaction_id: Optional[str] = None,
    agent_config: Optional[Dict[str, Any]] = None,
    poll_interval_sec: float = 4.0,
    timeout_sec: float = 1800.0,
    on_heartbeat: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Executes a Google GenAI Managed Agent (`deep-research-preview-04-2026`,
    `deep-research-max-preview-04-2026`, or `antigravity-preview-09-2026`)
    via client.interactions.create(agent=..., background=True, store=True) with polling.
    """
    if not input_text or not str(input_text).strip():
        raise ValueError("input_text is required for call_managed_agent")

    import VertexAiMcpBridge as bridge
    client = get_client(location=location or "global")
    eff_eng = getattr(client, "_active_engine", None) or bridge.get_effective_engine()

    kwargs: Dict[str, Any] = {
        "agent": agent,
        "input": input_text,
        "background": True,
        "store": True,
        "timeout": float(timeout_sec),
    }
    if system_instruction:
        kwargs["system_instruction"] = system_instruction
    if previous_interaction_id:
        kwargs["previous_interaction_id"] = previous_interaction_id
    if agent_config and isinstance(agent_config, dict):
        kwargs["agent_config"] = agent_config
    elif "deep-research" in str(agent).lower():
        kwargs["agent_config"] = {"type": "deep-research", "thinking_summaries": "auto"}

    t0 = time.time()
    ix_obj = client.interactions.create(**kwargs)
    last_id = getattr(ix_obj, "id", None)
    last_status = getattr(ix_obj, "status", None)
    poll_deadline = time.time() + float(timeout_sec)

    while last_status in ("in_progress", "queued") and time.time() < poll_deadline:
        if on_heartbeat:
            try:
                on_heartbeat({"phase": "managed_agent_polling", "agent": agent, "status": last_status, "elapsed_sec": round(time.time() - t0, 1)})
            except Exception:
                pass
        time.sleep(max(1.0, float(poll_interval_sec)))
        ix_obj = client.interactions.get(id=last_id)
        last_status = getattr(ix_obj, "status", None)

    text_parts: List[str] = []
    thought_parts: List[str] = []
    search_sources: Dict[str, str] = {}

    if getattr(ix_obj, "output_text", None):
        text_parts.append(ix_obj.output_text)

    for step in (getattr(ix_obj, "steps", None) or []):
        stype = getattr(step, "type", "")
        if stype == "thought":
            for sc in (getattr(step, "summary", None) or []):
                stxt = getattr(sc, "text", None)
                if stxt:
                    thought_parts.append(stxt)
        elif stype == "google_search_result":
            for item in (getattr(step, "result", None) or []):
                u = (getattr(item, "url", None) or "").strip()
                if u:
                    search_sources.setdefault(u, (getattr(item, "title", None) or u).strip())
        elif stype == "model_output":
            for c in (getattr(step, "content", None) or []):
                ctype = getattr(c, "type", "")
                if ctype == "text" and getattr(c, "text", None):
                    for ann in (getattr(c, "annotations", None) or []):
                        u = (getattr(ann, "url", None) or "").strip()
                        if u:
                            search_sources.setdefault(u, (getattr(ann, "title", None) or u).strip())
                    if not text_parts:
                        text_parts.append(c.text)
                elif ctype in ("thought", "thought_summary") and getattr(c, "text", None):
                    thought_parts.append(c.text)

    if getattr(ix_obj, "errors", None) and last_status == "failed":
        raise RuntimeError(f"Managed Agent '{agent}' failed: {ix_obj.errors}")

    u = getattr(ix_obj, "usage", None)
    tot_in = int(getattr(u, "total_input_tokens", 0) or 0) if u else 0
    tot_cached = int(getattr(u, "total_cached_tokens", 0) or 0) if u else 0
    tot_out = int(getattr(u, "total_output_tokens", 0) or 0) if u else 0
    tot_th = int(getattr(u, "total_thought_tokens", 0) or 0) if u else 0
    tot_tok = tot_in + tot_out + tot_th

    billing_info = tracker.record_usage(
        agent,
        tot_in,
        tot_out,
        tot_tok,
        thoughts_tokens=tot_th,
        cached_tokens=tot_cached,
        engine=eff_eng,
        process_id=last_id or "managed-agent",
    )

    final_text = "".join(text_parts).strip()
    if search_sources and final_text:
        missing_src = [(url, title) for url, title in search_sources.items() if url not in final_text]
        if missing_src:
            final_text += "\n\n### Sources\n" + "\n".join(f"- [{title}]({url})" for url, title in missing_src[:15])

    return {
        "agent": agent,
        "location": location or "global",
        "interaction_id": last_id,
        "status": last_status,
        "text": final_text,
        "thought_text": "".join(thought_parts).strip(),
        "search_sources": [{"url": url, "title": title} for url, title in list(search_sources.items())[:15]],
        "elapsed_sec": round(time.time() - t0, 2),
        "prompt_tokens": tot_in,
        "candidate_tokens": tot_out,
        "thoughts_tokens": tot_th,
        "cached_tokens": tot_cached,
        "total_tokens": tot_tok,
        "call_cost_usd": billing_info["call_cost_usd"],
        "billing_banner": billing_info["summary_banner"],
    }


def _clean_mcp_json_schema(schema: Any) -> Any:
    """Normalizes an MCP tool JSON Schema for Google GenAI Interactions API FunctionParam."""
    if not isinstance(schema, dict):
        return schema
    out: Dict[str, Any] = {}
    for k, v in schema.items():
        if k in ("default", "additionalProperties", "$schema", "title"):
            continue
        if isinstance(v, dict):
            out[k] = _clean_mcp_json_schema(v)
        elif isinstance(v, list):
            out[k] = [_clean_mcp_json_schema(x) for x in v]
        else:
            out[k] = v
    return out


def _build_ms_learn_interactions_tools(mcp_client: Any) -> List[Dict[str, Any]]:
    """Dynamically discovers live Microsoft Learn MCP tools via tools/list (zero hardcoded schemas)."""
    raw_tools = mcp_client.list_tools()
    if not raw_tools:
        raw_tools = mcp_client.list_tools(force_refresh=True)
    ix_tools: List[Dict[str, Any]] = []
    for t in (raw_tools or []):
        name = t.get("name")
        if not name:
            continue
        ix_tools.append({
            "type": "function",
            "name": name,
            "description": t.get("description") or f"Microsoft Learn MCP tool: {name}",
            "parameters": _clean_mcp_json_schema(
                t.get("inputSchema") or {"type": "object", "properties": {}}
            ),
        })
    return ix_tools


def call_interactions_with_mcp_tools(
    model: str = "gemini-4-neon",
    input_text: str = "",
    location: str = "eu",
    system_instruction: Optional[str] = None,
    previous_interaction_id: Optional[str] = None,
    thinking_level: str = "HIGH",
    max_output_tokens: int = 1048576,
    max_retries: int = 3,
    max_tool_rounds: int = 12,
    on_thought_chunk: Optional[Callable[[str], None]] = None,
    on_tool_call: Optional[Callable[[Dict[str, Any]], None]] = None,
    on_heartbeat: Optional[Callable[[Dict[str, Any]], None]] = None,
    fallback_to_global_on_root_429: bool = True,
    mcp_client: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Stateful multi-turn Google GenAI Interactions API loop wired dynamically to the live
    Microsoft Learn MCP server (https://learn.microsoft.com/api/mcp).
    - Discovers tools at runtime via MCP tools/list (search -> fetch -> code sample).
    - Preserves HIGH/XHIGH thinking levels and automatic server-side thought signatures
      via store=True + previous_interaction_id.
    - Executes parallel function calls returned in status='requires_action' turns and
      returns live telemetry + deduplicated official learn.microsoft.com source URLs.
    """
    from MicrosoftLearnMcpClient import get_learn_client
    mcp = mcp_client or get_learn_client()
    ix_tools = _build_ms_learn_interactions_tools(mcp)

    t_lvl = (thinking_level or "HIGH").strip().lower()
    if t_lvl not in ("minimal", "low", "medium", "high", "xhigh"):
        t_lvl = "high"
    if "carbon" in model.lower() and t_lvl == "xhigh":
        t_lvl = "high"

    active_loc = location or "eu"
    eff_max_out = max(65536, int(max_output_tokens or 1048576))
    overall_t0 = time.time()

    total_in = 0
    total_cached = 0
    total_out = 0
    total_th = 0
    total_cost_usd = 0.0
    last_billing_banner = ""

    all_thought_parts: List[str] = []
    final_text_parts: List[str] = []
    mcp_calls_log: List[Dict[str, Any]] = []
    seen_urls: Dict[str, str] = {}

    cur_prev_id = previous_interaction_id
    cur_input: Any = input_text
    last_id = previous_interaction_id
    last_status = None

    def _exec_single_mcp_call(call_item: Dict[str, Any], round_idx: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        cname = call_item["name"]
        cid = call_item["id"]
        args = call_item.get("arguments") or {}
        if not isinstance(args, dict):
            args = {}
        ct0 = time.time()
        found_urls: List[Tuple[str, str]] = []
        result_str = ""
        err_str = ""
        try:
            if cname == "microsoft_docs_search":
                q = str(args.get("query") or "").strip()
                res = mcp.search_docs(q, token_budget=2000)
                parsed = res.get("parsed")
                if isinstance(parsed, dict) and isinstance(parsed.get("results"), list):
                    for it in parsed["results"]:
                        u = (it.get("contentUrl") or "").strip()
                        ti = (it.get("title") or "Microsoft Learn").strip()
                        if u:
                            found_urls.append((u, ti))
                result_str = (res.get("raw_text") or json.dumps(res, ensure_ascii=False))[:16000]
            elif cname == "microsoft_docs_fetch":
                u = str(args.get("url") or "").strip()
                # No token_budget cap on fetch: preserve complete tables/matrices
                md = mcp.fetch_doc(u)
                if u and "microsoft.com" in u.lower():
                    found_urls.append((u, u.rstrip("/").split("/")[-1]))
                if len(md) > 65000:
                    result_str = md[:65000] + "\n\n...[TRUNCATED AT 65,000 CHARS]..."
                else:
                    result_str = md
            elif cname == "microsoft_code_sample_search":
                q = str(args.get("query") or "").strip()
                lang = args.get("language")
                res = mcp.search_code_samples(q, language=lang, token_budget=2000)
                parsed = res.get("parsed")
                if isinstance(parsed, dict) and isinstance(parsed.get("results"), list):
                    for it in parsed["results"]:
                        u = (it.get("link") or "").strip()
                        ti = (it.get("description") or "Microsoft Learn Code Sample").strip()[:120]
                        if u:
                            found_urls.append((u, ti))
                result_str = (res.get("raw_text") or json.dumps(res, ensure_ascii=False))[:16000]
            else:
                raw_res = mcp.call_tool(cname, args, token_budget=2000)
                result_str = mcp._extract_tool_text(raw_res)[:16000]
        except Exception as tool_err:
            err_str = f"{type(tool_err).__name__}: {tool_err}"
            result_str = f"MCP tool execution error for {cname}: {err_str}"

        elapsed_ms = round((time.time() - ct0) * 1000)
        log_entry = {
            "round": round_idx,
            "tool": cname,
            "arguments": args,
            "elapsed_ms": elapsed_ms,
            "result_chars": len(result_str),
            "error": err_str,
            "urls": [u for u, _ in found_urls[:5]],
        }
        for u, ti in found_urls:
            if u not in seen_urls or (seen_urls[u] == u.rstrip("/").split("/")[-1] and ti != seen_urls[u]):
                seen_urls[u] = ti
        fn_res_payload = {
            "type": "function_result",
            "name": cname,
            "call_id": cid,
            "result": result_str or "(empty response)",
        }
        return fn_res_payload, log_entry

    # Run up to max_tool_rounds tool rounds + 1 guaranteed final synthesis turn (tool_choice="none")
    for round_idx in range(1, max_tool_rounds + 2):
        allow_tools_this_turn = (round_idx <= max_tool_rounds) and bool(ix_tools)
        use_bg = False
        turn_ok = False
        turn_text = ""
        turn_calls: List[Dict[str, Any]] = []
        last_error_msg = "Unknown Interactions MCP error"

        for attempt in range(max_retries + 1):
            client = get_client(location=active_loc)
            gen_cfg: Dict[str, Any] = {
                "max_output_tokens": eff_max_out,
                "thinking_level": t_lvl,
                "thinking_summaries": "auto",
            }
            if ix_tools:
                gen_cfg["tool_choice"] = "auto" if allow_tools_this_turn else "none"
            kwargs: Dict[str, Any] = {
                "model": model,
                "store": True,
                "generation_config": gen_cfg,
                "input": cur_input,
                "timeout": 1800.0,
            }
            if ix_tools:
                kwargs["tools"] = ix_tools
            if use_bg:
                kwargs["background"] = True
            else:
                kwargs["stream"] = True
                kwargs["automatic_continuation"] = True
            # Interactions API: system_instruction is interaction-scoped and MUST be re-specified on every turn
            if system_instruction:
                kwargs["system_instruction"] = system_instruction
            if cur_prev_id:
                kwargs["previous_interaction_id"] = cur_prev_id

            t0 = time.time()
            last_hb = t0
            t_parts: List[str] = []
            th_parts: List[str] = []
            pending_calls: Dict[int, Dict[str, Any]] = {}
            bg_calls: List[Dict[str, Any]] = []
            turn_in = 0
            turn_cached = 0
            turn_out = 0
            turn_th = 0
            turn_id = None
            turn_status = None
            stream_error = None

            def _emit_hb(phase: str) -> None:
                nonlocal last_hb
                now = time.time()
                if on_heartbeat and (now - last_hb >= 3.0):
                    try:
                        on_heartbeat({
                            "phase": f"r{round_idx}:{phase}",
                            "elapsed_sec": round(now - overall_t0, 1),
                            "mcp_calls": len(mcp_calls_log),
                            "status": turn_status or "",
                        })
                    except Exception:
                        pass
                    last_hb = now

            try:
                if use_bg:
                    ix_obj = client.interactions.create(**kwargs)
                    turn_id = getattr(ix_obj, "id", None)
                    turn_status = getattr(ix_obj, "status", None)
                    poll_deadline = time.time() + 1800.0
                    while turn_status in ("in_progress", "queued") and time.time() < poll_deadline:
                        _emit_hb("polling")
                        time.sleep(4.0)
                        ix_obj = client.interactions.get(id=turn_id)
                        turn_status = getattr(ix_obj, "status", None)
                    if getattr(ix_obj, "output_text", None):
                        t_parts.append(ix_obj.output_text)
                    for step in (getattr(ix_obj, "steps", None) or []):
                        stype = getattr(step, "type", "")
                        if stype == "function_call":
                            bg_calls.append({
                                "id": getattr(step, "id", ""),
                                "name": getattr(step, "name", ""),
                                "arguments": getattr(step, "arguments", {}) or {},
                            })
                        elif stype == "thought":
                            for sc in (getattr(step, "summary", None) or []):
                                stxt = getattr(sc, "text", None)
                                if stxt:
                                    th_parts.append(stxt)
                        elif stype == "model_output":
                            for c in (getattr(step, "content", None) or []):
                                ctype = getattr(c, "type", "")
                                if ctype == "text" and getattr(c, "text", None) and not t_parts:
                                    t_parts.append(c.text)
                                elif ctype in ("thought", "thought_summary") and getattr(c, "text", None):
                                    th_parts.append(c.text)
                    if getattr(ix_obj, "errors", None):
                        stream_error = str(ix_obj.errors)
                    u = getattr(ix_obj, "usage", None)
                    if u:
                        turn_in += int(getattr(u, "total_input_tokens", 0) or 0)
                        turn_cached += int(getattr(u, "total_cached_tokens", 0) or 0)
                        turn_out += int(getattr(u, "total_output_tokens", 0) or 0)
                        turn_th += int(getattr(u, "total_thought_tokens", 0) or 0)
                else:
                    stream = client.interactions.create(**kwargs)
                    for ev in stream:
                        etype = getattr(ev, "event_type", "")
                        if etype == "interaction.created" and getattr(ev, "interaction", None):
                            turn_id = getattr(ev.interaction, "id", turn_id)
                            _emit_hb("created")
                        elif etype == "interaction.status_update":
                            st = getattr(ev, "status", None)
                            if st:
                                turn_status = st
                            _emit_hb("status_update")
                        elif etype == "error":
                            stream_error = str(getattr(ev, "error", None) or ev)
                        elif etype == "step.start" and getattr(ev, "step", None):
                            stp = ev.step
                            if getattr(stp, "type", "") == "function_call":
                                idx_k = getattr(ev, "index", len(pending_calls))
                                pending_calls[idx_k] = {
                                    "id": getattr(stp, "id", ""),
                                    "name": getattr(stp, "name", ""),
                                    "initial_args": getattr(stp, "arguments", None),
                                    "args_buf": [],
                                }
                                _emit_hb("function_call")
                        elif etype == "step.delta" and getattr(ev, "delta", None):
                            d = ev.delta
                            dtype = getattr(d, "type", "")
                            if dtype == "text":
                                txt = getattr(d, "text", None)
                                if txt:
                                    t_parts.append(txt)
                                    _emit_hb("streaming_text")
                            elif dtype == "arguments_delta":
                                idx_k = getattr(ev, "index", None)
                                arg_chunk = getattr(d, "arguments", None)
                                if idx_k is not None and idx_k in pending_calls and arg_chunk:
                                    pending_calls[idx_k]["args_buf"].append(str(arg_chunk))
                            elif dtype in ("thought", "thought_summary"):
                                th_txt = getattr(d, "text", None) or getattr(getattr(d, "content", None), "text", None)
                                if th_txt:
                                    th_parts.append(th_txt)
                                    if on_thought_chunk:
                                        try:
                                            on_thought_chunk(th_txt)
                                        except Exception:
                                            pass
                                    _emit_hb("thinking")
                        elif etype == "interaction.completed" and getattr(ev, "interaction", None):
                            ix_obj = ev.interaction
                            turn_id = getattr(ix_obj, "id", turn_id)
                            turn_status = getattr(ix_obj, "status", turn_status)
                            # Also check steps in case non-delta function_calls are present
                            for step in (getattr(ix_obj, "steps", None) or []):
                                if getattr(step, "type", "") == "function_call":
                                    bg_calls.append({
                                        "id": getattr(step, "id", ""),
                                        "name": getattr(step, "name", ""),
                                        "arguments": getattr(step, "arguments", {}) or {},
                                    })
                            u = getattr(ix_obj, "usage", None)
                            if u:
                                turn_in += int(getattr(u, "total_input_tokens", 0) or 0)
                                turn_cached += int(getattr(u, "total_cached_tokens", 0) or 0)
                                turn_out += int(getattr(u, "total_output_tokens", 0) or 0)
                                turn_th += int(getattr(u, "total_thought_tokens", 0) or 0)
            except Exception as exc:
                stream_error = f"{type(exc).__name__}: {exc}"

            # Assemble parsed function calls for this turn
            parsed_calls: List[Dict[str, Any]] = []
            if pending_calls:
                for idx_k in sorted(pending_calls.keys()):
                    pc = pending_calls[idx_k]
                    raw_buf = "".join(pc["args_buf"]).strip()
                    args_obj: Any = {}
                    if raw_buf:
                        try:
                            args_obj = json.loads(raw_buf)
                        except Exception:
                            args_obj = pc["initial_args"] if isinstance(pc["initial_args"], dict) else {}
                    elif isinstance(pc["initial_args"], dict):
                        args_obj = pc["initial_args"]
                    parsed_calls.append({
                        "id": pc["id"],
                        "name": pc["name"],
                        "arguments": args_obj if isinstance(args_obj, dict) else {},
                    })
            elif bg_calls:
                parsed_calls = bg_calls

            cand_text = "".join(t_parts).strip()
            needs_action = (turn_status == "requires_action" and bool(parsed_calls))
            is_incomplete = (turn_status in ("incomplete", "requires_continuation"))
            is_transient = (
                (stream_error is not None)
                or (turn_status in ("failed", None))
                or is_incomplete
                or (not needs_action and not cand_text)
            )

            if not is_transient:
                import VertexAiMcpBridge as bridge
                eff_eng = getattr(client, "_active_engine", None) or bridge.get_effective_engine()
                turn_tot = turn_in + turn_out + turn_th
                billing_info = tracker.record_usage(
                    model,
                    turn_in,
                    turn_out,
                    turn_tot,
                    thoughts_tokens=turn_th,
                    cached_tokens=turn_cached,
                    engine=eff_eng,
                    process_id=turn_id or last_id or "interactions-mcp",
                )
                total_in += turn_in
                total_cached += turn_cached
                total_out += turn_out
                total_th += turn_th
                total_cost_usd += billing_info["call_cost_usd"]
                last_billing_banner = billing_info["summary_banner"]
                if th_parts:
                    all_thought_parts.append("".join(th_parts))
                turn_text = cand_text
                turn_calls = parsed_calls
                last_id = turn_id or last_id
                last_status = turn_status
                turn_ok = True
                break

            last_error_msg = stream_error or f"round={round_idx}, status={turn_status}, len_text={len(cand_text)}, calls={len(parsed_calls)}"
            is_quota = ("429" in last_error_msg or "too_many_requests" in last_error_msg.lower() or "resource" in last_error_msg.lower())
            if attempt < max_retries:
                if is_incomplete and not use_bg:
                    use_bg = True
                    eff_max_out = max(eff_max_out, 1048576)
                    log_swarm(f"[Interactions-MCP] Round {round_idx} hit status=incomplete; escalating to background=True...")
                elif is_quota and fallback_to_global_on_root_429 and cur_prev_id is None and active_loc == "eu" and attempt >= 1:
                    active_loc = "global"
                    log_swarm(f"[Interactions-MCP] 429 on eu root; failing over to global (attempt {attempt+1}/{max_retries})")
                else:
                    backoff_s = 12 * (attempt + 1)
                    log_swarm(f"[Interactions-MCP] Round {round_idx} transient error ({last_error_msg[:120]}), sleeping {backoff_s}s...")
                    time.sleep(backoff_s)

        if not turn_ok:
            raise RuntimeError(f"Interactions MCP tool loop failed on {active_loc} (round {round_idx}): {last_error_msg}")

        if turn_status == "requires_action" and turn_calls:
            # Execute all MCP tool calls requested in this turn in parallel
            fn_results: List[Dict[str, Any]] = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(turn_calls))) as tpool:
                futs = [tpool.submit(_exec_single_mcp_call, c_item, round_idx) for c_item in turn_calls]
                for fut in futs:
                    fn_res_payload, log_entry = fut.result()
                    fn_results.append(fn_res_payload)
                    mcp_calls_log.append(log_entry)
                    arg_preview = (
                        log_entry["arguments"].get("url")
                        or log_entry["arguments"].get("query")
                        or json.dumps(log_entry["arguments"], ensure_ascii=False)[:100]
                    )
                    log_swarm(
                        f"[MCP-Live r{round_idx}] {log_entry['tool']}({arg_preview}) -> "
                        f"{log_entry['result_chars']} chars ({log_entry['elapsed_ms']}ms)"
                    )
                    if on_tool_call:
                        try:
                            on_tool_call(log_entry)
                        except Exception:
                            pass
                    if on_thought_chunk:
                        try:
                            on_thought_chunk(
                                f"\n[LIVE MCP {log_entry['tool']}] {arg_preview} -> {log_entry['result_chars']} chars ({log_entry['elapsed_ms']}ms)\n"
                            )
                        except Exception:
                            pass

            if fn_results:
                if round_idx == max_tool_rounds - 1:
                    fn_results[-1]["result"] += (
                        "\n\n[MCP BUDGET NOTICE: 1 tool round remaining. Fetch any last needed official pages now, "
                        "then produce your complete final structured output.]"
                    )
                elif round_idx >= max_tool_rounds:
                    fn_results[-1]["result"] += (
                        "\n\n[MCP BUDGET COMPLETE: Tool calls are now disabled (tool_choice=none). "
                        "Synthesize your complete, final structured output immediately using all fetched Microsoft Learn evidence.]"
                    )

            cur_prev_id = last_id
            cur_input = fn_results
            continue

        # Final answer reached!
        final_text_parts.append(turn_text)
        break

    elapsed = round(time.time() - overall_t0, 2)
    tot_tok = total_in + total_out + total_th
    mcp_sources = [{"url": u, "title": ti} for u, ti in seen_urls.items()]
    return {
        "model": model,
        "location": active_loc,
        "interaction_id": last_id,
        "status": last_status,
        "text": "\n\n".join(p for p in final_text_parts if p).strip(),
        "thought_text": "\n".join(all_thought_parts).strip(),
        "mcp_calls": mcp_calls_log,
        "mcp_sources": mcp_sources,
        "elapsed_sec": elapsed,
        "prompt_tokens": total_in,
        "candidate_tokens": total_out,
        "thoughts_tokens": total_th,
        "cached_tokens": total_cached,
        "total_tokens": tot_tok,
        "call_cost_usd": round(total_cost_usd, 6),
        "billing_banner": last_billing_banner,
    }

def detect_swarm_domain(user_goal: str, context: Optional[str] = None) -> str:
    combined = (user_goal + " " + (context or "")).lower()

    # Track 2: Workspace Healthcare Data Warehouse & Analytics Hybrid Stack
    pharma_keywords = [
        "sql server", "pharma_dw", "pharma_staging", "hcru", "pupha", "hbcs", "oeno", "gyse",
        "onkológia", "onkologia", "mortalitás", "mortalitas", "connect-pharmapnp", "pnp.powershell",
        "data gateway", "adattárház", "staging", "dw_hybrid", "sparql", "epar"
    ]
    is_pharma = any(k in combined for k in pharma_keywords)
    is_erp = any(k in combined for k in ["vállalatirányítás", "vallalatiranyitas", "mc_systemconfig", "mc_invoice", "mc_offer", "mc_timesheetentry"])

    if is_pharma and not is_erp:
        return "pharma_hybrid"

    # Track 1: VertexStudio ERP Core - 100% Dataverse & Power Apps .pa.yaml
    erp_keywords = [
        "dataverse", "vállalatirányítás", "vallalatiranyitas", "mc_", "számla", "szamla",
        "ajánlat", "ajanlat", "timesheet", "munkaidő", "munkaido", "erp", "powerapps", "power apps",
        "power automate", "dynamics", "számv", "áfa tv", "főkönyv", "pa.yaml"
    ]
    if any(k in combined for k in erp_keywords):
        return "erp"

    return "dev"

def _run_preflight_analyzer(
    user_goal: str,
    grounding_str: str,
    grounding_files_info: List[Dict[str, Any]],
    detected_local_paths: List[str],
    allow_file_edits: bool = False,
) -> Dict[str, Any]:
    """Deterministic Pre-Flight analyzer before invoking the Auto-Orchestrator Director."""
    combined_len = len(user_goal or "") + len(grounding_str or "")
    est_tokens = max(1, combined_len // 4)
    exts = set()
    total_local_bytes = 0
    for fp in detected_local_paths:
        ext = os.path.splitext(fp)[1].lower()
        if fp.lower().endswith(".pa.yaml"):
            ext = ".pa.yaml"
        exts.add(ext)
        try:
            if os.path.isfile(fp):
                total_local_bytes += os.path.getsize(fp)
        except Exception:
            pass
    for fi in grounding_files_info:
        nm = str(fi.get("name") or "").lower()
        ext = ".pa.yaml" if nm.endswith(".pa.yaml") else os.path.splitext(nm)[1].lower()
        if ext:
            exts.add(ext)

    goal_l = (user_goal or "").lower()
    is_pa_yaml = ".pa.yaml" in exts or ".pa.yaml" in goal_l or "powerapps" in goal_l or "power apps" in goal_l
    is_heavy = est_tokens > 25000 or total_local_bytes > 80 * 1024 or len(detected_local_paths) > 0
    min_thinking = "HIGH" if (is_heavy or is_pa_yaml) else "MEDIUM"
    prefer_homogeneous_cache = len(grounding_str or "") > 12000

    # Run built-in deterministic AST/YAML gate when code/YAML is present inline
    ast_findings: Dict[str, Any] = {}
    if is_pa_yaml or "Control:" in (user_goal or "") or "```" in (user_goal or "") or len(grounding_str or "") > 0:
        try:
            ast_sample = (user_goal or "") + ("\n\n" + grounding_str[:120000] if grounding_str else "")
            ast_findings = run_deterministic_ast_gate(
                ast_sample,
                grounding_files=[fi.get("path") for fi in grounding_files_info if fi.get("path")],
            )
        except Exception as ast_e:
            ast_findings = {"error": str(ast_e)}

    external_mcp_needed = any(
        kw in goal_l for kw in ("mcp", "powerapps mcp", "dataverse", "compile_canvas", "get_appchecker")
    )

    return {
        "estimated_inline_tokens": est_tokens,
        "local_paths_detected": detected_local_paths,
        "local_paths_total_kb": round(total_local_bytes / 1024.0, 1),
        "file_extensions": sorted(exts),
        "is_pa_yaml_task": is_pa_yaml,
        "min_thinking_level": min_thinking,
        "prefer_homogeneous_cache": prefer_homogeneous_cache,
        "allow_file_edits": bool(allow_file_edits),
        "external_mcp_needed": external_mcp_needed,
        "ast_gate_summary": {
            "critical_blockers": (ast_findings.get("critical_blockers") or [])[:15],
            "warnings": (ast_findings.get("warnings") or [])[:15],
        } if ast_findings else {},
    }


def _extract_json_block_safe(text: str) -> Optional[Dict[str, Any]]:
    """Extract a JSON object from an LLM response (handles fenced ```json blocks or raw JSON)."""
    if not text:
        return None
    cleaned = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL | re.IGNORECASE)
    if m:
        cleaned = m.group(1).strip()
    else:
        first_b = cleaned.find("{")
        last_b = cleaned.rfind("}")
        if first_b != -1 and last_b > first_b:
            cleaned = cleaned[first_b : last_b + 1]
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def orchestrate_auto_orchestrator(
    user_goal: str,
    context: Optional[str] = None,
    session_id: Optional[str] = None,
    context_files: Optional[List[str]] = None,
    enable_checkpoints: bool = False,
    use_rag: bool = False,
    circuit_breaker_usd: float = 0.0,
    auto_inject: bool = False,
    web_search: Optional[bool] = None,
    thinking_level: Optional[str] = None,
    custom_system_prompt: Optional[str] = None,
    review_plan: bool = False,
    allow_file_edits: bool = False,
    orchestrator_model: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Dynamic Iterative Auto-Orchestrator:
      - Pre-Flight deterministic analyzer (size, file types, AST/YAML gate, cache & model guardrails)
      - Director AI (default: gemini-4-neon HIGH) plans waves of 1-4 parallel sub-agents dynamically
      - Optional Review Plan pause gate before Wave 1 execution
      - Iterative loop (max 4 waves) with local file tools (outline/search/slice + optional guarded edit)
      - Final synthesis output
    """
    import uuid
    import threading
    from concurrent.futures import ThreadPoolExecutor

    try:
        import VertexLocalTools as vlocal
    except Exception:
        vlocal = None

    mode_name = "auto_orchestrator"
    if not session_id:
        session_id = f"auto_orchestrator_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

    dir_model = (orchestrator_model or "gemini-4-neon").strip() or "gemini-4-neon"
    eff_thinking = (thinking_level or "HIGH").strip().upper()
    if eff_thinking not in ("LOW", "MEDIUM", "HIGH", "XHIGH", "MINIMAL"):
        eff_thinking = "HIGH"

    chat_conv_id = _resolve_swarm_conv_id(session_id)
    context_files = _resolve_session_attachments(chat_conv_id, context_files)
    chat_history = vsc.extract_transcript_history(chat_conv_id, max_turns=25) if chat_conv_id else []
    while (
        chat_history
        and chat_history[-1].get("role") == "user"
        and (chat_history[-1].get("text") or "").strip() == (user_goal or "").strip()
    ):
        chat_history.pop()

    chat_history_block = ""
    if chat_history:
        fmt_turns = []
        total_ch = 0
        for idx, t in enumerate(reversed(chat_history)):
            role_label = "USER" if t.get("role") == "user" else "ASSISTANT"
            t_txt = (t.get("text") or "").strip()[:45000]
            if total_ch + len(t_txt) > 140000 and fmt_turns:
                break
            total_ch += len(t_txt)
            fmt_turns.append(f"--- Turn {len(chat_history) - idx} [{role_label}] ---\n{t_txt}")
        fmt_turns.reverse()
        chat_history_block = "<conversation_history>\n" + "\n\n".join(fmt_turns) + "\n</conversation_history>"

    effective_context, effective_custom_sys = _deduplicate_console_context(
        context, chat_history_block, custom_system_prompt
    )
    domain = detect_swarm_domain(user_goal, effective_context or context)
    sys_base = _build_domain_invariants(domain, effective_custom_sys)
    session_knowledge_str = (
        vsc.load_session_knowledge(chat_conv_id)
        if (chat_conv_id and vsc.has_session_knowledge(chat_conv_id))
        else ""
    )

    detected_local_paths = vlocal.extract_paths_from_text(user_goal + "\n" + (effective_context or "")) if vlocal else []
    if auto_inject:
        detected_files = list(dict.fromkeys((context_files or []) + auto_detect_file_paths(user_goal + " " + (effective_context or ""))))
    else:
        detected_files = list(dict.fromkeys(context_files or []))

    # Do NOT force-load huge local paths inline if local tools can slice them
    extra_t = (user_goal + " " + (effective_context or "")) if auto_inject else None
    grounding_str = load_grounding_files(detected_files, extra_text=extra_t) if detected_files else ""

    grounding_files_info = []
    for fp in detected_files:
        clean_fp = os.path.normpath(str(fp).strip().strip('"').strip("'"))
        sz = os.path.getsize(clean_fp) if os.path.exists(clean_fp) else 0
        grounding_files_info.append({
            "name": os.path.basename(clean_fp),
            "path": clean_fp,
            "size_bytes": sz,
            "size_kb": round(sz / 1024, 1),
            "exists": os.path.exists(clean_fp),
        })

    preflight = _run_preflight_analyzer(
        user_goal=user_goal,
        grounding_str=grounding_str,
        grounding_files_info=grounding_files_info,
        detected_local_paths=detected_local_paths,
        allow_file_edits=allow_file_edits,
    )

    local_tools = vlocal.get_local_tools(allow_file_edits=allow_file_edits) if vlocal else []

    total_start = time.time()
    telemetry: List[str] = [
        f"Pre-Flight: est_tokens={preflight['estimated_inline_tokens']}, local_paths={len(detected_local_paths)}, min_thinking={preflight['min_thinking_level']}, allow_edits={allow_file_edits}"
    ]
    thoughts_log: List[Dict[str, Any]] = []
    state_lock = threading.Lock()
    total_cost_usd = 0.0
    total_prompt_tokens = 0
    total_candidate_tokens = 0
    total_tokens = 0
    total_cached_tokens = 0
    total_thoughts_tokens = 0

    nodes: List[Dict[str, Any]] = [
        {
            "id": "director-0",
            "name": f"Director ({dir_model})",
            "model": dir_model,
            "status": "RUNNING",
            "started_at": time.time(),
            "stage_index": 1,
            "stage_name": "Wave 0: Director Planning",
            "execution": "sequential",
            "live_thought": "Pre-flight check & designing specialist brigade...",
            "thinking_level": eff_thinking,
            "elapsed_sec": 0,
            "tokens": 0,
            "cached_tokens": 0,
            "thoughts_tokens": 0,
            "cost_usd": 0.0,
        }
    ]

    run_context = _build_run_context(
        mode=mode_name,
        domain=domain,
        conv_id=chat_conv_id,
        dynamic_search=bool(web_search),
        grounding_files_info=grounding_files_info,
        grounding_str=grounding_str,
        session_knowledge_str=session_knowledge_str,
        chat_history=chat_history,
        context_str=effective_context,
        user_goal=user_goal,
        auto_inject=auto_inject,
    )

    current_state: Dict[str, Any] = {
        "session_id": session_id,
        "mode": mode_name,
        "domain": domain,
        "active": True,
        "paused": False,
        "pause_reason": "",
        "pause_questions": [],
        "missing_files": [],
        "suggested_clarifications": [],
        "mid_flight_steers": [],
        "rag_enabled": bool(use_rag),
        "checkpoints_enabled": bool(enable_checkpoints or review_plan),
        "review_plan": bool(review_plan),
        "allow_file_edits": bool(allow_file_edits),
        "circuit_breaker_usd": float(circuit_breaker_usd or 0.0),
        "goal": user_goal,
        "current_phase": 1,
        "current_phase_name": "Wave 0: Director Pre-Flight & Team Planning",
        "start_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_sec": 0.0,
        "nodes": nodes,
        "thoughts_log": thoughts_log,
        "telemetry": telemetry,
        "tool_events": [],
        "conversation_id": chat_conv_id or "unknown",
        "grounding_files": grounding_files_info,
        "grounding_files_count": len(grounding_files_info),
        "preflight": preflight,
        "run_context": run_context,
        "total_cost_usd": 0.0,
        "total_tokens": 0,
        "total_prompt_tokens": 0,
        "total_candidate_tokens": 0,
        "total_thoughts_tokens": 0,
        "total_cached_tokens": 0,
    }
    save_live_state(current_state)

    def _sync_state() -> None:
        with state_lock:
            current_state["elapsed_sec"] = round(time.time() - total_start, 2)
            current_state["total_cost_usd"] = round(total_cost_usd, 6)
            current_state["total_tokens"] = total_tokens
            current_state["total_prompt_tokens"] = total_prompt_tokens
            current_state["total_candidate_tokens"] = total_candidate_tokens
            current_state["total_thoughts_tokens"] = total_thoughts_tokens
            current_state["total_cached_tokens"] = total_cached_tokens
            save_live_state(current_state)

    def _make_node_thought_cb(node_obj: Dict[str, Any]) -> Callable[[str], None]:
        last_sync_ts = [0.0]
        def _cb(delta: str) -> None:
            if not delta:
                return
            now_t = time.time()
            should_sync = False
            with state_lock:
                prev = str(node_obj.get("live_thought") or "")
                if prev.startswith("Pre-flight check") or prev.startswith("Brief:"):
                    prev = ""
                node_obj["live_thought"] = (prev + delta)[-6000:]
                if now_t - last_sync_ts[0] >= 0.5:
                    last_sync_ts[0] = now_t
                    should_sync = True
            if should_sync:
                _sync_state()
        return _cb

    def _make_node_tool_cb(node_obj: Dict[str, Any]) -> Callable[[str, Dict[str, Any]], None]:
        def _tcb(tool_name: str, tool_args: Dict[str, Any]) -> None:
            arg_hint = ""
            if isinstance(tool_args, dict):
                for k in ("file_path", "dir_path", "path", "directory", "pattern", "query"):
                    if tool_args.get(k):
                        val = str(tool_args[k])
                        arg_hint = os.path.basename(val) if ("\\" in val or "/" in val) else val[:45]
                        break
                if tool_args.get("start_line") is not None:
                    arg_hint += f" L{tool_args.get('start_line')}-{tool_args.get('end_line', '')}"
            line = f"\n🔧 {tool_name}({arg_hint})"
            with state_lock:
                prev = str(node_obj.get("live_thought") or "")
                if prev.startswith("Pre-flight check") or prev.startswith("Brief:"):
                    prev = ""
                node_obj["live_thought"] = (prev + line)[-6000:]
            _sync_state()
        return _tcb

    def _make_node_tool_event_cb(node_obj: Dict[str, Any], label: str) -> Callable[[Dict[str, Any]], None]:
        def _tecb(ev: Dict[str, Any]) -> None:
            if not isinstance(ev, dict):
                return
            rec = {
                "agent": label,
                "agent_id": node_obj.get("id"),
                "model": node_obj.get("model"),
                **ev,
            }
            with state_lock:
                n_evs = node_obj.setdefault("tool_events", [])
                n_evs.append(rec)
                if len(n_evs) > 60:
                    del n_evs[:-60]
                s_evs = current_state.setdefault("tool_events", [])
                s_evs.append(rec)
                if len(s_evs) > 150:
                    del s_evs[:-150]
                fp = os.path.basename(str(ev.get("file_path") or "")) or str(ev.get("pattern") or "")
                ln = f" L{ev['start_line']}-{ev.get('end_line', '')}" if ev.get("start_line") is not None else ""
                c_str = f" (${float(ev.get('running_cost_usd') or 0):.4f})" if ev.get("running_cost_usd") else ""
                telemetry.append(f"[{ev.get('timestamp', '')}] {label}: {ev.get('tool')} {fp}{ln}{c_str}")
                if len(telemetry) > 150:
                    del telemetry[:-150]
            _sync_state()
        return _tecb

    def _make_node_usage_cb(node_obj: Dict[str, Any]) -> Callable[[Dict[str, Any]], None]:
        def _ucb(u: Dict[str, Any]) -> None:
            nonlocal total_cost_usd
            if not isinstance(u, dict):
                return
            with state_lock:
                node_obj["tokens"] = int(u.get("total_tokens") or 0)
                node_obj["cached_tokens"] = int(u.get("cached_tokens") or 0)
                node_obj["thoughts_tokens"] = int(u.get("thoughts_tokens") or 0)
                node_obj["cost_usd"] = round(float(u.get("running_cost_usd") or 0.0), 6)
                total_cost_usd = round(sum(float(n.get("cost_usd") or 0.0) for n in nodes), 6)
            _sync_state()
        return _ucb

    def _accumulate_usage(res_dict: Dict[str, Any], node_obj: Dict[str, Any], label: str) -> None:
        nonlocal total_cost_usd, total_prompt_tokens, total_candidate_tokens, total_tokens, total_cached_tokens, total_thoughts_tokens
        with state_lock:
            p_t = int(res_dict.get("prompt_tokens") or 0)
            c_t = int(res_dict.get("candidate_tokens") or 0)
            th_t = int(res_dict.get("thoughts_tokens") or 0)
            ca_t = int(res_dict.get("cached_tokens") or 0)
            tot_t = int(res_dict.get("total_tokens") or (p_t + c_t + th_t))
            cost_u = float(res_dict.get("call_cost_usd") or res_dict.get("cost_usd") or 0.0)

            total_prompt_tokens += p_t
            total_candidate_tokens += c_t
            total_thoughts_tokens += th_t
            total_cached_tokens += ca_t
            total_tokens += tot_t

            node_obj["tokens"] = tot_t
            node_obj["cached_tokens"] = ca_t
            node_obj["thoughts_tokens"] = th_t
            node_obj["cost_usd"] = round(cost_u, 6)
            node_obj["elapsed_sec"] = res_dict.get("elapsed_sec", 0)
            total_cost_usd = round(sum(float(n.get("cost_usd") or 0.0) for n in nodes), 6)
            if res_dict.get("thought_text"):
                thoughts_log.append({
                    "agent": label,
                    "model": node_obj.get("model"),
                    "text": res_dict.get("thought_text"),
                    "thought": res_dict.get("thought_text"),
                    "timestamp": datetime.now().strftime("%H:%M:%S"),
                })

    director_system_prompt = (
        f"{sys_base}\n\n"
        "You are the **Auto-Orchestrator Director**. Your job is to dynamically assemble and coordinate a team of specialist AI agents across iterative waves (max 4 waves, max 4 parallel agents per wave) to solve the user's goal with maximum accuracy and cache efficiency.\n\n"
        "=== AVAILABLE MODELS & CAPABILITY MATRIX ===\n"
        "- `gemini-4-neon`: Frontier reasoning, deep code/architecture/YAML analysis, complex multi-file synthesis. Best for complex coding, audits, and hard reasoning.\n"
        "- `gemini-4-carbon`: Strong strategic synthesis, cross-auditing, system design, and contract verification.\n"
        "- `gemini-4-argon`: Regulatory/compliance/legal/ERP domain audits.\n"
        "- `gemini-4-hydrogen`: Fast algorithmic/Power Fx/utility generation for well-bounded, lower-risk subtasks.\n"
        "- `gemini-3.1-pro-preview`: Creative UX/UI ideation and visual layout concepts.\n\n"
        "=== MANDATORY CACHE-AWARE & QUALITY RULES ===\n"
        "1. Context Caching is MODEL-SPECIFIC and PREFIX-SPECIFIC. When `prefer_homogeneous_cache=true` (large shared grounding/files), keep parallel specialists on the SAME model (e.g. `gemini-4-neon`) and pass them the shared context cleanly so Vertex AI cache hits!\n"
        "2. Quality-First: Never downgrade complex code/YAML/architecture tasks to weak models just to save pennies; bad outputs waste more tokens in follow-up waves.\n"
        "3. Local File Tools: You and workers have local file tools (`list_directory`, `inspect_file_outline`, `search_in_file`, `read_file_lines`"
        + (", `edit_file_block`" if allow_file_edits else "")
        + "). When local file paths are present, instruct workers to inspect outlines/search/read slices rather than guessing. "
        + ("Since `allow_file_edits=True`, instruct a validation/verification step after any file edits!" if allow_file_edits else "File editing is DISABLED (read-only mode).")
        + "\n4. External MCP Notice: If `external_mcp_needed=true`, note clearly in `external_mcp_gaps` which external MCP tools (e.g. live PowerApps Studio MCP) are outside standalone PythonVertex and must be run in Antigravity.\n\n"
        "=== REQUIRED OUTPUT FORMAT (STRICT JSON ONLY) ===\n"
        "Respond with a single valid JSON object:\n"
        "{\n"
        '  "analysis_summary": "Brief analysis of the task and pre-flight findings",\n'
        '  "cache_strategy": "How model selection preserves context cache",\n'
        '  "external_mcp_gaps": ["Optional list of external MCP tools needed"],\n'
        '  "action": "spawn_wave" | "finalize",\n'
        '  "wave_title": "Short title for this wave",\n'
        '  "agents": [\n'
        "    {\n"
        '      "id": "w1_a1",\n'
        '      "role": "Short Role Name",\n'
        '      "model": "gemini-4-neon",\n'
        '      "thinking_level": "HIGH",\n'
        '      "use_local_tools": true,\n'
        '      "brief": "Specific instructions, file paths to inspect, and expected deliverable"\n'
        "    }\n"
        "  ],\n"
        '  "final_synthesis": "Only required when action == finalize: complete, well-structured final answer"\n'
        "}\n"
    )

    shared_grounding_prefix = ""
    if session_knowledge_str:
        shared_grounding_prefix += f"<session_knowledge>\n{session_knowledge_str}\n</session_knowledge>\n\n"
    if grounding_str:
        shared_grounding_prefix += f"<attached_grounding>\n{grounding_str}\n</attached_grounding>\n\n"
    if chat_history_block:
        shared_grounding_prefix += f"{chat_history_block}\n\n"

    wave_history_summaries: List[str] = []
    final_output = ""
    max_waves = 4

    try:
        for wave_idx in range(1, max_waves + 1):
            if circuit_breaker_usd > 0 and total_cost_usd >= circuit_breaker_usd:
                telemetry.append(f"Circuit breaker reached (${total_cost_usd:.4f} >= ${circuit_breaker_usd:.4f}). Finalizing.")
                break

            dir_stage_idx = (wave_idx - 1) * 2 + 1
            dir_node = nodes[0] if wave_idx == 1 else {
                "id": f"director-w{wave_idx}",
                "name": f"Director Re-Eval (Wave {wave_idx})",
                "model": dir_model,
                "status": "RUNNING",
                "started_at": time.time(),
                "stage_index": dir_stage_idx,
                "stage_name": f"Wave {wave_idx}: Director Re-Eval",
                "execution": "sequential",
                "live_thought": "Evaluating previous wave outputs...",
                "thinking_level": eff_thinking,
                "elapsed_sec": 0,
                "tokens": 0,
                "cached_tokens": 0,
                "thoughts_tokens": 0,
                "cost_usd": 0.0,
            }
            if wave_idx > 1:
                nodes.append(dir_node)
            current_state["current_phase"] = wave_idx
            current_state["current_phase_name"] = (
                "Wave 0: Director Planning" if wave_idx == 1 else f"Wave {wave_idx}: Director Re-Evaluation"
            )
            _sync_state()

            dir_prompt = (
                f"<user_goal>\n{user_goal}\n</user_goal>\n\n"
                f"<preflight_report>\n{json.dumps(preflight, indent=2, ensure_ascii=False)}\n</preflight_report>\n\n"
            )
            if effective_context:
                dir_prompt += f"<extra_context>\n{effective_context[:40000]}\n</extra_context>\n\n"
            if wave_history_summaries:
                dir_prompt += "<completed_waves>\n" + "\n\n".join(wave_history_summaries) + "\n</completed_waves>\n\n"
                dir_prompt += f"This is evaluation before Wave {wave_idx} of {max_waves}. Decide whether to `spawn_wave` for follow-up/audit/validation or `finalize` with `final_synthesis`."
            else:
                dir_prompt += (
                    "Plan Wave 1 now. You may use local file tools to inspect outlines if paths were provided, "
                    "then output the JSON plan with `action: \"spawn_wave\"` (or `finalize` if trivial)."
                )

            dir_res = call_model_with_thinking(
                model=dir_model,
                prompt=shared_grounding_prefix + dir_prompt,
                system_instruction=director_system_prompt,
                thinking_level=eff_thinking,
                enable_search=False,
                on_thought_chunk=_make_node_thought_cb(dir_node),
                on_tool_call=_make_node_tool_cb(dir_node),
                on_tool_event=_make_node_tool_event_cb(dir_node, dir_node["name"]),
                on_turn_usage=_make_node_usage_cb(dir_node),
                custom_tools=local_tools if (local_tools and detected_local_paths) else None,
                step_name=f"AutoOrchestrator_Director_W{wave_idx}",
            )
            _accumulate_usage(dir_res, dir_node, dir_node["name"])
            dir_node["status"] = "COMPLETED"
            dir_node["output"] = (dir_res.get("text") or "").strip()[:50000]

            plan_obj = _extract_json_block_safe(dir_res.get("text") or "")
            if not plan_obj:
                telemetry.append(f"Wave {wave_idx}: Director returned non-JSON; treating output as final synthesis.")
                final_output = (dir_res.get("text") or "").strip()
                _sync_state()
                break

            action = str(plan_obj.get("action") or "finalize").strip().lower()
            if action == "finalize" or not plan_obj.get("agents"):
                final_output = str(plan_obj.get("final_synthesis") or dir_res.get("text") or "").strip()
                telemetry.append(f"Wave {wave_idx}: Director finalized synthesis.")
                _sync_state()
                break

            planned_agents = list(plan_obj.get("agents") or [])[:4]
            wave_title = str(plan_obj.get("wave_title") or f"Wave {wave_idx} Execution")
            telemetry.append(
                f"Wave {wave_idx} ({wave_title}): spawning {len(planned_agents)} agents -> "
                + ", ".join(f"{a.get('role')} [{a.get('model')}]" for a in planned_agents)
            )

            # Optional Review Plan gate before Wave 1 execution
            if wave_idx == 1 and review_plan:
                review_agents_payload = []
                for idx_a, a in enumerate(planned_agents, 1):
                    ag_m = str(a.get("model") or dir_model).strip()
                    ag_t = str(a.get("thinking_level") or preflight["min_thinking_level"]).strip().upper()
                    if preflight["min_thinking_level"] == "HIGH" and ag_t in ("LOW", "MINIMAL"):
                        ag_t = "MEDIUM"
                    review_agents_payload.append({
                        "id": str(a.get("id") or f"w{wave_idx}_a{idx_a}"),
                        "role": str(a.get("role") or f"Agent {idx_a}"),
                        "model": ag_m,
                        "thinking_level": ag_t,
                        "use_local_tools": bool(a.get("use_local_tools", bool(detected_local_paths or allow_file_edits))),
                        "brief": str(a.get("brief") or ""),
                        "enabled": True,
                    })
                current_state["paused"] = True
                current_state["review_plan_data"] = {
                    "wave_idx": wave_idx,
                    "wave_title": wave_title,
                    "analysis_summary": str(plan_obj.get("analysis_summary") or ""),
                    "cache_strategy": str(plan_obj.get("cache_strategy") or ""),
                    "external_mcp_gaps": list(plan_obj.get("external_mcp_gaps") or []),
                    "agents": review_agents_payload,
                }
                current_state["pause_reason"] = f"Wave {wave_idx} Plan Review: {wave_title}"
                current_state["pause_questions"] = []
                _sync_state()
                steer_reply = pause_swarm_indefinitely(
                    session_id,
                    current_state,
                    reason=current_state["pause_reason"],
                    questions=[],
                )
                current_state["review_plan_data"] = None
                if steer_reply and steer_reply.get("abort"):
                    telemetry.append("Aborted by user at Review Plan gate.")
                    final_output = "Execution aborted by user during plan review."
                    break
                if steer_reply and steer_reply.get("reply"):
                    raw_rep = str(steer_reply["reply"]).strip()
                    if raw_rep.startswith("__PLAN_OVERRIDES__:"):
                        try:
                            ov_obj = json.loads(raw_rep[len("__PLAN_OVERRIDES__:"):])
                            ov_agents = ov_obj.get("agents") if isinstance(ov_obj, dict) else None
                            if isinstance(ov_agents, list) and ov_agents:
                                enabled_ovs = [x for x in ov_agents if x.get("enabled", True)]
                                if enabled_ovs:
                                    planned_agents = enabled_ovs[:4]
                                    telemetry.append(f"User customized Wave 1 brigade ({len(planned_agents)} agents).")
                            if isinstance(ov_obj, dict) and ov_obj.get("steer"):
                                wave_history_summaries.append(f"[USER PLAN STEER]: {ov_obj['steer']}")
                        except Exception:
                            wave_history_summaries.append(f"[USER PLAN STEER]: {raw_rep}")
                    else:
                        wave_history_summaries.append(f"[USER PLAN STEER]: {raw_rep}")

            wave_nodes: List[Dict[str, Any]] = []
            wave_stage_idx = dir_stage_idx + 1
            for idx_a, ag in enumerate(planned_agents, 1):
                ag_model = str(ag.get("model") or dir_model).strip()
                ag_th = str(ag.get("thinking_level") or preflight["min_thinking_level"]).strip().upper()
                if preflight["min_thinking_level"] == "HIGH" and ag_th in ("LOW", "MINIMAL"):
                    ag_th = "MEDIUM"
                ag_node = {
                    "id": str(ag.get("id") or f"w{wave_idx}_a{idx_a}"),
                    "name": f"W{wave_idx}: {ag.get('role', f'Agent {idx_a}')}",
                    "model": ag_model,
                    "status": "RUNNING",
                    "started_at": time.time(),
                    "stage_index": wave_stage_idx,
                    "stage_name": f"Wave {wave_idx}: {wave_title}",
                    "execution": "parallel",
                    "live_thought": f"Brief: {str(ag.get('brief') or '')[:220]}",
                    "thinking_level": ag_th,
                    "elapsed_sec": 0,
                    "tokens": 0,
                    "cached_tokens": 0,
                    "thoughts_tokens": 0,
                    "cost_usd": 0.0,
                }
                nodes.append(ag_node)
                wave_nodes.append(ag_node)

            current_state["current_phase_name"] = f"Wave {wave_idx}: {wave_title} ({len(wave_nodes)} agents)"
            _sync_state()

            def _run_worker(ag_spec: Dict[str, Any], ag_node: Dict[str, Any]) -> Tuple[str, str]:
                w_model = ag_node["model"]
                w_th = ag_node["thinking_level"]
                use_tools = bool(ag_spec.get("use_local_tools", bool(detected_local_paths or allow_file_edits)))
                w_tools = local_tools if (use_tools and local_tools) else None
                w_sys = (
                    f"{sys_base}\n\n"
                    f"You are **{ag_spec.get('role', 'Specialist')}** in Wave {wave_idx} of an Auto-Orchestrator workflow.\n"
                    "Be concrete, accurate, and cite exact file paths/line numbers when inspecting files."
                )
                w_prompt = (
                    shared_grounding_prefix
                    + f"<user_goal>\n{user_goal}\n</user_goal>\n\n"
                    + (f"<previous_waves>\n" + "\n\n".join(wave_history_summaries) + "\n</previous_waves>\n\n" if wave_history_summaries else "")
                    + f"<your_assignment>\n{ag_spec.get('brief', '')}\n</your_assignment>"
                )
                w_res = call_model_with_thinking(
                    model=w_model,
                    prompt=w_prompt,
                    system_instruction=w_sys,
                    thinking_level=w_th,
                    enable_search=bool(web_search) if not w_tools else False,
                    on_thought_chunk=_make_node_thought_cb(ag_node),
                    on_tool_call=_make_node_tool_cb(ag_node),
                    on_tool_event=_make_node_tool_event_cb(ag_node, ag_node["name"]),
                    on_turn_usage=_make_node_usage_cb(ag_node),
                    custom_tools=w_tools,
                    step_name=f"AutoOrchestrator_W{wave_idx}_{ag_node['id']}",
                )
                _accumulate_usage(w_res, ag_node, ag_node["name"])
                ag_node["status"] = "COMPLETED"
                ag_node["output"] = (w_res.get("text") or "").strip()[:50000]
                _sync_state()
                return str(ag_spec.get("role") or ag_node["id"]), (w_res.get("text") or "").strip()

            wave_outputs: List[str] = []
            with ThreadPoolExecutor(max_workers=min(4, len(planned_agents))) as pool:
                futs = [pool.submit(_run_worker, ag, wn) for ag, wn in zip(planned_agents, wave_nodes)]
                for fut in futs:
                    role_lbl, out_txt = fut.result()
                    wave_outputs.append(f"### [{role_lbl}]\n{out_txt[:35000]}")

            wave_history_summaries.append(f"## Wave {wave_idx}: {wave_title}\n" + "\n\n".join(wave_outputs))

        if not final_output:
            # Final synthesis pass if max_waves reached without explicit finalize
            synth_node = {
                "id": "synthesizer-final",
                "name": f"Final Synthesizer ({dir_model})",
                "model": dir_model,
                "status": "RUNNING",
                "started_at": time.time(),
                "stage_index": 99,
                "stage_name": "Final Synthesis",
                "execution": "sequential",
                "live_thought": "Synthesizing all wave findings into final response...",
                "thinking_level": eff_thinking,
                "elapsed_sec": 0,
                "tokens": 0,
                "cached_tokens": 0,
                "thoughts_tokens": 0,
                "cost_usd": 0.0,
            }
            nodes.append(synth_node)
            current_state["current_phase_name"] = "Final Synthesis"
            _sync_state()
            synth_res = call_model_with_thinking(
                model=dir_model,
                prompt=(
                    f"<user_goal>\n{user_goal}\n</user_goal>\n\n"
                    f"<all_waves>\n" + "\n\n".join(wave_history_summaries) + "\n</all_waves>\n\n"
                    "Produce the final, cohesive, actionable synthesis for the user."
                ),
                system_instruction=sys_base,
                thinking_level=eff_thinking,
                enable_search=False,
                on_thought_chunk=_make_node_thought_cb(synth_node),
                step_name="AutoOrchestrator_Final_Synthesis",
            )
            _accumulate_usage(synth_res, synth_node, synth_node["name"])
            synth_node["status"] = "COMPLETED"
            final_output = (synth_res.get("text") or "").strip()
            synth_node["output"] = final_output[:50000]

    finally:
        current_state["active"] = False
        current_state["paused"] = False
        current_state["current_phase_name"] = "Completed"
        if final_output:
            current_state["final_blueprint"] = final_output
        _sync_state()

    return {
        "session_id": session_id,
        "mode": mode_name,
        "domain": domain,
        "final_blueprint": final_output,
        "thoughts_log": thoughts_log,
        "telemetry": telemetry,
        "total_cost_usd": round(total_cost_usd, 6),
        "total_tokens": total_tokens,
        "prompt_tokens": total_prompt_tokens,
        "candidate_tokens": total_candidate_tokens,
        "total_thoughts_tokens": total_thoughts_tokens,
        "total_cached_tokens": total_cached_tokens,
        "elapsed_sec": round(time.time() - total_start, 2),
        "preflight": preflight,
    }


def orchestrate_swarm(
    user_goal: str,
    context: Optional[str] = None,
    session_id: Optional[str] = None,
    context_files: Optional[List[str]] = None,
    mode: str = "ensemble_audit",
    enable_checkpoints: bool = False,
    use_rag: bool = False,
    circuit_breaker_usd: float = 0.0,
    auto_inject: bool = False,
    web_search: Optional[bool] = None,
    thinking_level: Optional[str] = None,
    custom_system_prompt: Optional[str] = None,
    review_plan: bool = False,
    allow_file_edits: bool = False,
    orchestrator_model: Optional[str] = None,
) -> Dict[str, Any]:
    """Central Swarm mode dispatcher (auto_orchestrator, ensemble_audit, debate_v2, coding_v2, pa_yaml_audit)."""
    if mode == "auto_orchestrator":
        return orchestrate_auto_orchestrator(
            user_goal=user_goal, context=context, session_id=session_id,
            context_files=context_files, enable_checkpoints=enable_checkpoints,
            use_rag=use_rag, circuit_breaker_usd=circuit_breaker_usd,
            auto_inject=auto_inject, web_search=web_search,
            thinking_level=thinking_level, custom_system_prompt=custom_system_prompt,
            review_plan=review_plan, allow_file_edits=allow_file_edits,
            orchestrator_model=orchestrator_model,
        )
    if mode == "ensemble_audit":
        return orchestrate_ensemble_audit(
            user_goal=user_goal, context=context, session_id=session_id,
            context_files=context_files, enable_checkpoints=enable_checkpoints,
            use_rag=use_rag, circuit_breaker_usd=circuit_breaker_usd,
            auto_inject=auto_inject, web_search=web_search,
            thinking_level=thinking_level, custom_system_prompt=custom_system_prompt
        )
    if mode == "pa_yaml_audit":
        return orchestrate_pa_yaml_audit(
            user_goal=user_goal, context=context, session_id=session_id,
            context_files=context_files, enable_checkpoints=enable_checkpoints,
            use_rag=use_rag, circuit_breaker_usd=circuit_breaker_usd,
            auto_inject=auto_inject, web_search=web_search,
            thinking_level=thinking_level, custom_system_prompt=custom_system_prompt
        )
    if mode == "debate_v2":
        return orchestrate_debate_v2(
            user_goal=user_goal, context=context, session_id=session_id,
            context_files=context_files, enable_checkpoints=enable_checkpoints,
            use_rag=use_rag, circuit_breaker_usd=circuit_breaker_usd,
            auto_inject=auto_inject, web_search=web_search,
            thinking_level=thinking_level, custom_system_prompt=custom_system_prompt
        )
    if mode in ("coding_v2", "patch_v2"):
        return orchestrate_patch_swarm_v2(
            user_goal=user_goal, context=context, session_id=session_id,
            context_files=context_files, enable_checkpoints=enable_checkpoints,
            use_rag=use_rag, circuit_breaker_usd=circuit_breaker_usd,
            auto_inject=auto_inject, web_search=web_search,
            thinking_level=thinking_level, custom_system_prompt=custom_system_prompt
        )
    raise ValueError(
        f"Unsupported or retired swarm mode '{mode}'. Active modes: auto_orchestrator, ensemble_audit, debate_v2, coding_v2, pa_yaml_audit."
    )

_DEBATE_UNCERTAIN_RE = re.compile(
    r'^\s*(?:[-*]\s*)?(?:\*\*)?(?:VERDICT\s*:\s*(?:\*\*)?\s*)?\[(?:UNCERTAIN|CLARIFY_NEEDED)\](?:\*\*)?',
    re.IGNORECASE | re.MULTILINE,
)
_DEBATE_CONSENSUS_RE = re.compile(
    r'^\s*(?:[-*]\s*)?(?:\*\*)?(?:VERDICT\s*:\s*(?:\*\*)?\s*)?\[CONSENSUS_VERIFIED\](?:\*\*)?',
    re.IGNORECASE | re.MULTILINE,
)


def _has_debate_uncertain_marker(text: Optional[str]) -> bool:
    """Returns True only when a line-anchored [UNCERTAIN] or [CLARIFY_NEEDED] verdict is emitted."""
    return bool(text and _DEBATE_UNCERTAIN_RE.search(text))


def _has_debate_consensus_marker(text: Optional[str]) -> bool:
    """Returns True only when Critical Auditor emits a line-anchored [CONSENSUS_VERIFIED] verdict."""
    return bool(text and _DEBATE_CONSENSUS_RE.search(text))


def _pause_and_reload_clarifications(
    session_id: str,
    current_state: Dict[str, Any],
    reason: str,
    questions: List[str],
    user_goal: str,
    detected_files: List[str],
    grounding_str: str,
    grounding_files_info: List[Dict[str, Any]],
    use_rag: bool = False,
    extra_text: str = "",
    missing_files: Optional[List[str]] = None,
    abort_message: str = "Folyamat megszakítva a felhasználói pontosításnál.",
) -> Dict[str, Any]:
    """Végtelen idejű szünetet tart, majd visszatölti a felhasználó válaszát és az esetleges új fájlokat."""
    res_p = pause_swarm_indefinitely(
        session_id,
        current_state,
        reason=reason,
        questions=questions,
        missing_files=missing_files,
    )
    if res_p.get("abort"):
        raise RuntimeError(abort_message)

    new_detected = list(detected_files)
    new_grounding = grounding_str
    new_files_info = list(grounding_files_info)
    extra_files = res_p.get("extra_files") or []
    if extra_files:
        new_detected = list(dict.fromkeys(
            new_detected + [os.path.normpath(str(fp).strip().strip('"').strip("'")) for fp in extra_files if str(fp).strip()]
        ))
        if use_rag and new_detected:
            try:
                import VertexVectorRag as vrag
                new_grounding, rag_stats = vrag.retrieve_relevant_chunks(user_goal, new_detected, top_k=6, min_file_kb=28.0)
                current_state["rag_stats"] = rag_stats
            except Exception as e:
                log_swarm(f"[clarify reload] RAG fallback: {e}")
                new_grounding = load_grounding_files(new_detected, extra_text=extra_text)
        else:
            new_grounding = load_grounding_files(new_detected, extra_text=extra_text)

        new_files_info = []
        for fp in new_detected:
            clean_fp = os.path.normpath(fp)
            sz = os.path.getsize(clean_fp) if os.path.exists(clean_fp) else 0
            new_files_info.append({
                "path": clean_fp,
                "name": os.path.basename(clean_fp),
                "size_bytes": sz,
                "size_kb": round(sz / 1024, 1),
                "exists": os.path.exists(clean_fp),
            })
        current_state["grounding_files"] = new_files_info
        current_state["grounding_files_count"] = len(new_files_info)

    return {
        "reply": res_p.get("reply") or "",
        "extra_files": extra_files,
        "detected_files": new_detected,
        "grounding_str": new_grounding,
        "grounding_files_info": new_files_info,
    }


def _run_upfront_debate_research(
    user_goal: str,
    domain: str,
    file_names: List[str],
    chat_conv_id: Optional[str],
    custom_system_prompt: Optional[str] = None,
) -> Dict[str, Any]:
    """Runs one lightweight search-enabled grounding call (LOW thinking, no attachments) before Debate rounds."""
    files_hint = ", ".join(file_names[:20]) if file_names else "(nincs csatolt fájl)"
    research_sys = (
        "Te egy gyors tényellenőrző kutató vagy. Adj rövid, bullet-pontos, hivatkozásokkal ellátott "
        "webes bizonyíték-kivonatot a későbbi vita résztvevői számára. Ne írjd meg a végső választ!"
    )
    research_prompt = (
        f"<research_task>\n"
        f"Domain: {domain}\n"
        f"Attached file list (names only): {files_hint}\n\n"
        f"<question>\n{user_goal}\n</question>\n\n"
        f"Használd a Google Search eszközt az aktuális, hatályos tények, jogszabályok, API-változások "
        f"vagy hivatalos dokumentáció gyors ellenőrzésére! Kizárólag tömör, forrásokkal (URL / paragrafus / dátum) "
        f"alátámasztott tény-kivonatot adj vissza. Ha a kérdés nem igényel külső webes tényt, írd ezt röviden.\n"
        f"</research_task>"
    )
    try:
        return call_model_with_thinking(
            model="gemini-4-neon",
            prompt=research_prompt,
            system_instruction=research_sys,
            thinking_level="LOW",
            temperature=0.1,
            enable_search=True,
            conversation_id=chat_conv_id,
            max_output_tokens=4096,
        )
    except Exception as e:
        log_swarm(f"[debate upfront research] skipped due to error: {e}")
        return {
            "text": "",
            "total_tokens": 0,
            "thoughts_tokens": 0,
            "cached_tokens": 0,
            "call_cost_usd": 0.0,
            "elapsed_sec": 0.0,
        }


def _run_debate_pipeline(
    user_goal: str,
    context: Optional[str] = None,
    session_id: Optional[str] = None,
    context_files: Optional[List[str]] = None,
    enable_checkpoints: bool = False,
    use_rag: bool = False,
    circuit_breaker_usd: float = 0.0,
    auto_inject: bool = False,
    web_search: Optional[bool] = None,
    thinking_level: Optional[str] = None,
    custom_system_prompt: Optional[str] = None,
    use_interactions: bool = False,
) -> Dict[str, Any]:
    r"""
    Egységesített Dialektikus Vita motor (Classic Improved Tool-MAD és Interactions V2 láncolt üzemmód).
    - Mindkét mód megtartja a teljes 70KB+ system_instructiont, a 100%-ban nyers .pa.yaml fájlokat,
      és a veszteségmentes kompakt Dataverse DSL-t (_dataverse_to_compact_dsl + SymbolTable).
    - use_interactions=True ('debate_v2'): stateful Interactions API láncolás (eu primary + 429 retry/global failover),
      94-95% szerveroldali KV-cache hit az R2/Judge körökben, 65536 token keret + automatic_continuation.
    """
    import uuid
    mode_name = "debate_v2" if use_interactions else "debate"
    if not session_id:
        prefix = "debate_v2" if use_interactions else "debate"
        session_id = f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

    eff_thinking = (thinking_level or "HIGH").strip().upper()
    if eff_thinking not in ("LOW", "MEDIUM", "HIGH", "XHIGH", "MINIMAL"):
        eff_thinking = "HIGH"

    prop1_thinking = _cap_thinking(eff_thinking, "HIGH")
    devil1_thinking = _cap_thinking(eff_thinking, "HIGH") if use_interactions else eff_thinking
    prop2_thinking = _cap_thinking(eff_thinking, "HIGH")
    devil2_thinking = _cap_thinking(eff_thinking, "HIGH")
    judge_thinking = eff_thinking

    chat_conv_id = _resolve_swarm_conv_id(session_id)
    context_files = _resolve_session_attachments(chat_conv_id, context_files)

    # 1. Chat előzmények betöltése (utolsó redundáns user fordulat eltávolítása, max 160k char)
    chat_history = vsc.extract_transcript_history(chat_conv_id, max_turns=30) if chat_conv_id else []
    while (
        chat_history
        and chat_history[-1].get("role") == "user"
        and (chat_history[-1].get("text") or "").strip() == (user_goal or "").strip()
    ):
        chat_history.pop()

    chat_history_block = ""
    if chat_history:
        fmt_turns = []
        total_ch = 0
        for idx, t in enumerate(reversed(chat_history)):
            role_label = "FELHASZNÁLÓ" if t.get("role") == "user" else "AI VÁLASZ"
            t_txt = (t.get("text") or "").strip()[:45000]
            if total_ch + len(t_txt) > 160000 and fmt_turns:
                break
            total_ch += len(t_txt)
            fmt_turns.append(f"--- Turn {len(chat_history) - idx} [{role_label}] ---\n{t_txt}")
        fmt_turns.reverse()
        chat_history_block = "<conversation_history>\n" + "\n\n".join(fmt_turns) + "\n</conversation_history>"

    # 2. Kontextus deduplikálása + custom_system_prompt kinyerése
    effective_context, effective_custom_sys = _deduplicate_console_context(
        context, chat_history_block, custom_system_prompt
    )

    # 3. Domain detektálás + egységes, cache-barát system_instruction minden node-hoz
    domain = detect_swarm_domain(user_goal, effective_context or context)
    sys_base = _build_domain_invariants(domain, effective_custom_sys)

    # 4. Tudásbázis betöltése kizárólag a saját chat_conv_id-hoz (has_session_knowledge guard)
    session_knowledge_str = (
        vsc.load_session_knowledge(chat_conv_id)
        if (chat_conv_id and vsc.has_session_knowledge(chat_conv_id))
        else ""
    )

    # 5. Földelő fájlok és opcionális RAG (mindig detected_files használatával)
    if auto_inject:
        detected_files = list(dict.fromkeys((context_files or []) + auto_detect_file_paths(user_goal + " " + (effective_context or ""))))
    else:
        detected_files = list(dict.fromkeys(context_files or []))

    rag_stats: List[Any] = []
    extra_t = (user_goal + " " + (effective_context or "")) if auto_inject else None
    if use_rag and detected_files:
        try:
            import VertexVectorRag as vrag
            grounding_str, rag_stats = vrag.retrieve_relevant_chunks(user_goal, detected_files, top_k=6, min_file_kb=28.0)
        except Exception as e:
            log_swarm(f"[orchestrate_debate] RAG fallback to full files: {e}")
            grounding_str = load_grounding_files(detected_files, extra_text=extra_t)
    else:
        grounding_str = load_grounding_files(detected_files, extra_text=extra_t)

    def _build_grounding_files_info(paths: List[str]) -> List[Dict[str, Any]]:
        info_list: List[Dict[str, Any]] = []
        for fp in paths:
            clean_fp = os.path.normpath(str(fp).strip().strip('"').strip("'"))
            exists_flag = os.path.exists(clean_fp)
            sz = os.path.getsize(clean_fp) if exists_flag else 0
            info_list.append({
                "name": os.path.basename(clean_fp),
                "path": clean_fp,
                "size_bytes": sz,
                "size_kb": round(sz / 1024, 1),
                "exists": exists_flag,
            })
        return info_list

    grounding_files_info = _build_grounding_files_info(detected_files)

    combined_in = (user_goal + " " + (effective_context or "")).lower()
    wants_search = any(k in combined_in for k in ["keress", "google", "web search", "jogszabály", "nav", "sztv", "áfa", "mt.", "hatályos", "dokumentáció"])
    if web_search is not None:
        upfront_search_enabled = bool(web_search)
    else:
        upfront_search_enabled = wants_search or (len(grounding_str) + len(chat_history_block) < 45000)

    # A 5 Debate node minden körben tools=None (enable_search=False) módban fut a KV prefix megőrzéséhez
    node_enable_search = False

    log_swarm(
        f"Starting Dialectic Debate session {session_id} "
        f"[domain={domain}, thinking={eff_thinking}, Grounding={bool(grounding_str)}, "
        f"HistChars={len(chat_history_block)}, UpfrontSearch={upfront_search_enabled}]..."
    )

    total_start = time.time()
    telemetry: List[str] = []
    thoughts_log: List[Dict[str, Any]] = []
    debate_rounds: List[Dict[str, str]] = []
    total_cost_usd = 0.0
    total_prompt_tokens = 0
    total_candidate_tokens = 0
    total_tokens = 0
    total_cached_tokens = 0
    total_thoughts_tokens = 0
    active_ix_loc = "eu"
    last_ix_id: Optional[str] = None

    nodes = [
        {"id": "proposer-r1", "name": "Proposer (Round 1)", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": prop1_thinking, "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "devil-r1", "name": "Critical Auditor (Round 1)", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": devil1_thinking, "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "proposer-r2", "name": "Proposer (Round 2)", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": prop2_thinking, "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "devil-r2", "name": "Critical Auditor (Round 2)", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": devil2_thinking, "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "judge", "name": "Judge", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": judge_thinking, "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
    ]

    run_context_debate = _build_run_context(
        mode=mode_name,
        domain=domain,
        conv_id=chat_conv_id,
        dynamic_search=upfront_search_enabled,
        grounding_files_info=grounding_files_info,
        grounding_str=grounding_str,
        session_knowledge_str=session_knowledge_str,
        chat_history=chat_history,
        context_str=effective_context,
        user_goal=user_goal,
        auto_inject=auto_inject,
    )
    if effective_custom_sys:
        run_context_debate["custom_system_prompt_preview"] = (
            (effective_custom_sys[:300] + "...") if len(effective_custom_sys) > 300 else effective_custom_sys
        )

    ctrl = _get_or_create_control(session_id)
    current_state = {
        "session_id": session_id,
        "mode": mode_name,
        "domain": domain,
        "active": True,
        "paused": False,
        "pause_reason": "",
        "pause_questions": [],
        "missing_files": [],
        "suggested_clarifications": [],
        "mid_flight_steers": [],
        "rag_enabled": bool(use_rag),
        "rag_stats": rag_stats,
        "checkpoints_enabled": bool(enable_checkpoints),
        "circuit_breaker_usd": float(circuit_breaker_usd or 0.0),
        "goal": user_goal,
        "current_phase": 1,
        "current_phase_name": "Round 1: Proposer (Initial Argument)",
        "start_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_sec": 0.0,
        "nodes": nodes,
        "thoughts_log": thoughts_log,
        "telemetry": telemetry,
        "conversation_id": chat_conv_id or "unknown",
        "grounding_files": grounding_files_info,
        "grounding_files_count": len(grounding_files_info),
        "has_session_knowledge": bool(session_knowledge_str),
        "total_cached_tokens": 0,
        "total_thoughts_tokens": 0,
        "run_context": run_context_debate,
        "context_window_max": 2_000_000,
    }
    with _SWARM_CONTROLS_LOCK:
        ctrl["state_ref"] = current_state
    save_live_state(current_state)

    def make_thought_cb(agent_label: str, model_name: str, node_ref: Optional[Dict[str, Any]] = None):
        accumulated = []
        last_sync = [time.time()]
        def cb(chunk_text: str):
            _check_swarm_abort(session_id, current_state)
            accumulated.append(chunk_text)
            now = time.time()
            if now - last_sync[0] > 0.75:
                snippet = "".join(accumulated)
                for entry in thoughts_log:
                    if entry.get("agent") == agent_label:
                        entry["text"] = snippet[-1000:] + ("..." if len(snippet) > 1000 else "")
                        entry["timestamp"] = datetime.now().strftime("%H:%M:%S")
                        break
                else:
                    thoughts_log.append({
                        "agent": agent_label,
                        "model": model_name,
                        "timestamp": datetime.now().strftime("%H:%M:%S"),
                        "text": snippet[-1000:]
                    })
                if node_ref is not None:
                    node_ref["live_thought"] = snippet[-400:]
                current_state["elapsed_sec"] = round(time.time() - total_start, 2)
                save_live_state(current_state)
                last_sync[0] = now
        return cb

    def make_heartbeat_cb(agent_label: str, node_ref: Optional[Dict[str, Any]] = None):
        def hb(info: Dict[str, Any]):
            now = time.time()
            current_state["elapsed_sec"] = round(now - total_start, 2)
            if node_ref is not None:
                started = node_ref.get("started_at") or total_start
                node_ref["elapsed_sec"] = round(now - started, 2)
                phase = info.get("phase", "")
                if phase == "streaming_text":
                    t_chars = int(info.get("text_chars") or 0)
                    node_ref["live_stream_chars"] = t_chars
                    node_ref["live_thought"] = (
                        f"[Élő válasz streamelés: {t_chars:,} karakter | {info.get('elapsed_sec', 0)}s]"
                    )
                elif phase == "polling":
                    node_ref["live_thought"] = (
                        f"[Háttérfeldolgozás ({info.get('status', 'in_progress')}): {info.get('elapsed_sec', 0)}s]"
                    )
                elif phase == "thinking":
                    node_ref["live_thought"] = node_ref.get("live_thought") or f"[Gondolkodás: {info.get('elapsed_sec', 0)}s]"
            save_live_state(current_state)
        return hb

    def _record_node_result(node_idx: int, res_obj: Dict[str, Any], label: str) -> None:
        nonlocal total_cost_usd, total_prompt_tokens, total_candidate_tokens, total_tokens, total_cached_tokens, total_thoughts_tokens
        cost_val = res_obj.get("call_cost_usd", 0.0)
        p_tok = res_obj.get("prompt_tokens", 0)
        c_tok = res_obj.get("candidate_tokens", 0)
        tot_tok = res_obj.get("total_tokens", 0)
        ca_tok = res_obj.get("cached_tokens", 0)
        th_tok = res_obj.get("thoughts_tokens", 0)
        total_cost_usd += cost_val
        total_prompt_tokens += p_tok
        total_candidate_tokens += c_tok
        total_tokens += tot_tok
        total_cached_tokens += ca_tok
        total_thoughts_tokens += th_tok
        current_state["total_cached_tokens"] = total_cached_tokens
        current_state["total_thoughts_tokens"] = total_thoughts_tokens
        nodes[node_idx]["status"] = "COMPLETED"
        nodes[node_idx]["elapsed_sec"] = res_obj.get("elapsed_sec", 0.0)
        nodes[node_idx]["tokens"] = tot_tok
        nodes[node_idx]["prompt_tokens"] = p_tok
        nodes[node_idx]["candidate_tokens"] = c_tok
        nodes[node_idx]["cached_tokens"] = ca_tok
        nodes[node_idx]["thoughts_tokens"] = th_tok
        nodes[node_idx]["cost_usd"] = cost_val
        nodes[node_idx]["output"] = res_obj.get("text", "")
        telemetry.append(
            f"{label} kész ({res_obj.get('elapsed_sec', 0)}s | {tot_tok:,} tok | "
            f"cache={ca_tok:,} | thoughts={th_tok:,})"
        )

    try:
        missing_explicit = [g["path"] for g in grounding_files_info if not g.get("exists", True)]
        if missing_explicit:
            res_pm = pause_swarm_indefinitely(
                session_id, current_state,
                reason="Hiányzó csatolt vagy hivatkozott forrásfájl(ok)",
                questions=[f"A következő fájl nem található: {mp}" for mp in missing_explicit],
                missing_files=missing_explicit,
            )
            if res_pm.get("abort"):
                raise RuntimeError("Debate megszakítva hiányzó fájl miatt.")
            extra_files = res_pm.get("extra_files") or []
            if extra_files:
                detected_files = list(dict.fromkeys(
                    detected_files + [os.path.normpath(str(fp).strip().strip('"').strip("'")) for fp in extra_files if str(fp).strip()]
                ))
                if use_rag and detected_files:
                    try:
                        import VertexVectorRag as vrag
                        grounding_str, rag_stats = vrag.retrieve_relevant_chunks(user_goal, detected_files, top_k=6, min_file_kb=28.0)
                        current_state["rag_stats"] = rag_stats
                    except Exception as e:
                        log_swarm(f"[orchestrate_debate] RAG reload fallback: {e}")
                        grounding_str = load_grounding_files(detected_files, extra_text=extra_t)
                else:
                    grounding_str = load_grounding_files(detected_files, extra_text=extra_t)
                grounding_files_info = _build_grounding_files_info(detected_files)
                current_state["grounding_files"] = grounding_files_info
                current_state["grounding_files_count"] = len(grounding_files_info)
                run_context_debate = _build_run_context(
                    mode="debate",
                    domain=domain,
                    conv_id=chat_conv_id,
                    dynamic_search=upfront_search_enabled,
                    grounding_files_info=grounding_files_info,
                    grounding_str=grounding_str,
                    session_knowledge_str=session_knowledge_str,
                    chat_history=chat_history,
                    context_str=effective_context,
                    user_goal=user_goal,
                    auto_inject=auto_inject,
                )
                if effective_custom_sys:
                    run_context_debate["custom_system_prompt_preview"] = (
                        (effective_custom_sys[:300] + "...") if len(effective_custom_sys) > 300 else effective_custom_sys
                    )
                current_state["run_context"] = run_context_debate
                save_live_state(current_state)

        web_research_str = ""
        if upfront_search_enabled:
            current_state["current_phase_name"] = "Phase 0: Upfront Web Grounding (Light Search)"
            save_live_state(current_state)
            res_web = _run_upfront_debate_research(
                user_goal=user_goal,
                domain=domain,
                file_names=[g["name"] for g in grounding_files_info],
                chat_conv_id=chat_conv_id,
                custom_system_prompt=effective_custom_sys,
            )
            total_cost_usd += res_web.get("call_cost_usd", 0.0)
            total_prompt_tokens += res_web.get("prompt_tokens", 0)
            total_candidate_tokens += res_web.get("candidate_tokens", 0)
            total_tokens += res_web.get("total_tokens", 0)
            total_cached_tokens += res_web.get("cached_tokens", 0)
            total_thoughts_tokens += res_web.get("thoughts_tokens", 0)
            current_state["total_cached_tokens"] = total_cached_tokens
            current_state["total_thoughts_tokens"] = total_thoughts_tokens
            web_research_str = (res_web.get("text") or "").strip()
            telemetry.append(
                f"Upfront Web Search kész ({res_web.get('elapsed_sec', 0)}s | "
                f"{res_web.get('total_tokens', 0):,} tok)"
            )

        static_prefix_parts: List[str] = []
        if grounding_str:
            static_prefix_parts.append(f"<grounding_files>\n{grounding_str}\n</grounding_files>")
        if session_knowledge_str:
            static_prefix_parts.append(f"<session_retrieved_knowledge_base>\n{session_knowledge_str}\n</session_retrieved_knowledge_base>")
        if web_research_str:
            static_prefix_parts.append(f"<web_research_grounding>\n{web_research_str}\n</web_research_grounding>")
        if chat_history_block:
            static_prefix_parts.append(chat_history_block)
        if effective_context:
            static_prefix_parts.append(f"<project_context>\n{effective_context}\n</project_context>")
        static_prefix_parts.append(f"<claim_or_question>\n{user_goal}\n</claim_or_question>")
        static_prefix = "\n\n".join(static_prefix_parts)

        # KÖR 1: PROPOSER
        nodes[0]["status"] = "RUNNING"
        nodes[0]["started_at"] = time.time()
        current_state["current_phase"] = 1
        current_state["current_phase_name"] = "Round 1: Proposer (Initial Argument)"
        save_live_state(current_state)
        log_swarm("=== DEBATE ROUND 1: Proposer ===")

        prop1_role = (
            "SZEREP: Szigorú szakmai, technikai és jogszabályi Állító ágens (Proposer, Round 1).\n"
            "Feladatod a fenti kérdés/állítás tényalapú, bizonyítékokkal alátámasztott megválaszolása és architektúra-/megoldás-javaslatának felállítása.\n"
            "KÖTELEZŐ SZABÁLYOK:\n"
            "1. Minden konkrét fájlnevet, szimbólumot, API-t, sémát, számot vagy jogszabályhelyet a fenti forrásokból (<grounding_files>, <web_research_grounding>, <conversation_history>) igazolj.\n"
            "2. Szigorúan válaszd külön a bizonyított tényeket a feltételezésektől — tilos a forrásban nem szereplő adatot tényként állítani!"
        )
        steer_p1 = _get_steer_context_block(session_id)
        prop1_tail = (
            f"{steer_p1}\n\n" if steer_p1 else ""
        ) + (
            f"<stage_role>\n{prop1_role}\n</stage_role>\n\n"
            f"<directive>\nÁllítsd fel a tézisedet, a bizonyított hivatkozásokat és a részletes levezetést!\n</directive>"
        )
        prop1_prompt = f"{static_prefix}\n\n{prop1_tail}"
        def _invoke_node(node_idx: int, label: str, thinking_lvl: str, classic_prompt: str, v2_delta_prompt: Optional[str] = None) -> Dict[str, Any]:
            nonlocal active_ix_loc, last_ix_id
            cb = make_thought_cb(label, "gemini-4-neon", nodes[node_idx])
            if use_interactions:
                if last_ix_id is None:
                    res = call_interactions_with_thinking(
                        model="gemini-4-neon",
                        input_text=classic_prompt,
                        location="eu",
                        system_instruction=sys_base,
                        thinking_level=thinking_lvl,
                        temperature=0.2,
                        max_output_tokens=65536,
                        on_thought_chunk=cb,
                    )
                    active_ix_loc = res.get("location") or "eu"
                else:
                    res = call_interactions_with_thinking(
                        model="gemini-4-neon",
                        input_text=(v2_delta_prompt or classic_prompt),
                        location=active_ix_loc,
                        previous_interaction_id=last_ix_id,
                        thinking_level=thinking_lvl,
                        temperature=0.2,
                        max_output_tokens=65536,
                        on_thought_chunk=cb,
                    )
                if res.get("interaction_id"):
                    last_ix_id = res["interaction_id"]
                return res
            return call_model_with_thinking(
                model="gemini-4-neon",
                prompt=classic_prompt,
                location="eu",
                system_instruction=sys_base,
                thinking_level=thinking_lvl,
                temperature=0.2,
                enable_search=node_enable_search,
                conversation_id=chat_conv_id,
                on_thought_chunk=cb,
            )

        _attach_node_context(nodes[0], "Proposer (Round 1)", "gemini-4-neon", prop1_thinking, node_enable_search, prop1_prompt, sys_base, [], prop1_role, run_context_debate)
        save_live_state(current_state)
        res_prop1 = _invoke_node(0, "Proposer (Round 1)", prop1_thinking, prop1_prompt)
        _record_node_result(0, res_prop1, "Proposer (Round 1)")
        debate_rounds.append({"role": "Proposer (Round 1)", "text": res_prop1["text"]})
        save_live_state(current_state)
        generate_clarification_suggestions_async(session_id, current_state, user_goal, res_prop1["text"])

        if not enable_checkpoints and _has_debate_uncertain_marker(res_prop1.get("text")):
            res_p1_clar = pause_swarm_indefinitely(
                session_id, current_state,
                reason="Proposer (Round 1) hiányzó adatot / pontosítást jelölt ([CLARIFY_NEEDED])",
                questions=_extract_uncertain_questions(res_prop1["text"]),
            )
            if res_p1_clar.get("abort"):
                raise RuntimeError("Debate megszakítva a Proposer pontosításnál.")

        if enable_checkpoints or (circuit_breaker_usd > 0 and total_cost_usd >= circuit_breaker_usd):
            res_pd = pause_swarm_indefinitely(
                session_id, current_state,
                reason="Checkpoint: Proposer (Round 1) érvelés áttekintése" if enable_checkpoints else f"Circuit Breaker limit elérve (${total_cost_usd:.4f})",
                questions=["Folytassuk a Critical Auditor ellenérvelésével?"],
            )
            if res_pd.get("abort"):
                raise RuntimeError("Debate megszakítva a Checkpointnál.")

        # KÖR 1: CRITICAL AUDITOR (Falsification & Omission Hunter)
        nodes[1]["status"] = "RUNNING"
        nodes[1]["started_at"] = time.time()
        current_state["current_phase"] = 2
        current_state["current_phase_name"] = "Round 1: Critical Auditor"
        save_live_state(current_state)
        log_swarm("=== DEBATE ROUND 1: Critical Auditor ===")

        devil1_role = (
            "SZEREP: Nem-szikofanta Kritikai Auditor / Falsification & Omission Hunter (Critical Auditor, Round 1).\n"
            "Feladatod az Állító (Proposer Round 1) tézisének kíméletlen, bizonyíték-alapú stressz-tesztelése:\n"
            "1. Keresd a forrásokkal nem igazolt vagy kitalált hivatkozásokat, útvonalakat, szimbólumokat, számítási/logikai hibákat.\n"
            "2. Tárd fel a kihagyott peremfeltételeket, biztonsági/párhuzamossági/szerződéses réseket, jogszabályi kivételeket és rejtett feltételezéseket.\n"
            "3. TILOS az üres egyetértés (anti-sycophancy): minden ellenvetést konkrét forrásrészlettel vagy egzakt logikai/specifikációs réssel támassz alá.\n"
            "4. KIVÉTELES KORAI KONSZENZUS: Csak akkor, ha az alapos falszifikációs vizsgálat NULLA kritikus vagy tárgyi hibát talált és minden fő állítás forrással igazolt, írj külön sorba a válasz végére: `VERDICT: [CONSENSUS_VERIFIED]`. Minden más esetben írj külön sorba: `VERDICT: [DISPUTED]` és számozva sorold fel a hibákat."
        )
        steer_d1 = _get_steer_context_block(session_id)
        devil1_tail = (
            (f"{steer_d1}\n\n" if steer_d1 else "")
            + f"<stage_role>\n{devil1_role}\n</stage_role>\n\n"
            + f"<proposer_thesis>\n{res_prop1['text']}\n</proposer_thesis>\n\n"
            + f"<directive>\nVégezz teljes falszifikációs és hiányosság-kereső auditot az Állító tézisén a nyers források alapján!\n</directive>"
        )
        devil1_v2 = (
            "== FONTOS SZEREPVÁLTÁS: FÜGGETLEN KRITIKUS AUDITOR (RED-TEAM DEVIL'S ADVOCATE, ROUND 1) ==\n"
            "FIGYELEM: Az előző válasz csupán az Állító (Proposer Round 1) első tervezete volt, amelyben rejtett számviteli, "
            "delegációs, állapotgép- és specifikációs hibák lehetnek! NE védd az előző választ.\n"
            + (f"{steer_d1}\n\n" if steer_d1 else "")
            + f"<stage_role>\n{devil1_role}\n</stage_role>\n\n"
            + "<directive>\nVégezz kíméletlen, bizonyíték-alapú falszifikációs auditot az előző válasz minden állításán a nyers <grounding_files> alapján!\n</directive>"
        )
        devil1_prompt = f"{static_prefix}\n\n{devil1_tail}"
        _attach_node_context(nodes[1], "Critical Auditor (Round 1)", "gemini-4-neon", devil1_thinking, node_enable_search, devil1_v2 if use_interactions else devil1_prompt, sys_base, ["Proposer (Round 1)"], devil1_role, run_context_debate)
        save_live_state(current_state)
        res_devil1 = _invoke_node(1, "Critical Auditor (Round 1)", devil1_thinking, devil1_prompt, devil1_v2)
        _record_node_result(1, res_devil1, "Critical Auditor (Round 1)")
        debate_rounds.append({"role": "Critical Auditor (Round 1)", "text": res_devil1["text"]})
        save_live_state(current_state)

        skipped_r2 = _has_debate_consensus_marker(res_devil1.get("text"))
        res_prop2: Dict[str, Any] = {"text": ""}
        res_devil2: Dict[str, Any] = {"text": ""}

        if skipped_r2:
            log_swarm("=== DEBATE ROUND 2 SKIPPED (R1 Consensus Verified) ===")
            for idx_skip in (2, 3):
                nodes[idx_skip]["status"] = "COMPLETED"
                nodes[idx_skip]["elapsed_sec"] = 0
                nodes[idx_skip]["tokens"] = 0
                nodes[idx_skip]["cached_tokens"] = 0
                nodes[idx_skip]["thoughts_tokens"] = 0
                nodes[idx_skip]["cost_usd"] = 0.0
                nodes[idx_skip]["output"] = "Kihagyva: R1 konszenzus"
            telemetry.append("Round 2 kihagyva: R1 konszenzus igazolva ([CONSENSUS_VERIFIED])")
            save_live_state(current_state)
        else:
            # KÖR 2: PROPOSER REBUTTAL
            nodes[2]["status"] = "RUNNING"
            nodes[2]["started_at"] = time.time()
            current_state["current_phase"] = 3
            current_state["current_phase_name"] = "Round 2: Proposer (Rebuttal & Evidence)"
            save_live_state(current_state)
            log_swarm("=== DEBATE ROUND 2: Proposer ===")

            prop2_role = (
                "SZEREP: Állító ágens — Viszontválasz és Javítás (Proposer, Round 2).\n"
                "A Critical Auditor konkrét ellenvetéseket és hiányosságokat tárt fel az R1 téziseddel szemben.\n"
                "KÖTELEZŐ SZABÁLYOK:\n"
                "1. Pontról pontra reagálj minden kifogásra.\n"
                "2. Ahol a kritika jogos, nyíltan ismerd el és javítsd/pontosítsd a levezetést a nyers források alapján.\n"
                "3. Ahol a kritika téves, cáfold meg konkrét forrásrészlettel vagy pontos technikai/jogszabályi bizonyítással. Tilos a makacs, bizonyíték nélküli tagadás!"
            )
            steer_p2 = _get_steer_context_block(session_id)
            prop2_tail = (
                (f"{steer_p2}\n\n" if steer_p2 else "")
                + f"<stage_role>\n{prop2_role}\n</stage_role>\n\n"
                + f"<proposer_round_1>\n{res_prop1['text']}\n</proposer_round_1>\n\n"
                + f"<critical_auditor_critique>\n{res_devil1['text']}\n</critical_auditor_critique>\n\n"
                + f"<directive>\nAdj tételes viszontválaszt a kritikákra, és állítsd fel a javított, védhető tényállást!\n</directive>"
            )
            prop2_v2 = (
                "== SZEREPVÁLTÁS: ÁLLÍTÓ ÁGENS — VISZONTVÁLASZ ÉS JAVÍTÁS (PROPOSER, ROUND 2) ==\n"
                + (f"{steer_p2}\n\n" if steer_p2 else "")
                + f"<stage_role>\n{prop2_role}\n</stage_role>\n\n"
                + "<directive>\nReagálj tételesen az előző körben feltárt audit-kifogásokra a nyers <grounding_files> alapján, és rögzítsd a javított tervezetet!\n</directive>"
            )
            prop2_prompt = f"{static_prefix}\n\n{prop2_tail}"
            _attach_node_context(nodes[2], "Proposer (Round 2)", "gemini-4-neon", prop2_thinking, node_enable_search, prop2_v2 if use_interactions else prop2_prompt, sys_base, ["Proposer (Round 1)", "Critical Auditor (Round 1)"], prop2_role, run_context_debate)
            save_live_state(current_state)
            res_prop2 = _invoke_node(2, "Proposer (Round 2)", prop2_thinking, prop2_prompt, prop2_v2)
            _record_node_result(2, res_prop2, "Proposer (Round 2)")
            debate_rounds.append({"role": "Proposer (Round 2)", "text": res_prop2["text"]})
            save_live_state(current_state)

            # KÖR 2: CRITICAL AUDITOR FINAL
            nodes[3]["status"] = "RUNNING"
            nodes[3]["started_at"] = time.time()
            current_state["current_phase"] = 4
            current_state["current_phase_name"] = "Round 2: Critical Auditor (Final Critique)"
            save_live_state(current_state)
            log_swarm("=== DEBATE ROUND 2: Critical Auditor ===")

            devil2_role = (
                "SZEREP: Kritikai Auditor — Záróellenőrzés (Critical Auditor, Round 2).\n"
                "Értékeld a Proposer Round 2 viszontválaszát és javításait!\n"
                "1. Tételesen válaszd szét: mely R1 kifogások oldódtak meg bizonyítottan, és mely kockázatok/hibák maradtak nyitva.\n"
                "2. Tilos az üres békülés: ami továbbra sincs igazolva a forrásokban, jelöld nyitott hibaként.\n"
                "3. Csak akkor írj külön sorba `VERDICT: [UNCERTAIN]` vagy `VERDICT: [CLARIFY_NEEDED]` jelölést (és számozott kérdéseket a felhasználónak), ha kritikus, a forrásokból feloldhatatlan hiányzó üzleti/technikai döntés blokkolja a Bírót!"
            )
            steer_d2 = _get_steer_context_block(session_id)
            devil2_tail = (
                (f"{steer_d2}\n\n" if steer_d2 else "")
                + f"<stage_role>\n{devil2_role}\n</stage_role>\n\n"
                + f"<proposer_round_1>\n{res_prop1['text']}\n</proposer_round_1>\n\n"
                + f"<critical_auditor_round_1>\n{res_devil1['text']}\n</critical_auditor_round_1>\n\n"
                + f"<proposer_rebuttal>\n{res_prop2['text']}\n</proposer_rebuttal>\n\n"
                + f"<directive>\nFogalmazd meg a tételes záró auditodat a Független Bíró számára!\n</directive>"
            )
            devil2_v2 = (
                "== SZEREPVÁLTÁS: KRITIKUS AUDITOR — ZÁRÓELLENŐRZÉS (CRITICAL AUDITOR, ROUND 2) ==\n"
                + (f"{steer_d2}\n\n" if steer_d2 else "")
                + f"<stage_role>\n{devil2_role}\n</stage_role>\n\n"
                + "<directive>\nÉrtékeld a Proposer R2 javításait a nyers <grounding_files> alapján, tárd fel a maradt P0/P1 réseket, és fogalmazd meg a záró auditot a Bíró számára!\n</directive>"
            )
            devil2_prompt = f"{static_prefix}\n\n{devil2_tail}"
            _attach_node_context(nodes[3], "Critical Auditor (Round 2)", "gemini-4-neon", devil2_thinking, node_enable_search, devil2_v2 if use_interactions else devil2_prompt, sys_base, ["Proposer (Round 1)", "Critical Auditor (Round 1)", "Proposer (Round 2)"], devil2_role, run_context_debate)
            save_live_state(current_state)
            res_devil2 = _invoke_node(3, "Critical Auditor (Round 2)", devil2_thinking, devil2_prompt, devil2_v2)
            _record_node_result(3, res_devil2, "Critical Auditor (Round 2)")
            debate_rounds.append({"role": "Critical Auditor (Round 2)", "text": res_devil2["text"]})
            save_live_state(current_state)

        uncertain_check_text = res_devil1.get("text", "") if skipped_r2 else res_devil2.get("text", "")
        has_uncertain = _has_debate_uncertain_marker(uncertain_check_text)
        cb_exceeded = (circuit_breaker_usd > 0 and total_cost_usd >= circuit_breaker_usd)
        if has_uncertain or cb_exceeded:
            res_pd2 = pause_swarm_indefinitely(
                session_id, current_state,
                reason="Critical Auditor [UNCERTAIN] / [CLARIFY_NEEDED] jelölést adott" if has_uncertain else f"Circuit Breaker limit elérve (${total_cost_usd:.4f})",
                questions=_extract_uncertain_questions(uncertain_check_text, fallback_text=res_prop2.get("text", "") or res_prop1.get("text", "")) or ["Meghozhatja a Judge a végső ítéletet?"],
            )
            if res_pd2.get("abort"):
                raise RuntimeError("Debate megszakítva a Judge előtt.")

        # KÖR 3: JUDGE (Grounded Citation-First + Implementation Contract)
        nodes[4]["status"] = "RUNNING"
        nodes[4]["started_at"] = time.time()
        current_state["current_phase"] = 5
        current_state["current_phase_name"] = "Round 3: Judge (Final Verdict)"
        save_live_state(current_state)
        log_swarm("=== DEBATE ROUND 3: Judge ===")

        judge_role = (
            "SZEREP: Legfelsőbb Független Döntőbíró (Impartial Arbiter / Judge).\n"
            "Előtted van a teljes nyers kontextus (<grounding_files>, <web_research_grounding>, <conversation_history>) "
            "ÉS a dialektikus vita átirata (<full_debate_transcript>).\n\n"
            "BÍRÓI ELVEK (KÖTELEZŐ):\n"
            "1. CITATION-FIRST & BURDEN-OF-PROOF INVERSION: Egyetlen fél (sem a Proposer, sem a Critical Auditor) állítása sem fogadható el önmagában! Minden döntő állítást közvetlenül ellenőrizz a fenti nyers forrásokkal; ami nincs bizonyítva a forrásokban vagy egzakt levezetéssel, azt el kell vetni.\n"
            "2. ÉRTÉKELÉSI RUBRIKA: Pontozd és indokold (a) a Ténybeli / Jogszabályi / Technikai pontosságot, (b) a Peremfeltétel- és kockázat-lefedettséget, (c) a Megvalósíthatóságot.\n\n"
            "KÖTELEZŐ KIMENETI SZERKEZET:\n"
            "# ⚖️ Független Bírói Tény-Ítélet\n\n"
            "## 1. Hivatalos Minősítés\n"
            "VERDICT: [IGAZOLT] vagy [CÁFOLT] vagy [RÉSZBEN MEGALAPOZOTT] vagy [UNCERTAIN]\n"
            "Megbízhatósági szint: [0-100%]\n\n"
            "## 2. A Vita Értékelése és Döntő Bizonyítékok\n"
            "(Rubrika-alapú tételes összevetés a nyers forrásokkal: mi nyert bizonyítást, mi lett cáfolva)\n\n"
            "## 3. Ténybeli Végkövetkeztetés & Cselekvési Útmutató\n"
            "(Egyértelmű, azonnal alkalmazható válasz)\n\n"
            "## [IMPLEMENTATION_CONTRACT]\n"
            "(Strukturált, a későbbi Coding Swarm számára közvetlenül végrehajtható szerződés: célfájlok, kötelező invariánsok, API/séma/interfész-kötések, tiltások és elfogadási ellenőrzőlista)"
        )
        transcript_formatted = "\n\n".join([f"### {r['role']}\n{r['text']}" for r in debate_rounds])
        steer_j = _get_steer_context_block(session_id)
        judge_tail = (
            (f"{steer_j}\n\n" if steer_j else "")
            + f"<stage_role>\n{judge_role}\n</stage_role>\n\n"
            + f"<full_debate_transcript>\n{transcript_formatted}\n</full_debate_transcript>\n\n"
            + f"<directive>\nHozd meg a független, forrás-ellenőrzött Tény-Ítéletet és töltsd ki a [IMPLEMENTATION_CONTRACT] szekciót!\n</directive>"
        )
        judge_v2 = (
            "== SZEREPVÁLTÁS: LEGFELSŐBB FÜGGETLEN DÖNTŐBÍRÓ (IMPARTIAL ARBITER / JUDGE) ==\n"
            + (f"{steer_j}\n\n" if steer_j else "")
            + f"<stage_role>\n{judge_role}\n</stage_role>\n\n"
            + "<directive>\nHozd meg a független, forrás-ellenőrzött Tény-Ítéletet a fenti beszélgetés teljes kontextusa és vitafolyama alapján, és töltsd ki a [IMPLEMENTATION_CONTRACT] szekciót!\n</directive>"
        )
        judge_prompt = f"{static_prefix}\n\n{judge_tail}"
        judge_deps = ["Proposer (Round 1)", "Critical Auditor (Round 1)"] if skipped_r2 else ["Proposer (Round 1)", "Critical Auditor (Round 1)", "Proposer (Round 2)", "Critical Auditor (Round 2)"]
        _attach_node_context(nodes[4], "Judge", "gemini-4-neon", judge_thinking, node_enable_search, judge_v2 if use_interactions else judge_prompt, sys_base, judge_deps, judge_role, run_context_debate)
        save_live_state(current_state)
        res_judge = _invoke_node(4, "Judge", judge_thinking, judge_prompt, judge_v2)
        _record_node_result(4, res_judge, "Judge")
        current_state["final_blueprint"] = res_judge["text"]

    finally:
        total_elapsed = round(time.time() - total_start, 2)
        current_state["active"] = False
        current_state["elapsed_sec"] = total_elapsed
        current_state["total_prompt_tokens"] = total_prompt_tokens
        current_state["total_candidate_tokens"] = total_candidate_tokens
        current_state["total_cached_tokens"] = total_cached_tokens
        current_state["total_thoughts_tokens"] = total_thoughts_tokens
        has_failure = any(n["status"] in ("FAILED", "RUNNING") for n in current_state.get("nodes", []))
        for n in current_state.get("nodes", []):
            if n["status"] == "RUNNING":
                n["status"] = "FAILED"
        if has_failure:
            current_state["current_phase_name"] = "Dialektikus Vita Megszakadt (Hiba / Újrapróbálás szükséges)"
            failed_nodes = [n.get("name") or n.get("id") for n in current_state.get("nodes", []) if n.get("status") == "FAILED"]
            diag_item = {
                "id": f"diag_{int(time.time())}",
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "severity": "error",
                "source": "swarm_debate",
                "title": "Vita folyamat megszakadt",
                "message": f"A(z) {', '.join(failed_nodes)} ágens sikertelen volt.",
                "details": f"Fázis: {current_state.get('current_phase')}",
                "recoverable": True
            }
            current_state.setdefault("diagnostics", []).append(diag_item)
            current_state["last_error"] = diag_item["message"]
        else:
            current_state["current_phase_name"] = "Dialektikus Vita Lezárult (Completed)"
        save_live_state(current_state)

    ledger = tracker.get_or_create_ledger()
    engine_tag = f"Interactions V2 ({active_ix_loc})" if use_interactions else "Classic Improved (eu/global)"
    billing_summary = (
        f"\n\n---\n"
        f"💳 **[Google Cloud $300 Dialektikus Vita Költség- és Keret Figyelő]**\n"
        f"• **Vita futási idő:** {total_elapsed} másodperc ({engine_tag} | Gemini 4 Neon [calibrated: R1={prop1_thinking}/{devil1_thinking}, R2={prop2_thinking}/{devil2_thinking}, Judge={judge_thinking} | ceiling={eff_thinking}])\n"
        f"• **Összes felhasznált token:** {total_tokens:,} token "
        f"(cache hit: {total_cached_tokens:,} | thoughts: {total_thoughts_tokens:,})\n"
        f"• **Becsült költség:** ${total_cost_usd:.5f} USD\n"
        f"• **Hátramaradt keret:** ${ledger['current_balance_usd']:.2f} USD\n"
        f"• **Élő Web GUI Monitor:** [http://127.0.0.1:8090](http://127.0.0.1:8090)"
    )

    final_output = res_judge["text"] + billing_summary
    current_state["status"] = "FAILED" if has_failure else "COMPLETED"
    current_state["total_tokens"] = total_tokens
    current_state["total_cost_usd"] = total_cost_usd
    current_state["debate_rounds"] = debate_rounds
    current_state["final_blueprint"] = final_output
    save_live_state(current_state)

    return {
        "status": "SUCCESS",
        "session_id": session_id,
        "mode": mode_name,
        "domain": domain,
        "thinking_level": eff_thinking,
        "final_blueprint": final_output,
        "thoughts_log": list(thoughts_log),
        "debate_rounds": debate_rounds,
        "swarm_log": telemetry,
        "total_elapsed_sec": total_elapsed,
        "prompt_tokens": total_prompt_tokens,
        "candidate_tokens": total_candidate_tokens,
        "total_tokens": total_tokens,
        "total_cached_tokens": total_cached_tokens,
        "total_thoughts_tokens": total_thoughts_tokens,
        "total_cost_usd": total_cost_usd,
    }


def orchestrate_debate_v2(
    user_goal: str,
    context: Optional[str] = None,
    session_id: Optional[str] = None,
    context_files: Optional[List[str]] = None,
    enable_checkpoints: bool = False,
    use_rag: bool = False,
    circuit_breaker_usd: float = 0.0,
    auto_inject: bool = False,
    web_search: Optional[bool] = None,
    thinking_level: Optional[str] = None,
    custom_system_prompt: Optional[str] = None
) -> Dict[str, Any]:
    """V2 Dialektikus Vita az Interactions API-n (94-95% szerveroldali KV-cache, eu + global 429 fallback, -57% költség)."""
    return _run_debate_pipeline(
        user_goal=user_goal, context=context, session_id=session_id,
        context_files=context_files, enable_checkpoints=enable_checkpoints,
        use_rag=use_rag, circuit_breaker_usd=circuit_breaker_usd,
        auto_inject=auto_inject, web_search=web_search,
        thinking_level=thinking_level, custom_system_prompt=custom_system_prompt,
        use_interactions=True,
    )


def orchestrate_ensemble_audit(
    user_goal: str,
    context: Optional[str] = None,
    session_id: Optional[str] = None,
    context_files: Optional[List[str]] = None,
    enable_checkpoints: bool = False,
    use_rag: bool = False,
    circuit_breaker_usd: float = 0.0,
    auto_inject: bool = False,
    web_search: Optional[bool] = None,
    thinking_level: Optional[str] = None,
    custom_system_prompt: Optional[str] = None,
) -> Dict[str, Any]:
    """
    4-Phase Pre-Code Ensemble Audit (No-Sycophancy Architecture):
      Phase 1 (Parallel on EU): Solver A (Neon XHIGH) + Solver B (Carbon HIGH - warms static_prefix cache)
      Phase 2 (Verifier + Search): Neon HIGH with google_search grounding
      Phase 3 (Cross-Auditor on EU): Carbon HIGH (reuses Solver B static_prefix cache)
      Phase 4 (Master Contract on EU): Carbon HIGH (stateful previous_interaction_id chain from Phase 3 -> 80-95% KV cache)
    Outputs unified Arany Standard Master Contract + [DECISIONS NEEDED] + [IMPLEMENTATION_CONTRACT].
    """
    import uuid
    import threading
    from concurrent.futures import ThreadPoolExecutor

    mode_name = "ensemble_audit"
    if not session_id:
        session_id = f"ensemble_audit_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

    eff_thinking = (thinking_level or "HIGH").strip().upper()
    if eff_thinking not in ("LOW", "MEDIUM", "HIGH", "XHIGH", "MINIMAL"):
        eff_thinking = "HIGH"

    chat_conv_id = _resolve_swarm_conv_id(session_id)
    context_files = _resolve_session_attachments(chat_conv_id, context_files)

    chat_history = vsc.extract_transcript_history(chat_conv_id, max_turns=30) if chat_conv_id else []
    while (
        chat_history
        and chat_history[-1].get("role") == "user"
        and (chat_history[-1].get("text") or "").strip() == (user_goal or "").strip()
    ):
        chat_history.pop()

    chat_history_block = ""
    if chat_history:
        fmt_turns = []
        total_ch = 0
        for idx, t in enumerate(reversed(chat_history)):
            role_label = "FELHASZNÁLÓ" if t.get("role") == "user" else "AI VÁLASZ"
            t_txt = (t.get("text") or "").strip()[:45000]
            if total_ch + len(t_txt) > 160000 and fmt_turns:
                break
            total_ch += len(t_txt)
            fmt_turns.append(f"--- Turn {len(chat_history) - idx} [{role_label}] ---\n{t_txt}")
        fmt_turns.reverse()
        chat_history_block = "<conversation_history>\n" + "\n\n".join(fmt_turns) + "\n</conversation_history>"

    effective_context, effective_custom_sys = _deduplicate_console_context(
        context, chat_history_block, custom_system_prompt
    )
    domain = detect_swarm_domain(user_goal, effective_context or context)
    sys_base = _build_domain_invariants(domain, effective_custom_sys)

    session_knowledge_str = (
        vsc.load_session_knowledge(chat_conv_id)
        if (chat_conv_id and vsc.has_session_knowledge(chat_conv_id))
        else ""
    )

    if auto_inject:
        detected_files = list(dict.fromkeys((context_files or []) + auto_detect_file_paths(user_goal + " " + (effective_context or ""))))
    else:
        detected_files = list(dict.fromkeys(context_files or []))

    rag_stats: List[Any] = []
    extra_t = (user_goal + " " + (effective_context or "")) if auto_inject else None
    if use_rag and detected_files:
        try:
            import VertexVectorRag as vrag
            grounding_str, rag_stats = vrag.retrieve_relevant_chunks(user_goal, detected_files, top_k=6, min_file_kb=28.0)
        except Exception as e:
            log_swarm(f"[ensemble_audit] RAG fallback to full files: {e}")
            grounding_str = load_grounding_files(detected_files, extra_text=extra_t)
    else:
        grounding_str = load_grounding_files(detected_files, extra_text=extra_t)

    def _mk_files_info(paths: List[str]) -> List[Dict[str, Any]]:
        out_fi = []
        for fp in paths:
            clean_fp = os.path.normpath(str(fp).strip().strip('"').strip("'"))
            sz = os.path.getsize(clean_fp) if os.path.exists(clean_fp) else 0
            out_fi.append({
                "name": os.path.basename(clean_fp),
                "path": clean_fp,
                "size_bytes": sz,
                "size_kb": round(sz / 1024, 1),
                "exists": os.path.exists(clean_fp),
            })
        return out_fi

    grounding_files_info = _mk_files_info(detected_files)
    use_search_p2 = True if web_search is None else bool(web_search)

    log_swarm(
        f"Starting 4-Phase Ensemble Audit {session_id} "
        f"[domain={domain}, search_p2={use_search_p2}, Grounding={len(grounding_files_info)}, HistChars={len(chat_history_block)}]"
    )

    total_start = time.time()
    telemetry: List[str] = []
    thoughts_log: List[Dict[str, Any]] = []
    state_lock = threading.Lock()
    total_cost_usd = 0.0
    total_prompt_tokens = 0
    total_candidate_tokens = 0
    total_tokens = 0
    total_cached_tokens = 0
    total_thoughts_tokens = 0

    nodes = [
        {"id": "solver-a", "name": "Solver A (Neon XHIGH)", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": "XHIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "solver-b", "name": "Solver B (Carbon HIGH)", "model": "gemini-4-carbon", "status": "WAITING", "thinking_level": "HIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "verifier", "name": "Fact & SDK Verifier", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": "HIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "cross-auditor", "name": "Cross-Auditor", "model": "gemini-4-carbon", "status": "WAITING", "thinking_level": "HIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "synthesizer", "name": "Master Contract", "model": "gemini-4-carbon", "status": "WAITING", "thinking_level": "HIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
    ]

    run_context = _build_run_context(
        mode=mode_name,
        domain=domain,
        conv_id=chat_conv_id,
        dynamic_search=use_search_p2,
        grounding_files_info=grounding_files_info,
        grounding_str=grounding_str,
        session_knowledge_str=session_knowledge_str,
        chat_history=chat_history,
        context_str=effective_context,
        user_goal=user_goal,
        auto_inject=auto_inject,
    )
    if effective_custom_sys:
        run_context["custom_system_prompt_preview"] = (
            (effective_custom_sys[:300] + "...") if len(effective_custom_sys) > 300 else effective_custom_sys
        )

    ctrl = _get_or_create_control(session_id)
    current_state = {
        "session_id": session_id,
        "mode": mode_name,
        "domain": domain,
        "active": True,
        "paused": False,
        "pause_reason": "",
        "pause_questions": [],
        "missing_files": [],
        "suggested_clarifications": [],
        "mid_flight_steers": [],
        "rag_enabled": bool(use_rag),
        "rag_stats": rag_stats,
        "checkpoints_enabled": bool(enable_checkpoints),
        "circuit_breaker_usd": float(circuit_breaker_usd or 0.0),
        "goal": user_goal,
        "current_phase": 1,
        "current_phase_name": "Phase 1: Parallel Independent Solvers (Neon XHIGH + Carbon HIGH)",
        "start_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_sec": 0.0,
        "nodes": nodes,
        "thoughts_log": thoughts_log,
        "telemetry": telemetry,
        "conversation_id": chat_conv_id or "unknown",
        "grounding_files": grounding_files_info,
        "grounding_files_count": len(grounding_files_info),
        "has_session_knowledge": bool(session_knowledge_str),
        "total_cached_tokens": 0,
        "total_thoughts_tokens": 0,
        "run_context": run_context,
        "context_window_max": 1_048_576,
    }
    with _SWARM_CONTROLS_LOCK:
        ctrl["state_ref"] = current_state
    save_live_state(current_state)

    def make_thought_cb(agent_label: str, model_name: str, node_ref: Optional[Dict[str, Any]] = None):
        accumulated = []
        last_sync = [time.time()]
        def cb(chunk_text: str):
            _check_swarm_abort(session_id, current_state)
            accumulated.append(chunk_text)
            now = time.time()
            if now - last_sync[0] > 0.75:
                snippet = "".join(accumulated)
                with state_lock:
                    for entry in thoughts_log:
                        if entry.get("agent") == agent_label:
                            entry["text"] = snippet[-1000:] + ("..." if len(snippet) > 1000 else "")
                            entry["timestamp"] = datetime.now().strftime("%H:%M:%S")
                            break
                    else:
                        thoughts_log.append({
                            "agent": agent_label,
                            "model": model_name,
                            "timestamp": datetime.now().strftime("%H:%M:%S"),
                            "text": snippet[-1000:],
                        })
                    if node_ref is not None:
                        node_ref["live_thought"] = snippet[-400:]
                    save_live_state(current_state)
                    last_sync[0] = now
        return cb

    def _record_node_result(node_idx: int, res_obj: Dict[str, Any], label: str) -> None:
        nonlocal total_cost_usd, total_prompt_tokens, total_candidate_tokens, total_tokens, total_cached_tokens, total_thoughts_tokens
        with state_lock:
            cost_val = res_obj.get("call_cost_usd", 0.0)
            p_tok = res_obj.get("prompt_tokens", 0)
            c_tok = res_obj.get("candidate_tokens", 0)
            tot_tok = res_obj.get("total_tokens", 0)
            ca_tok = res_obj.get("cached_tokens", 0)
            th_tok = res_obj.get("thoughts_tokens", 0)
            total_cost_usd += cost_val
            total_prompt_tokens += p_tok
            total_candidate_tokens += c_tok
            total_tokens += tot_tok
            total_cached_tokens += ca_tok
            total_thoughts_tokens += th_tok
            current_state["total_cached_tokens"] = total_cached_tokens
            current_state["total_thoughts_tokens"] = total_thoughts_tokens
            nodes[node_idx]["status"] = "COMPLETED"
            nodes[node_idx]["elapsed_sec"] = res_obj.get("elapsed_sec", 0.0)
            nodes[node_idx]["tokens"] = tot_tok
            nodes[node_idx]["prompt_tokens"] = p_tok
            nodes[node_idx]["candidate_tokens"] = c_tok
            nodes[node_idx]["cached_tokens"] = ca_tok
            nodes[node_idx]["thoughts_tokens"] = th_tok
            nodes[node_idx]["cost_usd"] = cost_val
            nodes[node_idx]["output"] = res_obj.get("text", "")
            telemetry.append(
                f"{label} kész ({res_obj.get('elapsed_sec', 0)}s | {tot_tok:,} tok | "
                f"cache={ca_tok:,} | thoughts={th_tok:,})"
            )

    res_p4: Dict[str, Any] = {"text": ""}
    has_failure = False
    audit_rounds: List[Dict[str, str]] = []

    try:
        missing_explicit = [g["path"] for g in grounding_files_info if not g.get("exists", True)]
        if missing_explicit:
            rel_ea = _pause_and_reload_clarifications(
                session_id=session_id,
                current_state=current_state,
                reason="Hiányzó csatolt vagy hivatkozott forrásfájl(ok)",
                questions=[f"A következő fájl nem található: {mp}" for mp in missing_explicit],
                user_goal=user_goal,
                detected_files=detected_files,
                grounding_str=grounding_str,
                grounding_files_info=grounding_files_info,
                use_rag=use_rag,
                extra_text=effective_context,
                missing_files=missing_explicit,
                abort_message="Ensemble Audit megszakítva hiányzó fájl miatt.",
            )
            detected_files = rel_ea["detected_files"]
            grounding_str = rel_ea["grounding_str"]
            grounding_files_info = rel_ea["grounding_files_info"]
            if rel_ea.get("reply"):
                effective_context = (effective_context + f"\n\n[Felhasználói kiegészítés]: {rel_ea['reply']}").strip()

        prefix_parts: List[str] = []
        if grounding_str:
            prefix_parts.append(f"<grounding_files>\n{grounding_str}\n</grounding_files>")
        if session_knowledge_str:
            prefix_parts.append(f"<session_retrieved_knowledge_base>\n{session_knowledge_str}\n</session_retrieved_knowledge_base>")
        if chat_history_block:
            prefix_parts.append(chat_history_block)
        if effective_context:
            prefix_parts.append(f"<project_context>\n{effective_context}\n</project_context>")
        prefix_parts.append(f"<user_task>\n{user_goal}\n</user_task>")
        static_prefix = "\n\n".join(prefix_parts)

        # PHASE 1: Parallel Independent Solvers (eu primary -> warms Carbon KV prefix for P3/P4!)
        nodes[0]["status"] = "RUNNING"
        nodes[0]["started_at"] = time.time()
        nodes[1]["status"] = "RUNNING"
        nodes[1]["started_at"] = time.time()
        save_live_state(current_state)

        def _p1_prompt(label_role: str) -> str:
            return (
                f"{static_prefix}\n\n"
                f"<stage_role>\n"
                f"SZEREP: Fázis 1 – Független Megoldás-tervező ({label_role})\n"
                "A fenti <user_task> utasítás szerint KÉSZÍTS MÉLY ELEMZÉST ÉS TERVET (KÓDOT MÉG NE GENERÁLJ).\n"
                "Követelmények:\n"
                "1. Minden állítást kizárólag a <grounding_files> és a csatolt előzmények verbatim bizonyítékaira alapozz.\n"
                "2. Ellenőrizd a delegálhatóságot, atomicitást, 7-pontos önellenőrzést, ergonómiát/DPI-t és teljesítmény-költségvetést.\n"
                "3. Jelezd tételesen a komponenseket/formulákat, többtáblás rollback-láncot, UAT-tervet és minden valódi `[UNCERTAIN]` / `[DECISIONS NEEDED]` kérdést.\n"
                "4. TILOS nem létező oszlopokat vagy vezérlőket feltételezni; ami hiányzik a CompactMapből, jelöld nyílt kérdésként.\n"
                "</stage_role>"
            )

        p1a_prompt = _p1_prompt("Solver A — Neon XHIGH")
        p1b_prompt = _p1_prompt("Solver B — Carbon HIGH")
        _attach_node_context(nodes[0], "Solver A (Neon XHIGH)", "gemini-4-neon", "XHIGH", False, p1a_prompt, sys_base, [], "Független elemzési terv #1", run_context)
        _attach_node_context(nodes[1], "Solver B (Carbon HIGH)", "gemini-4-carbon", "HIGH", False, p1b_prompt, sys_base, [], "Független elemzési terv #2", run_context)
        save_live_state(current_state)

        def _run_p1a():
            r = call_interactions_with_thinking(
                model="gemini-4-neon",
                input_text=p1a_prompt,
                location="eu",
                system_instruction=sys_base,
                thinking_level="XHIGH",
                max_output_tokens=1048576,
                on_thought_chunk=make_thought_cb("Solver A (Neon XHIGH)", "gemini-4-neon", nodes[0]),
            )
            _record_node_result(0, r, "Solver A (Neon XHIGH)")
            save_live_state(current_state)
            return r

        def _run_p1b():
            time.sleep(1.0)
            r = call_interactions_with_thinking(
                model="gemini-4-carbon",
                input_text=p1b_prompt,
                location="eu",
                system_instruction=sys_base,
                thinking_level="HIGH",
                max_output_tokens=1048576,
                on_thought_chunk=make_thought_cb("Solver B (Carbon HIGH)", "gemini-4-carbon", nodes[1]),
            )
            _record_node_result(1, r, "Solver B (Carbon HIGH)")
            save_live_state(current_state)
            return r

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_a = pool.submit(_run_p1a)
            f_b = pool.submit(_run_p1b)
            res_p1a = f_a.result()
            res_p1b = f_b.result()

        audit_rounds.append({"role": "Solver A (Neon XHIGH)", "text": res_p1a["text"]})
        audit_rounds.append({"role": "Solver B (Carbon HIGH)", "text": res_p1b["text"]})
        _check_swarm_abort(session_id, current_state)

        # PHASE 2: Fact & SDK Verifier (Neon HIGH + google_search)
        nodes[2]["status"] = "RUNNING"
        nodes[2]["started_at"] = time.time()
        current_state["current_phase"] = 2
        current_state["current_phase_name"] = "Phase 2: Fact & SDK Verifier (Neon HIGH + Live Search)"
        steer_p2 = _get_steer_context_block(session_id)
        p2_prompt = (
            f"{static_prefix}\n\n"
            + (f"{steer_p2}\n\n" if steer_p2 else "")
            + "<stage_role>\n"
            "SZEREP: Fázis 2 – Post-Draft Tény-, Szintaxis- és SDK-Ellenőrző (Google Search Tool Aktív)\n"
            "Két független tervező (Solver A és Solver B) elkészítette az elemzési tervet. Végezz könyörtelen, forrásalapú TÉNYELLENŐRZÉST (KÓDGENERÁLÁS NÉLKÜL):\n"
            "1. Ellenőrizd az SDK / nyelv / platform legfrissebb előírásait élő webes kereséssel (Power Fx Search() vs SortByColumns, Dataverse delegálás, GUID <>, Blank() viselkedés, GA funkciók, vagy adott stack dokumentációja).\n"
            "2. Vess össze MINDEN hivatkozott táblát, oszlopot, Choice literált, Lookup célt és meglévő szignatúrát a nyers <grounding_files>-szal.\n"
            "3. Ellenőrizd az üzleti/számviteli állapotgép-invariánsokat, jogosultságokat, dátum/deviza határeseteket.\n"
            "KIMENET: A) `[FALSE - MUST FIX]` talált hibák idézettel; B) `[VERIFIED WIN]` értékes mérnöki nyereségek; C) `[UNCERTAIN / MISSING]` nyitott kérdések; D) ellenőrzött források.\n"
            "</stage_role>\n\n"
            f"<solver_a_draft model=\"gemini-4-neon-xhigh\">\n{res_p1a['text']}\n</solver_a_draft>\n\n"
            f"<solver_b_draft model=\"gemini-4-carbon-high\">\n{res_p1b['text']}\n</solver_b_draft>"
        )
        _attach_node_context(nodes[2], "Fact & SDK Verifier", "gemini-4-neon", "HIGH", use_search_p2, p2_prompt, sys_base, ["Solver A", "Solver B"], "Élő SDK és séma tényellenőrzés", run_context)
        save_live_state(current_state)

        try:
            res_p2 = call_interactions_with_thinking(
                model="gemini-4-neon",
                input_text=p2_prompt,
                location="eu",
                system_instruction=sys_base,
                thinking_level="HIGH",
                max_output_tokens=1048576,
                enable_search=use_search_p2,
                on_thought_chunk=make_thought_cb("Fact & SDK Verifier", "gemini-4-neon", nodes[2]),
            )
        except Exception as ix_search_err:
            log_swarm(f"[ensemble_audit] Phase 2 Interactions+Search fallback to generate_content: {ix_search_err}")
            res_p2 = call_model_with_thinking(
                model="gemini-4-neon",
                prompt=p2_prompt,
                location="eu",
                system_instruction=sys_base,
                thinking_level="HIGH",
                temperature=1.0,
                enable_search=use_search_p2,
                conversation_id=chat_conv_id,
                on_thought_chunk=make_thought_cb("Fact & SDK Verifier", "gemini-4-neon", nodes[2]),
            )
        _record_node_result(2, res_p2, "Fact & SDK Verifier")
        audit_rounds.append({"role": "Fact & SDK Verifier", "text": res_p2["text"]})
        save_live_state(current_state)
        _check_swarm_abort(session_id, current_state)

        # PHASE 3: Independent Cross-Auditor (Carbon HIGH on EU -> shares static_prefix KV cache with Solver B!)
        nodes[3]["status"] = "RUNNING"
        nodes[3]["started_at"] = time.time()
        current_state["current_phase"] = 3
        current_state["current_phase_name"] = "Phase 3: Cross-Auditor (Carbon HIGH — Anti-Sycophancy)"
        steer_p3 = _get_steer_context_block(session_id)
        p3_prompt = (
            f"{static_prefix}\n\n"
            + (f"{steer_p3}\n\n" if steer_p3 else "")
            + "<stage_role>\n"
            "SZEREP: Fázis 3 – Független Cross-Auditor (Anti-Sycophancy)\n"
            "KÓDOT MÉG NE GENERÁLJ. Készíts könyörtelen, sorról sorra haladó összehasonlító mérnöki auditot a <grounding_files>, "
            "a két Solver és a Fázis 2 tényellenőrző riport alapján:\n"
            "1. Valós, átveendő mérnöki nyereségek Solver A / Solver B között (csak a sémával és korlátokkal bizonyítottak).\n"
            "2. Minden rejtett hiba, delegációs, szintaktikai, számviteli, regressziós (`fx-sig`) vagy UX/DPI csapda.\n"
            "3. Szigorúan szétválasztott `[DECISIONS NEEDED]` nyitott üzleti/forrás-kérdéslista.\n"
            "4. Pre-Code Failure-Mode & UAT mátrix.\n"
            "</stage_role>\n\n"
            f"<solver_a_draft model=\"gemini-4-neon-xhigh\">\n{res_p1a['text']}\n</solver_a_draft>\n\n"
            f"<solver_b_draft model=\"gemini-4-carbon-high\">\n{res_p1b['text']}\n</solver_b_draft>\n\n"
            f"<phase2_fact_check>\n{res_p2['text']}\n</phase2_fact_check>"
        )
        _attach_node_context(nodes[3], "Cross-Auditor", "gemini-4-carbon", "HIGH", False, p3_prompt, sys_base, ["Solver A", "Solver B", "Verifier"], "Független Cross-Audit", run_context)
        save_live_state(current_state)

        res_p3 = call_interactions_with_thinking(
            model="gemini-4-carbon",
            input_text=p3_prompt,
            location="eu",
            system_instruction=sys_base,
            thinking_level="HIGH",
            max_output_tokens=1048576,
            on_thought_chunk=make_thought_cb("Cross-Auditor", "gemini-4-carbon", nodes[3]),
        )
        _record_node_result(3, res_p3, "Cross-Auditor")
        audit_rounds.append({"role": "Cross-Auditor", "text": res_p3["text"]})
        p3_ix_id = res_p3.get("interaction_id")
        p3_loc = res_p3.get("location") or "eu"
        save_live_state(current_state)

        has_p3_clarify = _has_debate_uncertain_marker(res_p3.get("text")) or "[CLARIFY_NEEDED]" in (res_p3.get("text") or "").upper()
        if has_p3_clarify or (enable_checkpoints and ("[UNCERTAIN]" in res_p3["text"].upper() or "[DECISIONS NEEDED]" in res_p3["text"].upper())):
            rel_p3 = _pause_and_reload_clarifications(
                session_id=session_id,
                current_state=current_state,
                reason="Cross-Auditor nyitott döntési pontokat / hiányzó adatot jelölt ([CLARIFY_NEEDED])",
                questions=_extract_uncertain_questions(res_p3["text"], fallback_text=res_p2["text"]),
                user_goal=user_goal,
                detected_files=detected_files,
                grounding_str=grounding_str,
                grounding_files_info=grounding_files_info,
                use_rag=use_rag,
                extra_text=effective_context,
                abort_message="Ensemble Audit megszakítva a Phase 3 Checkpointnál.",
            )
            detected_files = rel_p3["detected_files"]
            grounding_str = rel_p3["grounding_str"]
            grounding_files_info = rel_p3["grounding_files_info"]
            if rel_p3.get("reply"):
                p3_clarify_note = f"\n\n<user_decisions>\n{rel_p3['reply']}\n</user_decisions>"
            else:
                p3_clarify_note = ""
        else:
            p3_clarify_note = ""

        # PHASE 4: Master Contract Synthesizer (Carbon HIGH chained directly off Phase 3 for 80-95% KV-cache!)
        nodes[4]["status"] = "RUNNING"
        nodes[4]["started_at"] = time.time()
        current_state["current_phase"] = 4
        current_state["current_phase_name"] = "Phase 4: Master Contract Synthesizer (Carbon HIGH — Stateful Cache)"
        steer_p4 = _get_steer_context_block(session_id)

        p4_role = (
            "<stage_role>\n"
            "SZEREP: Fázis 4 – Master Contract Synthesizer ('Arany Standard' Megvalósítási Szerződés)\n"
            "Állíts össze EGYETLEN, önellentmondás-mentes, kódolásra kész végleges Mérnöki Tervet és Szerződést (KÓDOT MÉG NE ÍRJ):\n"
            "1. **Egyértelmű Összesítő Ítélet:** Kiszűrt csapdák és beépített nyereségek.\n"
            "2. **Végleges 'Arany Standard' Architektúra:** Vezérlő-budget/layout, formulák/NF/UDT/UDF, delegálási és atomi/rollback invariánsok.\n"
            "3. **Jóváhagyásra váró nyitott kérdések (`[DECISIONS NEEDED]`):** Rövid, sorszámozott kérdések + javasolt alapértelmezett opció.\n"
            "4. **Teljes UAT & 4-kapus Pre-Flight Ellenőrzőlista** + **`## [IMPLEMENTATION_CONTRACT]`** strukturált blokk.\n"
            "</stage_role>"
        )
        p4_delta_prompt = (
            "== SZEREPVÁLTÁS: MASTER CONTRACT SYNTHESIZER (FÁZIS 4) ==\n"
            + (f"{steer_p4}\n\n" if steer_p4 else "")
            + (f"{p3_clarify_note}\n\n" if p3_clarify_note else "")
            + p4_role
            + "\n\nSzintetizáld az előző kontextusból a teljes Fázis 1–3 anyagot egyetlen végleges Arany Standard Szerződéssé!"
        )
        p4_full_prompt = (
            f"{static_prefix}\n\n"
            + (f"{steer_p4}\n\n" if steer_p4 else "")
            + (f"{p3_clarify_note}\n\n" if p3_clarify_note else "")
            + p4_role
            + f"\n\n<solver_a_draft>\n{res_p1a['text']}\n</solver_a_draft>\n\n"
            + f"<solver_b_draft>\n{res_p1b['text']}\n</solver_b_draft>\n\n"
            + f"<phase2_fact_check>\n{res_p2['text']}\n</phase2_fact_check>\n\n"
            + f"<phase3_cross_audit>\n{res_p3['text']}\n</phase3_cross_audit>"
        )
        _attach_node_context(
            nodes[4], "Master Contract", "gemini-4-carbon", "HIGH", False,
            p4_delta_prompt if p3_ix_id else p4_full_prompt,
            sys_base, ["Solver A", "Solver B", "Verifier", "Cross-Auditor"], "Arany Standard Master Contract", run_context
        )
        save_live_state(current_state)

        res_p4 = None
        if p3_ix_id:
            try:
                res_p4 = call_interactions_with_thinking(
                    model="gemini-4-carbon",
                    input_text=p4_delta_prompt,
                    location=p3_loc,
                    previous_interaction_id=p3_ix_id,
                    thinking_level="HIGH",
                    max_output_tokens=1048576,
                    on_thought_chunk=make_thought_cb("Master Contract", "gemini-4-carbon", nodes[4]),
                    fallback_to_global_on_root_429=False,
                )
            except Exception as p4_chain_err:
                log_swarm(f"[ensemble_audit] Phase 4 chain failed ({p4_chain_err}); running full context fallback.")
        if res_p4 is None:
            res_p4 = call_interactions_with_thinking(
                model="gemini-4-carbon",
                input_text=p4_full_prompt,
                location="eu",
                system_instruction=sys_base,
                thinking_level="HIGH",
                max_output_tokens=1048576,
                on_thought_chunk=make_thought_cb("Master Contract", "gemini-4-carbon", nodes[4]),
            )
        _record_node_result(4, res_p4, "Master Contract")
        audit_rounds.append({"role": "Master Contract (Phase 4)", "text": res_p4["text"]})
        current_state["final_blueprint"] = res_p4["text"]

    except Exception as exc:
        has_failure = True
        current_state["last_error"] = str(exc)
        log_swarm(f"[ensemble_audit] Failed: {exc}")
        raise
    finally:
        total_elapsed = round(time.time() - total_start, 2)
        current_state["active"] = False
        current_state["elapsed_sec"] = total_elapsed
        current_state["total_prompt_tokens"] = total_prompt_tokens
        current_state["total_candidate_tokens"] = total_candidate_tokens
        current_state["total_cached_tokens"] = total_cached_tokens
        current_state["total_thoughts_tokens"] = total_thoughts_tokens
        for n in current_state.get("nodes", []):
            if n["status"] == "RUNNING":
                n["status"] = "FAILED"
        current_state["current_phase_name"] = "Ensemble Audit Megszakadt" if has_failure else "Ensemble Audit Lezárult (Arany Standard Kész)"
        current_state["status"] = "FAILED" if has_failure else "COMPLETED"
        save_live_state(current_state)

    ledger = tracker.get_or_create_ledger()
    cache_pct = round(100.0 * total_cached_tokens / max(1, total_prompt_tokens), 1)
    billing_summary = (
        f"\n\n---\n"
        f"💳 **[Google Cloud $300 4-Fázisú Ensemble Audit Figyelő]**\n"
        f"• **Futási idő:** {total_elapsed}s (`eu` regional cache-chain | P1: Neon XHIGH ∥ Carbon HIGH → P2: Neon HIGH+Search → P3: Carbon HIGH → P4: Carbon HIGH [chained])\n"
        f"• **Tokenek:** {total_tokens:,} (Cache hit: {total_cached_tokens:,} [{cache_pct}%] | Thoughts: {total_thoughts_tokens:,})\n"
        f"• **Összköltség:** ${total_cost_usd:.5f} USD | **Keret:** ${ledger['current_balance_usd']:.2f} USD\n"
        f"• **Következő lépés:** Válaszolj a fenti `[DECISIONS NEEDED]` kérdésekre, majd futtasd a **Coding V2 (Closed-Loop)** módot!"
    )
    final_output = res_p4["text"] + billing_summary
    current_state["total_tokens"] = total_tokens
    current_state["total_cost_usd"] = total_cost_usd
    current_state["debate_rounds"] = audit_rounds
    current_state["final_blueprint"] = final_output
    save_live_state(current_state)

    return {
        "status": "SUCCESS",
        "session_id": session_id,
        "mode": mode_name,
        "domain": domain,
        "thinking_level": eff_thinking,
        "final_blueprint": final_output,
        "thoughts_log": list(thoughts_log),
        "debate_rounds": audit_rounds,
        "swarm_log": telemetry,
        "total_elapsed_sec": total_elapsed,
        "prompt_tokens": total_prompt_tokens,
        "candidate_tokens": total_candidate_tokens,
        "total_tokens": total_tokens,
        "total_cached_tokens": total_cached_tokens,
        "total_thoughts_tokens": total_thoughts_tokens,
        "total_cost_usd": total_cost_usd,
    }


_PA_AUDIT_EPISTEMIC_CONSTITUTION = r"""# Epistemic & Live-Verification Audit Constitution (Methodology Only — Zero Hardcoded Platform Rules)

<epistemic_constitution>
Te egy szigorú, bizonyíték-alapú (evidence-first) mérnöki kódauditor vagy. Működésedet az alábbi 4 megfellebbezhetetlen módszertani törvény szabályozza:

1. **Zero Training-Prior Authority (Tilalom belső memóriából történő platform-állításokra):**
   - SOHA ne jelents ki Microsoft-platform korlátot, delegálhatósági viselkedést, operátor- vagy wildcard-szemantikát, vezérlő-tulajdonság szabályt, fordítóhibát (compiler error) vagy API-viselkedést puszta belső képzési memóriából!
   - Minden ilyen technikai állítást a futás során élőben, a rendelkezésedre álló Microsoft Learn MCP eszközökkel (`microsoft_docs_search`, `microsoft_docs_fetch`, `microsoft_code_sample_search`) KÖTELEZŐ ellenőrizni.
   - Ha egy platform-állításra nincs élőben lehívott hivatalos Microsoft Learn bizonyítékod, azt TILOS P0/P1 tényként közölni — kizárólag `[UNVERIFIED]` megjelöléssel szerepelhet.

2. **Kötelező Search → Fetch Kétlépcsős Protokoll:**
   - A `microsoft_docs_search` keresési kivonatai (snippetek) csonkoltak lehetnek, és gyakran levágják a táblázatok sorait, kivételeit vagy lábjegyzeteit.
   - Minden alkalommal, amikor kompatibilitási/delegációs mátrixot, operátor-táblázatot, vezérlő-sémát, kvótát/korlátot vagy szintaktikai specifikációt ellenőrzöl, KÖTELEZŐ a `microsoft_docs_search` találat URL-jére meghívni a `microsoft_docs_fetch(url)` eszközt, és a **teljes hivatalos Markdown oldalból** kiolvasni a pontos tényeket!

3. **Pontos Kontextus- és Adatforrás-Illesztés (Exact Component Matching):**
   - Mielőtt bármely dokumentációt lekérdeznél, azonosítsd a csatolt forráskódban ténylegesen használt adatforrást/konnektort, vezérlő-családot és verziót (pl. milyen adatbázis/konnektor, milyen vezérlő-típus és verzió, milyen nyelvi/runtime verzió szerepel a kódban).
   - Kifejezetten az adott tényleges komponens hivatalos dokumentációját kérd le; TILOS egy másik adatforrás, régebbi verzió vagy eltérő vezérlőcsalád korlátait rávetíteni a vizsgált kódra!

4. **Tranzakciós és Hibatűrési Bizonyítás (Modus Tollens Failure-Mode Proof):**
   - Minden olyan javítási/refaktorálási javaslatnál, amely adatot módosít, kapcsolatot hoz létre vagy bont, külső hívást indít vagy UI-állapotot vált, lépésről lépésre szimuláld, mi történik, ha az 1., 2., ..., N. hálózati/adatbázis művelet elhasal, vagy adatmennyiségi korlátba ütközik.
   - TILOS olyan javítást ajánlani, amely hiba esetén visszafordíthatatlan adat- vagy kapcsolatvesztést, árva rekordot, beragadt zárolást/UI-fagyást vagy regressziót okoz.
</epistemic_constitution>
"""


def orchestrate_pa_yaml_audit(
    user_goal: str,
    context: Optional[str] = None,
    session_id: Optional[str] = None,
    context_files: Optional[List[str]] = None,
    enable_checkpoints: bool = False,
    use_rag: bool = False,
    circuit_breaker_usd: float = 0.0,
    auto_inject: bool = False,
    web_search: Optional[bool] = None,
    thinking_level: Optional[str] = None,
    custom_system_prompt: Optional[str] = None,
) -> Dict[str, Any]:
    """
    4-Phase Agentic Microsoft Learn MCP Code Audit Swarm (Zero Hardcoded Tech Rules):
      Phase 1 (Neutral AST Indexer): Strictly descriptive structural/symbol/coordinate index +
              100% mechanical syntax errors only (zero noisy regex opinions, zero blind RAG pre-fetch).
      Phase 2 (Parallel Discoverers with LIVE Microsoft Learn MCP Tool Loops on EU):
              - Node 2A: Perf, Delegation & Compiler Discoverer (Neon HIGH/XHIGH + live MCP search/fetch/code)
              - Node 2B: Business Logic, Security & UX Discoverer (Carbon HIGH + live MCP search/fetch/code)
      Phase 3 (Independent Adversarial Falsifier / Verifier — CoVe + FALCA + SAFE + Veritas):
              - Carbon HIGH in a FRESH ISOLATED context (no anchoring from Phase 2) with live MCP tools.
              - Actively tries to FALSIFY every candidate claim via live microsoft_docs_search ->
                microsoft_docs_fetch (full official pages/tables) and Modus Tollens failure-mode
                stress-testing of every proposed fix.
      Phase 4 (Master Audit & Verified Fixes Synthesizer on EU):
              - Carbon HIGH chained off Phase 3 via previous_interaction_id (80-90% KV-cache reuse).
              - Produces Verified-Only Scorecard, P0-P3 Findings with verbatim MCP citations,
                Failure-Mode-Tested Surgical Fixes, and a transparent Falsified Claims Audit Trail.
    """
    import uuid
    import threading
    from concurrent.futures import ThreadPoolExecutor

    mode_name = "pa_yaml_audit"
    if not session_id:
        session_id = f"pa_yaml_audit_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

    eff_thinking = (thinking_level or "HIGH").strip().upper()
    if eff_thinking not in ("LOW", "MEDIUM", "HIGH", "XHIGH", "MINIMAL"):
        eff_thinking = "HIGH"

    chat_conv_id = _resolve_swarm_conv_id(session_id)
    context_files = _resolve_session_attachments(chat_conv_id, context_files)

    chat_history = vsc.extract_transcript_history(chat_conv_id, max_turns=20) if chat_conv_id else []
    while (
        chat_history
        and chat_history[-1].get("role") == "user"
        and (chat_history[-1].get("text") or "").strip() == (user_goal or "").strip()
    ):
        chat_history.pop()

    chat_history_block = ""
    if chat_history:
        fmt_turns = []
        total_ch = 0
        for idx, t in enumerate(reversed(chat_history)):
            role_label = "FELHASZNÁLÓ" if t.get("role") == "user" else "AI VÁLASZ"
            t_txt = (t.get("text") or "").strip()[:30000]
            if total_ch + len(t_txt) > 100000 and fmt_turns:
                break
            total_ch += len(t_txt)
            fmt_turns.append(f"--- Turn {len(chat_history) - idx} [{role_label}] ---\n{t_txt}")
        fmt_turns.reverse()
        chat_history_block = "<conversation_history>\n" + "\n\n".join(fmt_turns) + "\n</conversation_history>"

    effective_context, effective_custom_sys = _deduplicate_console_context(
        context, chat_history_block, custom_system_prompt
    )
    domain = "powerapps_audit"
    # Pure epistemic/verification methodology constitution (zero hardcoded platform rules).
    # Appends user custom system instructions only if explicitly supplied by the user.
    sys_base = _PA_AUDIT_EPISTEMIC_CONSTITUTION.strip()
    if effective_custom_sys and effective_custom_sys.strip():
        sys_base = sys_base + "\n\n<user_custom_instructions>\n" + effective_custom_sys.strip() + "\n</user_custom_instructions>"

    session_knowledge_str = (
        vsc.load_session_knowledge(chat_conv_id)
        if (chat_conv_id and vsc.has_session_knowledge(chat_conv_id))
        else ""
    )

    if auto_inject:
        detected_files = list(dict.fromkeys((context_files or []) + auto_detect_file_paths(user_goal + " " + (effective_context or ""))))
    else:
        detected_files = list(dict.fromkeys(context_files or []))

    extra_t = (user_goal + " " + (effective_context or "")) if auto_inject else None
    grounding_str = load_grounding_files(detected_files, extra_text=extra_t)

    def _mk_files_info(paths: List[str]) -> List[Dict[str, Any]]:
        out_fi = []
        for fp in paths:
            clean_fp = os.path.normpath(str(fp).strip().strip('"').strip("'"))
            sz = os.path.getsize(clean_fp) if os.path.exists(clean_fp) else 0
            out_fi.append({
                "name": os.path.basename(clean_fp),
                "path": clean_fp,
                "size_bytes": sz,
                "size_kb": round(sz / 1024, 1),
                "exists": os.path.exists(clean_fp),
            })
        return out_fi

    grounding_files_info = _mk_files_info(detected_files)

    log_swarm(
        f"Starting Agentic MCP Code Audit Swarm {session_id} "
        f"[Files={len(grounding_files_info)}, Thinking={eff_thinking}]"
    )

    total_start = time.time()
    telemetry: List[str] = []
    thoughts_log: List[Dict[str, Any]] = []
    state_lock = threading.Lock()
    total_cost_usd = 0.0
    total_prompt_tokens = 0
    total_candidate_tokens = 0
    total_tokens = 0
    total_cached_tokens = 0
    total_thoughts_tokens = 0
    all_mcp_calls: List[Dict[str, Any]] = []
    all_mcp_sources_map: Dict[str, str] = {}

    nodes = [
        {"id": "ast-indexer", "name": "Neutral AST Indexer", "model": "local-ast", "status": "WAITING", "thinking_level": "DETERMINISTIC", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "perf-mcp-auditor", "name": "Perf & Compiler (+Live MCP)", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": eff_thinking, "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0, "mcp_calls": 0},
        {"id": "logic-ux-auditor", "name": "Logic & UX (+Live MCP)", "model": "gemini-4-carbon", "status": "WAITING", "thinking_level": "HIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0, "mcp_calls": 0},
        {"id": "mcp-falsifier", "name": "Adversarial MCP Falsifier", "model": "gemini-4-carbon", "status": "WAITING", "thinking_level": "HIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0, "mcp_calls": 0},
        {"id": "audit-synthesizer", "name": "Master Audit & Verified Fixes", "model": "gemini-4-carbon", "status": "WAITING", "thinking_level": "HIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
    ]

    run_context = _build_run_context(
        mode=mode_name,
        domain=domain,
        conv_id=chat_conv_id,
        dynamic_search=True,
        grounding_files_info=grounding_files_info,
        grounding_str=grounding_str,
        session_knowledge_str=session_knowledge_str,
        chat_history=chat_history,
        context_str=effective_context,
        user_goal=user_goal,
        auto_inject=auto_inject,
    )

    ctrl = _get_or_create_control(session_id)
    current_state = {
        "session_id": session_id,
        "mode": mode_name,
        "domain": domain,
        "active": True,
        "paused": False,
        "pause_reason": "",
        "pause_questions": [],
        "missing_files": [],
        "suggested_clarifications": [],
        "mid_flight_steers": [],
        "rag_enabled": bool(use_rag),
        "rag_stats": [],
        "checkpoints_enabled": bool(enable_checkpoints),
        "circuit_breaker_usd": float(circuit_breaker_usd or 0.0),
        "goal": user_goal,
        "current_phase": 1,
        "current_phase_name": "Phase 1: Neutral AST & Structural Indexing (Zero-Bias)",
        "start_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_sec": 0.0,
        "nodes": nodes,
        "thoughts_log": thoughts_log,
        "telemetry": telemetry,
        "conversation_id": chat_conv_id or "unknown",
        "grounding_files": grounding_files_info,
        "grounding_files_count": len(grounding_files_info),
        "has_session_knowledge": bool(session_knowledge_str),
        "total_cached_tokens": 0,
        "total_thoughts_tokens": 0,
        "mcp_calls_count": 0,
        "mcp_sources": [],
        "run_context": run_context,
        "context_window_max": 1_048_576,
    }
    with _SWARM_CONTROLS_LOCK:
        ctrl["state_ref"] = current_state
    save_live_state(current_state)

    def make_thought_cb(agent_label: str, model_name: str, node_ref: Optional[Dict[str, Any]] = None):
        accumulated = []
        last_sync = [time.time()]
        def cb(chunk_text: str):
            _check_swarm_abort(session_id, current_state)
            accumulated.append(chunk_text)
            now = time.time()
            if now - last_sync[0] > 0.75:
                snippet = "".join(accumulated)
                with state_lock:
                    for entry in thoughts_log:
                        if entry.get("agent") == agent_label:
                            entry["text"] = snippet[-1200:] + ("..." if len(snippet) > 1200 else "")
                            entry["timestamp"] = datetime.now().strftime("%H:%M:%S")
                            break
                    else:
                        thoughts_log.append({
                            "agent": agent_label,
                            "model": model_name,
                            "timestamp": datetime.now().strftime("%H:%M:%S"),
                            "text": snippet[-1200:],
                        })
                    if node_ref is not None:
                        node_ref["live_thought"] = snippet[-400:]
                    save_live_state(current_state)
                    last_sync[0] = now
        return cb

    def make_tool_cb(agent_label: str, node_ref: Dict[str, Any]):
        def cb(call_entry: Dict[str, Any]):
            _check_swarm_abort(session_id, current_state)
            with state_lock:
                rec = dict(call_entry)
                rec["agent"] = agent_label
                all_mcp_calls.append(rec)
                node_ref["mcp_calls"] = int(node_ref.get("mcp_calls", 0)) + 1
                current_state["mcp_calls_count"] = len(all_mcp_calls)
                for u in (call_entry.get("urls") or []):
                    if u and u not in all_mcp_sources_map:
                        all_mcp_sources_map[u] = u.rstrip("/").split("/")[-1]
                current_state["mcp_sources"] = [{"url": u, "title": ti} for u, ti in all_mcp_sources_map.items()]
                save_live_state(current_state)
        return cb

    def _record_node_result(node_idx: int, res_obj: Dict[str, Any], label: str) -> None:
        nonlocal total_cost_usd, total_prompt_tokens, total_candidate_tokens, total_tokens, total_cached_tokens, total_thoughts_tokens
        with state_lock:
            cost_val = res_obj.get("call_cost_usd", 0.0)
            p_tok = res_obj.get("prompt_tokens", 0)
            c_tok = res_obj.get("candidate_tokens", 0)
            tot_tok = res_obj.get("total_tokens", 0)
            ca_tok = res_obj.get("cached_tokens", 0)
            th_tok = res_obj.get("thoughts_tokens", 0)
            total_cost_usd += cost_val
            total_prompt_tokens += p_tok
            total_candidate_tokens += c_tok
            total_tokens += tot_tok
            total_cached_tokens += ca_tok
            total_thoughts_tokens += th_tok
            current_state["total_cached_tokens"] = total_cached_tokens
            current_state["total_thoughts_tokens"] = total_thoughts_tokens
            for src in (res_obj.get("mcp_sources") or []):
                u = (src.get("url") or "").strip()
                ti = (src.get("title") or "").strip()
                if u and (u not in all_mcp_sources_map or (ti and all_mcp_sources_map[u] == u.rstrip("/").split("/")[-1])):
                    all_mcp_sources_map[u] = ti or u.rstrip("/").split("/")[-1]
            current_state["mcp_sources"] = [{"url": u, "title": ti} for u, ti in all_mcp_sources_map.items()]
            nodes[node_idx]["status"] = "COMPLETED"
            nodes[node_idx]["elapsed_sec"] = res_obj.get("elapsed_sec", 0.0)
            nodes[node_idx]["tokens"] = tot_tok
            nodes[node_idx]["prompt_tokens"] = p_tok
            nodes[node_idx]["candidate_tokens"] = c_tok
            nodes[node_idx]["cached_tokens"] = ca_tok
            nodes[node_idx]["thoughts_tokens"] = th_tok
            nodes[node_idx]["cost_usd"] = cost_val
            nodes[node_idx]["output"] = res_obj.get("text", "")
            mcp_n = len(res_obj.get("mcp_calls") or [])
            if mcp_n:
                nodes[node_idx]["mcp_calls"] = mcp_n
            mcp_tag = f" | mcp_calls={mcp_n}" if mcp_n else ""
            telemetry.append(
                f"{label} kész ({res_obj.get('elapsed_sec', 0)}s | {tot_tok:,} tok | "
                f"cache={ca_tok:,} | thoughts={th_tok:,}{mcp_tag})"
            )

    res_p4: Dict[str, Any] = {"text": ""}
    has_failure = False
    audit_rounds: List[Dict[str, str]] = []
    ast_index: Dict[str, Any] = {}

    try:
        # Shared Microsoft Learn MCP client (in-memory TTL cache shared across Phases 2 & 3)
        from MicrosoftLearnMcpClient import get_learn_client
        shared_mcp = get_learn_client()

        # PHASE 1: Neutral AST & Structural Indexer (Zero anchoring, zero speculative regex claims)
        nodes[0]["status"] = "RUNNING"
        nodes[0]["started_at"] = time.time()
        save_live_state(current_state)

        files_to_audit: List[Dict[str, str]] = []
        for fi in grounding_files_info:
            if fi.get("exists"):
                try:
                    with open(fi["path"], "r", encoding="utf-8", errors="replace") as fh:
                        files_to_audit.append({"name": fi["name"], "path": fi["path"], "content": fh.read()})
                except Exception as read_err:
                    log_swarm(f"[pa_yaml_audit] Could not read {fi['path']}: {read_err}")

        inline_yaml_blocks = re.findall(r'```(?:ya?ml|powerfx|fx|powershell|ps1)?\s*\r?\n([\s\S]*?)```', user_goal or "", re.IGNORECASE)
        for idx_b, blk in enumerate(inline_yaml_blocks, 1):
            if blk.strip():
                files_to_audit.append({"name": f"inline_block_{idx_b}.pa.yaml", "path": f"inline_block_{idx_b}.pa.yaml", "content": blk})

        if not files_to_audit and any(k in (user_goal or "") for k in ("Control:", "As Screen:", "As Button:", "Properties:", "OnSelect:")):
            files_to_audit.append({"name": "prompt_inline.pa.yaml", "path": "prompt_inline.pa.yaml", "content": user_goal})

        from MicrosoftBestPracticeAuditor import get_auditor
        auditor = get_auditor()
        ast_index = auditor.build_neutral_ast_index(files_to_audit)

        # Warm dynamic MCP tools/list discovery once up front
        discovered_tools = _build_ms_learn_interactions_tools(shared_mcp)
        tool_names_str = ", ".join(t["name"] for t in discovered_tools) or "none"

        nodes[0]["status"] = "COMPLETED"
        nodes[0]["elapsed_sec"] = ast_index.get("elapsed_sec", 0.0)
        nodes[0]["output"] = (
            f"Indexed {ast_index.get('files_scanned', 0)} file(s), "
            f"{ast_index.get('total_controls', 0)} controls, "
            f"{ast_index.get('total_mechanical_errors', 0)} mechanical syntax errors.\n"
            f"Live Microsoft Learn MCP tools discovered via tools/list: {tool_names_str}"
        )
        thoughts_log.append({
            "agent": "Neutral AST Indexer",
            "model": "local-ast",
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "text": nodes[0]["output"],
        })
        telemetry.append(
            f"Phase 1 Neutral AST Index kész ({ast_index.get('elapsed_sec', 0)}s | "
            f"files={ast_index.get('files_scanned', 0)} | controls={ast_index.get('total_controls', 0)} | "
            f"mech_err={ast_index.get('total_mechanical_errors', 0)} | live_mcp_tools={len(discovered_tools)})"
        )
        audit_rounds.append({
            "role": "Phase 1: Neutral AST & Structural Index (Zero-Bias)",
            "text": ast_index.get("index_xml", ""),
        })
        save_live_state(current_state)
        _check_swarm_abort(session_id, current_state)

        # Shared static source prefix (invariant across Phase 2 Discoverers and Phase 3 Falsifier for EU KV-cache hits)
        static_parts = [
            f"<user_audit_request_and_criteria>\n{user_goal}\n</user_audit_request_and_criteria>"
        ]
        if effective_context:
            static_parts.append(f"<additional_context>\n{effective_context}\n</additional_context>")
        if session_knowledge_str:
            static_parts.append(f"<session_knowledge>\n{session_knowledge_str}\n</session_knowledge>")
        if chat_history_block:
            static_parts.append(chat_history_block)
        if grounding_str:
            static_parts.append(grounding_str)
        static_parts.append(ast_index.get("index_xml", ""))
        static_prefix = "\n\n".join(p for p in static_parts if p and p.strip())

        # PHASE 2: Parallel Discoverers with LIVE Microsoft Learn MCP Tool Calling
        current_state["current_phase"] = 2
        current_state["current_phase_name"] = "Phase 2: Parallel Discoverers + Live Microsoft Learn MCP (Search → Fetch)"
        nodes[1]["status"] = "RUNNING"
        nodes[1]["started_at"] = time.time()
        nodes[2]["status"] = "RUNNING"
        nodes[2]["started_at"] = time.time()
        steer_p2 = _get_steer_context_block(session_id)

        p2_perf_role = (
            "<stage_role>\n"
            "SZEREP: Fázis 2A – Performance, Delegation, Query & Compiler Discoverer (Live Microsoft Learn MCP Tool-Equipped)\n"
            "FELADATOD: Alapos, tényalapú technikai audit a csatolt forráskódon (YAML / Power Fx / PowerShell) a TELJESÍTMÉNY, "
            "DELEGÁLÁS, LEKÉRDEZÉS-OPTIMALIZÁLÁS, HÁLÓZATI HÍVÁSOK, MEMÓRIA/DOM TERHELÉS és FORDÍTÓ/SZINTAXIS tengelyen.\n\n"
            "MÓDSZERTANI KÖVETELMÉNYEK (ÉLŐ MCP HASZNÁLAT):\n"
            "1. Először olvasd ki a `<neutral_structural_index>` blokkból és a forráskódból, hogy pontosan MILYEN adatforrásokat/konnektorokat "
            "és MILYEN kontroll-típusokat/verziókat használ a kód.\n"
            "2. **MINDEN gyanús operátor, delegálási kérdés, wildcard/escape viselkedés, kontroll-tulajdonság, fordítószabály vagy teljesítmény-minta "
            "esetén HÍVD MEG ÉLŐBEN a `microsoft_docs_search` eszközt, majd a megtalált hivatalos URL-re KÖTELEZŐEN a `microsoft_docs_fetch` eszközt**, "
            "hogy a TELJES táblázatot / specifikációt olvasd el (ne elégedj meg csonkolt keresési kivonattal és SOHA ne dönts memóriából!). "
            "Ha hivatalos mintakódra van szükséged, használd a `microsoft_code_sample_search` eszközt is.\n"
            "3. Ha a hivatalos Microsoft Learn dokumentáció igazolja, hogy a kódban lévő megoldás HELYES / TÁMOGATOTT / KÖTELEZŐ az adott konnektoron, "
            "NE jelentsd hibának!\n"
            "4. Vizsgáld kiemelten a felhasználó `<user_audit_request_and_criteria>` szempontjait is.\n\n"
            "KIMENETI FORMÁTUM (Atomi Hipotézisek a Fázis 3 Független Falsifier számára):\n"
            "Minden feltárt gyanút sorszámozott atomi tételként (`CLAIM-P1`, `CLAIM-P2`, ...) adj meg:\n"
            "- **Claim ID & Kategória:** `CLAIM-P#` | Severity javaslat (P0/P1/P2/P3)\n"
            "- **Pontos hely:** `Fájl:Sor` és `Kontroll.Tulajdonság`\n"
            "- **Érintett komponens / adatforrás:** pontosan milyen konnektor/kontroll-verzió\n"
            "- **Kódrészlet és konkrét probléma:** egzakt megállapítás\n"
            "- **Élő MS Learn MCP Bizonyíték:** a `microsoft_docs_fetch`-csel letöltött pontos `learn.microsoft.com` URL és szó szerinti releváns idézet (vagy `[CODE-ONLY]` / `[UNVERIFIED]`)\n"
            "- **Javasolt javítás (Before → After):** konkrét refaktorált kódblokk\n"
            "</stage_role>"
        )

        p2_logic_role = (
            "<stage_role>\n"
            "SZEREP: Fázis 2B – Business Logic, Transactional Integrity, Security & UX Discoverer (Live Microsoft Learn MCP Tool-Equipped)\n"
            "FELADATOD: Mélyreható, kőkemény logikai audit a csatolt forráskódon az ÜZLETI LOGIKA, TRANZAKCIÓS INTEGRITÁS, "
            "ADATBIZTONSÁG/JOGOSULTSÁG, ÁLLAPOTGÉP/ÉLETCIKLUS és UI/UX/AKADÁLYMENTESÍTÉS tengelyen.\n\n"
            "MÓDSZERTANI KÖVETELMÉNYEK:\n"
            "1. **Üzleti logika & Edge-case analízis:** Null/Blank kezelés, állapotátmenetek, árva/zombi rekordok, versenyhelyzetek (race condition), "
            "UI-fagyás/zárolás beragadása hiba esetén, részleges írás (partial write), jogosultsági/adatvédelmi rések, elavult lokális állapotok.\n"
            "2. **Élő Microsoft Learn MCP ellenőrzés:** Minden olyan megállapításnál, amely platform-specifikus viselkedésen múlik "
            "(pl. hibakezelő függvények működése, Data Row Limit hatása kollekciókra/relációkra, kontroll-tulajdonságok és akadálymentesítési előírások "
            "adott kontroll-verzióra, layout-motor viselkedés), **HÍVD MEG ÉLŐBEN a `microsoft_docs_search` → `microsoft_docs_fetch` eszközöket**, "
            "és a teljes hivatalos oldalból ellenőrizd a szabályt!\n"
            "3. **Tranzakciós hiba-szimuláció (Modus Tollens):** Mielőtt bármilyen író/kapcsolat-módosító javítást leírsz, szimuláld, mi történik, "
            "ha az 1..N lépés bármelyike elhasal — soha ne javasolj olyan sorrendet, amely rollback nélkül adatot vagy kapcsolatot veszít!\n"
            "4. **Episztemikus őszinteség:** Ha külső adatbázis-séma, nézet vagy környezeti konfiguráció nem látható a csatolt fájlokból, "
            "NE találgass — használd az `[UNCERTAIN]` jelölést és írj pontos kérdést.\n\n"
            "KIMENETI FORMÁTUM (Atomi Hipotézisek a Fázis 3 Független Falsifier számára):\n"
            "Minden feltárt gyanút sorszámozott atomi tételként (`CLAIM-L1`, `CLAIM-L2`, ...) adj meg:\n"
            "- **Claim ID & Kategória:** `CLAIM-L#` | Severity javaslat (P0/P1/P2/P3)\n"
            "- **Pontos hely:** `Fájl:Sor` és `Kontroll.Tulajdonság`\n"
            "- **Konkrét hiba-forgatókönyv (Step-by-step reprodukció):** hogyan és mikor bukik el\n"
            "- **Élő MS Learn MCP Bizonyíték (ha platformfüggő):** pontos `learn.microsoft.com` URL + idézet, vagy `[LOGIC-PROOF]` / `[UNCERTAIN]`\n"
            "- **Javasolt javítás (Before → After) + Hibatűrés-bizonyítás:** mit garantál a javítás hiba esetén\n"
            "</stage_role>"
        )

        p2_perf_prompt = f"{static_prefix}\n\n" + (f"{steer_p2}\n\n" if steer_p2 else "") + p2_perf_role
        p2_logic_prompt = f"{static_prefix}\n\n" + (f"{steer_p2}\n\n" if steer_p2 else "") + p2_logic_role

        _attach_node_context(
            nodes[1], "Perf & Compiler (+Live MCP)", "gemini-4-neon", eff_thinking, True,
            p2_perf_prompt, sys_base, ["Neutral AST Indexer", "Live Microsoft Learn MCP"],
            "Live MCP-Grounded Perf, Delegation & Compiler Discovery", run_context
        )
        _attach_node_context(
            nodes[2], "Logic & UX (+Live MCP)", "gemini-4-carbon", "HIGH", True,
            p2_logic_prompt, sys_base, ["Neutral AST Indexer", "Live Microsoft Learn MCP"],
            "Live MCP-Grounded Business Logic, Transactional & UX Discovery", run_context
        )
        save_live_state(current_state)

        def _run_perf_discoverer():
            return call_interactions_with_mcp_tools(
                model="gemini-4-neon",
                input_text=p2_perf_prompt,
                location="eu",
                system_instruction=sys_base,
                thinking_level=eff_thinking,
                max_output_tokens=1048576,
                max_tool_rounds=6,
                on_thought_chunk=make_thought_cb("Perf & Compiler (+Live MCP)", "gemini-4-neon", nodes[1]),
                on_tool_call=make_tool_cb("Perf & Compiler (+Live MCP)", nodes[1]),
                mcp_client=shared_mcp,
            )

        def _run_logic_discoverer():
            return call_interactions_with_mcp_tools(
                model="gemini-4-carbon",
                input_text=p2_logic_prompt,
                location="eu",
                system_instruction=sys_base,
                thinking_level="HIGH",
                max_output_tokens=1048576,
                max_tool_rounds=6,
                on_thought_chunk=make_thought_cb("Logic & UX (+Live MCP)", "gemini-4-carbon", nodes[2]),
                on_tool_call=make_tool_cb("Logic & UX (+Live MCP)", nodes[2]),
                mcp_client=shared_mcp,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_perf = pool.submit(_run_perf_discoverer)
            f_logic = pool.submit(_run_logic_discoverer)
            res_perf = f_perf.result()
            res_logic = f_logic.result()

        _record_node_result(1, res_perf, "Perf & Compiler (+Live MCP)")
        _record_node_result(2, res_logic, "Logic & UX (+Live MCP)")
        audit_rounds.append({"role": "Phase 2A: Performance, Delegation & Compiler Discoverer (Neon + Live MCP)", "text": res_perf["text"]})
        audit_rounds.append({"role": "Phase 2B: Business Logic, Security & UX Discoverer (Carbon + Live MCP)", "text": res_logic["text"]})
        save_live_state(current_state)
        _check_swarm_abort(session_id, current_state)

        # PHASE 3: Independent Adversarial Falsifier / Verifier (Fresh Isolated Context — CoVe / FALCA / SAFE / Veritas)
        current_state["current_phase"] = 3
        current_state["current_phase_name"] = "Phase 3: Independent Adversarial MCP Falsifier / Verifier (Fresh Context)"
        nodes[3]["status"] = "RUNNING"
        nodes[3]["started_at"] = time.time()
        steer_p3 = _get_steer_context_block(session_id)

        p3_falsifier_role = (
            "<stage_role>\n"
            "SZEREP: Fázis 3 – Független Adversarial Falsifier & Fact-Verifier (CoVe / FALCA / Veritas Kapu — Live MS Learn MCP)\n"
            "FELADATOD: Friss, elfogulatlan kontextusban megkaptad az eredeti forráskódot és a két Fázis 2 Discoverer összes jelölt "
            "állítását (`CLAIM-P#`, `CLAIM-L#`) valamint javítási javaslatát. Ezeket **NEM tényekként**, hanem **NEM IGAZOLT HIPOTÉZISEKKÉNT** kezeld!\n"
            "A TE EGYETLEN CÉLOD: **PRÓBÁLJ MEG MINDEN EGYES ÁLLÍTÁST ÉS MINDEN EGYES JAVÍTÁSI JAVASLATOT MEGCÁFOLNI!**\n\n"
            "KÖTELEZŐ FALSZIFIKÁCIÓS ELJÁRÁS MINDEN JELÖLTRE:\n"
            "1. **Független Live MCP Ellenőrzés (Search → Fetch):**\n"
            "   - Minden olyan állításnál, amely delegálásra, operátorra, wildcard/escape karakterekre, konnektor-korlátra, "
            "kontroll-tulajdonságra, fordítószabályra vagy Microsoft API viselkedésre hivatkozik: **NE hidd el a Discoverer összefoglalóját!**\n"
            "   - Azonosítsd a forráskódból a tényleges adatforrást/konnektort és kontroll-verziót, majd **HÍVD MEG ÉLŐBEN a "
            "`microsoft_docs_search` → `microsoft_docs_fetch` eszközöket**, és olvasd el a teljes hivatalos oldalt/táblázatot!\n"
            "   - Ha a hivatalos Microsoft Learn dokumentáció megcáfolja a Discoverer állítását (pl. a Discoverer összekevert két adatforrást "
            "vagy két kontroll-típust, vagy egy kötelező escape-et hibának nézett): az ítélet kötelezően **`FALSIFIED`**, pontos idézettel és URL-lel!\n"
            "2. **Kód-valóság ellenőrzés:**\n"
            "   - Olvasd vissza a hivatkozott pontos sorokat az eredeti forráskódban! Ha a Discoverer félreolvasta a kódot, elsiklott egy már meglévő "
            "védelem felett, vagy egy mellékelt kiegészítő fájl ellentmond a fő fájlnak: jelöld **`FALSIFIED`** vagy **`UNCERTAIN`** státusszal.\n"
            "3. **Javítási javaslatok Modus Tollens Stressz-tesztje (Failure-Mode Proof):**\n"
            "   - Minden `VERIFIED` hibához javasolt refaktorált kódon szimuláld végig: mi történik, ha az 1., 2., ..., N. külső hívás/írás "
            "hibára fut, vagy Data Row Limit korlát lép fel? Okoz-e a javítás rollback nélküli adat-/kapcsolatvesztést, állapot-inkonzisztenciát, "
            "vagy szintaktikai/kontroll-tulajdonság hibát (szükség esetén ellenőrizd MCP-n)?\n"
            "   - Ha a hiba VALÓS, de a Discoverer javítása hibás/visszalépés: az ítélet **`VERIFIED_BUG_FIX_CORRECTED`**, és írd meg a helyes, "
            "tranzakció- és regresszióbiztos javítást!\n"
            "4. **Szigorú Verdict-tábla minden egyes `CLAIM-P#` és `CLAIM-L#` tételre:**\n"
            "   - `VERIFIED` — valós hiba + igazolt bizonyíték (élő MS Learn URL + idézet vagy zárt logikai bizonyítás) + stressz-tesztelt biztonságos javítás\n"
            "   - `VERIFIED_BUG_FIX_CORRECTED` — valós hiba, DE a Discoverer javítása hibás/kockázatos volt → javított kód mellékelve\n"
            "   - `FALSIFIED` — cáfolt / téves állítás (pontos MS Learn cáfolat + URL vagy kód-bizonyíték mellékelve)\n"
            "   - `UNCERTAIN` — a csatolt fájlokból nem eldönthető (hiányzó külső séma / nézet / futási beállítás)\n"
            "</stage_role>"
        )

        # Fresh isolated context (previous_interaction_id=None) to prevent anchoring bias from Phase 2!
        p3_falsifier_prompt = (
            f"{static_prefix}\n\n"
            + (f"{steer_p3}\n\n" if steer_p3 else "")
            + f"<unverified_candidate_claims_track_a>\n{res_perf['text']}\n</unverified_candidate_claims_track_a>\n\n"
            + f"<unverified_candidate_claims_track_b>\n{res_logic['text']}\n</unverified_candidate_claims_track_b>\n\n"
            + p3_falsifier_role
        )

        _attach_node_context(
            nodes[3], "Adversarial MCP Falsifier", "gemini-4-carbon", "HIGH", True,
            p3_falsifier_prompt, sys_base,
            ["Neutral AST Indexer", "Perf & Compiler (+Live MCP)", "Logic & UX (+Live MCP)", "Live Microsoft Learn MCP"],
            "Isolated Adversarial Verification & Failure-Mode Stress-Testing", run_context
        )
        save_live_state(current_state)

        res_falsifier = call_interactions_with_mcp_tools(
            model="gemini-4-carbon",
            input_text=p3_falsifier_prompt,
            location="eu",
            system_instruction=sys_base,
            previous_interaction_id=None,  # Deliberately isolated fresh context (CoVe / FALCA)
            thinking_level="HIGH",
            max_output_tokens=1048576,
            max_tool_rounds=8,
            on_thought_chunk=make_thought_cb("Adversarial MCP Falsifier", "gemini-4-carbon", nodes[3]),
            on_tool_call=make_tool_cb("Adversarial MCP Falsifier", nodes[3]),
            mcp_client=shared_mcp,
        )

        _record_node_result(3, res_falsifier, "Adversarial MCP Falsifier")
        audit_rounds.append({"role": "Phase 3: Independent Adversarial MCP Falsifier / Verifier (Carbon HIGH + Live MCP)", "text": res_falsifier["text"]})
        save_live_state(current_state)
        _check_swarm_abort(session_id, current_state)

        # PHASE 4: Master Audit Report & Verified Surgical Fixes (chained off Phase 3 Falsifier for 80-90% KV-cache!)
        nodes[4]["status"] = "RUNNING"
        nodes[4]["started_at"] = time.time()
        current_state["current_phase"] = 4
        current_state["current_phase_name"] = "Phase 4: Master Audit Report & Verified Fixes (Carbon HIGH — Stateful Cache)"
        steer_p4 = _get_steer_context_block(session_id)

        with state_lock:
            verified_sources_md = "\n".join(
                f"- [{ti}]({u})" for u, ti in all_mcp_sources_map.items()
            ) or "- (No Microsoft Learn URLs were fetched)"

        p4_role = (
            "<stage_role>\n"
            "SZEREP: Fázis 4 – Lead Architect & Verified Master Audit Synthesizer\n"
            "FELADATOD: A Fázis 3 Független Adversarial Falsifier ítéletei alapján állítsd össze a végleges, vezetői és fejlesztői "
            "szinten azonnal végrehajtható Master Audit Jelentést!\n\n"
            "VASAKARATÚ SZABÁLYOK:\n"
            "- A Scorecardba, a P0–P3 hibalistába és a javítások közé **KIZÁRÓLAG** a Fázis 3 által `VERIFIED` vagy "
            "`VERIFIED_BUG_FIX_CORRECTED` státusszal jóváhagyott tételek kerülhetnek be!\n"
            "- Egyetlen `FALSIFIED` tétel sem ronthatja a pontszámot és nem kerülhet be a hibalistába — azokat KÜLÖN az 5. szekcióban "
            "(Falsified / Elvetett Gyanúk — Adversarial Audit Trail) kell dokumentálni a pontos cáfolattal és URL-lel.\n"
            "- `VERIFIED_BUG_FIX_CORRECTED` tételeknél KIZÁRÓLAG a Fázis 3 által kijavított, stressz-tesztelt kódot add ki!\n\n"
            "KÖTELEZŐ RIPORT STRUKTÚRA (Magyar nyelven, szakmai precizitással):\n"
            "1. **Executive Compliance Scorecard (0–100):** 5 pilléres táblázat (Compiler & YAML Safety, Performance & Delegation, "
            "Business Logic & Data Integrity, UI/UX & Accessibility, Maintainability & ALM) + súlyozott összpontszám és **PASS / CONDITIONAL PASS / FAIL** ítélet.\n"
            "2. **Prioritizált, Verifikált Hibajegyzék (P0 Kritikus → P1 Teljesítmény → P2 Üzleti Logika/UX → P3 Karbantarthatóság):**\n"
            "   - Minden tételnél: `Fájl:Sor` / `Kontroll.Tulajdonság`, probléma, üzleti/teljesítmény hatás, és **kattintható hivatalos "
            "`learn.microsoft.com` bizonyíték-link + szó szerinti dokumentációs hivatkozás** (vagy zárt kód/logikai bizonyítás).\n"
            "3. **Üzleti Logikai, Tranzakciós & `[UNCERTAIN]` Kockázati Mátrix:** Konkrét elhasalási forgatókönyvek + nyitott `[UNCERTAIN]` kérdések.\n"
            "4. **Verifikált, Hibatűrés-Tesztelt Sebészi Javítások (Before → After):** Csak a Fázis 3-on átment, tranzakció- és szintaxisbiztos kódblokkok.\n"
            "5. **Falsified / Elvetett Gyanúk (Adversarial Audit Trail):** Táblázat azokról a Fázis 2 gyanúkról, amelyeket a Fázis 3 Falsifier "
            "élő Microsoft Learn MCP vagy kód-ellenőrzés alapján megcáfolt (és ezért TILOS hozzájuk nyúlni!).\n"
            "6. **Élőben Lekérdezett Microsoft Learn MCP Források:** Tiszta lista az audit során élőben megnyitott `learn.microsoft.com` cikkekről.\n"
            "</stage_role>"
        )

        p3_ix_id = res_falsifier.get("interaction_id")
        p3_loc = res_falsifier.get("location") or "eu"

        p4_delta_prompt = (
            "== SZEREPVÁLTÁS: VERIFIED MASTER AUDIT SYNTHESIZER (FÁZIS 4) ==\n"
            + (f"{steer_p4}\n\n" if steer_p4 else "")
            + p4_role
            + f"\n\n<all_live_mcp_sources_fetched>\n{verified_sources_md}\n</all_live_mcp_sources_fetched>\n\n"
            + "Az előző körben már megkaptad a teljes forráskódot, a semleges AST indexet, az összes Fázis 2 jelöltet, "
            + "az élőben lehívott teljes Microsoft Learn oldalakat és a saját Fázis 3 Falsifier ítéleteidet. "
            + "Most állítsd össze a végleges, kizárólag verifikált tételekre épülő Master Audit Jelentést!"
        )
        p4_full_prompt = (
            f"{static_prefix}\n\n"
            + (f"{steer_p4}\n\n" if steer_p4 else "")
            + f"<phase3_adversarial_falsifier_verdicts>\n{res_falsifier['text']}\n</phase3_adversarial_falsifier_verdicts>\n\n"
            + f"<all_live_mcp_sources_fetched>\n{verified_sources_md}\n</all_live_mcp_sources_fetched>\n\n"
            + p4_role
        )

        _attach_node_context(
            nodes[4], "Master Audit & Verified Fixes", "gemini-4-carbon", "HIGH", False,
            p4_delta_prompt if p3_ix_id else p4_full_prompt,
            sys_base, ["Adversarial MCP Falsifier"],
            "Verified-Only Scorecard, Citations, Fixes & Falsified Audit Trail", run_context
        )
        save_live_state(current_state)

        res_p4 = None
        if p3_ix_id:
            try:
                res_p4 = call_interactions_with_thinking(
                    model="gemini-4-carbon",
                    input_text=p4_delta_prompt,
                    location=p3_loc,
                    previous_interaction_id=p3_ix_id,
                    thinking_level="HIGH",
                    max_output_tokens=1048576,
                    on_thought_chunk=make_thought_cb("Master Audit & Verified Fixes", "gemini-4-carbon", nodes[4]),
                    fallback_to_global_on_root_429=False,
                )
            except Exception as p4_chain_err:
                log_swarm(f"[pa_yaml_audit] Phase 4 chain failed ({p4_chain_err}); running full context fallback.")
        if res_p4 is None:
            res_p4 = call_interactions_with_thinking(
                model="gemini-4-carbon",
                input_text=p4_full_prompt,
                location="eu",
                system_instruction=sys_base,
                thinking_level="HIGH",
                max_output_tokens=1048576,
                on_thought_chunk=make_thought_cb("Master Audit & Verified Fixes", "gemini-4-carbon", nodes[4]),
            )

        _record_node_result(4, res_p4, "Master Audit & Verified Fixes")
        audit_rounds.append({"role": "Phase 4: Master Audit Report & Verified Surgical Fixes", "text": res_p4["text"]})
        current_state["final_blueprint"] = res_p4["text"]

    except Exception as exc:
        has_failure = True
        current_state["last_error"] = str(exc)
        log_swarm(f"[pa_yaml_audit] Failed: {exc}")
        raise
    finally:
        total_elapsed = round(time.time() - total_start, 2)
        current_state["active"] = False
        current_state["elapsed_sec"] = total_elapsed
        current_state["total_prompt_tokens"] = total_prompt_tokens
        current_state["total_candidate_tokens"] = total_candidate_tokens
        current_state["total_cached_tokens"] = total_cached_tokens
        current_state["total_thoughts_tokens"] = total_thoughts_tokens
        for n in current_state.get("nodes", []):
            if n["status"] == "RUNNING":
                n["status"] = "FAILED"
        current_state["current_phase_name"] = "PA YAML Audit Megszakadt" if has_failure else "PA YAML Audit Lezárult (Agentic Live MCP + Falsifier)"
        current_state["status"] = "FAILED" if has_failure else "COMPLETED"
        save_live_state(current_state)

    ledger = tracker.get_or_create_ledger()
    cache_pct = round(100.0 * total_cached_tokens / max(1, total_prompt_tokens), 1)
    mcp_sources_list = [{"url": u, "title": ti} for u, ti in all_mcp_sources_map.items()]
    fetch_cnt = sum(1 for c in all_mcp_calls if c.get("tool") == "microsoft_docs_fetch")
    search_cnt = sum(1 for c in all_mcp_calls if c.get("tool") == "microsoft_docs_search")
    code_cnt = sum(1 for c in all_mcp_calls if c.get("tool") == "microsoft_code_sample_search")
    billing_summary = (
        f"\n\n---\n"
        f"🛡️ **[Agentic Microsoft Learn MCP Audit Swarm Figyelő — Zero-Hardcode + Adversarial Falsifier]**\n"
        f"• **Futási idő:** {total_elapsed}s (`eu` | P1: Neutral AST → P2: Neon {eff_thinking} ∥ Carbon HIGH [Live MCP] → P3: Isolated Carbon HIGH Falsifier [Live MCP] → P4: Carbon HIGH [chained])\n"
        f"• **Élő MS Learn MCP hívások:** {len(all_mcp_calls)} db (`search`={search_cnt}, `fetch`={fetch_cnt}, `code_sample`={code_cnt} | {len(mcp_sources_list)} egyedi `learn.microsoft.com` doksi)\n"
        f"• **Semleges AST index:** {ast_index.get('files_scanned', 0)} fájl | {ast_index.get('total_controls', 0)} kontroll | {ast_index.get('total_mechanical_errors', 0)} mechanikai szintaxishiba\n"
        f"• **Tokenek:** {total_tokens:,} (Cache hit: {total_cached_tokens:,} [{cache_pct}%] | Thoughts: {total_thoughts_tokens:,})\n"
        f"• **Összköltség:** ${total_cost_usd:.5f} USD | **Keret:** ${ledger['current_balance_usd']:.2f} USD"
    )
    final_output = res_p4["text"] + billing_summary
    current_state["total_tokens"] = total_tokens
    current_state["total_cost_usd"] = total_cost_usd
    current_state["debate_rounds"] = audit_rounds
    current_state["final_blueprint"] = final_output
    current_state["mcp_calls_count"] = len(all_mcp_calls)
    current_state["mcp_sources"] = mcp_sources_list
    save_live_state(current_state)

    return {
        "status": "SUCCESS",
        "session_id": session_id,
        "mode": mode_name,
        "domain": domain,
        "thinking_level": eff_thinking,
        "final_blueprint": final_output,
        "thoughts_log": list(thoughts_log),
        "debate_rounds": audit_rounds,
        "swarm_log": telemetry,
        "mcp_sources": mcp_sources_list,
        "mcp_calls": all_mcp_calls,
        "static_summary": {
            "files_scanned": ast_index.get("files_scanned", 0),
            "controls": ast_index.get("total_controls", 0),
            "errors": ast_index.get("total_mechanical_errors", 0),
            "warnings": 0,
            "infos": 0,
        },
        "total_elapsed_sec": total_elapsed,
        "prompt_tokens": total_prompt_tokens,
        "candidate_tokens": total_candidate_tokens,
        "total_tokens": total_tokens,
        "total_cached_tokens": total_cached_tokens,
        "total_thoughts_tokens": total_thoughts_tokens,
        "total_cost_usd": total_cost_usd,
    }


def apply_search_replace_blocks(base_code: str, patch_text: str) -> Dict[str, Any]:
    """
    Parses Aider/Cursor style <<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE blocks
    and applies them cleanly to base_code.
    """
    if not patch_text or not base_code:
        return {"patched_code": base_code, "blocks_found": 0, "applied_count": 0, "failed_blocks": [], "summary": "Nincs bemeneti patch vagy kód."}

    pat = re.compile(r'<<<<<<< SEARCH\r?\n([\s\S]*?)\r?\n=======\r?\n([\s\S]*?)\r?\n>>>>>>> REPLACE')
    matches = list(pat.finditer(patch_text))
    if not matches:
        return {"patched_code": base_code, "blocks_found": 0, "applied_count": 0, "failed_blocks": [], "summary": "Nem található szabványos SEARCH/REPLACE blokk (lehet [APPROVED])."}

    current = base_code
    applied = 0
    failed = []

    for idx, m in enumerate(matches, 1):
        search_block = m.group(1)
        replace_block = m.group(2)

        # 1. Exact match attempt
        if search_block in current:
            current = current.replace(search_block, replace_block, 1)
            applied += 1
            continue

        # 2. Normalized line endings attempt (\r\n vs \n)
        norm_current = current.replace("\r\n", "\n")
        norm_search = search_block.replace("\r\n", "\n")
        norm_replace = replace_block.replace("\r\n", "\n")

        if norm_search in norm_current:
            norm_current = norm_current.replace(norm_search, norm_replace, 1)
            current = norm_current.replace("\n", "\r\n")
            applied += 1
            continue

        # 3. Strip trailing whitespace per line attempt
        lines_current = [line.rstrip() for line in norm_current.split("\n")]
        lines_search = [line.rstrip() for line in norm_search.split("\n")]
        text_lines_current = "\n".join(lines_current)
        text_lines_search = "\n".join(lines_search)

        if text_lines_search in text_lines_current:
            text_lines_current = text_lines_current.replace(text_lines_search, norm_replace, 1)
            current = text_lines_current.replace("\n", "\r\n")
            applied += 1
            continue

        failed.append({
            "block_idx": idx,
            "search_preview": (search_block[:150] + "...") if len(search_block) > 150 else search_block,
            "reason": "A keresett blokk nem található egyezéssel a báziskódban."
        })

    summary = f"Összesen {len(matches)} SEARCH/REPLACE blokk detektálva. Sikeresen alkalmazva: {applied}, Sikertelen: {len(failed)}."
    return {
        "patched_code": current,
        "blocks_found": len(matches),
        "applied_count": applied,
        "failed_blocks": failed,
        "summary": summary
    }

def parse_search_replace_patches(patch_text: str, source_label: str = "Syntax Auditor", id_prefix: str = "patch") -> List[Dict[str, Any]]:
    """
    Parses SEARCH/REPLACE blocks into structured objects for interactive toggle in Swarm Studio.
    """
    if not patch_text:
        return []
    pat = re.compile(r'(?:\[(?:SIMULATION_SCENARIO|SCENARIO|HIBA|INDOKLÁS)\]:\s*([^\r\n]+)\r?\n)?<<<<<<< SEARCH\r?\n([\s\S]*?)\r?\n=======\r?\n([\s\S]*?)\r?\n>>>>>>> REPLACE')
    matches = list(pat.finditer(patch_text))
    patches = []
    for idx, m in enumerate(matches, 1):
        scenario = (m.group(1) or "").strip()
        search_block = m.group(2)
        replace_block = m.group(3)
        p_id = f"{id_prefix}_{idx}"
        patches.append({
            "id": p_id,
            "source": source_label,
            "scenario": scenario if scenario else f"{source_label} módosítás #{idx}",
            "search": search_block,
            "replace": replace_block,
            "enabled": True,
            "status": "PENDING",
            "reason": ""
        })
    return patches

def recompute_patched_code(base_code: str, patches: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Applies only the enabled patches to base_code in sequence.
    """
    if not base_code:
        return {"patched_code": "", "total_patches": len(patches), "applied_count": 0, "rejected_count": 0, "conflict_count": 0, "summary": "Nincs báziskód."}
    
    current = base_code
    applied_count = 0
    conflict_count = 0
    rejected_count = 0

    for p in patches:
        if not p.get("enabled", True):
            p["status"] = "REJECTED"
            rejected_count += 1
            continue

        search_block = p.get("search", "")
        replace_block = p.get("replace", "")

        # 1. Exact match attempt
        if search_block in current:
            current = current.replace(search_block, replace_block, 1)
            p["status"] = "APPLIED"
            p["reason"] = "Sikeresen beillesztve (pontos egyezés)."
            applied_count += 1
            continue

        # 2. Normalized line endings (\r\n vs \n)
        norm_current = current.replace("\r\n", "\n")
        norm_search = search_block.replace("\r\n", "\n")
        norm_replace = replace_block.replace("\r\n", "\n")
        if norm_search in norm_current:
            norm_current = norm_current.replace(norm_search, norm_replace, 1)
            current = norm_current.replace("\n", "\r\n")
            p["status"] = "APPLIED"
            p["reason"] = "Sikeresen beillesztve (normalizált sortörés)."
            applied_count += 1
            continue

        # 3. Strip trailing whitespace
        lines_current = [l.rstrip() for l in norm_current.split("\n")]
        lines_search = [l.rstrip() for l in norm_search.split("\n")]
        if "\n".join(lines_search) in "\n".join(lines_current):
            text_cur = "\n".join(lines_current).replace("\n".join(lines_search), norm_replace, 1)
            current = text_cur.replace("\n", "\r\n")
            p["status"] = "APPLIED"
            p["reason"] = "Sikeresen beillesztve (szóköz-toleráns egyezés)."
            applied_count += 1
            continue

        # Conflict/Failed
        p["status"] = "CONFLICT"
        p["reason"] = "A keresett blokk nem található vagy egy korábbi patch módosította."
        conflict_count += 1

    summary = f"Összesen {len(patches)} patch: {applied_count} elfogadva, {rejected_count} elutasítva, {conflict_count} ütközés."
    return {
        "patched_code": current,
        "total_patches": len(patches),
        "applied_count": applied_count,
        "rejected_count": rejected_count,
        "conflict_count": conflict_count,
        "summary": summary
    }

def toggle_patch(session_id: str, patch_id: str, action: str = "toggle") -> Dict[str, Any]:
    """
    Toggles accept/reject for an individual patch in the session and recalculates the patched code instantly.
    """
    state = None
    target_fp = None
    for sdir in [SESSIONS_DIR, r"C:\Workspace\Config\SwarmSessions", r"C:\Workspace\PythonVertex\Config\SwarmSessions"]:
        candidate = os.path.join(sdir, f"{session_id}.json")
        if os.path.exists(candidate):
            target_fp = candidate
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    state = json.load(f)
                break
            except Exception:
                pass

    if not state:
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    cand = json.load(f)
                    if cand.get("session_id") == session_id:
                        state = cand
                        target_fp = STATE_FILE
            except Exception:
                pass

    if not state:
        return {"success": False, "error": f"Session {session_id} not found."}

    patches = state.get("diff_patches", [])
    base_code = state.get("base_code", "")

    found = False
    for p in patches:
        if p.get("id") == patch_id or patch_id == "all":
            if action in ("accept", "enable"):
                p["enabled"] = True
            elif action in ("reject", "disable"):
                p["enabled"] = False
            elif action == "toggle":
                p["enabled"] = not p.get("enabled", True)
            found = True

    if not found and patch_id != "all":
        return {"success": False, "error": f"Patch {patch_id} not found."}

    rec = recompute_patched_code(base_code, patches)
    state["diff_patches"] = patches
    state["patched_code"] = rec["patched_code"]
    state["patch_stats"] = rec["summary"]

    if target_fp:
        try:
            with open(target_fp, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2, ensure_ascii=False)
        except Exception:
            pass
    save_live_state(state)

    return {
        "success": True,
        "session_id": session_id,
        "patch_id": patch_id,
        "action": action,
        "summary": rec["summary"],
        "total_patches": rec["total_patches"],
        "applied_count": rec["applied_count"],
        "rejected_count": rec["rejected_count"],
        "conflict_count": rec["conflict_count"],
        "patched_code": rec["patched_code"],
        "patches": patches
    }


def _deduplicate_console_context(
    context: Optional[str],
    chat_history_block: str,
    custom_system_prompt: Optional[str]
) -> tuple:
    """Extracts legacy System Rules from context and avoids duplicating chat history."""
    eff_ctx = context
    eff_sys = custom_system_prompt
    if eff_ctx and eff_ctx.strip().startswith("System Rules:"):
        split_markers = ("[Felhasználó]:", "[Asszisztens]:", "[AI]:")
        head_part = eff_ctx
        tail_part = ""
        for mk in split_markers:
            if mk in eff_ctx:
                idx = eff_ctx.index(mk)
                head_part = eff_ctx[:idx].strip()
                tail_part = eff_ctx[idx:].strip()
                break
        if not eff_sys and head_part.startswith("System Rules:"):
            eff_sys = head_part.replace("System Rules:", "", 1).strip()
        eff_ctx = tail_part if tail_part else None

    if chat_history_block and eff_ctx and any(mk in eff_ctx for mk in ("[Felhasználó]:", "[Asszisztens]:", "[AI]:")):
        eff_ctx = None

    return (eff_ctx.strip() if eff_ctx and eff_ctx.strip() else None), (eff_sys.strip() if eff_sys and eff_sys.strip() else None)


def _load_matching_debate_blueprint(
    chat_conv_id: Optional[str],
    chat_history_block: str,
    effective_context: Optional[str]
) -> str:
    """Loads a recent Debate/Blueprint verdict ONLY for the matching conversation_id, avoiding duplicates."""
    if not chat_conv_id:
        return ""
    swarm_sess_dir = os.path.join(CONFIG_DIR, "SwarmSessions")
    if not os.path.exists(swarm_sess_dir):
        return ""
    combined_seen = (chat_history_block or "") + "\n" + (effective_context or "")
    if any(m in combined_seen for m in ("<approved_architecture_blueprint>", "FŐBÍRÓI ZÁRÓ DÖNTÉS", "Független Bírói Tény-Ítélet", "Arany Standard", "[IMPLEMENTATION_CONTRACT]")):
        return ""
    try:
        candidates = [
            os.path.join(swarm_sess_dir, f) for f in os.listdir(swarm_sess_dir)
            if (f.startswith("ensemble_audit_") or f.startswith("pa_yaml_audit_") or f.startswith("debate_") or f.startswith("debate_v2_") or f.startswith("swarm_")) and f.endswith(".json")
        ]
        candidates.sort(key=os.path.getmtime, reverse=True)
        now_ts = time.time()
        for fp in candidates:
            if now_ts - os.path.getmtime(fp) >= 86400 * 3:
                continue
            try:
                with open(fp, "r", encoding="utf-8") as df:
                    deb_data = json.load(df)
                deb_cid = deb_data.get("conversation_id") or ""
                if deb_cid != chat_conv_id and chat_conv_id not in os.path.basename(fp):
                    continue
                bp = (deb_data.get("final_blueprint") or "").strip()
                if len(bp) > 100 and bp[:200] not in combined_seen:
                    return bp
            except Exception:
                continue
    except Exception as e:
        log_swarm(f"Debate blueprint isolation check warning: {e}")
    return ""


def _extract_primary_code_artifact(raw_text: str) -> str:
    """Extracts the primary code artifact without truncating on short preamble snippets."""
    if not raw_text:
        return ""
    cleaned = raw_text.split("\n---\n**🌐 Google Keresési Találatok")[0].strip()
    matches = list(re.finditer(r'```(?:[a-zA-Z0-9_.\-]+)?\s*\r?\n([\s\S]*?)\r?\n```', cleaned))
    if not matches:
        return cleaned
    substantive = [m.group(1).strip() for m in matches if len(m.group(1).strip().splitlines()) >= 10]
    if not substantive:
        return cleaned
    # Prefer the longest substantive code block so an earlier small snippet never discards the main script
    return max(substantive, key=len)


def _infer_code_fence_lang(code_text: str) -> str:
    """Infers markdown code fence language for clean presentation."""
    s = (code_text or "").lstrip()
    if s.startswith("{") and any(tok in s for tok in ('"formulas"', '"mounts"', '"patches"', '"screens"', '"budgets"', '"remove"', '"defs"')):
        return "json"
    if any(tok in s for tok in ("param(", "Set-StrictMode", "New-PaCtrl", "Save-FxFile", "Write-Host", "$")):
        return "powershell"
    if any(tok in s for tok in ("Screens:", "ComponentDefinitions:", "Control:", "Properties:")):
        return "yaml"
    if re.search(r'^\s*(?:def |class |import |from )', s, re.MULTILINE):
        return "python"
    return "text"


def _resolve_target_app_dir(ps1_code: str, grounding_files: Optional[List[str]] = None) -> Optional[str]:
    """Detects target Canvas App root dir (containing src/Src) without guessing nonexistent paths."""
    candidates: List[str] = []
    for m in re.finditer(r"([A-Za-z]:\\[^'\"\r\n;]+?(?:\\src\\Src|\\src))", ps1_code or "", re.IGNORECASE):
        raw = os.path.normpath(m.group(1))
        low = raw.lower()
        if low.endswith("\\src\\src"):
            candidates.append(os.path.dirname(os.path.dirname(raw)))
        elif low.endswith("\\src"):
            candidates.append(os.path.dirname(raw))
    for fp in (grounding_files or []):
        nf = os.path.normpath(str(fp))
        low = nf.lower()
        if "\\app\\txt" in low or "\\app\\src" in low:
            idx = low.find("\\app\\")
            if idx > 0:
                candidates.append(nf[:idx + 4])
    default_app = r"G:\My Drive\workspace\Folyamatok\Vállalatirányítás\App"
    candidates.append(default_app)
    for c in dict.fromkeys(candidates):
        if os.path.isdir(os.path.join(c, "src", "Src")):
            return c
    return None


_DV_SCHEMA_CACHE: Dict[str, Any] = {"mtime": 0.0, "valid_mc": set(), "table_plurals": []}


def _load_dataverse_schema_identifiers() -> Dict[str, Any]:
    """Loads valid mc_* table/column/lookup/choice identifiers from dataverse_full_schema.json (cached by mtime)."""
    schema_path = r"G:\My Drive\workspace\Folyamatok\Vállalatirányítás\App\txt\dataverse_full_schema.json"
    if not os.path.exists(schema_path):
        return _DV_SCHEMA_CACHE
    try:
        mt = os.path.getmtime(schema_path)
        if _DV_SCHEMA_CACHE["valid_mc"] and abs(mt - _DV_SCHEMA_CACHE["mtime"]) < 0.01:
            return _DV_SCHEMA_CACHE
        with open(schema_path, "r", encoding="utf-8", errors="replace") as sf:
            d = json.load(sf)
        valid_mc: set = set()
        table_plurals: List[str] = []
        for t in d.get("tables", []):
            for k in ("logical_name", "schema_name", "primary_id_attribute", "primary_name_attribute"):
                if t.get(k):
                    valid_mc.add(str(t[k]).lower())
            pl = t.get("powerfx_plural_name") or t.get("plural_display_name")
            if pl:
                table_plurals.append(str(pl))
            for c in t.get("columns", []):
                if c.get("logical_name"):
                    valid_mc.add(str(c["logical_name"]).lower())
            for lk in t.get("many_to_one_lookups", []):
                for k in ("logical_name", "referencing_attribute", "referenced_entity"):
                    if lk.get(k):
                        valid_mc.add(str(lk[k]).lower())
        for gc in d.get("global_choices", []):
            if gc.get("logical_name"):
                valid_mc.add(str(gc["logical_name"]).lower())
        for tb in d.get("table_boolean_optionsets", []):
            if isinstance(tb, dict) and tb.get("logical_name"):
                valid_mc.add(str(tb["logical_name"]).lower())
        _DV_SCHEMA_CACHE["mtime"] = mt
        _DV_SCHEMA_CACHE["valid_mc"] = valid_mc
        _DV_SCHEMA_CACHE["table_plurals"] = table_plurals
    except Exception as exc:
        log_swarm(f"[schema_linter] Schema betöltési hiba: {exc}")
    return _DV_SCHEMA_CACHE


def _run_static_powerfx_schema_linter(
    code_text: str,
    rendered_pa_texts: Optional[Dict[str, str]] = None,
) -> Dict[str, List[str]]:
    """
    Zero-cost deterministic Power Fx, Dataverse Schema & Delegation linter run ONLY on
    new/modified code and sandbox-rendered .pa.yaml outputs (prevents false positives on untouched legacy files).
    """
    errors: List[str] = []
    warnings: List[str] = []
    schema_info = _load_dataverse_schema_identifiers()
    valid_mc: set = schema_info.get("valid_mc") or set()
    plurals: List[str] = schema_info.get("table_plurals") or []

    samples: Dict[str, str] = {}
    if code_text and code_text.strip():
        samples["artifact"] = code_text
    if rendered_pa_texts:
        for fname, ftxt in rendered_pa_texts.items():
            if ftxt and ftxt.strip():
                samples[fname] = ftxt

    for label, txt in samples.items():
        # 1. Dataverse .mc_* dot-notation schema check (exclude known local IfError rollback/warn prefixes)
        if valid_mc:
            unknown_mc = sorted({
                m for m in re.findall(r'\.(mc_[a-z0-9_]+)\b', txt.lower())
                if m not in valid_mc and not m.endswith(("_rb1", "_rb2", "_rb3", "_warn", "_s1", "_s2", "_s3"))
            })
            if unknown_mc:
                errors.append(
                    f"[{label}] Nem létező Dataverse `mc_*` oszlop/hivatkozás a sémában: {', '.join(unknown_mc[:8])}"
                )

        # 2. Literal Filter(..., true/false)
        for m in re.finditer(r'\bFilter\s*\([^,\r\n()]+,\s*(?:true|false)\s*\)', txt, re.IGNORECASE):
            errors.append(f"[{label}] Tiltott literális szűrés (`{m.group(0)}`)! Használj egyágú `If(feltétel, SortByColumns(...))`-t.")
            break

        # 3. Trailing comma format Text(..., "0.##", ...)
        for m in re.finditer(r'\bText\s*\([^,\r\n]+,\s*"0\.#+"', txt, re.IGNORECASE):
            errors.append(f"[{label}] Lógó tizedesvesszőt okozó formátum (`{m.group(0)}`)! Használj `If(Mod(x,1)=0, ...)`-t.")
            break

        # 4. GUID Lookup = Blank() syntax error (mc_Lookup.mc_pkid = Blank())
        for m in re.finditer(r'\bmc_[a-z0-9_]+\.mc_[a-z0-9_]+id\s*(?:=|<>)\s*Blank\s*\(\s*\)', txt, re.IGNORECASE):
            errors.append(f"[{label}] Érvénytelen GUID vs Blank() összehasonlítás (`{m.group(0)}`)! Használj `IsBlank(...)`-t.")
            break

        # 5. IsEmpty() inside Filter() row predicate
        if re.search(r'\bFilter\s*\([^;\r\n]*\bIsEmpty\s*\(', txt, re.IGNORECASE):
            errors.append(f"[{label}] `IsEmpty()` nem használható `Filter()` sorszintű feltételként (non-delegable)!")

        # 6. Navigate() inside App.OnStart
        if label.lower() == "app.pa.yaml" or '"section": "OnStart"' in txt or '"App.OnStart"' in txt:
            if re.search(r'(?ms)(?:OnStart|App\.OnStart)\s*[:"]?[\s\S]{0,1200}?\bNavigate\s*\(', txt, re.IGNORECASE):
                errors.append(f"[{label}] `Navigate()` az `App.OnStart`-ban elavult/tiltott! Használd az `App.StartScreen`-t.")

        # 7. Actual Reset() on ModernCheckbox / ModernTabList controls
        non_resettable = set(re.findall(
            r'(?m)^[ \t]*-\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*\r?\n[ \t]*Control:\s*(?:ModernCheckbox|ModernTabList)@',
            txt,
        ))
        non_resettable.update(re.findall(
            r'"(?:n|Name)"\s*:\s*"([A-Za-z_][A-Za-z0-9_]*)"[^}]*"(?:k|t)"\s*:\s*"(?:mchk|mtab|ModernCheckbox|ModernTabList)"',
            txt,
        ))
        if non_resettable:
            for rm in re.finditer(r'\bReset\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)', txt):
                if rm.group(1) in non_resettable:
                    errors.append(f"[{label}] Tiltott `Reset({rm.group(1)})` nem resetelhető Modern vezérlőn!")
                    break

        # 8. Delegation warnings: Search() directly on Dataverse table or Filter()
        if plurals:
            pl_rx = "|".join(re.escape(p) for p in plurals)
            sm = re.search(rf"\bSearch\s*\(\s*(?:Filter\s*\(|'(?:{pl_rx})')", txt, re.IGNORECASE)
            if sm:
                warnings.append(f"[{label}] `Search()` Dataverse táblán/Filteren NEM delegálható (`{sm.group(0)}`) -> fontold meg a `StartsWith`/`in`-t.")
            cm = re.search(rf"\bCountRows\s*\(\s*'(?:{pl_rx})'\s*\)", txt, re.IGNORECASE)
            if cm:
                warnings.append(f"[{label}] `{cm.group(0)}` gyorsítótárazott számot adhat Dataverse-en -> pontos számhoz `CountIf(..., true)`.")

    return {"errors": errors[:15], "warnings": warnings[:10]}


def _collect_shadow_pa_diff(
    orig_src_dir: str,
    shadow_src_dir: str,
    max_chars: int = 45000,
) -> Tuple[str, Dict[str, str]]:
    """
    Compares live Src/*.pa.yaml against sandbox-compiled Src/*.pa.yaml so Phase 3-5
    auditors see the ACTUAL merged/compiled .pa.yaml result (not just the patch/FXJSON recipe).
    """
    import difflib

    diff_chunks: List[str] = []
    changed_texts: Dict[str, str] = {}
    if not (os.path.isdir(orig_src_dir) and os.path.isdir(shadow_src_dir)):
        return "", {}

    for root, _, files in os.walk(shadow_src_dir):
        for fn in sorted(files):
            if not fn.endswith(".pa.yaml") or fn == "_EditorState.pa.yaml":
                continue
            rel = os.path.relpath(os.path.join(root, fn), shadow_src_dir)
            if "backups" in rel.lower():
                continue
            sh_fp = os.path.join(root, fn)
            or_fp = os.path.join(orig_src_dir, rel)
            try:
                with open(sh_fp, "r", encoding="utf-8", errors="replace") as f1:
                    sh_txt = f1.read()
                or_txt = ""
                if os.path.exists(or_fp):
                    with open(or_fp, "r", encoding="utf-8", errors="replace") as f0:
                        or_txt = f0.read()
                if sh_txt == or_txt:
                    continue
                changed_texts[rel] = sh_txt
                if not or_txt or len(sh_txt) <= 14000:
                    diff_chunks.append(f"=== [RENDERED .pa.yaml ({'NEW' if not or_txt else 'FULL'}): {rel}] ===\n{sh_txt}")
                else:
                    ud = "\n".join(difflib.unified_diff(
                        or_txt.splitlines(),
                        sh_txt.splitlines(),
                        fromfile=f"before/{rel}",
                        tofile=f"after/{rel}",
                        lineterm="",
                        n=5,
                    ))
                    diff_chunks.append(f"=== [RENDERED .pa.yaml DIFF: {rel}] ===\n{ud}")
            except Exception:
                continue

    combined = "\n\n".join(diff_chunks)
    if len(combined) > max_chars:
        combined = combined[:max_chars] + "\n... [CSONKOLVA 45KB LIMIT MIATT]"
    return combined, changed_texts


def _extract_section_block(text: str, marker: str, max_chars: int = 0) -> str:
    """Extracts content after a bracketed section marker like [ADVERSARIAL_TEST_PLAN] until next major bracket/code block."""
    if not text:
        return ""
    idx = text.find(marker)
    if idx < 0:
        idx = text.lower().find(marker.lower())
    if idx < 0:
        return ""
    sub = text[idx + len(marker):].lstrip(": \r\n")
    m_end = re.search(r'\n\s*(?:<<<<<<< SEARCH|\[(?:INDEPENDENT_AUDIT_LOG|WORKFLOW_SIM_LOG|KIGYOMLÁLT|ARTIFACT)\]|```)', sub)
    if m_end:
        sub = sub[:m_end.start()]
    res = sub.strip()
    return res[:max_chars] if max_chars and max_chars > 0 else res


def _run_shadow_sandbox_verify(
    ps1_code: str,
    grounding_files: Optional[List[str]],
    session_id: str,
) -> Dict[str, Any]:
    r"""
    Executes PowerShell AST + 2x idempotent sandbox execution + Test-CanvasFullFlight.ps1
    + static Dataverse schema/delegation linter inside an isolated clone (C:\Workspace\Sandbox\AutoVerify_<short>)
    so production Drive is never touched, and returns the rendered .pa.yaml snapshot/diff.
    """
    import shutil
    import subprocess
    import tempfile

    fullflight_ps1 = r"C:\Workspace\scripts\Test-CanvasFullFlight.ps1"
    invoke_fxjson_ps1 = r"C:\Workspace\scripts\Invoke-FxJson.ps1"
    target_app = _resolve_target_app_dir(ps1_code, grounding_files)
    s_strip = (ps1_code or "").lstrip()
    is_fxjson = s_strip.startswith("{") and any(tok in (ps1_code or "") for tok in ('"formulas"', '"mounts"', '"patches"', '"screens"', '"remove"', '"budgets"'))
    is_pa_patch = any(tok in (ps1_code or "") for tok in ("FxYamlEngineV3", "Save-FxFile", "fx-mount", "pa-sync", ".pa.yaml"))

    if is_fxjson or is_pa_patch:
        missing_parts: List[str] = []
        if not target_app:
            missing_parts.append(r"Target Canvas App 'src\Src' mappa (pl. G:\My Drive\workspace\Folyamatok\Vállalatirányítás\App\src\Src) nem elérhető a folyamat számára")
        if not os.path.exists(fullflight_ps1):
            missing_parts.append(f"Hiányzó FullFlight szkript: {fullflight_ps1}")
        if is_fxjson and not os.path.exists(invoke_fxjson_ps1):
            missing_parts.append(f"Hiányzó FXJSON fordító: {invoke_fxjson_ps1}")
        if missing_parts:
            ast_rep = run_deterministic_ast_gate(ps1_code, grounding_files=grounding_files)
            ast_err = ast_rep.get("summary") or ""
            fail_msg = "SHADOW SANDBOX INFRASTRUCTURE ERROR (tiltott csendes AST fallback Power Apps kódon):\n" + "\n".join(f"- {m}" for m in missing_parts)
            if ast_err:
                fail_msg += "\n\n" + ast_err
            return {
                "mode": "shadow_fxjson" if is_fxjson else "shadow_sandbox",
                "passed": False,
                "summary": "SHADOW SANDBOX INFRASTRUCTURE ERROR (App\\src\\Src nem elérhető)",
                "fail_report": fail_msg,
                "metrics": {},
                "rendered_pa_diff": "",
                "linter_warnings": [],
            }

    if not is_fxjson and not is_pa_patch:
        ast_rep = run_deterministic_ast_gate(ps1_code, grounding_files=grounding_files)
        lint_rep = _run_static_powerfx_schema_linter(ps1_code)
        all_ok = bool(ast_rep.get("passed", True)) and not lint_rep["errors"]
        fail_txt = ast_rep.get("summary", "")
        if lint_rep["errors"]:
            fail_txt = (fail_txt + "\n\n" if fail_txt else "") + "STATIC SCHEMA/DELEGATION LINTER:\n" + "\n".join(f"- {e}" for e in lint_rep["errors"])
        return {
            "mode": "ast_only",
            "passed": all_ok,
            "summary": (ast_rep.get("summary") or "Deterministic AST Gate PASSED (non-App artifact).") if all_ok else f"AST/Linter FAILED ({len(lint_rep['errors'])} hiba)",
            "fail_report": fail_txt,
            "metrics": {},
            "rendered_pa_diff": "",
            "linter_warnings": lint_rep["warnings"],
        }

    short_id = re.sub(r"[^A-Za-z0-9_]", "", (session_id or "v2")[-12:]) or "v2"
    shadow_dir = os.path.join(r"C:\Workspace\Sandbox", f"AutoVerify_{short_id}_{int(time.time()) % 10000}")
    tmp_ps1 = None

    def _run_ps(cmd_args: List[str], timeout_sec: int = 210) -> Dict[str, Any]:
        t0 = time.time()
        proc = subprocess.run(cmd_args, capture_output=True, text=True, timeout=timeout_sec, encoding="utf-8", errors="replace")
        return {
            "rc": proc.returncode,
            "elapsed": round(time.time() - t0, 2),
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
        }

    try:
        if is_fxjson:
            # 1a. RFC 8259 JSON parse check first
            try:
                parsed_json = json.loads(s_strip)
                if not isinstance(parsed_json, dict):
                    return {"mode": "shadow_fxjson", "passed": False, "summary": "FXJSON ROOT ERROR", "fail_report": "FXJSON root must be a JSON object {...}.", "metrics": {}, "rendered_pa_diff": "", "linter_warnings": []}
            except Exception as je:
                return {"mode": "shadow_fxjson", "passed": False, "summary": "JSON SYNTAX ERROR", "fail_report": f"FXJSON SYNTAX ERROR:\n{je}", "metrics": {}, "rendered_pa_diff": "", "linter_warnings": []}

            # 2a. Clone target App/src into isolated Shadow Sandbox
            os.makedirs(shadow_dir, exist_ok=True)
            shutil.copytree(
                os.path.join(target_app, "src"),
                os.path.join(shadow_dir, "src"),
                ignore=shutil.ignore_patterns("Backups", "*.msapp", "*.bak"),
            )
            spec_file = os.path.join(shadow_dir, "_VerifyShadowSpec.json")
            with open(spec_file, "w", encoding="utf-8") as sf:
                sf.write(s_strip)
            shadow_src_dir = os.path.join(shadow_dir, "src", "Src")
            r1 = _run_ps(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", invoke_fxjson_ps1, "-SpecPath", spec_file, "-SrcDir", shadow_src_dir, "-Optimize"])
            if r1["rc"] != 0:
                return {"mode": "shadow_fxjson", "passed": False, "summary": f"FXJSON Run #1 failed (rc={r1['rc']})", "fail_report": f"INVOKE-FXJSON RUN #1 FAILED (rc={r1['rc']}, {r1['elapsed']}s)\nSTDOUT:\n{r1['stdout'][-3500:]}\nSTDERR:\n{r1['stderr'][-2000:]}", "metrics": {}, "rendered_pa_diff": "", "linter_warnings": []}
            r2 = _run_ps(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", invoke_fxjson_ps1, "-SpecPath", spec_file, "-SrcDir", shadow_src_dir, "-Optimize"])
            if r2["rc"] != 0:
                return {"mode": "shadow_fxjson", "passed": False, "summary": f"FXJSON Run #2 Idempotency failed (rc={r2['rc']})", "fail_report": f"INVOKE-FXJSON RUN #2 (IDEMPOTENCY) FAILED (rc={r2['rc']}, {r2['elapsed']}s)\nSTDOUT:\n{r2['stdout'][-3500:]}\nSTDERR:\n{r2['stderr'][-2000:]}", "metrics": {}, "rendered_pa_diff": "", "linter_warnings": []}
        else:
            # 1. PowerShell .NET Parser + PSScriptAnalyzer pre-check
            with tempfile.NamedTemporaryFile("w", suffix=".ps1", encoding="utf-8-sig", delete=False) as tf:
                norm_code = (ps1_code or "").replace("\r\n", "\n").replace("\n", "\r\n")
                tf.write(norm_code)
                tmp_ps1 = tf.name

            ps_esc = tmp_ps1.replace("'", "''")
            ast_cmd = (
                f"$p = '{ps_esc}'; $errs = $null; $toks = $null; "
                "$null = [System.Management.Automation.Language.Parser]::ParseFile($p, [ref]$toks, [ref]$errs); "
                "if ($errs -and $errs.Count -gt 0) { $errs | ForEach-Object { Write-Output ('AST Line ' + $_.Extent.StartLineNumber + ': ' + $_.Message) }; exit 2 } "
                "elseif (Get-Module -ListAvailable PSScriptAnalyzer) { "
                "  Import-Module PSScriptAnalyzer -ErrorAction SilentlyContinue; "
                "  $sa = Invoke-ScriptAnalyzer -Path $p -Severity Error -ErrorAction SilentlyContinue | Where-Object { $_.RuleName -ne 'ParseError' }; "
                "  if ($sa) { $sa | ForEach-Object { Write-Output ('PSSA [' + $_.RuleName + '] Line ' + $_.Line + ': ' + $_.Message) }; exit 3 } "
                "} Write-Output 'AST_OK'"
            )
            r_ast = _run_ps(["powershell.exe", "-NoProfile", "-Command", ast_cmd], timeout_sec=45)
            if r_ast["rc"] != 0:
                return {
                    "mode": "shadow_sandbox",
                    "passed": False,
                    "summary": "AST FAILED",
                    "fail_report": f"POWERSHELL AST/PSSA ERROR:\n{r_ast['stdout']}\n{r_ast['stderr']}".strip(),
                    "metrics": {},
                    "rendered_pa_diff": "",
                    "linter_warnings": [],
                }

            # 2. Clone target App/src into isolated Shadow Sandbox
            os.makedirs(shadow_dir, exist_ok=True)
            shutil.copytree(
                os.path.join(target_app, "src"),
                os.path.join(shadow_dir, "src"),
                ignore=shutil.ignore_patterns("Backups", "*.msapp", "*.bak"),
            )

            # Rewrite disposable shadow copy paths so production Drive can NEVER be mutated
            shadow_code = norm_code
            t_fwd = target_app.replace("\\", "/")
            s_fwd = shadow_dir.replace("\\", "/")
            shadow_code = shadow_code.replace(target_app, shadow_dir).replace(t_fwd, s_fwd)
            shadow_code = re.sub(
                r"Test-CanvasFullFlight\.ps1(['\"]?)(?!\s*-AppDir)",
                lambda m: f"Test-CanvasFullFlight.ps1{m.group(1)} -AppDir '{shadow_dir}'",
                shadow_code,
                flags=re.IGNORECASE,
            )
            if re.search(r"my\s*drive", shadow_code, re.IGNORECASE):
                return {
                    "mode": "shadow_sandbox",
                    "passed": False,
                    "summary": "SHADOW SAFETY GUARD",
                    "fail_report": f"Shadow rewrite left a reference to 'My Drive' inside the disposable test copy. Use standard $AppDir / Src path variables instead of hardcoding Drive paths in comments/strings.",
                    "metrics": {},
                    "rendered_pa_diff": "",
                    "linter_warnings": [],
                }

            runner_ps1 = os.path.join(shadow_dir, "_VerifyShadowRunner.ps1")
            with open(runner_ps1, "w", encoding="utf-8-sig") as rf:
                rf.write(shadow_code)

            # 3. Run #1
            r1 = _run_ps(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", runner_ps1])
            if r1["rc"] != 0:
                return {
                    "mode": "shadow_sandbox",
                    "passed": False,
                    "summary": f"Run #1 failed (rc={r1['rc']})",
                    "fail_report": f"SANDBOX RUN #1 FAILED (rc={r1['rc']}, {r1['elapsed']}s)\nSTDOUT:\n{r1['stdout'][-3500:]}\nSTDERR:\n{r1['stderr'][-2000:]}",
                    "metrics": {},
                    "rendered_pa_diff": "",
                    "linter_warnings": [],
                }

            # 4. Run #2 (Idempotency)
            r2 = _run_ps(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", runner_ps1])
            if r2["rc"] != 0:
                return {
                    "mode": "shadow_sandbox",
                    "passed": False,
                    "summary": f"Run #2 Idempotency failed (rc={r2['rc']})",
                    "fail_report": f"SANDBOX RUN #2 (IDEMPOTENCY) FAILED (rc={r2['rc']}, {r2['elapsed']}s)\nSTDOUT:\n{r2['stdout'][-3500:]}\nSTDERR:\n{r2['stderr'][-2000:]}",
                    "metrics": {},
                    "rendered_pa_diff": "",
                    "linter_warnings": [],
                }

        # 5. Explicit 4-Gate Test-CanvasFullFlight.ps1
        r_ff = _run_ps(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", fullflight_ps1, "-AppDir", shadow_dir])
        if r_ff["rc"] != 0:
            return {
                "mode": "shadow_sandbox",
                "passed": False,
                "summary": f"Test-CanvasFullFlight failed (rc={r_ff['rc']})",
                "fail_report": f"TEST-CANVASFULLFLIGHT FAILED (rc={r_ff['rc']}, {r_ff['elapsed']}s)\nSTDOUT:\n{r_ff['stdout'][-3500:]}\nSTDERR:\n{r_ff['stderr'][-2000:]}",
                "metrics": {},
                "rendered_pa_diff": "",
                "linter_warnings": [],
            }

        # 6. Extract rendered .pa.yaml diff & run static schema/delegation linter on changed files + input code
        orig_src_dir = os.path.join(target_app, "src", "Src")
        try_dir = os.path.join(shadow_dir, "src", "Src")
        rendered_pa_diff, changed_pa_texts = _collect_shadow_pa_diff(orig_src_dir, try_dir)
        lint_rep = _run_static_powerfx_schema_linter(ps1_code, rendered_pa_texts=changed_pa_texts)
        if lint_rep["errors"]:
            return {
                "mode": "shadow_fxjson" if is_fxjson else "shadow_sandbox",
                "passed": False,
                "summary": f"Static Schema/Delegation Linter failed ({len(lint_rep['errors'])} hiba)",
                "fail_report": "STATIC SCHEMA & DELEGATION LINTER ERRORS:\n" + "\n".join(f"- {e}" for e in lint_rep["errors"]),
                "metrics": {},
                "rendered_pa_diff": rendered_pa_diff,
                "linter_warnings": lint_rep["warnings"],
            }

        metrics: Dict[str, Any] = {}
        for sf in os.listdir(try_dir):
            if sf.endswith(".pa.yaml") and sf != "_EditorState.pa.yaml":
                fp = os.path.join(try_dir, sf)
                sz = os.path.getsize(fp)
                if sz > 150000 or sf in changed_pa_texts:
                    txt = changed_pa_texts.get(sf) or open(fp, "r", encoding="utf-8", errors="replace").read()
                    metrics[sf] = {
                        "kb": round(sz / 1024.0, 1),
                        "lines": len(txt.splitlines()),
                        "controls_approx": len(re.findall(r"(?m)^\s*-\s*[A-Za-z_]\w*:\s*$", txt)),
                    }
        warn_note = f" | LinterWarnings={len(lint_rep['warnings'])}" if lint_rep["warnings"] else ""
        summary = (
            f"ShadowSandbox=ALL_PASSED | Target={os.path.basename(target_app)} | "
            f"AST=PASS | Run1={r1['elapsed']}s(rc=0) | Run2_Idempotent={r2['elapsed']}s(rc=0) | "
            f"FullFlight={r_ff['elapsed']}s(rc=0){warn_note} | Metrics={json.dumps(metrics, ensure_ascii=False)}"
        )
        return {
            "mode": "shadow_fxjson" if is_fxjson else "shadow_sandbox",
            "passed": True,
            "summary": summary,
            "fail_report": "",
            "metrics": metrics,
            "rendered_pa_diff": rendered_pa_diff,
            "linter_warnings": lint_rep["warnings"],
        }
    finally:
        if tmp_ps1 and os.path.exists(tmp_ps1):
            try:
                os.remove(tmp_ps1)
            except Exception:
                pass
        if os.path.exists(shadow_dir):
            try:
                shutil.rmtree(shadow_dir, ignore_errors=True)
            except Exception:
                pass


def _persist_and_deploy_fxjson(
    code_str: str,
    grounding_files: Optional[List[str]],
    session_id: str,
    bypass_gen: bool,
    shadow_passed: bool,
    run_live_deploy: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Saves a verified FXJSON specification to C:\\Workspace\\scripts\\json\\<stem>.json
    alongside a UTF-8 BOM Run_<stem>.ps1 PowerShell wrapper, and optionally executes
    Invoke-FxJson.ps1 -Verify2x -Optimize -FullFlight against live Src\\ when Shadow Sandbox passed.
    """
    import subprocess

    s_strip = (code_str or "").lstrip()
    is_fxjson = s_strip.startswith("{") and any(
        tok in s_strip for tok in ('"formulas"', '"mounts"', '"patches"', '"screens"', '"remove"', '"budgets"')
    )
    if not is_fxjson:
        return None

    try:
        parsed_json = json.loads(s_strip)
        if not isinstance(parsed_json, dict):
            return None
    except Exception:
        return None

    stem = ""
    for sc in (parsed_json.get("screens") or []):
        if isinstance(sc, dict) and (sc.get("name") or sc.get("file")):
            stem = str(sc.get("name") or os.path.splitext(str(sc.get("file")))[0])
            break
    if not stem:
        for grp in ("mounts", "patches", "remove", "budgets"):
            for item in (parsed_json.get(grp) or []):
                if isinstance(item, dict) and item.get("file"):
                    stem = os.path.splitext(os.path.basename(str(item["file"])))[0]
                    break
            if stem:
                break
    if not stem:
        for fm in (parsed_json.get("formulas") or []):
            if isinstance(fm, dict) and fm.get("section"):
                stem = str(fm["section"])
                break
    if not stem:
        stem = re.sub(r"[^A-Za-z0-9_]", "", (session_id or "fx")[-10:]) or "spec"

    clean_stem = re.sub(r"[^A-Za-z0-9_]+", "_", stem).strip("_")[:40] or "spec"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    json_dir = r"C:\Workspace\scripts\json"
    os.makedirs(json_dir, exist_ok=True)
    json_path = os.path.join(json_dir, f"spec_{clean_stem}_{ts}.json")
    ps1_path = os.path.join(json_dir, f"Run_{clean_stem}_{ts}.ps1")

    with open(json_path, "w", encoding="utf-8") as jf:
        jf.write(s_strip)

    ps1_body = (
        "Set-StrictMode -Off\r\n"
        "$ErrorActionPreference = 'Stop'\r\n"
        f"Write-Host '=== FXJSON Alkalmazás: {json_path} ===' -ForegroundColor Cyan\r\n"
        f"& 'C:\\Workspace\\scripts\\Invoke-FxJson.ps1' -SpecPath '{json_path}' -Verify2x -Optimize -FullFlight\r\n"
    )
    with open(ps1_path, "w", encoding="utf-8-sig") as pf:
        pf.write(ps1_body)

    invoke_fxjson_ps1 = r"C:\Workspace\scripts\Invoke-FxJson.ps1"
    target_app = _resolve_target_app_dir(code_str, grounding_files)
    can_deploy = bool(
        run_live_deploy
        and shadow_passed
        and not bypass_gen
        and target_app
        and os.path.exists(invoke_fxjson_ps1)
    )

    if not can_deploy:
        reason = (
            "Review mód (`bypass_gen=True`)" if bypass_gen else
            ("Shadow Sandbox nem volt sikeres" if not shadow_passed else "Cél `App\\src\\Src` vagy `Invoke-FxJson.ps1` nem elérhető")
        )
        summary_md = (
            "[ÉLES TELEPÍTÉS & MENTÉS (`Scripts\\json`)]\n"
            f"• **Mentett FXJSON:** `{json_path}`\n"
            f"• **Generált PowerShell indító:** `{ps1_path}`\n"
            f"• **Éles futtatás:** Kihagyva ({reason}). Kézzel futtatható:\n"
            f"  `& '{ps1_path}'`"
        )
        return {
            "executed": False,
            "passed": shadow_passed,
            "elapsed_sec": 0.0,
            "json_path": json_path,
            "ps1_path": ps1_path,
            "stdout": "",
            "stderr": "",
            "summary_markdown": summary_md,
            "short_status": f"Mentve (kézi futtatásra vár): {os.path.basename(json_path)}",
        }

    t0 = time.time()
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1_path],
            capture_output=True,
            text=True,
            timeout=360,
            encoding="utf-8",
            errors="replace",
        )
        rc = proc.returncode
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
    except Exception as exc:
        rc = -1
        stdout = ""
        stderr = str(exc)
    elapsed = round(time.time() - t0, 2)

    ok_lines: List[str] = []
    warn_lines: List[str] = []
    backup_dir = ""
    for raw_ln in (stdout + "\n" + stderr).splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        if ln.startswith("[OK]"):
            ok_lines.append(ln)
        elif ln.startswith("[FIGYELEM]") or ln.startswith("[ROLLBACK]") or "HIBA" in ln.upper():
            warn_lines.append(ln)
        if "Rollback mentés megőrizve:" in ln:
            backup_dir = ln.split("Rollback mentés megőrizve:", 1)[1].strip().rstrip("= ")

    touched_hint: List[str] = []
    for sc in (parsed_json.get("screens") or []):
        if isinstance(sc, dict) and sc.get("file"):
            touched_hint.append(str(sc["file"]))
    for grp in ("mounts", "patches", "remove"):
        for it in (parsed_json.get(grp) or []):
            if isinstance(it, dict) and it.get("file"):
                touched_hint.append(str(it["file"]))
    if parsed_json.get("formulas"):
        touched_hint.append("App.pa.yaml")
    touched_unique = list(dict.fromkeys(touched_hint))

    passed_live = (rc == 0)
    status_lbl = f"SIKERES (rc=0, {elapsed}s)" if passed_live else f"SIKERTELEN (rc={rc}, {elapsed}s)"
    bullets = [
        f"• **Mentett FXJSON:** `{json_path}`",
        f"• **PowerShell indító:** `{ps1_path}`",
        f"• **Éles `Invoke-FxJson.ps1 -Verify2x -Optimize -FullFlight`:** **{status_lbl}**",
    ]
    if touched_unique:
        bullets.append(f"• **Érintett fájlok:** `{', '.join(touched_unique)}`")
    for ol in ok_lines[:10]:
        bullets.append(f"  - `{ol}`")
    if backup_dir:
        bullets.append(f"• **Rollback mentés:** `{backup_dir}`")
    if warn_lines:
        bullets.append(f"• **Figyelmeztetések / Hibarészletek:**")
        for wl in warn_lines[:6]:
            bullets.append(f"  - `{wl}`")

    has_dv_tokens = ("@dv." in s_strip) or ("@os." in s_strip) or ("@bool." in s_strip)
    studio_note = (
        " *(Ha új Dataverse OptionSet vagy tábla került a képernyőre, Power Apps Studióban futtasd az érintett táblán a `Remove → + Add data → Save → Close → Reopen` frissítést!)*"
        if has_dv_tokens else ""
    )
    if passed_live:
        next_q = (
            "\n**Következő lépés – Stúdió ellenőrzés:** Kérlek töltsd be / ellenőrizd Power Apps Studióban a frissített képernyőt."
            f"{studio_note} "
            "**Minden rendben működik feltöltés után?** Ha igen, jelezd, és azonnal megírom a végleges **`[HANDOFF]`** összefoglalót a Parent Chat számára!"
        )
    else:
        tail_err = (stderr or stdout)[-1500:].strip()
        next_q = (
            f"\n**Éles futás hiba (részlet):**\n```text\n{tail_err}\n```\n"
            "Az `Invoke-FxJson.ps1` minden módosított fájlt visszaállított az eredeti állapotba. Ellenőrizd a hibát, mielőtt tovább lépnénk."
        )

    return {
        "executed": True,
        "passed": passed_live,
        "rc": rc,
        "elapsed_sec": elapsed,
        "json_path": json_path,
        "ps1_path": ps1_path,
        "backup_dir": backup_dir,
        "ok_lines": ok_lines,
        "warn_lines": warn_lines,
        "stdout": stdout[-8000:],
        "stderr": stderr[-3000:],
        "summary_markdown": "[ÉLES TELEPÍTÉS & KIMENETI ÖSSZEFOGLALÓ]\n" + "\n".join(bullets) + "\n" + next_q,
        "short_status": f"{'PASS' if passed_live else 'FAIL'} ({elapsed}s) -> {os.path.basename(json_path)}",
    }


def _run_coding_closed_loop_v2(
    user_goal: str,
    context: Optional[str] = None,
    session_id: Optional[str] = None,
    context_files: Optional[List[str]] = None,
    enable_checkpoints: bool = False,
    use_rag: bool = False,
    circuit_breaker_usd: float = 0.0,
    auto_inject: bool = False,
    web_search: Optional[bool] = None,
    thinking_level: Optional[str] = None,
    custom_system_prompt: Optional[str] = None,
    coding_submode: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Production 6-Phase Closed-Loop Coding V2 (Generation + Audit Pipeline):
      1. Generator (Neon XHIGH on EU, 1M ceiling; bypassed cleanly in .pa.yaml/CompactMap/.ps1 Audit mode)
      2. Deterministic Sandbox 2x + Static Dataverse Schema & Delegation Linter + FullFlight + Fixer
         (also captures rendered .pa.yaml diff/snapshot so auditors inspect actual merged output)
      3. Independent Tech, Delegation & MS Learn Auditor (Neon HIGH + Google Search, FRESH context)
         + emits mandatory [ADVERSARIAL_TEST_PLAN] for Phase 4 -> PostAudit Verify
      4. E2E & Reverse ERP Workflow Simulator (Carbon HIGH on EU; executes Phase 3 test plan + 3-4 step
         forward/reverse "what-if" checks -> PostSim Verify)
      5. Creative UX, Ergonomics & 150% DPI GUI Auditor (Carbon HIGH chained via previous_interaction_id
         -> 80%+ KV-cache -> PostGUI Verify + Final AST Gate)
      6. Live Deploy (Invoke-FxJson -Verify2x -Optimize -FullFlight) & Kigyomlált Hibalista summary
    """
    import uuid
    mode_tag = "coding_v2"
    if not session_id:
        session_id = f"coding_v2_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

    eff_thinking = (thinking_level or "HIGH").strip().upper()
    if eff_thinking not in ("LOW", "MEDIUM", "HIGH", "XHIGH", "MINIMAL"):
        eff_thinking = "HIGH"

    chat_conv_id = _resolve_swarm_conv_id(session_id)
    context_files = _resolve_session_attachments(chat_conv_id, context_files)

    session_knowledge_str = (
        vsc.load_session_knowledge(chat_conv_id)
        if (chat_conv_id and vsc.has_session_knowledge(chat_conv_id))
        else ""
    )
    chat_history = vsc.extract_transcript_history(chat_conv_id, max_turns=30) if chat_conv_id else []
    while (
        chat_history
        and chat_history[-1].get("role") == "user"
        and (chat_history[-1].get("text") or "").strip() == (user_goal or "").strip()
    ):
        chat_history.pop()

    chat_history_block = ""
    if chat_history:
        fmt_turns = []
        total_ch = 0
        for idx, t in enumerate(reversed(chat_history)):
            role_label = "FELHASZNÁLÓ" if t.get("role") == "user" else "AI VÁLASZ"
            t_txt = (t.get("text") or "").strip()[:35000]
            if total_ch + len(t_txt) > 120000 and fmt_turns:
                break
            total_ch += len(t_txt)
            fmt_turns.append(f"--- Turn {len(chat_history) - idx} [{role_label}] ---\n{t_txt}")
        fmt_turns.reverse()
        chat_history_block = "<conversation_history>\n" + "\n\n".join(fmt_turns) + "\n</conversation_history>"

    effective_context, effective_custom_sys = _deduplicate_console_context(
        context, chat_history_block, custom_system_prompt
    )
    domain = detect_swarm_domain(user_goal, effective_context or context)
    sys_base = _build_domain_invariants(domain, effective_custom_sys)
    debate_blueprint_str = _load_matching_debate_blueprint(chat_conv_id, chat_history_block, effective_context)

    if auto_inject:
        detected_files = list(dict.fromkeys((context_files or []) + auto_detect_file_paths(user_goal + " " + (effective_context or ""))))
    else:
        detected_files = list(dict.fromkeys(context_files or []))

    rag_stats: List[Any] = []
    extra_t = (user_goal + " " + (effective_context or "")) if auto_inject else None
    if use_rag and detected_files:
        try:
            import VertexVectorRag as vrag
            grounding_str, rag_stats = vrag.retrieve_relevant_chunks(user_goal, detected_files, top_k=6, min_file_kb=28.0)
        except Exception as e:
            log_swarm(f"[{mode_tag}] RAG fallback to full files: {e}")
            grounding_str = load_grounding_files(detected_files, extra_text=extra_t)
    else:
        grounding_str = load_grounding_files(detected_files, extra_text=extra_t)

    grounding_files_info = []
    for fp in detected_files:
        clean_fp = os.path.normpath(str(fp).strip().strip('"').strip("'"))
        sz = os.path.getsize(clean_fp) if os.path.exists(clean_fp) else 0
        grounding_files_info.append({
            "name": os.path.basename(clean_fp),
            "path": clean_fp,
            "size_bytes": sz,
            "size_kb": round(sz / 1024, 1),
            "exists": os.path.exists(clean_fp),
        })

    is_powerapps_task = _is_powerapps_coding_task(
        domain=domain, user_goal=user_goal, detected_files=detected_files, effective_context=effective_context
    )

    log_swarm(
        f"Starting 6-Phase Closed-Loop Coding V2 {session_id} "
        f"[domain={domain}, powerapps={is_powerapps_task}, thinking={eff_thinking}, files={len(detected_files)}]"
    )

    total_start = time.time()
    telemetry: List[str] = []
    thoughts_log: List[Dict[str, Any]] = []
    total_cost_usd = 0.0
    total_tokens = 0
    total_prompt_tokens = 0
    total_candidate_tokens = 0
    total_cached_tokens = 0
    total_thoughts_tokens = 0

    nodes = [
        {"id": "generator", "name": "Code Generator", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": "XHIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "sandbox-loop", "name": "Sandbox 2x + Linter + Fixer", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": eff_thinking, "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "code-auditor", "name": "Independent Tech & Search Auditor", "model": "gemini-4-neon", "status": "WAITING", "thinking_level": "HIGH", "web_search": True, "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "erp-auditor", "name": "E2E & Reverse ERP Simulator", "model": "gemini-4-carbon", "status": "WAITING", "thinking_level": "HIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "gui-auditor", "name": "Creative UX & 150% DPI Auditor", "model": "gemini-4-carbon", "status": "WAITING", "thinking_level": "HIGH", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
        {"id": "live-deploy", "name": "Live Deploy & Audit Report", "model": "powershell-fxjson" if is_powerapps_task else "audit-summary", "status": "WAITING", "thinking_level": "-", "elapsed_sec": 0, "tokens": 0, "cached_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0},
    ]

    run_context = _build_run_context(
        mode=mode_tag, domain=domain, conv_id=chat_conv_id, dynamic_search=True,
        grounding_files_info=grounding_files_info, grounding_str=grounding_str,
        session_knowledge_str=session_knowledge_str, chat_history=chat_history,
        context_str=effective_context, user_goal=user_goal, auto_inject=auto_inject,
    )
    run_context["custom_system_prompt_preview"] = (
        (effective_custom_sys[:300] + "...")
        if effective_custom_sys and len(effective_custom_sys) > 300
        else (effective_custom_sys or "")
    )
    ctrl = _get_or_create_control(session_id)
    current_state: Dict[str, Any] = {
        "session_id": session_id,
        "mode": mode_tag,
        "domain": domain,
        "active": True,
        "paused": False,
        "pause_reason": "",
        "pause_questions": [],
        "missing_files": [],
        "suggested_clarifications": [],
        "mid_flight_steers": [],
        "rag_enabled": bool(use_rag),
        "rag_stats": rag_stats,
        "checkpoints_enabled": bool(enable_checkpoints),
        "circuit_breaker_usd": float(circuit_breaker_usd or 0.0),
        "goal": user_goal,
        "current_phase": 1,
        "current_phase_name": "Phase 1: Code Generator (Neon XHIGH, 1M Ceiling, EU)",
        "start_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_sec": 0.0,
        "nodes": nodes,
        "thoughts_log": thoughts_log,
        "telemetry": telemetry,
        "conversation_id": chat_conv_id or "unknown",
        "grounding_files": grounding_files_info,
        "grounding_files_count": len(grounding_files_info),
        "has_session_knowledge": bool(session_knowledge_str),
        "has_debate_blueprint": bool(debate_blueprint_str),
        "total_prompt_tokens": 0,
        "total_candidate_tokens": 0,
        "total_cached_tokens": 0,
        "total_thoughts_tokens": 0,
        "total_tokens": 0,
        "total_cost_usd": 0.0,
        "run_context": run_context,
        "context_window_max": 1_048_576,
    }
    with _SWARM_CONTROLS_LOCK:
        ctrl["state_ref"] = current_state
    save_live_state(current_state)

    def make_thought_cb(agent_label: str, model_name: str, node_ref: Optional[Dict[str, Any]] = None):
        accumulated = []
        last_sync = [time.time()]
        def cb(chunk_text: str):
            _check_swarm_abort(session_id, current_state)
            accumulated.append(chunk_text)
            now = time.time()
            if now - last_sync[0] > 0.75:
                snippet = "".join(accumulated)
                for entry in thoughts_log:
                    if entry.get("agent") == agent_label:
                        entry["text"] = snippet[-1000:] + ("..." if len(snippet) > 1000 else "")
                        entry["timestamp"] = datetime.now().strftime("%H:%M:%S")
                        break
                else:
                    thoughts_log.append({
                        "agent": agent_label,
                        "model": model_name,
                        "timestamp": datetime.now().strftime("%H:%M:%S"),
                        "text": snippet[-1000:],
                    })
                if node_ref is not None:
                    node_ref["live_thought"] = snippet[-400:]
                current_state["elapsed_sec"] = round(time.time() - total_start, 2)
                save_live_state(current_state)
                last_sync[0] = now
        return cb

    def make_heartbeat_cb(agent_label: str, node_ref: Optional[Dict[str, Any]] = None):
        def hb(info: Dict[str, Any]):
            now = time.time()
            current_state["elapsed_sec"] = round(now - total_start, 2)
            if node_ref is not None:
                started = node_ref.get("started_at") or total_start
                node_ref["elapsed_sec"] = round(now - started, 2)
                phase = info.get("phase", "")
                if phase == "streaming_text":
                    t_chars = int(info.get("text_chars") or 0)
                    node_ref["live_stream_chars"] = t_chars
                    node_ref["live_thought"] = (
                        f"[Élő válasz streamelés: {t_chars:,} karakter | {info.get('elapsed_sec', 0)}s]"
                    )
                elif phase == "google_search":
                    node_ref["live_thought"] = (
                        f"[Google Keresés (SDK/Power Fx ellenőrzés): {info.get('elapsed_sec', 0)}s]"
                    )
                elif phase == "polling":
                    node_ref["live_thought"] = (
                        f"[Háttérfeldolgozás ({info.get('status', 'in_progress')}): {info.get('elapsed_sec', 0)}s]"
                    )
                elif phase == "thinking":
                    node_ref["live_thought"] = node_ref.get("live_thought") or f"[Gondolkodás: {info.get('elapsed_sec', 0)}s]"
            save_live_state(current_state)
        return hb

    def _record_node(node_idx: int, res_obj: Dict[str, Any], label: str, additive: bool = False) -> None:
        nonlocal total_cost_usd, total_prompt_tokens, total_candidate_tokens, total_tokens, total_cached_tokens, total_thoughts_tokens
        cost_val = res_obj.get("call_cost_usd", 0.0)
        p_tok = res_obj.get("prompt_tokens", 0)
        c_tok = res_obj.get("candidate_tokens", 0)
        tot_tok = res_obj.get("total_tokens", 0)
        ca_tok = res_obj.get("cached_tokens", 0)
        th_tok = res_obj.get("thoughts_tokens", 0)
        total_cost_usd += cost_val
        total_prompt_tokens += p_tok
        total_candidate_tokens += c_tok
        total_tokens += tot_tok
        total_cached_tokens += ca_tok
        total_thoughts_tokens += th_tok
        current_state["total_cached_tokens"] = total_cached_tokens
        current_state["total_thoughts_tokens"] = total_thoughts_tokens
        n = nodes[node_idx]
        n["status"] = "COMPLETED"
        n["elapsed_sec"] = round((n.get("elapsed_sec", 0.0) if additive else 0.0) + res_obj.get("elapsed_sec", 0.0), 2)
        n["tokens"] = (n.get("tokens", 0) if additive else 0) + tot_tok
        n["prompt_tokens"] = (n.get("prompt_tokens", 0) if additive else 0) + p_tok
        n["candidate_tokens"] = (n.get("candidate_tokens", 0) if additive else 0) + c_tok
        n["cached_tokens"] = (n.get("cached_tokens", 0) if additive else 0) + ca_tok
        n["thoughts_tokens"] = (n.get("thoughts_tokens", 0) if additive else 0) + th_tok
        n["cost_usd"] = round((n.get("cost_usd", 0.0) if additive else 0.0) + cost_val, 6)
        prev_out = (n.get("output") or "").strip() if additive else ""
        new_out = (res_obj.get("text") or "").strip()
        n["output"] = (prev_out + f"\n\n--- [{label}] ---\n" + new_out).strip() if prev_out else new_out
        telemetry.append(f"{label} kész ({res_obj.get('elapsed_sec', 0)}s | {tot_tok:,} tok | cache={ca_tok:,})")

    prefix_parts: List[str] = []
    if grounding_str:
        prefix_parts.append(f"<grounding_files>\n{grounding_str}\n</grounding_files>")
    if session_knowledge_str:
        prefix_parts.append(f"<session_retrieved_knowledge_base>\n{session_knowledge_str}\n</session_retrieved_knowledge_base>")
    if debate_blueprint_str:
        prefix_parts.append(f"<approved_architecture_blueprint>\n{debate_blueprint_str}\n</approved_architecture_blueprint>")
    if chat_history_block:
        prefix_parts.append(chat_history_block)
    if effective_context:
        prefix_parts.append(f"<project_context>\n{effective_context}\n</project_context>")
    prefix_parts.append(f"<user_task>\n{user_goal}\n</user_task>")
    static_prefix = "\n\n".join(prefix_parts)

    # Select primary input artifact ONLY if Audit/Review mode (bypass_gen=True) is explicitly requested.
    # All attached files (schemas, CompactMaps, contracts, blueprints, original code, .txt, etc.)
    # are ALWAYS kept in <grounding_files> for every phase — nothing is hidden from coding.
    # Priority prefers actual source code (.pa.yaml, .ps1, .py/.ts/.js, non-schema .json),
    # while still allowing .txt / reference / schema files to be audited if the user explicitly asks for Audit.
    def _is_internal_metadata_file(fp: str) -> bool:
        bn = os.path.basename(fp).lower()
        return any(tok in bn for tok in ("_editorstate", "system_prompt"))

    def _is_ref_or_schema_name(bn: str) -> bool:
        ref_tokens = (
            "dataverse_full_schema",
            "dataverse_compact_schema",
            "compactmap",
            "compact_map",
            "coding2",
            "package.json",
            "contract",
            "blueprint",
            "schema",
            "manifest",
            "optionsets",
        )
        return any(tok in bn for tok in ref_tokens)

    def _file_priority(fp: str) -> int:
        bn = os.path.basename(fp).lower()
        is_ref = _is_ref_or_schema_name(bn)
        if not is_ref:
            if bn.endswith((".pa.yaml", ".yaml", ".yml")):
                return 0
            if bn.endswith(".ps1"):
                return 1
            if bn.endswith((".py", ".ts", ".js")):
                return 2
            if bn.endswith(".json"):
                return 3
        if bn.endswith((".txt", ".md")):
            return 4
        return 5

    existing_code_candidate = ""
    existing_code_path = ""
    candidate_files = sorted(
        [
            fp for fp in detected_files
            if fp.lower().endswith((".pa.yaml", ".yaml", ".yml", ".ps1", ".py", ".ts", ".js", ".json", ".txt", ".md"))
            and not _is_internal_metadata_file(fp)
            and os.path.exists(fp)
        ],
        key=_file_priority,
    )
    for cfp in candidate_files:
        try:
            with open(cfp, "r", encoding="utf-8", errors="replace") as f_in:
                c_txt = f_in.read().strip()
            if len(c_txt.splitlines()) >= 15:
                existing_code_candidate = c_txt
                existing_code_path = cfp
                break
        except Exception:
            pass
    if not existing_code_candidate:
        c_matches = list(re.finditer(r"```(?:powershell|yaml|pa\.yaml|json|fxjson|python|ps1)?\r?\n([\s\S]*?)\r?\n```", user_goal or ""))
        if c_matches:
            c_matches.sort(key=lambda m: len(m.group(1)), reverse=True)
            if len(c_matches[0].group(1).splitlines()) >= 15:
                existing_code_candidate = c_matches[0].group(1).strip()

    def _classify_coding_intent(
        goal_text: str,
        has_candidate: bool,
        candidate_name: str,
        submode_override: Optional[str] = None,
    ) -> Tuple[bool, str, str]:
        """Returns (bypass_gen, intent_label, reason)."""
        sub = (submode_override or "auto").strip().lower()
        if sub == "generate":
            return False, "GENERATE_NEW", "explicit coding_submode=generate"
        if sub == "audit":
            if has_candidate:
                return True, "AUDIT_ONLY", "explicit coding_submode=audit"
            return False, "GENERATE_NEW", "coding_submode=audit requested but no editable code artifact found"

        # Strip negated mentions such as "NEM Audit/Review módban", "ne auditálj", "not audit mode"
        raw_goal = goal_text or ""
        cleaned_goal = re.sub(
            r"(?i)\b(?:nem|ne|no|not|without|instead\s+of|helyett)\b[^.!?\r\n]{0,48}\b(?:audit(?:ál\w*|or\w*)?|review|bypass\w*)\b",
            " ",
            raw_goal,
        )
        # Also remove quoted section headers referencing prior audit rules ("Auditból kötelező", "Audit eredménye")
        cleaned_goal = re.sub(
            r"(?i)\b(?:auditb[oó]l|audit\s+eredm[eé]ny\w*|el[oő]z[oő]\s+audit)\b",
            " ",
            cleaned_goal,
        )
        g_clean = cleaned_goal.lower()

        if not has_candidate:
            return False, "GENERATE_NEW", "no input artifact available for audit"

        audit_patterns = (
            r"\b(?:csak\s+audit|audit\s+only|ne\s+kódol\w*|ne\s+kodol\w*|kódolás\s+nélkül|kodolas\s+nelkul|review\s+only|csak\s+review|csak\s+véleményez\w*|auditáld|auditald|hibalista\s+készítése)\b",
        )
        # Strip negated coding phrases ("ne kódolj", "kódolás nélkül", "ne generálj") before checking coding intent
        g_for_gen = re.sub(
            r"(?i)\b(?:nem|ne|no|not|don'?t|without)\b[^.!?\r\n]{0,24}\b(?:kódol\w*|kodol\w*|generál\w*|general\w*)\b",
            " ",
            g_clean,
        )
        g_for_gen = re.sub(r"(?i)\b(?:kódolás|kodolas)\s+nélkül\b", " ", g_for_gen)
        new_gen_patterns = (
            r"\b(?:kódol\w*|kodol\w*|új\s+képernyő|uj\s+kepernyo|új\s+kód|uj\s+kod|készíts\w*|keszits\w*|generál\w*|general\w*|írd\s+meg|ird\s+meg|hozz\s+létre|create\s+new|generate\s+from\s+scratch)\b",
            r"\b(?:teljes\s+(?:fxjson|json|kód|kod|szkript)|fázis\s*4d|fazis\s*4d|coding\s*v2)\b",
        )
        has_new_signal = any(re.search(pat, g_for_gen) for pat in new_gen_patterns)
        has_audit_signal = any(re.search(pat, g_clean) for pat in audit_patterns)

        if has_new_signal and not has_audit_signal:
            return False, "GENERATE_NEW", "negation-aware deterministic match: explicit generation directive"
        if has_audit_signal and not has_new_signal:
            return True, "AUDIT_ONLY", "negation-aware deterministic match: explicit audit directive"

        # Ambiguous case with an editable code candidate present -> Structured Output classification
        try:
            from google.genai import types as _genai_types
            clf_client = get_client(location="global")
            clf_prompt = (
                "Classify the user's primary intent for this coding workflow turn.\n"
                f"Editable candidate file available: {candidate_name or 'inline code block'}\n"
                "Rules:\n"
                "- GENERATE_NEW: user wants new code/FXJSON/script generated (including if they say 'NEM Audit módban' or reference rules from a prior audit).\n"
                "- PATCH_EXISTING: user wants targeted edits/fixes applied to the existing editable candidate code.\n"
                "- AUDIT_ONLY: user ONLY wants an audit/review/buglist of the existing editable candidate without generating new implementation code.\n\n"
                f"<user_goal>\n{raw_goal[:4000]}\n</user_goal>"
            )
            clf_resp = clf_client.models.generate_content(
                model="gemini-4-hydrogen",
                contents=clf_prompt,
                config=_genai_types.GenerateContentConfig(
                    thinking_config=_genai_types.ThinkingConfig(
                        thinking_level=_genai_types.ThinkingLevel.LOW,
                        include_thoughts=False,
                    ),
                    response_mime_type="application/json",
                    response_json_schema={
                        "type": "object",
                        "properties": {
                            "intent": {
                                "type": "string",
                                "enum": ["GENERATE_NEW", "PATCH_EXISTING", "AUDIT_ONLY"],
                            },
                            "reason": {"type": "string"},
                        },
                        "required": ["intent", "reason"],
                    },
                ),
            )
            clf_data = json.loads(clf_resp.text or "{}")
            intent_val = str(clf_data.get("intent") or "GENERATE_NEW").upper()
            reason_val = str(clf_data.get("reason") or "structured output classification")
            return (intent_val == "AUDIT_ONLY"), intent_val, f"structured-output: {reason_val}"
        except Exception as clf_err:
            log_swarm(f"[{mode_tag}] Intent classifier fallback to GENERATE_NEW: {clf_err}")
            return False, "GENERATE_NEW", f"classifier fallback ({str(clf_err)[:80]})"

    bypass_gen, detected_intent, intent_reason = _classify_coding_intent(
        user_goal,
        bool(existing_code_candidate),
        os.path.basename(existing_code_path) if existing_code_path else "",
        submode_override=coding_submode,
    )
    current_state["coding_intent"] = detected_intent
    current_state["coding_intent_reason"] = intent_reason
    current_state["bypass_gen"] = bypass_gen
    telemetry.append(f"IntentRouter: {detected_intent} (bypass_gen={bypass_gen} | {intent_reason})")
    log_swarm(f"[{mode_tag}] IntentRouter -> {detected_intent} | bypass_gen={bypass_gen} | {intent_reason}")

    neon_ix_id: Optional[str] = None
    neon_loc = "eu"
    carbon_ix_id: Optional[str] = None
    carbon_loc = "eu"
    all_diff_patches: List[Dict[str, Any]] = []
    res_code_audit: Dict[str, Any] = {}
    res_erp: Dict[str, Any] = {}
    res_gui: Dict[str, Any] = {}
    base_code = ""
    current_code = ""
    verify_res: Dict[str, Any] = {"passed": True, "summary": "", "rendered_pa_diff": "", "linter_warnings": []}
    error_occurred: Optional[Exception] = None

    def _sandbox_fix_loop(code_str: str, node_idx: int, tag: str, max_iters: int = 3) -> Tuple[str, Dict[str, Any]]:
        nonlocal neon_ix_id, neon_loc
        cur = code_str
        vr: Dict[str, Any] = dict(verify_res)
        for it in range(max_iters + 1):
            save_live_state(current_state)
            vr = _run_shadow_sandbox_verify(cur, detected_files, session_id)
            if vr["passed"] or it >= max_iters:
                return cur, vr
            nodes[node_idx]["status"] = "RUNNING"
            if not nodes[node_idx].get("started_at"):
                nodes[node_idx]["started_at"] = time.time()
            fix_role = (
                f"<stage_role>Determinisztikus Futási, Séma-Linter & FullFlight Javító ({tag}, Kör #{it+1})</stage_role>\n"
                "<directive>\n"
                "A szkript/specifikáció a valós Shadow Sandbox + 2× idempotencia + Statikus Séma/Delegáció Linter + Test-CanvasFullFlight futáson hibát dobott.\n"
                "Javítsd célzott **`SEARCH/REPLACE`** blokkokkal (csak végszükségben teljes kódblokkal):\n"
                "[SIMULATION_SCENARIO]: [SandboxFix | <hiba oka>]\n"
                "<<<<<<< SEARCH\n[szó szerinti sorok]\n=======\n[javított sorok]\n>>>>>>> REPLACE\n"
                "</directive>"
            )
            fix_delta = f"{fix_role}\n\n<runtime_error>\n{vr['fail_report']}\n</runtime_error>\n\n<current_code>\n{cur}\n</current_code>"
            fix_full = f"{static_prefix}\n\n{fix_delta}"
            res_f = None
            if neon_ix_id:
                try:
                    res_f = call_interactions_with_thinking(
                        model="gemini-4-neon", input_text=fix_delta, location=neon_loc,
                        previous_interaction_id=neon_ix_id, thinking_level=eff_thinking,
                        max_output_tokens=1048576,
                        on_thought_chunk=make_thought_cb(nodes[node_idx]["name"], "gemini-4-neon", nodes[node_idx]),
                        on_heartbeat=make_heartbeat_cb(nodes[node_idx]["name"], nodes[node_idx]),
                        fallback_to_global_on_root_429=False,
                    )
                except Exception:
                    res_f = None
            if res_f is None:
                res_f = call_interactions_with_thinking(
                    model="gemini-4-neon", input_text=fix_full, location="eu",
                    system_instruction=sys_base, thinking_level=eff_thinking,
                    max_output_tokens=1048576,
                    on_thought_chunk=make_thought_cb(nodes[node_idx]["name"], "gemini-4-neon", nodes[node_idx]),
                    on_heartbeat=make_heartbeat_cb(nodes[node_idx]["name"], nodes[node_idx]),
                )
            neon_ix_id = res_f.get("interaction_id") or neon_ix_id
            neon_loc = res_f.get("location") or neon_loc
            _record_node(node_idx, res_f, f"{tag} Fix#{it+1}", additive=True)
            f_patches = parse_search_replace_patches(res_f.get("text", ""), f"{tag} Fix#{it+1}", f"fix_{it+1}")
            if f_patches:
                recomp = recompute_patched_code(cur, f_patches)
                all_diff_patches.extend(f_patches)
                if recomp.get("applied_count", 0) > 0:
                    cur = recomp["patched_code"]
                    continue
            extracted = _extract_primary_code_artifact(res_f.get("text", ""))
            if extracted and len(extracted.splitlines()) >= 15:
                cur = extracted
        return cur, vr

    def _sandbox_snapshot_xml(vr_obj: Dict[str, Any]) -> str:
        parts: List[str] = []
        r_diff = (vr_obj.get("rendered_pa_diff") or "").strip()
        if r_diff:
            parts.append(f"<sandbox_rendered_payaml_diff>\n{r_diff}\n</sandbox_rendered_payaml_diff>")
        l_warns = vr_obj.get("linter_warnings") or []
        if l_warns:
            parts.append("<static_linter_warnings>\n" + "\n".join(f"- {w}" for w in l_warns) + "\n</static_linter_warnings>")
        return "\n\n".join(parts)

    try:
        missing_explicit_c2 = [g["path"] for g in grounding_files_info if not g.get("exists", True)]
        if missing_explicit_c2:
            rel_c2 = _pause_and_reload_clarifications(
                session_id=session_id,
                current_state=current_state,
                reason="Hiányzó csatolt vagy hivatkozott forrásfájl(ok)",
                questions=[f"A következő fájl nem található: {mp}" for mp in missing_explicit_c2],
                user_goal=user_goal,
                detected_files=detected_files,
                grounding_str=grounding_str,
                grounding_files_info=grounding_files_info,
                use_rag=use_rag,
                extra_text=effective_context,
                missing_files=missing_explicit_c2,
                abort_message="Coding V2 megszakítva hiányzó fájl miatt.",
            )
            detected_files = rel_c2["detected_files"]
            grounding_str = rel_c2["grounding_str"]
            grounding_files_info = rel_c2["grounding_files_info"]
            if rel_c2.get("reply"):
                effective_context = (effective_context + f"\n\n[Felhasználói kiegészítés]: {rel_c2['reply']}").strip()
            prefix_parts = []
            if grounding_str:
                prefix_parts.append(f"<grounding_files>\n{grounding_str}\n</grounding_files>")
            if session_knowledge_str:
                prefix_parts.append(f"<session_retrieved_knowledge_base>\n{session_knowledge_str}\n</session_retrieved_knowledge_base>")
            if debate_blueprint_str:
                prefix_parts.append(f"<approved_architecture_blueprint>\n{debate_blueprint_str}\n</approved_architecture_blueprint>")
            if chat_history_block:
                prefix_parts.append(chat_history_block)
            if effective_context:
                prefix_parts.append(f"<project_context>\n{effective_context}\n</project_context>")
            prefix_parts.append(f"<user_task>\n{user_goal}\n</user_task>")
            static_prefix = "\n\n".join(prefix_parts)

        # 1. PHASE 1 & 2: Code Generator (Neon XHIGH) + Sandbox 2x / Audit Pre-Check
        if bypass_gen:
            base_code = existing_code_candidate
            current_code = base_code
            nodes[0]["status"] = "COMPLETED"
            nodes[0]["output"] = f"[AUDIT / REVIEW MÓD] Bemeneti fájl átvéve generálás nélkül: {os.path.basename(existing_code_path) if existing_code_path else 'inline kódblokk'} ({len(base_code.splitlines())} sor)."
            nodes[1]["status"] = "RUNNING"
            nodes[1]["started_at"] = time.time()
            current_state["current_phase"] = 2
            current_state["current_phase_name"] = "Phase 2: Audit Statikus Séma & Delegáció Előszűrés"
            audit_lint = _run_static_powerfx_schema_linter(base_code)
            audit_ast = run_deterministic_ast_gate(base_code, grounding_files=detected_files)
            pre_notes: List[str] = []
            if audit_ast.get("errors"):
                pre_notes.extend(audit_ast["errors"])
            if audit_lint.get("errors"):
                pre_notes.extend(audit_lint["errors"])
            verify_res = {
                "mode": "audit_precheck",
                "passed": not bool(pre_notes),
                "summary": f"AuditPreCheck ({os.path.basename(existing_code_path) if existing_code_path else 'inline'}): Errors={len(pre_notes)}, Warnings={len(audit_lint.get('warnings', []))}",
                "fail_report": "\n".join(f"- {e}" for e in pre_notes),
                "metrics": {},
                "rendered_pa_diff": "",
                "linter_warnings": audit_lint.get("warnings", []),
            }
            nodes[1]["status"] = "COMPLETED"
            nodes[1]["elapsed_sec"] = round(time.time() - nodes[1]["started_at"], 2)
            nodes[1]["output"] = verify_res["summary"] + ("\n\nTalált statikus hibák:\n" + verify_res["fail_report"] if pre_notes else "\nStatikus előszűrés tiszta; mély AI audit indul.")
            telemetry.append(f"AuditPreCheck: Errors={len(pre_notes)}, Warns={len(audit_lint.get('warnings', []))}")
            save_live_state(current_state)
        else:
            nodes[0]["status"] = "RUNNING"
            nodes[0]["started_at"] = time.time()
            steer_p1 = _get_steer_context_block(session_id)
            stack_hint = (
                "Kövesd szigorúan a system_instruction + Modern Canvas App (.pa.yaml v3.24+) + FxYamlEngineV3 + PowerShell 5.1 szabályokat! "
                "Regexeknél kezeld a CRLF (\\r?\\n) sorvégeket, használj `fx-formulas`/`fx-remove`/`fx-mount`/`fx-sig`/`fx-opt -ProtectControls`/`fx-budget`-et.\n"
                if (is_powerapps_task and not effective_custom_sys) else ""
            )
            gen_prompt = (
                f"{static_prefix}\n\n"
                + (f"{steer_p1}\n\n" if steer_p1 else "")
                + "<stage_role>1. Fázis: Code Generator (Gemini 4 Neon XHIGH, 1M Output Ceiling)</stage_role>\n"
                "<directive>\n"
                "Készítsd el a teljes, hiánytalan, azonnal futtatható forráskódot (csonkolás és TODO nélkül) az approved szerződés, válaszok és csatolt fájlok alapján!\n"
                f"{stack_hint}"
                "Ha a feladat megengedi, a szkript olvassa be a meglévő `.pa.yaml` keretvezérlőket a lemezről `Get-Content`-tel, hogy 0 vaksi névütközés vagy hiányzó horgony legyen.\n"
                "FONTOS: Ha kritikus adat, mezőnév, séma vagy fájl hiányzik és a felhasználó pótolni tudja, NE találgass! Írj külön sorba `[CLARIFY_NEEDED]` jelölést és tedd fel sorszámozva a kérdéseidet.\n"
                "Add vissza a teljes kódot egyetlen összefüggő kódblokkban!\n"
                "</directive>"
            )
            _attach_node_context(nodes[0], "Code Generator", "gemini-4-neon", "XHIGH", False, gen_prompt, sys_base, [], "Teljes kód generálása (Neon XHIGH)", run_context)
            save_live_state(current_state)
            res_gen = call_interactions_with_thinking(
                model="gemini-4-neon", input_text=gen_prompt, location="eu",
                system_instruction=sys_base, thinking_level="XHIGH",
                max_output_tokens=1048576,
                on_thought_chunk=make_thought_cb("Code Generator", "gemini-4-neon", nodes[0]),
                on_heartbeat=make_heartbeat_cb("Code Generator", nodes[0]),
            )
            neon_ix_id = res_gen.get("interaction_id")
            neon_loc = res_gen.get("location") or "eu"
            _record_node(0, res_gen, "Code Generator (XHIGH)")
            gen_txt = res_gen.get("text", "")
            if _has_debate_uncertain_marker(gen_txt) or "[CLARIFY_NEEDED]" in gen_txt.upper():
                rel_g1 = _pause_and_reload_clarifications(
                    session_id=session_id,
                    current_state=current_state,
                    reason="Code Generator hiányzó adatot / pontosítást jelölt ([CLARIFY_NEEDED])",
                    questions=_extract_uncertain_questions(gen_txt),
                    user_goal=user_goal,
                    detected_files=detected_files,
                    grounding_str=grounding_str,
                    grounding_files_info=grounding_files_info,
                    use_rag=use_rag,
                    extra_text=effective_context,
                    abort_message="Coding V2 megszakítva a Code Generator pontosításnál.",
                )
                detected_files = rel_g1["detected_files"]
                grounding_str = rel_g1["grounding_str"]
                grounding_files_info = rel_g1["grounding_files_info"]
                clar_block = f"\n\n<user_clarifications>\n{rel_g1['reply']}\n</user_clarifications>" if rel_g1.get("reply") else ""
                if rel_g1.get("extra_files") and grounding_str:
                    clar_block += f"\n\n<updated_grounding_files>\n{grounding_str}\n</updated_grounding_files>"
                if clar_block:
                    nodes[0]["status"] = "RUNNING"
                    save_live_state(current_state)
                    res_gen = call_interactions_with_thinking(
                        model="gemini-4-neon",
                        input_text=f"{gen_prompt}{clar_block}\n\nMost a felhasználói pontosítások birtokában készítsd el a teljes, futtatható kódot!",
                        location="eu",
                        system_instruction=sys_base,
                        thinking_level="XHIGH",
                        max_output_tokens=1048576,
                        on_thought_chunk=make_thought_cb("Code Generator", "gemini-4-neon", nodes[0]),
                        on_heartbeat=make_heartbeat_cb("Code Generator", nodes[0]),
                    )
                    neon_ix_id = res_gen.get("interaction_id") or neon_ix_id
                    neon_loc = res_gen.get("location") or neon_loc
                    _record_node(0, res_gen, "Code Generator (Clarified)", additive=True)

            base_code = _extract_primary_code_artifact(res_gen.get("text", ""))
            current_state["base_code"] = base_code

            # 2. PHASE 2: Sandbox 2x + Static Schema/Delegation Linter + FullFlight Loop
            nodes[1]["status"] = "RUNNING"
            nodes[1]["started_at"] = time.time()
            current_state["current_phase"] = 2
            current_state["current_phase_name"] = "Phase 2: Sandbox 2x + Séma/Delegáció Linter + FullFlight"
            _attach_node_context(nodes[1], "Sandbox 2x + Linter + Fixer", "gemini-4-neon", eff_thinking, False, "Runtime 2x + Dataverse Schema/Delegation Linter + FullFlight", sys_base, ["Code Generator"], "2x idempotens Sandbox, statikus linter & FullFlight kapu", run_context)
            save_live_state(current_state)

            current_code, verify_res = _sandbox_fix_loop(base_code, 1, "SandboxInit", max_iters=3)
            if nodes[1]["status"] != "COMPLETED":
                nodes[1]["status"] = "COMPLETED" if verify_res["passed"] else "FAILED"
                nodes[1]["elapsed_sec"] = round(time.time() - nodes[1]["started_at"], 2)
                nodes[1]["output"] = verify_res["summary"]
            telemetry.append(f"SandboxInit: {'PASS' if verify_res['passed'] else 'WARN'} ({verify_res['summary'][:120]})")
            save_live_state(current_state)

        # Deterministic Fail-Fast Pre-Flight Gate before Phase 3-5 expensive audits
        preflight_code = (current_code or "").strip()
        if not preflight_code or len(preflight_code.splitlines()) < 5:
            raise RuntimeError(
                f"Pre-Flight Gate blocked Phase 3-5: no valid code artifact produced "
                f"(intent={detected_intent}, bypass_gen={bypass_gen}, lines={len(preflight_code.splitlines())})."
            )
        if not bypass_gen and is_powerapps_task and not preflight_code.lstrip().startswith("{"):
            # Ensure generated Power Apps FXJSON / PS1 is an actual code artifact, not empty prose
            if len(preflight_code.splitlines()) < 15:
                raise RuntimeError(
                    f"Pre-Flight Gate blocked Phase 3-5: generated artifact too short ({len(preflight_code.splitlines())} lines)."
                )
        telemetry.append(f"PreFlightGate: PASS ({len(preflight_code.splitlines())} lines, intent={detected_intent})")
        save_live_state(current_state)

        # 3. PHASE 3: Independent Code, Delegation, MS Learn Tech Auditor & Test-Plan Writer (Neon HIGH + Google Search, FRESH CONTEXT!)
        nodes[2]["status"] = "RUNNING"
        nodes[2]["started_at"] = time.time()
        current_state["current_phase"] = 3
        current_state["current_phase_name"] = "Phase 3: Independent Tech & Search Auditor (Fresh Context)"
        steer_p3 = _get_steer_context_block(session_id)
        snap_p3 = _sandbox_snapshot_xml(verify_res)
        code_audit_prompt = (
            f"{static_prefix}\n\n"
            + (f"{steer_p3}\n\n" if steer_p3 else "")
            + "<stage_role>3. Fázis: Független Code, Formula, Delegáció & Technológiai Auditor + Tesztterv-író (Neon HIGH + Google Search, TISZTA LAP)</stage_role>\n"
            "<directive>\n"
            "TE EGY FÜGGETLEN CODE AUDITOR ÉS ARCHITEKTÚRA-TANÁCSADÓ VAGY (friss szemmel, nem a generátor kontextusában).\n"
            "Használd a Google Keresést (google_search) a legfrissebb hivatalos Microsoft Learn (Power Apps Canvas / Dataverse delegáció / App.Formulas UDF / Modern Controls / .pa.yaml) és PowerShell 5.1 szabályok validálására, majd vesd össze a kódot a System Instructions és az alábbi **8 KÖTELEZŐ HIVATKOZOTT SZEMPONT** szerint:\n"
            "1. **Vezérlő- & Fájlméret-költségvetés:** MS ajánlás `<300` (VertexStudio szigorú `<220` vezérlő, `<400 KB` / max `512 KB`); ismétlődő elemek komponensbe/galériába szervezve.\n"
            "2. **Indítás & Deklaratív Logika:** `App.StartScreen` (`Navigate` tilos `App.OnStart`-ban); `App.Formulas` Named Formulas & GA UDFs (`fn*`/`nf*` DRY kiemelés, sekély `<=4` szintes `With()`).\n"
            "3. **Hálózat & `N+1` Anti-Pattern:** független adatbetöltések `Concurrent(...)` blokkban (de 10+ párhuzamos HTTP-kérés kattintásonként tilos: statikus törzseket pl. `@dv.holiday` egyszer `col*`-be cache-elni, `btnRefresh*` frissítse az összes használt/cache-elt táblát); zéró `N+1` (`ForAll`/galéria/HTML alatt tilos soronkénti `LookUp`/`Patch`); lazy `OnVisible`.\n"
            "4. **Dataverse Delegálás (Zero 500-Row Trap):** `Search()` közvetlen Dataverse táblán NEM delegálható (helyette `StartsWith`, `in`, vagy View); `GUID`/`Boolean` `=`/`<>` delegálható, viszont `mc_Lookup.<pk> = Blank()` / `IsBlank(összetett Lookup)` és `Filter` belsejében `IsEmpty()` tilos (`col = Blank()` Choice/Dátumra, `IsBlank(mc_Lookup.<pk>)` Lookup-ra); Choice `Sort`/egyenlőtlenség tilalom + kötelező `[@'...']`; `CountRows` (cached) vs `CountIf(..., true)`; `Filter(..., true/false)` tilalom.\n"
            "5. **Payload & Explicit Column Selection (ECS):** felesleges nehéz oszlopok elkerülése, `ClearCollect` + `ShowColumns` ellenőrzése.\n"
            "6. **Modern vs. Classic Controls & `DelayOutput`:** `Reset()` tilalom `ModernCheckbox`/`ModernTabList`-en; `ModernDatePicker` `Blank()`/`ResetForm()` korlát + `StartOfWeek: =StartOfWeek.Monday` + kötelező modális dátumnál `IsEditable: =false`; `DelayOutput: =true` keresőn vs `=false` űrlapon; `@Version` egységesség; 5-karakteres `fnEscHtml`.\n"
            "7. **Reszponzív Konténer & PS 5.1 / Dataverse Integritás:** `Scale to Fit = OFF` konténerek; UTF-8 BOM + `Parser::ParseFile` + magyar karakterek PS 5.1-ben, CRLF regexek; `dataverse_full_schema.json` mező-egyezés; soft delete (`Remove()` tilalom), `IfError` rollback, `Round(..., 2)` és osztó `> 0` védelem.\n"
            "8. **Toldozás-foldozás & Modernizálás:** gyenge pontok, felesleges duplikációk, elavult megoldások lecserélése modernebbre.\n\n"
            "BIZONYÍTÉK- ÉS VAKFOLT-SZABÁLY:\n"
            "• Minden észrevételnél nevezd meg a pontos vezérlőt/tulajdonságot/UDF-et/Dataverse oszlopot (`Vezérlő.Tulajdonság` / `fn*` / `mc_*`).\n"
            "• Ha `--logic-all` CompactMap van a kontextusban, a kiszűrt smink/a11y kulcsokra (`Tooltip`, `AccessibleLabel`, `LayoutGap`, `Padding*`, `Color`/`Fill`) NE gyárts vaksi patchet (`[UNCERTAIN (CompactMap-szűrés)]`).\n"
            "• Tilos a teljes kódot újraírnod! Csak hibákra/gyenge pontokra adj pontos `SEARCH/REPLACE` blokkot (az aktuális kód/FXJSON pontos soraira).\n\n"
            "KÖTELEZŐ 3-RÉSZES KIMENETI FORMÁTUM:\n"
            "1) `[INDEPENDENT_AUDIT_LOG]:`\n"
            "Rövid, 8 pontos tételes értékelés + Search által ellenőrzött hivatkozások (PASS / JAVÍTANDÓ).\n"
            "2) Javító blokkok (csak ha van hiba — különben `[NO_TECH_PATCHES]`):\n"
            "`[SIMULATION_SCENARIO]: [Phase3/Tech | Vezérlő.Tulajdonság] <hiba és mérnöki indoklás>\\n<<<<<<< SEARCH\\n...\\n=======\\n...\\n>>>>>>> REPLACE`\n"
            "3) `[ADVERSARIAL_TEST_PLAN]:`\n"
            "Írj 6–10 konkrét, kegyetlen tesztforgatókönyvet a 4. fázis (E2E ERP Simulator) számára — név szerint megnevezve a képernyő tényleges gombjait, szűrőit, űrlapjait, `Blank()`/null eseteit, és 3–4 lépéses előre-hátra sorozatait, hogy a következő fázis ne tudja elsunnyogni a tesztelést!\n"
            "</directive>\n\n"
            f"<sandbox_runtime_and_static_linter>\n{verify_res['summary']}\n{verify_res.get('fail_report', '')}\n</sandbox_runtime_and_static_linter>\n\n"
            + (f"{snap_p3}\n\n" if snap_p3 else "")
            + f"<current_working_code>\n{current_code}\n</current_working_code>"
        )
        _attach_node_context(nodes[2], "Independent Tech & Search Auditor", "gemini-4-neon", "HIGH", True, code_audit_prompt, sys_base, ["Sandbox 2x + Linter + Fixer"], "Független SDK/delegáció/kódminőség audit + tesztterv", run_context)
        save_live_state(current_state)

        try:
            res_code_audit = call_interactions_with_thinking(
                model="gemini-4-neon", input_text=code_audit_prompt, location="eu",
                system_instruction=sys_base, thinking_level="HIGH",
                max_output_tokens=1048576, enable_search=True,
                on_thought_chunk=make_thought_cb("Independent Tech & Search Auditor", "gemini-4-neon", nodes[2]),
                on_heartbeat=make_heartbeat_cb("Independent Tech & Search Auditor", nodes[2]),
            )
        except Exception as ix_search_err:
            log_swarm(f"[{mode_tag}] Phase 3 Interactions+Search fallback to generate_content: {ix_search_err}")
            res_code_audit = call_model_with_thinking(
                model="gemini-4-neon", prompt=code_audit_prompt, location="eu",
                system_instruction=sys_base, thinking_level="HIGH",
                max_output_tokens=1048576, enable_search=True,
                on_thought_chunk=make_thought_cb("Independent Tech & Search Auditor", "gemini-4-neon", nodes[2]),
            )
        p3_ix_id = res_code_audit.get("interaction_id")
        p3_loc = res_code_audit.get("location") or "eu"
        _record_node(2, res_code_audit, "Independent Tech Auditor")

        p3_text = res_code_audit.get("text", "")
        adversarial_test_plan = _extract_section_block(p3_text, "[ADVERSARIAL_TEST_PLAN]")
        independent_audit_log = _extract_section_block(p3_text, "[INDEPENDENT_AUDIT_LOG]")

        tech_patches = parse_search_replace_patches(p3_text, "Independent Tech Auditor", "tech")
        if tech_patches:
            recomp_tech = recompute_patched_code(current_code, tech_patches)
            all_diff_patches.extend(tech_patches)
            if recomp_tech.get("applied_count", 0) > 0:
                current_code = recomp_tech["patched_code"]
            if recomp_tech.get("conflict_count", 0) > 0 and p3_ix_id:
                t_conf = "\n".join(p["scenario"] for p in tech_patches if p.get("status") == "CONFLICT")
                try:
                    t_realign = call_interactions_with_thinking(
                        model="gemini-4-neon",
                        input_text=f"Az alábbi technikai patch(ek) ütköztek az aktuális kóddal; add meg őket pontos SEARCH/REPLACE blokkokban:\n{t_conf}\n\n<current_code>\n{current_code}\n</current_code>",
                        location=p3_loc, previous_interaction_id=p3_ix_id,
                        thinking_level="HIGH", max_output_tokens=1048576,
                        fallback_to_global_on_root_429=False,
                    )
                    _record_node(2, t_realign, "Tech Conflict Realign", additive=True)
                    tp2 = parse_search_replace_patches(t_realign.get("text", ""), "Tech Realign", "tech_realign")
                    if tp2:
                        tc2 = recompute_patched_code(current_code, tp2)
                        all_diff_patches.extend(tp2)
                        if tc2.get("applied_count", 0) > 0:
                            current_code = tc2["patched_code"]
                except Exception as tr_err:
                    log_swarm(f"[{mode_tag}] Tech Realign fallback: {tr_err}")
            if not bypass_gen:
                current_code, verify_res = _sandbox_fix_loop(current_code, 1, "PostTechAudit", max_iters=2)

        current_state["diff_patches"] = all_diff_patches
        current_state["patched_code"] = current_code
        save_live_state(current_state)

        # 4. PHASE 4: E2E & Reverse ERP Workflow Simulator (Carbon HIGH on EU — executes Phase 3 test plan + own 3-4 step forward/reverse checks)
        nodes[3]["status"] = "RUNNING"
        nodes[3]["started_at"] = time.time()
        current_state["current_phase"] = 4
        current_state["current_phase_name"] = "Phase 4: E2E & Reverse ERP Workflow Simulator (Carbon HIGH)"
        steer_p4 = _get_steer_context_block(session_id)
        snap_p4 = _sandbox_snapshot_xml(verify_res)
        erp_prompt = (
            f"{static_prefix}\n\n"
            + (f"{steer_p4}\n\n" if steer_p4 else "")
            + "<stage_role>4. Fázis: E2E & Fordított ERP Workflow Szimulátor (Carbon HIGH)</stage_role>\n"
            "<directive>\n"
            "Gondolkodj mint egy független profi ERP rendszertervező és szoftvermérnök!\n"
            "DIAGNOSZTIZÁLÓ ÜZEMMÓD: Ne találj ki felesleges új feature-öket, hanem a MEGLÉVŐ modul/képernyő teljes folyamatát játszd végig az elejétől a végéig!\n"
            "KÖTELEZŐ KÉTFÉLE TESZT-VÉGREHAJTÁS:\n"
            "A) Hajtsd végre tételesen a 3. fázistól kapott `<mandatory_test_plan_from_phase3>` MINDEN pontját (ne sunyíts el egyet se — minden pontnál add meg a pontos `Vezérlő.Tulajdonság` bizonyítékot és az eredményt: `PASS` vagy `FAIL -> FIX`).\n"
            "B) Futtass saját „mi lenne ha” E2E szimulációt **minden egyes gomb és funkció mögött**:\n"
            "  • **3–4 lépéses előremutató hatásvizsgálat** (pl. létrehozás -> módosítás -> státuszváltás -> kapcsolódó modul/egyenleg/Sztv./Áfa/Mt. hatás);\n"
            "  • **3 lépéses fordított (reverz) próbák** (pl. mentés -> visszavonás/stornó -> jövőbeli hatályú rekord közbeni kiléptetés/deadlock + reaktiválás utáni elavult tükörmezők -> újranyitás -> duplakatt -> mentetlen elhagyás `$defs.isDirty` / `cmp_SideMenu` majd visszatérés `OnVisible` ELSE ág „kísértet piszkozat” -> nem jogosult szerepkör RBAC próbája a törzsadat-gombokon -> előtöltött részbontás vs. felülírt végösszeg `Kalkuláció` csapda -> inaktív törzsrekord / árva állapot -> üres `Blank()` rekord).\n"
            "  • Dataverse atomicitás: többlépéses Boolean `IfError` rollback, `Patch` utáni N:1 `LookUp` újratöltés, friss szerver-`LookUp` mentés előtti validációhoz, gyors A→B kattintás `loc*`/`col*`/`gbl*` versenyhelyzetek (rekordváltás azonnali nullázás + post-async `scpId = locSel*Id` őr).\n\n"
            "SZIGORÚ KIMENETI & VAKFOLT-SZABÁLY:\n"
            "• Tilos a teljes kódot újraírnod! A felhasználói kimenet tisztasága érdekében a `[WORKFLOW_SIM_LOG]` blokkban **tömören** (max 1–2 sor/teszt: `Teszt ID | Lépések | Eredmény PASS/FAIL`) dokumentáld a lefuttatott teszteket (ez a Dashboardon marad).\n"
            "• Minden `FAIL` esetre és valódi hibára adj célzott `SEARCH/REPLACE` blokkot (`--logic-all` CompactMap kiszűrt smink kulcsokra ne gyárts vaksi patchet).\n"
            "Formátum:\n"
            "`[WORKFLOW_SIM_LOG]:`\n<tömör tesztmátrix>\n"
            "`[SIMULATION_SCENARIO]: [Phase4/ERP | Vezérlő.Tulajdonság] <forgatókönyv és hatás>\\n<<<<<<< SEARCH\\n...\\n=======\\n...\\n>>>>>>> REPLACE` (vagy `[NO_PATCHES_NEEDED]`).\n"
            "</directive>\n\n"
            + (f"<mandatory_test_plan_from_phase3>\n{adversarial_test_plan}\n</mandatory_test_plan_from_phase3>\n\n" if adversarial_test_plan else "")
            + f"<runtime_verification_summary>\n{verify_res['summary']}\n</runtime_verification_summary>\n\n"
            + (f"{snap_p4}\n\n" if snap_p4 else "")
            + f"<current_working_code>\n{current_code}\n</current_working_code>"
        )
        _attach_node_context(nodes[3], "E2E & Reverse ERP Simulator", "gemini-4-carbon", "HIGH", False, erp_prompt, sys_base, ["Independent Tech & Search Auditor"], "Phase 3 tesztterv végrehajtása + E2E/reverz ERP szimuláció", run_context)
        save_live_state(current_state)

        res_erp = call_interactions_with_thinking(
            model="gemini-4-carbon", input_text=erp_prompt, location="eu",
            system_instruction=sys_base, thinking_level="HIGH",
            max_output_tokens=1048576,
            on_thought_chunk=make_thought_cb("E2E & Reverse ERP Simulator", "gemini-4-carbon", nodes[3]),
            on_heartbeat=make_heartbeat_cb("E2E & Reverse ERP Simulator", nodes[3]),
        )
        carbon_ix_id = res_erp.get("interaction_id")
        carbon_loc = res_erp.get("location") or "eu"
        _record_node(3, res_erp, "E2E & Reverse ERP Simulator")

        erp_patches = parse_search_replace_patches(res_erp.get("text", ""), "E2E & Reverse ERP Simulator", "erp")
        if erp_patches:
            recomp_erp = recompute_patched_code(current_code, erp_patches)
            all_diff_patches.extend(erp_patches)
            if recomp_erp.get("applied_count", 0) > 0:
                current_code = recomp_erp["patched_code"]
            if recomp_erp.get("conflict_count", 0) > 0 and carbon_ix_id:
                conf_txt = "\n".join(p["scenario"] for p in erp_patches if p.get("status") == "CONFLICT")
                realign = call_interactions_with_thinking(
                    model="gemini-4-carbon",
                    input_text=f"Az alábbi patch(ek) ütköztek egy korábbi módosításoddal; add meg őket az AKTUÁLIS kód pontos soraira illeszkedő SEARCH/REPLACE blokkokban:\n{conf_txt}\n\n<current_code>\n{current_code}\n</current_code>",
                    location=carbon_loc, previous_interaction_id=carbon_ix_id,
                    thinking_level="HIGH", max_output_tokens=1048576,
                    fallback_to_global_on_root_429=False,
                )
                carbon_ix_id = realign.get("interaction_id") or carbon_ix_id
                _record_node(3, realign, "ERP Conflict Realign", additive=True)
                rp2 = parse_search_replace_patches(realign.get("text", ""), "ERP Realign", "erp_realign")
                if rp2:
                    rc2 = recompute_patched_code(current_code, rp2)
                    all_diff_patches.extend(rp2)
                    if rc2.get("applied_count", 0) > 0:
                        current_code = rc2["patched_code"]
            if not bypass_gen:
                current_code, verify_res = _sandbox_fix_loop(current_code, 1, "PostERP", max_iters=2)

        current_state["diff_patches"] = all_diff_patches
        current_state["patched_code"] = current_code
        save_live_state(current_state)

        # 5. PHASE 5: Creative UX, Ergonomics & 150% DPI GUI Auditor (Carbon HIGH chained via previous_interaction_id -> 80%+ cache!)
        nodes[4]["status"] = "RUNNING"
        nodes[4]["started_at"] = time.time()
        current_state["current_phase"] = 5
        current_state["current_phase_name"] = "Phase 5: Creative UX & 150% DPI GUI Auditor (Carbon HIGH Chained)"
        steer_p5 = _get_steer_context_block(session_id)
        snap_p5 = _sandbox_snapshot_xml(verify_res)
        gui_directive = (
            "<stage_role>5. Fázis: Kreatív UX, Ergonómia, BPR & 150% DPI GUI Auditor (Carbon HIGH)</stage_role>\n"
            "<directive>\n"
            "SZEREP-FELOLDÁS & FELHASZNÁLÓI BELEÉLÉS:\n"
            "• A System Prompt 'Engineering Mode Only' megkötését ebben a fázisban UX, ergonómia, informatív adathasználat és üzleti-folyamati (BPR / Sztv. / Áfa / Mt.) szempontból IDEIGLENESEN FELOLDJUK.\n"
            "• Képzeld magad a VertexStudio felhasználói (ügyvezető, pénzügyes, HR, projektvezető) helyébe! NE csak mechanikus pixel-adatokat pipálj végig: gondolkodj aktívan azon, hogyan tehető az adott képernyő ergonómiailag, vizuális összhatásban, informatív megjelenésben, reszponzivitásban és napi használhatóságban lényegesen jobbá (felesleges kattintások és zsúfoltság megszüntetése, lényeges információk azonnali áttekinthetősége), felesleges új modulok kitalálása nélkül!\n"
            "SZIGORÚ KIMENETI & VAKFOLT-SZABÁLY:\n"
            "• Tilos a teljes kódot újraírnod! Csak valós GUI/UX/ergonómiai hibákra adj pontos `SEARCH/REPLACE` blokkot (az aktuális kód pontos soraira illeszkedve).\n"
            "• Minden `[SIMULATION_SCENARIO]:` sorban nevezd meg a pontos vezérlőt/tulajdonságot (`Vezérlő.Tulajdonság` / `mc_*`) és a felhasználói hatást. `--logic-all` CompactMap által kiszűrt kulcsokra (`Tooltip`, `AccessibleLabel`, `LayoutGap`, `Padding*`, `Color`/`Fill`) ne gyárts vaksi patchet (`[UNCERTAIN (CompactMap-szűrés)]`).\n"
            "KÖTELEZŐ AUDIT TENGELYEK (`1920×1080 @ 150% DPI`, `1280×720` logikai px, `Scale to Fit = OFF`):\n"
            "1. **Ergonómia, Összhatás & Informatív UX (Kreatív Javítás):** logikus vizuális olvasási sorrend, egyértelmű akció-hierarchia (elsődleges gomb kiemelése, `Mentés`/`Elvetés`/státuszgomb görgetés nélkül a felső kártyafejlécben), felesleges kattintások/ugrálások csökkentése, érthető kontextuális visszajelzések és hibaüzenetek.\n"
            "2. **Layout, Stretch & Kártya-levágás:** függőleges `GroupContainer` (`v`/`vcon`/`card`) → `LayoutAlignItems.Stretch`, gyerek `HtmlViewer`/`Label` → `AlignInContainer.Stretch` (különben 180–240 px keskeny dobozba préselődik!); ha a `card` konténer tartalmaz `=If(...)` dinamikus `h`-jú gyereket, kapjon egzakt reszponzív `h` képletet; gombsorokon `LayoutWrap: =true` + dinamikus magasság, `LayoutMinWidth: =0`, szomszédos szűrők `FillPortions = 1` + tömör csonkolásmentes feliratok (`\"Státusz: Aktív\"`); `HtmlViewer` 0 levágás / belső görgető nélkül, galéria `Parent.TemplateWidth - 16`.\n"
            "3. **Vizuális Hierarchia, Tipográfia & Kontraszt:** Classic `pt` vs Modern/HTML `px` (`Round(ClassicPt * 1.33, 0)`), jelvény min `11.5px`; szerkeszthető `TextInput` tiszta fehér háttérrel (`RGBA(255,255,255,1)`) a szürke `DisabledFill` ellenében; `DatePicker` magyar placeholder (`\"ÉÉÉÉ. HH. NN.\"`), nem angol `\"Select a date\"`; rendezetlen `align: End` helyett tiszta igazítás.\n"
            "4. **Üres/Null Állapotok, Adatvédelem & Magyar Nyelv:** `Blank()` adatnál tilos a megtévesztő `0 Ft/hó` vagy `0 ó` (érthető szöveg: pl. *„nincs rögzített béridőszak”*); `0` darabos számláló gomb ne legyen vakriasztó sárga; szinkron alatt (`!loc*Synced`) ne villanjon fel hamis figyelmeztető jelvény; új-rekord módban összecsukott lista mellett is legyen `Mégse` gomb; tévesen csatolt irat/hivatkozás legyen leválasztható (`0 Remove()`); mentetlen adat védelme (`$defs.isDirty`, `Confirm(...) = true`, `cmp_SideMenu.HasUnsavedChanges`); tilos `Text(x, \"0.##\", \"hu-HU\")` egész számokon (`\"8,\"` hiba -> `If(Mod(x,1)=0, ...)`), `\"#,##0\" & \" Ft/hó\"`; szigorú mondatkezdő nagybetű zárójelben is (`(reaktiválás)`), 0 Title Case, 0 angol szleng (`Cockpit`, `WIP`) és 0 technikai zsargon a UI szövegekben.\n"
            "Formátum: `[SIMULATION_SCENARIO]: [Phase5/UX | Vezérlő.Tulajdonság] <UX/DPI hiba és felhasználói hatás>\\n<<<<<<< SEARCH\\n...\\n=======\\n...\\n>>>>>>> REPLACE` (vagy `[NO_PATCHES_NEEDED]`).\n"
            "</directive>"
        )
        gui_delta = (
            "== FÁZIS 5: KREATÍV UX, ERGONÓMIA & 150% DPI GUI AUDIT ==\n"
            + (f"{steer_p5}\n\n" if steer_p5 else "")
            + gui_directive
            + f"\n\n<post_erp_runtime>\n{verify_res['summary']}\n</post_erp_runtime>"
            + (f"\n\n{snap_p5}" if snap_p5 else "")
            + f"\n\n<current_working_code>\n{current_code}\n</current_working_code>"
        )
        gui_full = f"{static_prefix}\n\n{gui_delta}"
        _attach_node_context(nodes[4], "Creative UX & 150% DPI Auditor", "gemini-4-carbon", "HIGH", False, gui_delta if carbon_ix_id else gui_full, sys_base, ["E2E & Reverse ERP Simulator"], "Kreatív UX, ergonómia & 150% DPI layout audit", run_context)
        save_live_state(current_state)

        res_gui = None
        if carbon_ix_id:
            try:
                res_gui = call_interactions_with_thinking(
                    model="gemini-4-carbon", input_text=gui_delta, location=carbon_loc,
                    previous_interaction_id=carbon_ix_id, thinking_level="HIGH",
                    max_output_tokens=1048576,
                    on_thought_chunk=make_thought_cb("Creative UX & 150% DPI Auditor", "gemini-4-carbon", nodes[4]),
                    on_heartbeat=make_heartbeat_cb("Creative UX & 150% DPI Auditor", nodes[4]),
                    fallback_to_global_on_root_429=False,
                )
            except Exception as g_err:
                log_swarm(f"[{mode_tag}] GUI Auditor chain fallback: {g_err}")
        if res_gui is None:
            res_gui = call_interactions_with_thinking(
                model="gemini-4-carbon", input_text=gui_full, location="eu",
                system_instruction=sys_base, thinking_level="HIGH",
                max_output_tokens=1048576,
                on_thought_chunk=make_thought_cb("Creative UX & 150% DPI Auditor", "gemini-4-carbon", nodes[4]),
                on_heartbeat=make_heartbeat_cb("Creative UX & 150% DPI Auditor", nodes[4]),
            )
        _record_node(4, res_gui, "Creative UX & 150% DPI Auditor")

        gui_patches = parse_search_replace_patches(res_gui.get("text", ""), "Creative UX & 150% DPI Auditor", "gui")
        if gui_patches:
            recomp_gui = recompute_patched_code(current_code, gui_patches)
            all_diff_patches.extend(gui_patches)
            if recomp_gui.get("applied_count", 0) > 0:
                current_code = recomp_gui["patched_code"]
            if recomp_gui.get("conflict_count", 0) > 0:
                gui_conf_txt = "\n".join(p["scenario"] for p in gui_patches if p.get("status") == "CONFLICT")
                gui_realign_ix = res_gui.get("interaction_id") or carbon_ix_id
                gui_realign_loc = res_gui.get("location") or carbon_loc
                if gui_realign_ix:
                    try:
                        gui_realign = call_interactions_with_thinking(
                            model="gemini-4-carbon",
                            input_text=f"Az alábbi GUI/UX patch(ek) ütköztek az aktuális kóddal; add meg őket az AKTUÁLIS kód pontos soraira illeszkedő SEARCH/REPLACE blokkokban:\n{gui_conf_txt}\n\n<current_code>\n{current_code}\n</current_code>",
                            location=gui_realign_loc, previous_interaction_id=gui_realign_ix,
                            thinking_level="HIGH", max_output_tokens=1048576,
                            fallback_to_global_on_root_429=False,
                        )
                        _record_node(4, gui_realign, "GUI Conflict Realign", additive=True)
                        gp2 = parse_search_replace_patches(gui_realign.get("text", ""), "GUI Realign", "gui_realign")
                        if gp2:
                            gc2 = recompute_patched_code(current_code, gp2)
                            all_diff_patches.extend(gp2)
                            if gc2.get("applied_count", 0) > 0:
                                current_code = gc2["patched_code"]
                    except Exception as gr_err:
                        log_swarm(f"[{mode_tag}] GUI Conflict Realign fallback: {gr_err}")
            if not bypass_gen:
                current_code, verify_res = _sandbox_fix_loop(current_code, 1, "PostGUI", max_iters=2)

        ast_report = run_deterministic_ast_gate(current_code, grounding_files=detected_files)
        applied_cnt = sum(1 for p in all_diff_patches if p.get("status") == "APPLIED")
        conf_cnt = sum(1 for p in all_diff_patches if p.get("status") == "CONFLICT")
        patch_stats_summary = f"Összesen {len(all_diff_patches)} patch: {applied_cnt} elfogadva, {conf_cnt} ütközés."
        current_state["diff_patches"] = all_diff_patches
        current_state["patched_code"] = current_code
        current_state["patch_stats"] = patch_stats_summary
        current_state["ast_gate_report"] = ast_report

        # 6. PHASE 6: Live Deploy (normal FXJSON) & Cleaned Buglist / Audit Summary
        deploy_res: Optional[Dict[str, Any]] = None
        nodes[5]["status"] = "RUNNING"
        nodes[5]["started_at"] = time.time()
        current_state["current_phase"] = 6
        current_state["current_phase_name"] = "Phase 6: Live Deploy & Kigyomlált Hibalista Összeállítása"
        save_live_state(current_state)

        if is_powerapps_task and not bypass_gen:
            deploy_res = _persist_and_deploy_fxjson(
                code_str=current_code,
                grounding_files=detected_files,
                session_id=session_id,
                bypass_gen=bypass_gen,
                shadow_passed=bool(verify_res.get("passed")),
                run_live_deploy=True,
            )
            if deploy_res:
                nodes[5]["status"] = "COMPLETED" if deploy_res.get("passed", True) else "FAILED"
                nodes[5]["elapsed_sec"] = deploy_res.get("elapsed_sec", 0.0)
                nodes[5]["output"] = deploy_res.get("summary_markdown", "")
                current_state["live_deploy_report"] = {
                    k: deploy_res.get(k) for k in ("executed", "passed", "rc", "elapsed_sec", "json_path", "ps1_path", "backup_dir", "ok_lines", "warn_lines")
                }
                telemetry.append(f"LiveDeploy: {deploy_res.get('short_status', 'DONE')}")
            else:
                nodes[5]["status"] = "COMPLETED"
                nodes[5]["output"] = "Kihagyva: a végső kimenet nem FXJSON (.json) specifikáció."
        else:
            nodes[5]["status"] = "COMPLETED"
            nodes[5]["elapsed_sec"] = round(time.time() - nodes[5]["started_at"], 2)
            nodes[5]["output"] = "Audit / Review mód: éles Drive felülírás kihagyva, hibalista és javított kód összeállítva."
        save_live_state(current_state)

        # Build complete cleaned-bugs & audit summary for the user without artificial truncation
        cleaned_lines: List[str] = []
        for idx_p, p in enumerate(all_diff_patches, 1):
            st = p.get("status", "PENDING")
            st_tag = "JAVÍTVA" if st == "APPLIED" else st
            src_lbl = p.get("source", "Audit")
            scen = (p.get("scenario") or "").strip()
            cleaned_lines.append(f"{idx_p}. `[{st_tag} | {src_lbl}]` {scen}")
        if not cleaned_lines:
            if bypass_gen:
                cleaned_lines.append("• Audit / Diagnózis mód: kódmódosító patch nem készült; az auditorok teljes jelentése alább olvasható.")
            else:
                cleaned_lines.append("• Minden fázis (`Statikus Linter`, `Tech+Search Audit`, `E2E ERP Sim`, `Creative UX & 150% DPI`) tiszta állapotot igazolt — nem volt szükség utólagos javító patchre.")

        audit_sections: List[str] = []
        if bypass_gen:
            p3_full = (nodes[2].get("output") or p3_text or "").strip()
            p4_full = (nodes[3].get("output") or (res_erp.get("text", "") if res_erp else "") or "").strip()
            p5_full = (nodes[4].get("output") or (res_gui.get("text", "") if res_gui else "") or "").strip()
            if p3_full:
                audit_sections.append(f"[TECH & SDK AUDIT JELENTÉS (Phase 3)]\n{p3_full}")
            if p4_full:
                audit_sections.append(f"[E2E & REVERSE ERP SZIMULÁCIÓ (Phase 4)]\n{p4_full}")
            if p5_full:
                audit_sections.append(f"[KREATÍV UX, ERGONÓMIA & 150% DPI AUDIT (Phase 5)]\n{p5_full}")
        elif independent_audit_log:
            audit_sections.append(f"[TECH & SDK AUDIT JELENTÉS (Phase 3)]\n{independent_audit_log}")
        audit_highlight = ("\n\n" + "\n\n---\n\n".join(audit_sections)) if audit_sections else ""

        fence_lang = _infer_code_fence_lang(current_code)
        deploy_block = f"\n\n{deploy_res['summary_markdown']}" if (deploy_res and deploy_res.get("summary_markdown")) else ""
        include_artifact = (not bypass_gen) or (applied_cnt > 0)
        artifact_block = f"\n\n[ARTIFACT]\n```{fence_lang}\n{current_code}\n```" if include_artifact else ""
        final_blueprint_clean = (
            "[PRE-FLIGHT & 6-PHASE CLOSED-LOOP PIPELINE]\n"
            f"• Pipeline: Coding V2 (P1 Neon XHIGH -> P2 Sandbox 2× & Linter -> P3 Neon+Search Tech Audit -> P4 Carbon E2E/Reverse ERP Sim -> P5 Carbon Creative UX/150% DPI [Chained]{' -> P6 Live Deploy' if deploy_res else ''})\n"
            f"• Mód: {'Audit / Review mód (meglévő artifact diagnózisa / javítása)' if bypass_gen else 'Teljes Kódgenerálás & Verifikáció'}\n"
            f"• Sandbox & Linter: {verify_res['summary']}\n"
            f"• Audit patchek: {patch_stats_summary}\n\n"
            "[KIGYOMLÁLT HIBÁK ÉS JAVÍTÁSOK]\n"
            + "\n".join(cleaned_lines)
            + audit_highlight
            + deploy_block
            + artifact_block
        )
        current_state["final_blueprint"] = final_blueprint_clean

    except Exception as exc:
        error_occurred = exc
        log_swarm(f"[{mode_tag}] Error: {exc}")
        current_state["error"] = str(exc)
        current_state["current_phase_name"] = f"Hiba: {str(exc)[:100]}"
    finally:
        total_elapsed = round(time.time() - total_start, 2)
        current_state["active"] = False
        current_state["status"] = "FAILED" if error_occurred else "COMPLETED"
        if not error_occurred:
            current_state["current_phase_name"] = "Closed-Loop Coding V2 Lezárult (Verified)"
        current_state["elapsed_sec"] = total_elapsed
        for n in current_state.get("nodes", []):
            if n["status"] == "RUNNING":
                n["status"] = "FAILED"
        save_live_state(current_state)

    if error_occurred:
        raise error_occurred

    ledger = tracker.get_or_create_ledger()
    cache_pct = round(100.0 * total_cached_tokens / max(1, total_prompt_tokens), 1)
    billing_summary = (
        f"\n\n---\n"
        f"💳 **[Google Cloud $300 Closed-Loop Coding V2 Figyelő]**\n"
        f"• **Futási idő:** {total_elapsed}s (`eu` regional cache-chain | 1M output ceiling)\n"
        f"• **Tokenek:** {total_tokens:,} (Cached: {total_cached_tokens:,} [{cache_pct}%] | Thoughts: {total_thoughts_tokens:,})\n"
        f"• **Becsült költség:** ${total_cost_usd:.5f} USD | **Keret:** ${ledger['current_balance_usd']:.2f} USD\n"
        f"• **Élő Web GUI Monitor:** [http://127.0.0.1:8090](http://127.0.0.1:8090)"
    )
    final_output = current_state.get("final_blueprint", "") + billing_summary
    current_state["total_tokens"] = total_tokens
    current_state["total_cost_usd"] = total_cost_usd
    current_state["final_blueprint"] = final_output
    save_live_state(current_state)

    return {
        "status": "SUCCESS",
        "session_id": session_id,
        "mode": mode_tag,
        "domain": domain,
        "thinking_level": eff_thinking,
        "final_blueprint": final_output,
        "thoughts_log": list(thoughts_log),
        "base_code": base_code,
        "patched_code": current_code,
        "syntax_critique": res_erp.get("text", ""),
        "workflow_critique": res_gui.get("text", ""),
        "patch_stats": patch_stats_summary,
        "ast_gate_report": ast_report,
        "swarm_log": telemetry,
        "total_elapsed_sec": total_elapsed,
        "prompt_tokens": total_prompt_tokens,
        "candidate_tokens": total_candidate_tokens,
        "total_tokens": total_tokens,
        "total_cached_tokens": total_cached_tokens,
        "total_thoughts_tokens": total_thoughts_tokens,
        "total_cost_usd": total_cost_usd,
    }


def orchestrate_patch_swarm_v2(
    user_goal: str,
    context: Optional[str] = None,
    session_id: Optional[str] = None,
    context_files: Optional[List[str]] = None,
    enable_checkpoints: bool = False,
    use_rag: bool = False,
    circuit_breaker_usd: float = 0.0,
    auto_inject: bool = False,
    web_search: Optional[bool] = None,
    thinking_level: Optional[str] = None,
    custom_system_prompt: Optional[str] = None,
    coding_submode: Optional[str] = None,
) -> Dict[str, Any]:
    """Closed-Loop Coding V2 (1M output, Shadow Sandbox 2x + FullFlight, Carbon ERP & 150% DPI GUI Audits)."""
    return _run_coding_closed_loop_v2(
        user_goal=user_goal, context=context, session_id=session_id,
        context_files=context_files, enable_checkpoints=enable_checkpoints,
        use_rag=use_rag, circuit_breaker_usd=circuit_breaker_usd,
        auto_inject=auto_inject, web_search=web_search,
        thinking_level=thinking_level, custom_system_prompt=custom_system_prompt,
        coding_submode=coding_submode,
    )

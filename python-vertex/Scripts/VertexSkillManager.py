# -*- coding: utf-8 -*-
"""
VertexSkillManager.py - File-backed Skill Manager for PythonVertex.
Scans C:\\Workspace\\PythonVertex\\Skills\\ for both:
  - <skill-folder>/SKILL.md (standard Agent Skill directory format)
  - *.md / *.txt files dropped directly into Skills/
Supports listing, rescanning, creating, updating, and deleting skills.
"""

import os
import re
import shutil
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
SKILLS_DIR = os.path.join(ROOT_DIR, "Skills")
RULES_DIR = os.path.join(ROOT_DIR, "Config", "Rules")

SHARED_SKILL_DIRS: List[Tuple[str, str]] = [
    (r"C:\Users\User\.gemini\config\skills", "antigravity"),
    (r"C:\Users\User\.agents\skills", "agents"),
    (r"C:\Workspace\.agents\skills", "project-agents"),
    (SKILLS_DIR, "local"),
]

SHARED_RULE_DIRS: List[Tuple[str, str]] = [
    (r"C:\Users\User\.gemini\config\rules", "antigravity"),
    (RULES_DIR, "local"),
]


def ensure_skills_dir() -> str:
    os.makedirs(SKILLS_DIR, exist_ok=True)
    return SKILLS_DIR


def ensure_rules_dir() -> str:
    os.makedirs(RULES_DIR, exist_ok=True)
    return RULES_DIR


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip().lower()).strip("-_")
    return s or f"skill-{int(datetime.now().timestamp())}"


def _parse_frontmatter(raw_text: str) -> Tuple[Dict[str, str], str]:
    text = (raw_text or "").replace("\r\n", "\n")
    meta: Dict[str, str] = {}
    body = text
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, flags=re.DOTALL)
    if m:
        fm_block = m.group(1)
        body = m.group(2)
        for line in fm_block.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                k = k.strip().lower()
                v = v.strip().strip('"').strip("'")
                if k:
                    meta[k] = v
    return meta, body.strip()


def _format_skill_markdown(name: str, description: str, content: str) -> str:
    clean_name = (name or "custom-skill").replace("\n", " ").strip()
    clean_desc = (description or "").replace("\n", " ").strip()
    clean_body = (content or "").replace("\r\n", "\n").strip()
    lines = ["---", f"name: {clean_name}"]
    if clean_desc:
        lines.append(f"description: {clean_desc}")
    lines.append("---")
    lines.append("")
    if clean_body:
        lines.append(clean_body)
    lines.append("")
    return "\n".join(lines)


def _read_skill_entry(file_path: str, skill_id: str, fmt: str) -> Optional[Dict[str, Any]]:
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read()
        stat = os.stat(file_path)
        meta, body = _parse_frontmatter(raw)
        name = meta.get("name") or skill_id
        desc = meta.get("description") or ""
        if not desc and body:
            for ln in body.splitlines():
                stripped = ln.strip().lstrip("#").strip()
                if stripped:
                    desc = stripped[:160]
                    break
        return {
            "id": skill_id,
            "name": name,
            "description": desc,
            "content": body,
            "raw_markdown": raw,
            "format": fmt,
            "file_path": file_path,
            "updated_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "size_bytes": stat.st_size,
        }
    except Exception:
        return None


def list_skills() -> List[Dict[str, Any]]:
    ensure_skills_dir()
    skills: List[Dict[str, Any]] = []
    seen_ids = set()

    for base_dir, source_label in SHARED_SKILL_DIRS:
        if not os.path.isdir(base_dir):
            continue
        try:
            entries = sorted(os.listdir(base_dir), key=lambda x: x.lower())
        except Exception:
            entries = []

        for entry in entries:
            full_path = os.path.join(base_dir, entry)
            if os.path.isdir(full_path):
                skill_md = os.path.join(full_path, "SKILL.md")
                if os.path.isfile(skill_md):
                    item = _read_skill_entry(skill_md, entry, "dir_skill_md")
                    if item and item["id"] not in seen_ids:
                        item["source"] = source_label
                        skills.append(item)
                        seen_ids.add(item["id"])
                else:
                    # Also check if a single .md file was dropped inside a subfolder
                    for sub in sorted(os.listdir(full_path)):
                        if sub.lower().endswith((".md", ".txt")):
                            sub_path = os.path.join(full_path, sub)
                            if os.path.isfile(sub_path):
                                sid = entry
                                item = _read_skill_entry(sub_path, sid, "dir_file")
                                if item and item["id"] not in seen_ids:
                                    item["source"] = source_label
                                    skills.append(item)
                                    seen_ids.add(item["id"])
                                break
            elif os.path.isfile(full_path) and entry.lower().endswith((".md", ".txt")):
                sid = os.path.splitext(entry)[0]
                if sid in seen_ids:
                    sid = entry
                item = _read_skill_entry(full_path, sid, "flat_file")
                if item and item["id"] not in seen_ids:
                    item["source"] = source_label
                    skills.append(item)
                    seen_ids.add(item["id"])

    skills.sort(key=lambda s: str(s.get("name") or s.get("id") or "").lower())
    return skills


def get_skill(skill_id: str) -> Optional[Dict[str, Any]]:
    for s in list_skills():
        if s["id"] == skill_id or s["name"] == skill_id:
            return s
    return None


def save_skill(payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_skills_dir()
    orig_id = str(payload.get("id") or "").strip()
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    content = str(payload.get("content") or "").strip()

    if not name and not orig_id:
        raise ValueError("Skill name is required.")
    if not name:
        name = orig_id

    existing = get_skill(orig_id) if orig_id else None
    if existing and os.path.isfile(existing["file_path"]):
        target_path = existing["file_path"]
        skill_id = existing["id"]
    else:
        slug = _slugify(orig_id or name)
        target_dir = os.path.join(SKILLS_DIR, slug)
        os.makedirs(target_dir, exist_ok=True)
        target_path = os.path.join(target_dir, "SKILL.md")
        skill_id = slug

    formatted = _format_skill_markdown(name=name, description=description, content=content)
    tmp_path = target_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(formatted)
    os.replace(tmp_path, target_path)

    saved = get_skill(skill_id) or _read_skill_entry(target_path, skill_id, "dir_skill_md")
    return {"success": True, "skill": saved}


def delete_skill(skill_id: str) -> Dict[str, Any]:
    ensure_skills_dir()
    sid = str(skill_id or "").strip()
    if not sid:
        return {"success": False, "error": "Missing skill id"}
    existing = get_skill(sid)
    if not existing:
        return {"success": False, "error": f"Skill '{sid}' not found"}

    fp = os.path.abspath(existing["file_path"])
    skills_root = os.path.abspath(SKILLS_DIR)
    if not fp.startswith(skills_root + os.sep):
        return {"success": False, "error": f"Shared skill '{sid}' ({existing.get('source', 'external')}) cannot be deleted from PythonVertex."}
    if existing.get("format") == "dir_skill_md":
        parent = os.path.dirname(fp)
        if parent.startswith(skills_root + os.sep) and parent != skills_root:
            shutil.rmtree(parent, ignore_errors=True)
    elif os.path.isfile(fp):
        os.remove(fp)

    return {"success": True, "deleted_id": sid}


def _read_rule_entry(file_path: str, rule_id: str, source_label: str) -> Optional[Dict[str, Any]]:
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read()
        stat = os.stat(file_path)
        meta, body = _parse_frontmatter(raw)
        name = meta.get("name") or ""
        if not name and body:
            for ln in body.splitlines():
                stripped = ln.strip()
                if stripped.startswith("#"):
                    name = stripped.lstrip("#").strip()[:90]
                    break
        if not name:
            name = rule_id
        desc = meta.get("description") or ""
        if not desc and body:
            for ln in body.splitlines():
                stripped = ln.strip().lstrip("#").strip()
                if stripped and stripped != name:
                    desc = stripped[:160]
                    break
        approx_tokens = max(1, (len(body) + 3) // 4) if body else 0
        return {
            "id": rule_id,
            "name": name,
            "description": desc,
            "content": body,
            "raw_markdown": raw,
            "source": source_label,
            "file_path": file_path,
            "updated_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "size_bytes": stat.st_size,
            "approx_tokens": approx_tokens,
        }
    except Exception:
        return None


def list_rules() -> List[Dict[str, Any]]:
    ensure_rules_dir()
    rules: List[Dict[str, Any]] = []
    seen_ids = set()

    for base_dir, source_label in SHARED_RULE_DIRS:
        if not os.path.isdir(base_dir):
            continue
        try:
            entries = sorted(os.listdir(base_dir), key=lambda x: x.lower())
        except Exception:
            entries = []
        for entry in entries:
            full_path = os.path.join(base_dir, entry)
            if os.path.isfile(full_path) and entry.lower().endswith((".md", ".txt")):
                rid = os.path.splitext(entry)[0]
                if rid in seen_ids:
                    continue
                item = _read_rule_entry(full_path, rid, source_label)
                if item:
                    rules.append(item)
                    seen_ids.add(rid)

    rules.sort(key=lambda r: (0 if r.get("source") == "antigravity" else 1, str(r.get("name") or r.get("id") or "").lower()))
    return rules


def get_rule(rule_id: str) -> Optional[Dict[str, Any]]:
    for r in list_rules():
        if r["id"] == rule_id or r["name"] == rule_id:
            return r
    return None


def save_rule(payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_rules_dir()
    orig_id = str(payload.get("id") or "").strip()
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    content = str(payload.get("content") or "").strip()

    if not name and not orig_id:
        raise ValueError("Rule name is required.")
    if not content:
        raise ValueError("Rule content is required.")
    if not name:
        name = orig_id

    slug = _slugify(orig_id or name)
    target_path = os.path.join(RULES_DIR, f"{slug}.md")

    formatted = _format_skill_markdown(name=name, description=description, content=content)
    tmp_path = target_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(formatted)
    os.replace(tmp_path, target_path)

    saved = _read_rule_entry(target_path, slug, "local")
    return {"success": True, "rule": saved}


def delete_rule(rule_id: str) -> Dict[str, Any]:
    ensure_rules_dir()
    rid = str(rule_id or "").strip()
    if not rid:
        return {"success": False, "error": "Missing rule id"}
    existing = get_rule(rid)
    if not existing:
        return {"success": False, "error": f"Rule '{rid}' not found"}
    fp = os.path.abspath(existing["file_path"])
    rules_root = os.path.abspath(RULES_DIR)
    if not fp.startswith(rules_root + os.sep):
        return {"success": False, "error": f"Shared rule '{rid}' ({existing.get('source', 'external')}) cannot be deleted from PythonVertex."}
    if os.path.isfile(fp):
        os.remove(fp)
    return {"success": True, "deleted_id": rid}

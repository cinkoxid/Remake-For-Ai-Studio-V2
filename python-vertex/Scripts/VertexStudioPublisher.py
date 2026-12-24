# -*- coding: utf-8 -*-
"""
VertexStudioPublisher.py
Publishes any local PythonVertex ConsoleSession into Google Cloud Agent Platform /
Vertex AI Studio Library (Saved Prompts) as a native multi-turn Dataset + DatasetVersion.
"""

import base64
import json
import mimetypes
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from google.cloud import aiplatform_v1beta1 as aip
from google.cloud import storage
from google.protobuf.json_format import ParseDict
from google.protobuf.struct_pb2 import Value

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(BASE_DIR, "Config")
DEFAULT_SA_PATH = os.path.join(CONFIG_DIR, "gcp_vertex_sa.json")
GCP_CONFIG_PATH = os.path.join(CONFIG_DIR, "gcp_config.json")

SCHEMA_URI = "gs://google-cloud-aiplatform/schema/dataset/metadata/text_prompt_1.0.0.yaml"
DEFAULT_LOCATION = "us-central1"


def _load_gcp_project_id() -> str:
    if os.path.exists(GCP_CONFIG_PATH):
        try:
            with open(GCP_CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if cfg.get("project_id"):
                return str(cfg["project_id"]).strip()
        except Exception:
            pass
    return "your-gcp-project-id"


def _load_project_number(sa_path: str) -> str:
    if os.path.exists(sa_path):
        try:
            with open(sa_path, "r", encoding="utf-8") as f:
                sa = json.load(f)
            # Standard GCP SA client_id is numeric; fallback to known project number if needed
            email = str(sa.get("client_email") or "")
            # Also check if project_number is stored in env
        except Exception:
            pass
    return os.environ.get("VERTEX_PROJECT_NUMBER", "850153160523")


def _resolve_gcs_bucket(
    sc: storage.Client,
    location: str = DEFAULT_LOCATION,
    preferred_bucket: Optional[str] = None,
) -> str:
    if preferred_bucket:
        return preferred_bucket
    loc_norm = (location or DEFAULT_LOCATION).strip().lower()
    buckets = list(sc.list_buckets())
    ai_buckets = [b for b in buckets if b.name.startswith("cloud-ai-platform-")]
    # 1. Prefer cloud-ai-platform-* bucket in the exact target region
    regional_ai = [
        b for b in ai_buckets if str(getattr(b, "location", "") or "").strip().lower() == loc_norm
    ]
    for b in regional_ai:
        if any(True for _ in b.list_blobs(prefix="prompt-data/", max_results=1)):
            return b.name
    if regional_ai:
        return regional_ai[0].name
    # 2. Fallback to any cloud-ai-platform-* bucket with prompt-data/
    for b in ai_buckets:
        if any(True for _ in b.list_blobs(prefix="prompt-data/", max_results=1)):
            return b.name
    if ai_buckets:
        return ai_buckets[0].name
    if buckets:
        return buckets[0].name
    raise RuntimeError("No GCS bucket found in project for storing prompt data.")


def _extract_bucket_from_gcs_uri(uri: str) -> Optional[str]:
    if not uri:
        return None
    if uri.startswith("gs://"):
        parts = uri[5:].split("/", 1)
        return parts[0] or None
    if uri.startswith("https://storage.googleapis.com/"):
        path = urlparse(uri).path.lstrip("/")
        return path.split("/", 1)[0] or None
    return None


def _guess_inline_mime(file_path: str, explicit_mime: Optional[str] = None) -> str:
    ext = os.path.splitext(file_path)[1].lower()
    text_exts = {
        ".txt", ".md", ".yaml", ".yml", ".json", ".ps1", ".psm1", ".psd1",
        ".py", ".js", ".ts", ".css", ".xml", ".sql", ".log", ".fx", ".pa", ".csv",
    }
    if ext in text_exts:
        return "text/plain"
    if ext == ".pdf":
        return "application/pdf"
    if ext == ".docx":
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if ext == ".xlsx":
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if ext == ".pptx":
        return "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    if explicit_mime and "/" in explicit_mime:
        return explicit_mime.strip()
    guessed, _ = mimetypes.guess_type(file_path)
    return guessed or "application/octet-stream"


def _is_aborted_error_model_msg(m: Dict[str, Any], text: str) -> bool:
    if m.get("aborted"):
        return True
    low = (text or "").strip().lower()
    if low.startswith("hiba történt a hívás során:") and "force-killed by user" in low:
        return True
    return False


def _collect_message_inline_parts(
    m: Dict[str, Any],
    excl_paths: set,
    excl_drive: set,
) -> List[Dict[str, Any]]:
    parts: List[Dict[str, Any]] = []
    seen_paths = set()
    seen_sig = set()
    cache_dir = os.path.join(CONFIG_DIR, "AiStudioCache")

    def _try_add(fpath: str, display_name: Optional[str] = None, explicit_mime: Optional[str] = None) -> None:
        if not fpath:
            return
        norm = os.path.normpath(str(fpath).strip().strip('"').strip("'"))
        norm_low = norm.lower()
        if norm_low in excl_paths or norm_low in seen_paths:
            return
        if not (os.path.exists(norm) and os.path.isfile(norm)):
            return
        try:
            fsize = os.path.getsize(norm)
        except OSError:
            return
        if fsize <= 0:
            return
        resolved_name = (display_name or os.path.basename(norm)).strip() or os.path.basename(norm)
        bname = resolved_name.lower()
        sig = (bname, fsize)
        if sig in seen_sig:
            return
        try:
            with open(norm, "rb") as fh:
                raw = fh.read()
        except OSError:
            return
        seen_paths.add(norm_low)
        seen_sig.add(sig)
        parts.append({
            "inline_data": {
                "mime_type": _guess_inline_mime(norm, explicit_mime=explicit_mime),
                "data": base64.b64encode(raw).decode("ascii"),
                "display_name": resolved_name,
            }
        })

    for att in (m.get("attachments") or []):
        if isinstance(att, dict):
            _try_add(
                str(att.get("local_path") or att.get("path") or ""),
                display_name=att.get("name"),
                explicit_mime=att.get("mime_type") or att.get("mime"),
            )
        elif isinstance(att, str):
            _try_add(att)

    for da in (m.get("drive_attachments") or []):
        if not isinstance(da, dict):
            continue
        d_id = str(da.get("id") or "").strip()
        c_idx = da.get("chunk_idx")
        if (d_id and d_id in excl_drive) or (c_idx is not None and str(c_idx) in excl_drive):
            continue
        lpath = str(da.get("local_path") or "").strip()
        if not lpath and d_id:
            cand = os.path.join(cache_dir, f"{d_id}.pdf")
            if os.path.exists(cand):
                lpath = cand
        _try_add(
            lpath,
            display_name=da.get("name"),
            explicit_mime=da.get("mime_type"),
        )

    return parts


def build_multiturn_contents(
    messages: List[Dict[str, Any]],
    session: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Converts PythonVertex ConsoleSession messages into Gemini multi-turn contents."""
    sess = session or {}
    excl_paths = {
        os.path.normpath(str(x).strip()).lower()
        for x in (sess.get("excluded_context_files") or [])
        if x and str(x).strip()
    }
    excl_drive = {
        str(x).strip()
        for x in (sess.get("excluded_drive_attachments") or [])
        if x and str(x).strip()
    }

    contents: List[Dict[str, Any]] = []
    for m in messages or []:
        raw_role = str(m.get("role") or "user").lower()
        role = "user" if raw_role == "user" else "model"
        if role == "model":
            text = str(m.get("answer_text") or m.get("text") or "").strip()
            if _is_aborted_error_model_msg(m, text):
                continue
        else:
            text = str(m.get("text") or "").strip()

        inline_parts = _collect_message_inline_parts(m, excl_paths, excl_drive) if role == "user" else []
        msg_parts: List[Dict[str, Any]] = list(inline_parts)
        if text:
            msg_parts.append({"text": text})
        if not msg_parts:
            continue

        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(msg_parts)
        else:
            contents.append({"role": role, "parts": msg_parts})
    if contents and contents[-1]["role"] == "user":
        # Vertex AI Studio Chat UI only renders complete (user, model) turn pairs;
        # append a placeholder model turn so a trailing saved-only user message stays visible.
        contents.append({
            "role": "model",
            "parts": [{"text": "(Mentett felhasználói üzenet — még nincs AI válasz)"}],
        })
    return contents


def publish_session_to_studio(
    session: Dict[str, Any],
    title_override: Optional[str] = None,
    project_id: Optional[str] = None,
    location: str = DEFAULT_LOCATION,
    gcs_bucket: Optional[str] = None,
    sa_path: Optional[str] = None,
    existing_dataset_id: Optional[str] = None,
    force_new: bool = False,
) -> Dict[str, Any]:
    """Creates or overwrites a Vertex AI Saved Prompt Dataset + DatasetVersion from a ConsoleSession dict."""
    sa_file = sa_path or DEFAULT_SA_PATH
    if not os.path.exists(sa_file):
        return {"success": False, "error": f"Service account key not found: {sa_file}"}

    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = sa_file
    proj_id = (project_id or _load_gcp_project_id()).strip()
    loc = (location or DEFAULT_LOCATION).strip()
    if loc == "global":
        # Saved Prompt Datasets in Vertex AI Studio are stored regionally (us-central1)
        loc = DEFAULT_LOCATION

    contents = build_multiturn_contents(session.get("messages") or [], session=session)
    if not contents:
        return {"success": False, "error": "Session has no non-empty messages to publish."}

    display_name = (
        (title_override or "").strip()
        or str(session.get("title") or "").strip()
        or str(session.get("session_id") or "PythonVertex Chat")
    )
    model_id = str(session.get("current_model") or "gemini-4-carbon").strip()
    if model_id.startswith("swarm-"):
        model_id = "gemini-4-carbon"
    model_ref = f"projects/{proj_id}/locations/global/publishers/google/models/{model_id}"
    sys_prompt = str(session.get("custom_system_prompt") or "").strip()

    ds_client = aip.DatasetServiceClient(
        client_options={"api_endpoint": f"{loc}-aiplatform.googleapis.com"}
    )
    sc = storage.Client(project=proj_id)
    bucket_name = _resolve_gcs_bucket(sc, location=loc, preferred_bucket=gcs_bucket)
    bucket = sc.bucket(bucket_name)

    # Check if an existing linked dataset should be overwritten
    target_ds_id = None
    if not force_new:
        pub_meta = session.get("published_vertex_dataset") or {}
        imp_meta = session.get("imported_vertex_dataset") or {}
        target_ds_id = (
            (existing_dataset_id or "").strip()
            or str(pub_meta.get("dataset_id") or "").strip()
            or str(imp_meta.get("dataset_id") or "").strip()
            or None
        )

    created_ds = None
    is_update = False
    next_ver = 1
    parent = f"projects/{proj_id}/locations/{loc}"

    if target_ds_id:
        try:
            existing_name = f"{parent}/datasets/{target_ds_id}"
            created_ds = ds_client.get_dataset(name=existing_name)
            is_update = True
            # Update display_name / model_reference if changed
            try:
                from google.protobuf.field_mask_pb2 import FieldMask
                upd_paths = []
                if getattr(created_ds, "display_name", "") != display_name:
                    upd_paths.append("display_name")
                if getattr(created_ds, "model_reference", "") != model_ref:
                    upd_paths.append("model_reference")
                if upd_paths:
                    upd_ds = aip.Dataset(
                        name=created_ds.name,
                        display_name=display_name,
                        model_reference=model_ref,
                    )
                    created_ds = ds_client.update_dataset(
                        dataset=upd_ds,
                        update_mask=FieldMask(paths=upd_paths),
                    )
            except Exception:
                pass
            # Determine next DatasetVersion number
            max_ver = 1
            try:
                for dv in ds_client.list_dataset_versions(parent=created_ds.name):
                    tail = str(getattr(dv, "name", "") or "").rsplit("/", 1)[-1]
                    if tail.isdigit():
                        max_ver = max(max_ver, int(tail))
            except Exception:
                pass
            next_ver = max_ver + 1
        except Exception:
            created_ds = None
            is_update = False

    # 1. Create Dataset if not updating an existing one
    if not created_ds:
        ds_meta = ParseDict({"promptType": "chat"}, Value())
        dataset = aip.Dataset(
            display_name=display_name,
            metadata_schema_uri=SCHEMA_URI,
            metadata=ds_meta,
            model_reference=model_ref,
        )
        op = ds_client.create_dataset(parent=parent, dataset=dataset)
        created_ds = op.result(timeout=60)
        next_ver = 1

    # created_ds.name format: projects/<project_number>/locations/<loc>/datasets/<dataset_id>
    name_parts = created_ds.name.split("/")
    proj_num = name_parts[1] if len(name_parts) >= 2 else _load_project_number(sa_file)
    dataset_id = name_parts[-1]

    # 2. Upload system instruction & prepare version paths
    prefix = f"prompt-data/{proj_num}-{dataset_id}"
    prompt_blob_path = f"{prefix}/prompt_text_{next_ver}.txt"
    prompt_latest_path = f"{prefix}/prompt_text.txt"
    sys_blob_path = f"{prefix}/prompt_system_instruction.txt"

    sys_payload = {"parts": [{"text": sys_prompt}]} if sys_prompt else {}
    bucket.blob(sys_blob_path).upload_from_string(
        json.dumps(sys_payload, ensure_ascii=False).encode("utf-8"),
        content_type="application/octet-stream",
    )

    gcs_uri = f"gs://{bucket_name}/{prompt_blob_path}"
    sys_gcs_uri = f"gs://{bucket_name}/{sys_blob_path}"

    # 3. Create DatasetVersion (initializes prompt_text*.txt slots)
    ts = datetime.now(timezone.utc).strftime("%Y_%m_%d_%H%M%S")
    ver_meta = ParseDict(
        {
            "gcsUri": gcs_uri,
            "systemInstructionGcsUri": sys_gcs_uri,
            "promptType": "chat",
        },
        Value(),
    )
    ds_version = aip.DatasetVersion(
        display_name=f"{display_name}_{ts}",
        metadata=ver_meta,
        model_reference=model_ref,
    )
    ver_op = ds_client.create_dataset_version(
        parent=created_ds.name, dataset_version=ds_version
    )
    created_ver = ver_op.result(timeout=60)

    # 4. Write prompt_text*.txt & prompt_system_instruction*.txt AFTER create_dataset_version
    # Use the actual bucket bound by Vertex AI in created_ver.metadata if available.
    try:
        from google.protobuf.json_format import MessageToDict
        ver_dict = MessageToDict(created_ver._pb)
        actual_gcs_uri = str((ver_dict.get("metadata") or {}).get("gcsUri") or "")
        actual_bucket = _extract_bucket_from_gcs_uri(actual_gcs_uri)
        if actual_bucket and actual_bucket != bucket_name:
            bucket_name = actual_bucket
            bucket = sc.bucket(bucket_name)
    except Exception:
        pass

    sys_latest_path = f"{prefix}/prompt_system_instruction.txt"
    sys_ver_path = f"{prefix}/prompt_system_instruction_{next_ver}.txt"
    raw_sys = json.dumps(sys_payload, ensure_ascii=False).encode("utf-8")
    for sp in (sys_latest_path, sys_ver_path):
        bucket.blob(sp).upload_from_string(
            raw_sys, content_type="application/octet-stream"
        )

    prompt_payload = {
        "structured_prompt": {
            "prompt_message": {
                "model": model_ref,
                "contents": contents,
                "safety_settings": [
                    {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "OFF"},
                    {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "OFF"},
                    {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "OFF"},
                    {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "OFF"},
                ],
                "generation_config": {
                    "max_output_tokens": "65535",
                },
            },
            "input_prefixes": ["user"],
            "output_prefixes": ["bot"],
        },
        "api_schema_version": "1.0.0",
    }
    raw_prompt = json.dumps(prompt_payload, ensure_ascii=False).encode("utf-8")
    for p in (prompt_blob_path, prompt_latest_path):
        bucket.blob(p).upload_from_string(
            raw_prompt, content_type="application/octet-stream"
        )

    console_url = (
        f"https://console.cloud.google.com/agent-platform/studio/saved-prompts/"
        f"locations/{loc}/{dataset_id}?project={proj_id}&model={model_id}&region=global"
    )
    attachments_uploaded = sum(
        1 for c in contents for p in (c.get("parts") or []) if "inline_data" in p
    )
    return {
        "success": True,
        "updated": is_update,
        "project_id": proj_id,
        "location": loc,
        "dataset_id": dataset_id,
        "dataset_name": created_ds.name,
        "version_name": created_ver.name,
        "messages_uploaded": len(contents),
        "attachments_uploaded": attachments_uploaded,
        "model_id": model_id,
        "display_name": display_name,
        "console_url": console_url,
    }

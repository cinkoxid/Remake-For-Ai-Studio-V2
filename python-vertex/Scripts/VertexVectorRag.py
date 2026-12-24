"""
VertexVectorRag.py - Enterprise Hybrid Vector + FTS5 RAG & Multimodal Embedding Engine
Uses Google GenAI `gemini-embedding-2` (with automatic `gemini-embedding-001` fallback),
Matryoshka `output_dimensionality=768`, task-specific `RETRIEVAL_DOCUMENT` / `RETRIEVAL_QUERY`,
DocumentExtractor for binary Office/PDF files, and SQLite WAL + FTS5 hybrid storage.
"""

import array
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import VertexBillingTracker as tracker

CONFIG_DIR = os.path.join(os.path.dirname(SCRIPT_DIR), "Config")
if not os.path.exists(CONFIG_DIR):
    CONFIG_DIR = r"C:\Workspace\PythonVertex\Config"

RAG_DIR = os.path.join(CONFIG_DIR, "VectorIndex")
os.makedirs(RAG_DIR, exist_ok=True)
RAG_DB_PATH = os.path.join(RAG_DIR, "vector_rag.db")

EMBED_MODEL = "gemini-embedding-2"
EMBED_FALLBACK_MODEL = "gemini-embedding-001"
EMBED_LOCATION = "global"
EMBED_DIMENSIONS = 768

_DB_LOCK = threading.RLock()
_DB_INIT_DONE = False


def _get_embed_client(location: str = EMBED_LOCATION):
    import VertexAiMcpBridge as bridge
    return bridge.get_client(location=location)


def _get_conn() -> sqlite3.Connection:
    global _DB_INIT_DONE
    conn = sqlite3.connect(RAG_DB_PATH, timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    with _DB_LOCK:
        if not _DB_INIT_DONE:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS indexed_files (
                    path_hash TEXT PRIMARY KEY,
                    path TEXT NOT NULL,
                    name TEXT NOT NULL,
                    mtime REAL NOT NULL,
                    size INTEGER NOT NULL,
                    embed_model TEXT NOT NULL,
                    dims INTEGER NOT NULL,
                    indexed_at TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path_hash TEXT NOT NULL,
                    chunk_idx INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    vector_blob BLOB NOT NULL,
                    norm REAL NOT NULL,
                    UNIQUE(path_hash, chunk_idx)
                );
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_chunks_ph ON rag_chunks(path_hash);")
            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS rag_chunks_fts USING fts5(
                        path_hash UNINDEXED,
                        chunk_idx UNINDEXED,
                        text
                    );
                    """
                )
            except Exception:
                pass
            conn.commit()
            _DB_INIT_DONE = True
    return conn


def _vec_to_blob(vec: List[float]) -> Tuple[bytes, float]:
    arr = array.array("f", (float(x) for x in vec))
    norm = math.sqrt(sum(x * x for x in arr))
    return arr.tobytes(), norm


def _blob_to_vec(blob: bytes) -> array.array:
    arr = array.array("f")
    arr.frombytes(blob)
    return arr


def _chunk_text(text: str, chunk_size: int = 1800, overlap: int = 250) -> List[str]:
    if not text:
        return []
    chunks = []
    start = 0
    n = len(text)
    while start < n:
        end = min(n, start + chunk_size)
        if end < n:
            nl = text.rfind("\n", start + int(chunk_size * 0.6), end)
            if nl > start:
                end = nl + 1
        part = text[start:end].strip()
        if part:
            chunks.append(part)
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return chunks


def _cosine_similarity(a: List[float], b: Any, norm_a: Optional[float] = None, norm_b: Optional[float] = None) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = norm_a if norm_a is not None else math.sqrt(sum(x * x for x in a))
    nb = norm_b if norm_b is not None else math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _embed_texts(
    texts: List[str],
    task_type: str = "RETRIEVAL_DOCUMENT",
    title: Optional[str] = None,
    dimensions: int = EMBED_DIMENSIONS,
) -> Tuple[List[List[float]], str]:
    if not texts:
        return [], EMBED_MODEL
    from google.genai import types

    def _run_model(model_name: str, loc: str) -> List[List[float]]:
        client = _get_embed_client(location=loc)
        effective_engine = getattr(client, "_active_engine", "vertex")
        vectors: List[List[float]] = []
        batch_size = 16
        total_chars = 0
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            total_chars += sum(len(t) for t in batch)
            cfg_kwargs: Dict[str, Any] = {
                "task_type": task_type,
                "output_dimensionality": dimensions,
            }
            if title and task_type == "RETRIEVAL_DOCUMENT":
                cfg_kwargs["title"] = title[:120]
            cfg = types.EmbedContentConfig(**cfg_kwargs)
            res = client.models.embed_content(model=model_name, contents=batch, config=cfg)
            for emb in (res.embeddings or []):
                vectors.append(list(emb.values or []))
        est_tokens = max(1, total_chars // 4)
        tracker.record_usage(model_name, est_tokens, 0, est_tokens, engine=effective_engine)
        return vectors

    try:
        return _run_model(EMBED_MODEL, EMBED_LOCATION), EMBED_MODEL
    except Exception:
        return _run_model(EMBED_FALLBACK_MODEL, "us-central1"), EMBED_FALLBACK_MODEL


def embed_multimodal_file(
    file_path: str,
    task_type: str = "RETRIEVAL_DOCUMENT",
    dimensions: int = EMBED_DIMENSIONS,
) -> Dict[str, Any]:
    """Generates a unified gemini-embedding-2 vector for image, PDF, audio, or video files."""
    from google.genai import types
    norm_p = os.path.normpath(file_path)
    if not os.path.exists(norm_p):
        raise FileNotFoundError(f"File not found: {norm_p}")
    ext = os.path.splitext(norm_p)[1].lower()
    mime_map = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".mp3": "audio/mp3",
        ".wav": "audio/wav",
        ".mp4": "video/mp4",
    }
    mime = mime_map.get(ext, "application/octet-stream")
    with open(norm_p, "rb") as f:
        raw = f.read()
    client = _get_embed_client(location=EMBED_LOCATION)
    effective_engine = getattr(client, "_active_engine", "vertex")
    cfg = types.EmbedContentConfig(task_type=task_type, output_dimensionality=dimensions)
    part = types.Part.from_bytes(data=raw, mime_type=mime)
    res = client.models.embed_content(model=EMBED_MODEL, contents=[part], config=cfg)
    vec = list(res.embeddings[0].values or []) if res.embeddings else []
    est_tokens = max(256, len(raw) // 512)
    tracker.record_usage(EMBED_MODEL, est_tokens, 0, est_tokens, engine=effective_engine)
    return {
        "model": EMBED_MODEL,
        "mime_type": mime,
        "dimensions": len(vec),
        "vector": vec,
    }


def _path_hash(file_path: str) -> str:
    return hashlib.sha256(os.path.normpath(file_path).lower().encode("utf-8")).hexdigest()[:24]


def _extract_indexable_text(norm_p: str) -> str:
    ext = os.path.splitext(norm_p)[1].lower()
    if ext in {".docx", ".doc", ".xlsx", ".xls", ".pdf", ".gdoc", ".gsheet", ".gslides"}:
        try:
            import DocumentExtractor as doc_ext
            return doc_ext.extract_document_text(norm_p, max_chars=1_200_000)
        except Exception:
            pass
    with open(norm_p, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def ensure_file_indexed(file_path: str) -> Dict[str, Any]:
    norm_p = os.path.normpath(file_path)
    if not os.path.exists(norm_p) or not os.path.isfile(norm_p):
        return {"error": f"File not found: {norm_p}", "chunks": []}

    mtime = os.path.getmtime(norm_p)
    size = os.path.getsize(norm_p)
    ph = _path_hash(norm_p)

    with _DB_LOCK:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM indexed_files WHERE path_hash = ?", (ph,)
            ).fetchone()
            if row and abs(float(row["mtime"]) - mtime) < 0.1 and int(row["size"]) == size and row["embed_model"] in (EMBED_MODEL, EMBED_FALLBACK_MODEL):
                chunk_rows = conn.execute(
                    "SELECT chunk_idx, text, vector_blob, norm FROM rag_chunks WHERE path_hash = ? ORDER BY chunk_idx ASC",
                    (ph,),
                ).fetchall()
                return {
                    "path": row["path"],
                    "name": row["name"],
                    "mtime": row["mtime"],
                    "size": row["size"],
                    "embed_model": row["embed_model"],
                    "dims": row["dims"],
                    "indexed_at": row["indexed_at"],
                    "chunks": [
                        {
                            "idx": cr["chunk_idx"],
                            "text": cr["text"],
                            "vector": _blob_to_vec(cr["vector_blob"]),
                            "norm": cr["norm"],
                        }
                        for cr in chunk_rows
                    ],
                }
        finally:
            conn.close()

    content = _extract_indexable_text(norm_p)
    chunks = _chunk_text(content)
    vectors, used_model = _embed_texts(
        chunks,
        task_type="RETRIEVAL_DOCUMENT",
        title=os.path.basename(norm_p),
    ) if chunks else ([], EMBED_MODEL)
    dims = len(vectors[0]) if vectors else EMBED_DIMENSIONS
    indexed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    chunk_entries = []
    with _DB_LOCK:
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO indexed_files (path_hash, path, name, mtime, size, embed_model, dims, indexed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ph, norm_p, os.path.basename(norm_p), mtime, size, used_model, dims, indexed_at),
            )
            conn.execute("DELETE FROM rag_chunks WHERE path_hash = ?", (ph,))
            try:
                conn.execute("DELETE FROM rag_chunks_fts WHERE path_hash = ?", (ph,))
            except Exception:
                pass
            for i, (ch, vec) in enumerate(zip(chunks, vectors)):
                blob, norm = _vec_to_blob(vec)
                conn.execute(
                    "INSERT INTO rag_chunks (path_hash, chunk_idx, text, vector_blob, norm) VALUES (?, ?, ?, ?, ?)",
                    (ph, i, ch, blob, norm),
                )
                try:
                    conn.execute(
                        "INSERT INTO rag_chunks_fts (path_hash, chunk_idx, text) VALUES (?, ?, ?)",
                        (ph, i, ch),
                    )
                except Exception:
                    pass
                chunk_entries.append({"idx": i, "text": ch, "vector": vec, "norm": norm})
            conn.commit()
        finally:
            conn.close()

    return {
        "path": norm_p,
        "name": os.path.basename(norm_p),
        "mtime": mtime,
        "size": size,
        "embed_model": used_model,
        "dims": dims,
        "indexed_at": indexed_at,
        "chunks": chunk_entries,
    }


def _fts_keyword_hits(query: str, path_hashes: List[str]) -> Dict[Tuple[str, int], float]:
    tokens = [t for t in re.findall(r"[A-Za-z0-9_áéíóöőúüűÁÉÍÓÖŐÚÜŰ]{3,}", query)][:8]
    if not tokens or not path_hashes:
        return {}
    fts_query = " OR ".join(f'"{t}"' for t in tokens)
    placeholders = ",".join("?" for _ in path_hashes)
    hits: Dict[Tuple[str, int], float] = {}
    with _DB_LOCK:
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"""
                SELECT path_hash, chunk_idx, bm25(rag_chunks_fts) AS rank
                FROM rag_chunks_fts
                WHERE rag_chunks_fts MATCH ? AND path_hash IN ({placeholders})
                ORDER BY rank ASC
                LIMIT 60
                """,
                [fts_query] + path_hashes,
            ).fetchall()
            for r in rows:
                # bm25() in SQLite FTS5 is negative (more negative = better match)
                score = min(1.0, max(0.0, (-float(r["rank"])) / 12.0))
                hits[(str(r["path_hash"]), int(r["chunk_idx"]))] = score
        except Exception:
            pass
        finally:
            conn.close()
    return hits


def retrieve_relevant_chunks(
    query: str,
    file_paths: List[str],
    top_k: int = 6,
    min_file_kb: float = 28.0
) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Kis fájlokat (< min_file_kb) teljes egészében visszaadja, nagy fájlokból pedig
    kizárólag a lekérdezéshez legközelebb álló top_k hibrid (vektoros + FTS5) szakaszt adja vissza.
    """
    if not file_paths:
        return "", []

    small_blocks = []
    large_files = []
    stats = []

    image_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico"}
    for fp in file_paths:
        norm_p = os.path.normpath(str(fp).strip().strip('"').strip("'"))
        if not os.path.exists(norm_p) or not os.path.isfile(norm_p):
            continue
        if os.path.splitext(norm_p)[1].lower() in image_exts:
            continue
        sz_kb = os.path.getsize(norm_p) / 1024.0
        if sz_kb <= min_file_kb:
            try:
                txt = _extract_indexable_text(norm_p)
                small_blocks.append(f'<file path="{norm_p}">\n{txt}\n</file>')
                stats.append({"path": norm_p, "mode": "full", "size_kb": round(sz_kb, 1)})
            except Exception:
                pass
        else:
            large_files.append((norm_p, sz_kb))

    rag_blocks = []
    if large_files and query and query.strip():
        try:
            q_vecs, _q_model = _embed_texts(
                [query.strip()[:4000]],
                task_type="RETRIEVAL_QUERY",
            )
            q_vec = q_vecs[0] if q_vecs else []
            q_norm = math.sqrt(sum(x * x for x in q_vec)) if q_vec else 0.0

            records = []
            ph_list = []
            for lfp, sz_kb in large_files:
                rec = ensure_file_indexed(lfp)
                records.append((lfp, sz_kb, rec))
                ph_list.append(_path_hash(lfp))

            fts_hits = _fts_keyword_hits(query.strip(), ph_list)

            scored: List[Tuple[float, str, int, str]] = []
            for lfp, sz_kb, rec in records:
                ph = _path_hash(lfp)
                for ch in rec.get("chunks", []):
                    sim = _cosine_similarity(q_vec, ch.get("vector", []), norm_a=q_norm, norm_b=ch.get("norm"))
                    kw_bonus = fts_hits.get((ph, int(ch.get("idx", 0))), 0.0)
                    hybrid = (0.85 * sim) + (0.15 * kw_bonus)
                    scored.append((hybrid, lfp, ch.get("idx", 0), ch.get("text", "")))
                stats.append({
                    "path": lfp,
                    "mode": "hybrid_vector_fts5_rag",
                    "embed_model": rec.get("embed_model", EMBED_MODEL),
                    "size_kb": round(sz_kb, 1),
                    "total_chunks": len(rec.get("chunks", [])),
                })

            scored.sort(key=lambda x: x[0], reverse=True)
            for sim, lfp, cidx, ctxt in scored[:top_k]:
                rag_blocks.append(f'<rag_chunk file="{lfp}" chunk_idx="{cidx}" similarity="{sim:.3f}">\n{ctxt}\n</rag_chunk>')
        except Exception as e:
            for lfp, sz_kb in large_files:
                try:
                    txt = _extract_indexable_text(lfp)[:20000]
                    rag_blocks.append(f'<file path="{lfp}" note="rag_fallback_excerpt">\n{txt}\n</file>')
                    stats.append({"path": lfp, "mode": "fallback_excerpt", "error": str(e)})
                except Exception:
                    pass

    combined = "\n\n".join(small_blocks + rag_blocks)
    return combined, stats


def get_rag_status() -> Dict[str, Any]:
    os.makedirs(RAG_DIR, exist_ok=True)
    files = []
    total_chunks = 0
    with _DB_LOCK:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """
                SELECT f.path, f.name, f.size, f.embed_model, f.dims, f.indexed_at, COUNT(c.id) AS chunk_cnt
                FROM indexed_files f
                LEFT JOIN rag_chunks c ON f.path_hash = c.path_hash
                GROUP BY f.path_hash
                ORDER BY f.indexed_at DESC
                """
            ).fetchall()
            for r in rows:
                cnt = int(r["chunk_cnt"] or 0)
                total_chunks += cnt
                files.append({
                    "name": r["name"],
                    "path": r["path"],
                    "size_kb": round(int(r["size"] or 0) / 1024, 1),
                    "chunks": cnt,
                    "embed_model": r["embed_model"],
                    "dims": r["dims"],
                    "indexed_at": r["indexed_at"],
                })
        finally:
            conn.close()
    return {
        "embed_model": EMBED_MODEL,
        "dimensions": EMBED_DIMENSIONS,
        "storage": "sqlite_wal_fts5",
        "indexed_files_count": len(files),
        "total_chunks": total_chunks,
        "files": files
    }


def index_standard_knowledge_files() -> Dict[str, Any]:
    candidates = [
        r"C:\Workspace\PythonVertex\Config\dataverse_19_tables_manifest.json",
        r"C:\Workspace\PythonVertex\Config\dataverse_optionsets_registry.json",
        r"G:\My Drive\vertexstudio\.agents\skills\canvas-ux-architecture\SKILL.md",
        r"G:\My Drive\vertexstudio\.agents\skills\fxyaml-engine-patcher\SKILL.md",
        r"G:\My Drive\vertexstudio\.agents\skills\dataverse-model-driven-architecture\SKILL.md"
    ]
    indexed = []
    for p in candidates:
        if os.path.exists(p):
            rec = ensure_file_indexed(p)
            indexed.append({"name": rec.get("name"), "chunks": len(rec.get("chunks", [])), "embed_model": rec.get("embed_model", EMBED_MODEL)})
    return {"status": "OK", "indexed": indexed, "summary": get_rag_status()}
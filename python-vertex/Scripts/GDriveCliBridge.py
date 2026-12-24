# ====================================================================================================
# VertexStudio - Native Google Drive CLI Bridge for Swarm Dashboard
# GDriveCliBridge.py
# Uses: C:\Users\User\.gemini\antigravity\bin\gdrive.cmd
# ====================================================================================================
import os
import sys
import json
import subprocess
import time
from typing import Dict, Any, List, Optional

GDRIVE_BIN = r"C:\Users\User\.gemini\antigravity\bin\gdrive.cmd"
ATTACHMENTS_DIR = r"C:\Workspace\PythonVertex\Config\Attachments"

def _get_executable() -> str:
    # Közvetlen bináris futtatása, ha elérhető (kiküszöböli a háttérfolyamatok batch/cmd.exe problémáit)
    plugin_bin_dir = r"C:\Users\User\.gemini\antigravity\plugin_data\gdrive\bin"
    if os.path.exists(plugin_bin_dir):
        for f in sorted(os.listdir(plugin_bin_dir), reverse=True):
            if f.startswith("gdrive") and f.endswith(".exe"):
                return os.path.join(plugin_bin_dir, f)
    return GDRIVE_BIN

def is_available() -> bool:
    return os.path.exists(_get_executable()) or os.path.exists(GDRIVE_BIN)

def _run_gdrive(args: List[str], timeout_sec: int = 30) -> subprocess.CompletedProcess:
    exe = _get_executable()
    is_batch = exe.lower().endswith(".cmd") or exe.lower().endswith(".bat")
    cmd = [exe] + args

    # Környezeti változók biztosítása a Google Drive CLI és Antigravity tokenek eléréséhez
    # Akár a SYSTEM fiók (Windows Scheduled Task), akár interaktív felhasználó futtatja
    env = os.environ.copy()
    user_cd = r"C:\Users\User"
    app_data = r"C:\Users\User\.gemini\antigravity"
    env["USERPROFILE"] = user_cd
    env["HOME"] = user_cd
    env["ANTIGRAVITY_APP_DATA_DIR"] = app_data
    if "systemprofile" in env.get("LOCALAPPDATA", "").lower() or not env.get("LOCALAPPDATA"):
        env["LOCALAPPDATA"] = r"C:\Users\User\AppData\Local"
    if "systemprofile" in env.get("APPDATA", "").lower() or not env.get("APPDATA"):
        env["APPDATA"] = r"C:\Users\User\AppData\Roaming"

    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        shell=is_batch,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_sec,
        env=env
    )

def list_files(folder_id: Optional[str] = None, max_results: int = 100) -> Dict[str, Any]:
    """Listázza a megadott Google Drive mappa tartalmát (vagy a gyökeret)."""
    if not is_available():
        return {"success": False, "error": f"gdrive.cmd nem található a gépen: {GDRIVE_BIN}"}

    args = ["readonly", "ls"]
    if folder_id and str(folder_id).strip():
        args.append(str(folder_id).strip())
    args.extend(["--json", "--max", str(max_results)])

    try:
        res = _run_gdrive(args)
        if res.returncode != 0:
            return {"success": False, "error": res.stderr.strip() or f"Hiba kód: {res.returncode}"}

        raw_items = json.loads(res.stdout)
        folders = []
        files = []

        for item in raw_items:
            mtype = item.get("mimeType", "")
            is_folder = mtype == "application/vnd.google-apps.folder"
            sz_str = item.get("size", "0")
            try:
                sz_kb = max(1, round(int(sz_str) / 1024)) if sz_str and int(sz_str) > 0 else 0
            except Exception:
                sz_kb = 0

            entry = {
                "id": item.get("id"),
                "name": item.get("name"),
                "mime_type": mtype,
                "is_folder": is_folder,
                "size_kb": sz_kb,
                "modified": item.get("modifiedTime", "")
            }

            if is_folder:
                folders.append(entry)
            else:
                files.append(entry)

        # Rendezés név szerint
        folders.sort(key=lambda x: x["name"].lower())
        files.sort(key=lambda x: x["name"].lower())

        return {
            "success": True,
            "folder_id": folder_id,
            "folders": folders,
            "files": files,
            "total_count": len(folders) + len(files)
        }

    except subprocess.TimeoutExpired:
        return {"success": False, "error": "A Google Drive lekérdezés túllépte az időkorlátot (timeout)"}
    except Exception as e:
        return {"success": False, "error": str(e)}

def search_files(query: str, max_results: int = 30) -> Dict[str, Any]:
    """Keres a Google Drive felhős tárhelyen név alapján."""
    if not is_available():
        return {"success": False, "error": "gdrive.cmd nem elérhető"}

    clean_q = query.strip()
    if not clean_q:
        return list_files(max_results=max_results)

    args = ["readonly", "search", "--name-contains", clean_q, "--json", "--max", str(max_results)]

    try:
        res = _run_gdrive(args)
        if res.returncode != 0:
            return {"success": False, "error": res.stderr.strip() or f"Kód: {res.returncode}"}

        raw_items = json.loads(res.stdout)
        results = []
        for item in raw_items:
            mtype = item.get("mimeType", "")
            is_folder = mtype == "application/vnd.google-apps.folder"
            sz_str = item.get("size", "0")
            try:
                sz_kb = max(1, round(int(sz_str) / 1024)) if sz_str and int(sz_str) > 0 else 0
            except Exception:
                sz_kb = 0

            results.append({
                "id": item.get("id"),
                "name": item.get("name"),
                "mime_type": mtype,
                "is_folder": is_folder,
                "size_kb": sz_kb,
                "modified": item.get("modifiedTime", "")
            })

        return {"success": True, "query": clean_q, "results": results}

    except Exception as e:
        return {"success": False, "error": str(e)}

def download_or_export(file_id: str, file_name: str, mime_type: str = "") -> Dict[str, Any]:
    """
    Letölt vagy exportál egy Google Drive fájlt a helyi Attachments mappába,
    hogy a felhasználó azonnal csatolni tudja a promptjához.
    """
    if not is_available():
        return {"success": False, "error": "gdrive.cmd nem elérhető"}

    os.makedirs(ATTACHMENTS_DIR, exist_ok=True)
    base_name = os.path.basename(file_name)

    # 1. Google Workspace formátumok exportálása
    if "application/vnd.google-apps.document" in mime_type:
        safe_fn = f"{base_name}.docx" if not base_name.endswith(".docx") else base_name
        dest = os.path.join(ATTACHMENTS_DIR, safe_fn)
        args = ["readonly", "export", file_id, dest, "--format", "docx"]
    elif "application/vnd.google-apps.spreadsheet" in mime_type:
        safe_fn = f"{base_name}.xlsx" if not base_name.endswith(".xlsx") else base_name
        dest = os.path.join(ATTACHMENTS_DIR, safe_fn)
        args = ["readonly", "export", file_id, dest, "--format", "xlsx"]
    elif "application/vnd.google-apps.presentation" in mime_type:
        safe_fn = f"{base_name}.pdf" if not base_name.endswith(".pdf") else base_name
        dest = os.path.join(ATTACHMENTS_DIR, safe_fn)
        args = ["readonly", "export", file_id, dest, "--format", "pdf"]
    else:
        # 2. Normál bináris fájlok letöltése (PDF, DOCX, XLSX, TXT stb.)
        dest = os.path.join(ATTACHMENTS_DIR, base_name)
        args = ["readonly", "download", file_id, "--out", dest]

    try:
        res = _run_gdrive(args, timeout_sec=60)
        if res.returncode != 0:
            return {"success": False, "error": res.stderr.strip() or f"Export/Download hiba: {res.returncode}"}

        if not os.path.exists(dest):
            return {"success": False, "error": "A célfájl nem jött létre a lemezen a letöltés után."}

        sz_kb = max(1, round(os.path.getsize(dest) / 1024))
        return {
            "success": True,
            "path": dest,
            "name": os.path.basename(dest),
            "size_kb": sz_kb,
            "mime_type": mime_type
        }

    except Exception as e:
        return {"success": False, "error": str(e)}

if __name__ == "__main__":
    print("Testing GDriveCliBridge...")
    res = list_files(max_results=5)
    print("List result:", json.dumps(res, indent=2, ensure_ascii=False))

def list_recent_files(max_results: int = 30) -> Dict[str, Any]:
    """Lekérdezi a Google Drive-on nemrég módosított vagy megtekintett fájlokat (Recent)."""
    if not is_available():
        return {"success": False, "error": "gdrive.cmd nem elérhető"}

    args = ["readonly", "recent", "--json", "--max", str(max_results)]
    try:
        res = _run_gdrive(args)
        if res.returncode != 0:
            return {"success": False, "error": res.stderr.strip() or f"Kód: {res.returncode}"}

        raw_items = json.loads(res.stdout)
        results = []
        for item in raw_items:
            mtype = item.get("mimeType", "")
            is_folder = mtype == "application/vnd.google-apps.folder"
            sz_str = item.get("size", "0")
            try:
                sz_kb = max(1, round(int(sz_str) / 1024)) if sz_str and int(sz_str) > 0 else 0
            except Exception:
                sz_kb = 0

            results.append({
                "id": item.get("id"),
                "name": item.get("name"),
                "mime_type": mtype,
                "is_folder": is_folder,
                "size_kb": sz_kb,
                "modified": item.get("modifiedTime", ""),
                "viewed": item.get("viewedByMeTime", "")
            })

        return {"success": True, "results": results}
    except Exception as e:
        return {"success": False, "error": str(e)}


def download_to_path(file_id: str, dest_path: str) -> Dict[str, Any]:
    """Letölt egy Google Drive fájlt közvetlenül a megadott célútvonalra."""
    if not is_available():
        return {"success": False, "error": "gdrive.cmd nem elérhető"}
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    args = ["readonly", "download", str(file_id).strip(), "--out", dest_path]
    try:
        res = _run_gdrive(args, timeout_sec=90)
        if res.returncode != 0:
            return {"success": False, "error": res.stderr.strip() or f"Letöltési hiba: {res.returncode}"}
        if not os.path.exists(dest_path):
            return {"success": False, "error": "A letöltött fájl nem található a lemezen."}
        return {"success": True, "path": dest_path, "size_bytes": os.path.getsize(dest_path)}
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_file_info(file_id: str) -> Dict[str, Any]:
    """Lekérdezi egyetlen Drive fájl metaadatait (név, méret, mimeType)."""
    if not is_available() or not file_id:
        return {"id": file_id, "name": f"Drive_{file_id}", "size_bytes": 0, "mime_type": ""}
    try:
        res = _run_gdrive(["readonly", "info", str(file_id).strip(), "--json"], timeout_sec=15)
        if res.returncode == 0 and res.stdout.strip():
            info = json.loads(res.stdout)
            sz = 0
            try:
                sz = int(info.get("size") or 0)
            except Exception:
                sz = 0
            return {
                "id": info.get("id", file_id),
                "name": info.get("name") or f"Drive_{file_id}",
                "size_bytes": sz,
                "size_kb": round(sz / 1024, 1) if sz > 0 else 0,
                "mime_type": info.get("mimeType", ""),
                "web_link": info.get("webViewLink", "")
            }
    except Exception:
        pass
    return {"id": file_id, "name": f"Drive_{file_id}", "size_bytes": 0, "size_kb": 0, "mime_type": ""}


def get_files_metadata_batch(file_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """Párhuzamosan felold több Google Drive fájl-ID-t névre és méretre."""
    import concurrent.futures
    uniq_ids = [str(fid).strip() for fid in dict.fromkeys(file_ids or []) if fid and str(fid).strip()]
    if not uniq_ids:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        fut_map = {ex.submit(get_file_info, fid): fid for fid in uniq_ids[:40]}
        for fut in concurrent.futures.as_completed(fut_map):
            fid = fut_map[fut]
            try:
                out[fid] = fut.result()
            except Exception:
                out[fid] = {"id": fid, "name": f"Drive_{fid}", "size_bytes": 0, "size_kb": 0, "mime_type": ""}
    return out


def update_drive_file_content(file_id: str, local_file_path: str, mime_type: Optional[str] = None) -> Dict[str, Any]:
    """
    In-place frissíti a Google Drive-on lévő AI Studio fájlt (megtartja az ID-t és linket!).
    Kritikus védelem: AI Studio prompt esetén a MIME-típus kötelezően 'application/vnd.google-makersuite.prompt',
    hogy a webes Google AI Studio felületen a mentett prompt soha ne tűnjön el és azonnal megnyitható maradjon.
    """
    if not is_available():
        return {"success": False, "error": "gdrive.cmd nem elérhető"}
    if not file_id or not local_file_path or not os.path.exists(local_file_path):
        return {"success": False, "error": "Hiányzó file_id vagy helyi fájl."}

    # Cél MIME-típus meghatározása és automatikus felderítése
    target_mime = mime_type
    is_aistudio = False
    try:
        with open(local_file_path, "r", encoding="utf-8", errors="ignore") as f:
            head = f.read(1500)
            if any(k in head for k in ('"chunkedPrompt"', '"runSettings"', '"structured_prompt"', '"prompt_message"')):
                is_aistudio = True
    except Exception:
        pass

    if not target_mime:
        if is_aistudio or local_file_path.endswith(".prompt"):
            target_mime = "application/vnd.google-makersuite.prompt"
        else:
            existing_info = get_file_info(file_id)
            ex_mime = existing_info.get("mime_type")
            if ex_mime and ex_mime != "application/json":
                target_mime = ex_mime
            elif is_aistudio:
                target_mime = "application/vnd.google-makersuite.prompt"

    if is_aistudio and not target_mime:
        target_mime = "application/vnd.google-makersuite.prompt"

    # Fájlkiterjesztés felkészítése: ha AI Studio prompt és a helyi fájl .json kiterjesztésű,
    # hozzunk létre egy ideiglenes .prompt fájlt a feltöltéshez, hogy a gdrive CLI és a Drive API
    # soha ne kényszerítse az application/json típust a fájlra
    upload_path = local_file_path
    temp_prompt_path = None
    if target_mime == "application/vnd.google-makersuite.prompt" and not local_file_path.endswith(".prompt"):
        temp_prompt_path = os.path.splitext(local_file_path)[0] + ".prompt"
        try:
            import shutil
            shutil.copy2(local_file_path, temp_prompt_path)
            upload_path = temp_prompt_path
        except Exception:
            upload_path = local_file_path

    args = ["mutate", "update", str(file_id).strip(), upload_path]
    if target_mime:
        args.extend(["--mime-type", target_mime])

    try:
        res = _run_gdrive(args, timeout_sec=90)
        if temp_prompt_path and os.path.exists(temp_prompt_path) and temp_prompt_path != local_file_path:
            try:
                os.remove(temp_prompt_path)
            except Exception:
                pass

        if res.returncode != 0:
            return {"success": False, "error": res.stderr.strip() or res.stdout.strip() or f"Hiba kód: {res.returncode}"}
        return {"success": True, "file_id": file_id, "mime_type": target_mime, "output": res.stdout.strip()}
    except Exception as e:
        if temp_prompt_path and os.path.exists(temp_prompt_path) and temp_prompt_path != local_file_path:
            try:
                os.remove(temp_prompt_path)
            except Exception:
                pass
        return {"success": False, "error": str(e)}


def upload_ai_studio_prompt(
    local_file_path: str,
    parent_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Uploads a native AI Studio prompt file to Drive and returns its file metadata."""
    mime_type = "application/vnd.google-makersuite.prompt"
    if not is_available():
        return {"success": False, "error": "gdrive.cmd nem elérhető"}
    if not local_file_path or not os.path.isfile(local_file_path):
        return {"success": False, "error": "Hiányzó helyi AI Studio prompt fájl."}

    upload_path = local_file_path
    temp_prompt_path = None
    if not local_file_path.lower().endswith(".prompt"):
        import shutil
        temp_prompt_path = os.path.splitext(local_file_path)[0] + ".prompt"
        try:
            shutil.copy2(local_file_path, temp_prompt_path)
            upload_path = temp_prompt_path
        except Exception as e:
            return {"success": False, "error": f"Nem készíthető .prompt feltöltési fájl: {e}"}

    args = ["mutate", "upload", upload_path, "--mime-type", mime_type, "--json"]
    if parent_id:
        args.extend(["--parent", str(parent_id).strip()])
    try:
        res = _run_gdrive(args, timeout_sec=90)
        if res.returncode != 0:
            return {"success": False, "error": res.stderr.strip() or res.stdout.strip() or f"Hiba kód: {res.returncode}"}
        result = {}
        try:
            result = json.loads(res.stdout) if res.stdout.strip() else {}
        except json.JSONDecodeError:
            result = {}
        if isinstance(result, list):
            result = result[0] if result and isinstance(result[0], dict) else {}
        if not isinstance(result, dict):
            result = {}
        file_meta = result.get("file") if isinstance(result.get("file"), dict) else result
        file_id = str(file_meta.get("id") or file_meta.get("file_id") or "").strip()
        if not file_id:
            recent = _run_gdrive(["readonly", "recent", "--json", "--max", "40"], timeout_sec=30)
            if recent.returncode != 0:
                return {
                    "success": False,
                    "error": "Drive upload returned success, but the new file could not be verified: "
                    + (recent.stderr.strip() or recent.stdout.strip() or "recent-file lookup failed"),
                }
            try:
                recent_items = json.loads(recent.stdout)
            except json.JSONDecodeError as e:
                return {"success": False, "error": f"Drive upload succeeded but recent-file lookup returned invalid JSON: {e}"}
            if isinstance(recent_items, dict):
                recent_items = recent_items.get("files") or recent_items.get("results") or []
            if not isinstance(recent_items, list):
                recent_items = []
            file_name = os.path.basename(upload_path)
            candidates = [
                item for item in recent_items
                if isinstance(item, dict)
                and item.get("name") == file_name
                and (item.get("mimeType") or item.get("mime_type")) == mime_type
                and item.get("id")
            ]
            if not candidates:
                return {
                    "success": False,
                    "error": "Drive upload returned success, but the new AI Studio prompt could not be found in recent Drive files.",
                }
            candidates.sort(key=lambda item: str(item.get("modifiedTime") or ""), reverse=True)
            file_meta = candidates[0]
            file_id = str(file_meta.get("id") or "").strip()
        return {
            "success": True,
            "file_id": file_id,
            "name": file_meta.get("name") or os.path.basename(upload_path),
            "mime_type": file_meta.get("mimeType") or file_meta.get("mime_type") or mime_type,
            "web_link": file_meta.get("webViewLink") or "",
            "output": res.stdout.strip(),
        }
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        if temp_prompt_path and os.path.exists(temp_prompt_path):
            try:
                os.remove(temp_prompt_path)
            except OSError:
                pass


def list_ai_studio_chats(max_results: int = 120) -> Dict[str, Any]:
    """
    Automatikusan felderíti a Google Drive gyökerében, a 'Google AI Studio*' mappákban,
    a legutóbbi elemek között és a helyi szinkronizált Drive mappákban található összes AI Studio chatet.
    """
    chats_by_id: Dict[str, Dict[str, Any]] = {}

    def _add_cloud_item(item: Dict[str, Any], folder_label: str = "Drive"):
        mtype = item.get("mimeType", "") or item.get("mime_type", "")
        name = item.get("name", "")
        if mtype == "application/vnd.google-makersuite.prompt" or name.endswith(".prompt"):
            fid = item.get("id")
            if not fid:
                return
            try:
                sz_b = int(item.get("size") or 0)
            except Exception:
                sz_b = 0
            chats_by_id[fid] = {
                "source": "cloud",
                "id": fid,
                "name": name,
                "folder": folder_label,
                "mime_type": mtype,
                "size_kb": max(1, round(sz_b / 1024)) if sz_b > 0 else (item.get("size_kb") or 0),
                "modified": item.get("modifiedTime", "") or item.get("modified", ""),
                "web_link": item.get("webViewLink", f"https://aistudio.google.com/app/prompts?state=%7B%22ids%22:%5B%22{fid}%22%5D%7D")
            }

    last_cloud_err = None
    if is_available():
        try:
            r_root = _run_gdrive(["readonly", "ls", "--json", "--max", "200"], timeout_sec=25)
            if r_root.returncode == 0 and r_root.stdout.strip():
                root_items = json.loads(r_root.stdout)
                ai_folders = []
                for it in root_items:
                    _add_cloud_item(it, "Drive gyökér")
                    if it.get("mimeType") == "application/vnd.google-apps.folder" and "ai studio" in (it.get("name") or "").lower():
                        ai_folders.append((it.get("id"), it.get("name")))
                r_fsearch = _run_gdrive(["readonly", "search", "--name-contains", "Google AI Studio", "--type", "folder", "--json", "--max", "15"], timeout_sec=20)
                if r_fsearch.returncode == 0 and r_fsearch.stdout.strip():
                    for fit in json.loads(r_fsearch.stdout):
                        pair = (fit.get("id"), fit.get("name"))
                        if pair[0] and pair not in ai_folders:
                            ai_folders.append(pair)

                for fid, fname in ai_folders[:5]:
                    r_sub = _run_gdrive(["readonly", "ls", str(fid), "--json", "--max", str(max_results)], timeout_sec=25)
                    if r_sub.returncode == 0 and r_sub.stdout.strip():
                        for sub_it in json.loads(r_sub.stdout):
                            _add_cloud_item(sub_it, fname)
            elif r_root.returncode != 0:
                last_cloud_err = r_root.stderr.strip() or f"gdrive ls hiba: {r_root.returncode}"
        except Exception as e:
            last_cloud_err = str(e)

        try:
            r_rec = _run_gdrive(["readonly", "recent", "--json", "--max", "80"], timeout_sec=20)
            if r_rec.returncode == 0 and r_rec.stdout.strip():
                for rit in json.loads(r_rec.stdout):
                    _add_cloud_item(rit, "Drive legutóbbi")
            elif r_rec.returncode != 0 and not last_cloud_err:
                last_cloud_err = r_rec.stderr.strip() or f"gdrive recent hiba: {r_rec.returncode}"
        except Exception as e:
            if not last_cloud_err:
                last_cloud_err = str(e)
    else:
        last_cloud_err = f"gdrive bináris nem érhető el: {GDRIVE_BIN}"

    results = sorted(chats_by_id.values(), key=lambda x: x.get("modified", ""), reverse=True)

    seen_names = {r["name"].lower() for r in results}
    local_candidates = [
        (r"G:\My Drive", "Helyi Drive gyökér"),
        (r"G:\My Drive\Google AI Studio", "Google AI Studio (Helyi)"),
        (r"G:\My Drive\Google AI Studio (1)", "Google AI Studio (1) (Helyi)")
    ]
    for ldir, llabel in local_candidates:
        if os.path.exists(ldir):
            try:
                for fn in os.listdir(ldir):
                    fp = os.path.join(ldir, fn)
                    if not os.path.isfile(fp):
                        continue
                    ext = os.path.splitext(fn)[1].lower()
                    if ext in (".prompt", ".json", "") and fn.lower() not in seen_names:
                        if os.path.getsize(fp) > 200:
                            try:
                                with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                                    head = f.read(1200)
                                if any(k in head for k in ('"chunkedPrompt"', '"runSettings"', '"structured_prompt"', '"prompt_message"', '"contents"')):
                                    results.append({
                                        "source": "local",
                                        "id": None,
                                        "path": fp,
                                        "name": fn,
                                        "folder": llabel,
                                        "mime_type": "application/vnd.google-makersuite.prompt",
                                        "size_kb": max(1, round(os.path.getsize(fp) / 1024)),
                                        "modified": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.path.getmtime(fp))),
                                        "web_link": ""
                                    })
                                    seen_names.add(fn.lower())
                            except Exception:
                                pass
            except Exception:
                pass

    res = {"success": True, "chats": results, "count": len(results)}
    if not results and last_cloud_err:
        res["error"] = last_cloud_err
    return res

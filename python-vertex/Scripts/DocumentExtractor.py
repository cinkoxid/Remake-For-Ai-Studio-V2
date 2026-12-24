# ====================================================================================================
# VertexStudio - Enterprise Multi-Format Document Text Extractor
# DocumentExtractor.py
# Supports: .docx, .doc, .xlsx, .xls, .pdf, .txt, .md, .csv, .json, .yaml, .sql, .ps1, .py
# ====================================================================================================
import os
import sys
import re
from typing import Optional

def extract_document_text(file_path: str, max_chars: int = 600_000) -> str:
    """
    Kivonatolja a tiszta szöveges és strukturált tartalmat a megadott fájlból.
    Támogatja a modern Office (.docx, .xlsx), a klasszikus (.doc, .xls), a PDF (.pdf)
    és az összes forráskód / szövegformátumot.
    """
    clean_p = os.path.normpath(file_path)
    if not os.path.exists(clean_p):
        return f"[HIBA: A fájl nem található az elérési úton: {clean_p}]"

    ext = os.path.splitext(clean_p)[1].lower()

    # 1. Word dokumentumok (.docx)
    if ext == ".docx":
        try:
            import docx
            doc = docx.Document(clean_p)
            parts = []
            for p in doc.paragraphs:
                t = p.text.strip()
                if t:
                    parts.append(t)
            for table in doc.tables:
                t_lines = []
                for row in table.rows:
                    row_vals = [cell.text.replace("\n", " ").strip() for cell in row.cells]
                    t_lines.append("| " + " | ".join(row_vals) + " |")
                if t_lines:
                    parts.append("\n".join(t_lines))
            full_text = "\n\n".join(parts)
            return full_text[:max_chars] if len(full_text) > max_chars else full_text
        except Exception as e:
            return f"[DOCX Olvasási hiba: {e}]"

    # 2. Excel táblázatok (.xlsx)
    if ext == ".xlsx":
        try:
            import openpyxl
            wb = openpyxl.load_workbook(clean_p, read_only=True, data_only=True)
            parts = []
            for sname in wb.sheetnames:
                ws = wb[sname]
                rows = []
                for row in ws.iter_rows(values_only=True):
                    if any(v is not None for v in row):
                        row_vals = [str(v).replace("\n", " ").strip() if v is not None else "" for v in row[:40]]
                        rows.append("| " + " | ".join(row_vals) + " |")
                    if len(rows) >= 500:
                        rows.append("... [További sorok levágva] ...")
                        break
                if rows:
                    parts.append(f"### Munkalap: {sname}\n" + "\n".join(rows))
            wb.close()
            full_text = "\n\n".join(parts)
            return full_text[:max_chars] if len(full_text) > max_chars else full_text
        except Exception as e:
            return f"[XLSX Olvasási hiba: {e}]"

    # 3. Klasszikus Excel táblázatok (.xls)
    if ext == ".xls":
        try:
            import xlrd
            wb = xlrd.open_workbook(clean_p)
            parts = []
            for s in wb.sheets():
                rows = []
                max_r = min(s.nrows, 500)
                for r in range(max_r):
                    row_vals = [str(s.cell_value(r, c)).replace("\n", " ").strip() for c in range(min(s.ncols, 40))]
                    if any(row_vals):
                        rows.append("| " + " | ".join(row_vals) + " |")
                if rows:
                    parts.append(f"### Munkalap: {s.name}\n" + "\n".join(rows))
            full_text = "\n\n".join(parts)
            return full_text[:max_chars] if len(full_text) > max_chars else full_text
        except Exception as e:
            return f"[XLS Olvasási hiba: {e}]"

    # 4. PDF dokumentumok (.pdf)
    if ext == ".pdf":
        try:
            import fitz
            doc = fitz.open(clean_p)
            parts = []
            for p_idx, page in enumerate(doc):
                t = page.get_text().strip()
                if t:
                    parts.append(f"--- {p_idx + 1}. Oldal ---\n{t}")
            doc.close()
            full_text = "\n\n".join(parts)
            return full_text[:max_chars] if len(full_text) > max_chars else full_text
        except Exception as e:
            return f"[PDF Olvasási hiba: {e}]"

    # 5. Klasszikus Word (.doc)
    if ext == ".doc":
        try:
            # Win32 COM kísérlet
            import win32com.client
            word = win32com.client.Dispatch("Word.Application")
            word.Visible = False
            doc = word.Documents.Open(os.path.abspath(clean_p), ReadOnly=True)
            text = doc.Content.Text
            doc.Close(False)
            word.Quit()
            clean_t = text.strip()
            return clean_t[:max_chars] if len(clean_t) > max_chars else clean_t
        except Exception:
            # Fallback szövegextrakció nyers binárisból
            try:
                with open(clean_p, "rb") as f:
                    raw = f.read(max_chars * 2)
                words = re.findall(rb"[\x20-\x7E\xC0-\xFF]{4,}", raw)
                extracted = b"\n".join(words).decode("latin-1", errors="ignore")
                return f"[Kivonat bináris .doc fájlból]:\n{extracted[:max_chars]}"
            except Exception as e:
                return f"[DOC Olvasási hiba: {e}]"

    # 5b. Google Workspace parancsikonok (.gdoc, .gsheet, .gslides)
    if ext in (".gdoc", ".gsheet", ".gslides"):
        try:
            import json
            import tempfile
            from urllib.parse import urlparse, parse_qs

            with open(clean_p, "r", encoding="utf-8", errors="replace") as f:
                meta = json.load(f)
            doc_id = (meta.get("doc_id") or meta.get("resource_id") or "").strip()
            if not doc_id and meta.get("url"):
                u = str(meta["url"])
                qs = parse_qs(urlparse(u).query)
                if qs.get("id"):
                    doc_id = qs["id"][0].strip()
                else:
                    m = re.search(r"/d/([a-zA-Z0-9_-]+)", u)
                    if m:
                        doc_id = m.group(1)
            if not doc_id:
                return f"[{ext.upper()} Hiba: Nem található doc_id vagy url a parancsikonban]"

            script_dir = os.path.dirname(os.path.abspath(__file__))
            if script_dir not in sys.path:
                sys.path.insert(0, script_dir)
            import GDriveCliBridge as gd

            if not gd.is_available():
                return f"[{ext.upper()} Hiba: gdrive CLI nem elérhető a Google Drive exportáláshoz (doc_id={doc_id})]"

            with tempfile.TemporaryDirectory() as tmpdir:
                if ext == ".gdoc":
                    for fmt in ("md", "txt"):
                        tmp_out = os.path.join(tmpdir, f"export.{fmt}")
                        res = gd._run_gdrive(["readonly", "export", doc_id, tmp_out, "--format", fmt], timeout_sec=60)
                        if res.returncode == 0 and os.path.exists(tmp_out):
                            with open(tmp_out, "r", encoding="utf-8", errors="replace") as ef:
                                txt = ef.read()
                            return txt[:max_chars] if len(txt) > max_chars else txt
                    return f"[GDOC Export hiba: {res.stderr.strip() or res.returncode}]"
                elif ext == ".gsheet":
                    tmp_out = os.path.join(tmpdir, "export.xlsx")
                    res = gd._run_gdrive(["readonly", "export", doc_id, tmp_out, "--format", "xlsx"], timeout_sec=60)
                    if res.returncode == 0 and os.path.exists(tmp_out):
                        return extract_document_text(tmp_out, max_chars=max_chars)
                    return f"[GSHEET Export hiba: {res.stderr.strip() or res.returncode}]"
                else:
                    tmp_out = os.path.join(tmpdir, "export.pdf")
                    res = gd._run_gdrive(["readonly", "export", doc_id, tmp_out, "--format", "pdf"], timeout_sec=60)
                    if res.returncode == 0 and os.path.exists(tmp_out):
                        return extract_document_text(tmp_out, max_chars=max_chars)
                    return f"[GSLIDES Export hiba: {res.stderr.strip() or res.returncode}]"
        except Exception as e:
            return f"[{ext.upper()} Olvasási hiba: {e}]"

    # 6. Alapértelmezett forráskód és sima szövegfájlok
    try:
        with open(clean_p, "r", encoding="utf-8", errors="replace") as f:
            c = f.read(max_chars)
        return c
    except Exception as e:
        return f"[Szövegolvasási hiba: {e}]"

if __name__ == "__main__":
    if len(sys.argv) > 1:
        out = extract_document_text(sys.argv[1], max_chars=1000)
        print(f"Extracted ({len(out)} chars):\n{out[:300]}")
    else:
        print("Usage: python DocumentExtractor.py <filepath>")

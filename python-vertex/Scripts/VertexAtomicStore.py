"""
VertexAtomicStore.py - Nagy megb?zhat?s?g? tranzakci?s JSON ?llapotkezel? motor
Biztos?tja a folyamaton bel?li (threading.RLock) ?s folyamatok k?z?tti (Windows msvcrt.locking)
atomit?st, exponenci?lis backoff os.replace kezel?st ?s s?r?l?sv?delmet (Zero Silent Wipe).
"""

import os
import sys
import copy
import json
import time
import shutil
import random
import logging
import threading
from typing import Callable, Dict, Any, Optional

if os.name == "nt":
    import msvcrt
else:
    import fcntl

# Szigor? stderr napl?z?s: SOHA nem ?runk a sys.stdout-ra (MCP stdio JSON-RPC v?delem)
logger = logging.getLogger("PythonVertex.AtomicStore")
if not logger.handlers:
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(logging.Formatter("[%(asctime)s] [%(name)s] [%(levelname)s] %(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.WARNING)
    logger.propagate = False

_REGISTRY_LOCK = threading.Lock()
_STORES: Dict[str, "AtomicJsonStore"] = {}


def resolve_config_dir(script_file: str) -> str:
    """Megkeresi a hivatalos Config k?nyvt?rat, prioriz?lva a csomag gy?ker?t."""
    script_dir = os.path.dirname(os.path.abspath(script_file))
    package_root = os.path.abspath(os.path.join(script_dir, ".."))
    pkg_cfg = os.path.join(package_root, "Config")
    if os.path.exists(pkg_cfg):
        return pkg_cfg
    pharma_cfg = r"C:\Workspace\Config"
    if os.path.exists(pharma_cfg):
        return pharma_cfg
    os.makedirs(pkg_cfg, exist_ok=True)
    return pkg_cfg


def get_store(file_path: str, lock_timeout_sec: float = 12.0) -> "AtomicJsonStore":
    """Singleton t?rol?-p?ld?nyt ad vissza a megadott abszol?t f?jl?tvonalhoz."""
    canonical = os.path.normcase(os.path.abspath(file_path))
    with _REGISTRY_LOCK:
        if canonical not in _STORES:
            _STORES[canonical] = AtomicJsonStore(canonical, lock_timeout_sec=lock_timeout_sec)
        return _STORES[canonical]


class AtomicJsonStore:
    """
    Tranzakci?s JSON ?llapotkezel?:
    - Re-entr?ns sz?lz?rol?s (threading.RLock)
    - Re-entr?ns sz?l-lok?lis tranzakci?s ?llapot (_local.active_state)
    - Oper?ci?srendszer-szint? folyamatk?zi z?rol?s (Windows msvcrt / Unix flock)
    - Atomi tempf?jl ?r?s + fsync + exponenci?lis backoff os.replace (WinError 5/32 v?delem)
    - S?r?l?sv?delem: .corrupt_<timestamp>.bak k?sz?t?se hiba eset?n (Zero Silent Wipe)
    """

    def __init__(self, target_path: str, lock_timeout_sec: float = 12.0):
        self.target_path = os.path.normcase(os.path.abspath(target_path))
        self.lock_path = f"{self.target_path}.lock"
        self.lock_timeout_sec = float(lock_timeout_sec)
        self._rlock = threading.RLock()
        self._local = threading.local()

    def _acquire_os_lock(self) -> int:
        """Kik?ri az OS szint? kiz?r?lagos folyamatz?rat a .lock f?jlon."""
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        deadline = time.time() + self.lock_timeout_sec
        attempt = 0

        while True:
            attempt += 1
            fd = None
            try:
                fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o666)
                if os.name == "nt":
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except (IOError, OSError) as e:
                if fd is not None:
                    try:
                        os.close(fd)
                    except Exception:
                        pass
                fd = None

                if time.time() >= deadline:
                    logger.error(f"OS lock timeout ({self.lock_timeout_sec}s) on: {self.lock_path} ({e})")
                    raise TimeoutError(f"Nem sikerult megszerezni a folyamatzarat ({self.lock_path}): {e}")

                sleep_time = min(0.12, 0.01 * (1.35 ** min(attempt, 10))) + random.uniform(0.005, 0.015)
                time.sleep(sleep_time)

    def _release_os_lock(self, fd: int):
        """Elengedi az OS szint? folyamatz?rat ?s lez?rja a f?jlle?r?t."""
        try:
            if os.name == "nt":
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except Exception:
                    pass
            else:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except Exception:
                    pass
        finally:
            try:
                os.close(fd)
            except Exception:
                pass

    def _replace_with_backoff(self, tmp_path: str, target_path: str, max_attempts: int = 10):
        """Biztons?gos os.replace exponenci?lis backoffal Windows NTFS WinError 5/32 ellen."""
        last_exc = None
        for attempt in range(1, max_attempts + 1):
            try:
                os.replace(tmp_path, target_path)
                return
            except (PermissionError, OSError) as e:
                last_exc = e
                if attempt == max_attempts:
                    logger.error(f"os.replace vegleg elbukott ({attempt}/{max_attempts}) on {target_path}: {e}")
                    raise
                backoff = min(0.25, 0.015 * (1.4 ** attempt)) + random.uniform(0.005, 0.02)
                time.sleep(backoff)
        if last_exc:
            raise last_exc

    def _read_unlocked(self, default_factory: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
        """Kiolvassa a JSON f?jlt s?r?l?sv?delemmel ?s retry-val."""
        if not os.path.exists(self.target_path):
            return default_factory()

        for attempt in range(1, 6):
            try:
                with open(self.target_path, "r", encoding="utf-8-sig") as f:
                    content = f.read().strip()
                if not content:
                    return default_factory()
                return json.loads(content)
            except (PermissionError, OSError) as e:
                if attempt == 5:
                    logger.warning(f"Nem sikerult beolvasni a fajlt 5 kiserlet utan: {self.target_path}: {e}")
                    return default_factory()
                time.sleep(0.02 * attempt)
            except json.JSONDecodeError as jde:
                # Val?di JSON s?r?l?s ?szlel?se: SOHA nem null?zzuk n?m?n!
                corrupt_backup = f"{self.target_path}.corrupt_{int(time.time())}.bak"
                try:
                    shutil.copy2(self.target_path, corrupt_backup)
                    logger.critical(f"SERULT JSON FAJL ELESITVE: Mentve ide: {corrupt_backup}. Hiba: {jde}")
                except Exception:
                    pass
                return default_factory()

        return default_factory()

    def _write_unlocked(self, data: Dict[str, Any]):
        """Ki?rja az adatokat atomi m?don lemezre fsync v?delemmel."""
        os.makedirs(os.path.dirname(self.target_path), exist_ok=True)
        tmp_path = f"{self.target_path}.tmp_{os.getpid()}_{threading.get_ident()}_{random.randint(1000, 9999)}"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass
            self._replace_with_backoff(tmp_path, self.target_path)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

    def read(self, default_factory: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
        """Biztons?gos, izol?lt olvas?s a legfrissebb lemezes ?llapotb?l."""
        with self._rlock:
            active = getattr(self._local, "active_state", None)
            if active is not None:
                return copy.deepcopy(active)

            fd = self._acquire_os_lock()
            try:
                return self._read_unlocked(default_factory)
            finally:
                self._release_os_lock(fd)

    def transact(
        self,
        mutator: Callable[[Dict[str, Any]], Optional[bool]],
        default_factory: Callable[[], Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Teljes Read-Modify-Write ACID tranzakci?:
        - Ha a mutator False-szal t?r vissza, a tranzakci? rollback-el (nincs lemezre ?r?s).
        - Re-entr?ns: be?gyazott transact() h?v?sok ugyanazt a sz?l-lok?lis ?llapotot l?tj?k.
        """
        with self._rlock:
            depth = getattr(self._local, "depth", 0)

            if depth > 0:
                state = self._local.active_state
                should_save = mutator(state)
                if should_save is False:
                    self._local.rollback = True
                return copy.deepcopy(state)

            fd = self._acquire_os_lock()
            self._local.depth = 1
            self._local.rollback = False
            try:
                state = self._read_unlocked(default_factory)
                self._local.active_state = state

                should_save = mutator(state)
                if should_save is not False and not getattr(self._local, "rollback", False):
                    self._write_unlocked(state)

                return copy.deepcopy(state)
            finally:
                self._local.depth = 0
                self._local.active_state = None
                self._local.rollback = False
                self._release_os_lock(fd)

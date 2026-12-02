"""Uygulama içinden güncelleme: GitHub'daki 'Son sürüm'ü kontrol eder, indirir, kendini değiştirip yeniden başlar."""
from __future__ import annotations
import os
import re
import sys
import tempfile
import threading
import zipfile

import requests
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QMessageBox, QProgressDialog

from .selfupdate import APPLY_FLAG, MANUAL_URL, TMP_PREFIX, launch

REPO = "tolgaonaral-commits/oyun-cevirmen"
API = f"https://api.github.com/repos/{REPO}/releases/tags/latest"
ASSET = "OyunCevirmen-windows.zip"

try:
    from ._version import BUILD_SHA
except Exception:
    BUILD_SHA = "dev"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def current_version() -> str:
    return BUILD_SHA[:7] if BUILD_SHA != "dev" else "geliştirici (kaynak kod)"


def fetch_latest() -> dict:
    """{'sha':..., 'url':..., 'size':...} döner, hata olursa RuntimeError."""
    try:
        r = requests.get(API, timeout=10, headers={"Accept": "application/vnd.github+json"})
    except requests.RequestException as e:
        raise RuntimeError(f"İnternete bağlanılamadı: {e}") from e
    if r.status_code == 404:
        raise RuntimeError("Güncelleme sunucusu bulunamadı (GitHub deposu gizli olabilir).")
    if r.status_code != 200:
        raise RuntimeError(f"GitHub hatası: {r.status_code}")
    data = r.json()
    m = re.search(r"\b[0-9a-f]{40}\b", data.get("body") or "")
    asset = next((a for a in data.get("assets", []) if a.get("name") == ASSET), None)
    if not m or not asset:
        raise RuntimeError("Son sürüm bilgisi okunamadı.")
    return {"sha": m.group(), "url": asset["browser_download_url"], "size": asset.get("size", 0)}


class _Bus(QObject):
    checked = Signal(object)    # dict | Exception
    progress = Signal(int)      # yüzde
    downloaded = Signal(object)  # klasör yolu | Exception


class Updater:
    def __init__(self, notify, on_exit=lambda: None):
        self.notify = notify  # overlay toast fonksiyonu
        self.on_exit = on_exit  # kapanmadan önce (tepsi simgesini kaldırmak vb.)
        self.bus = _Bus()
        self.bus.checked.connect(self._on_checked)
        self.bus.progress.connect(self._on_progress)
        self.bus.downloaded.connect(self._on_downloaded)
        self.silent = True
        self.dlg = None
        self.cancelled = False
        self.busy = False

    # ---------- kontrol ----------
    def check(self, silent: bool):
        """silent=True: açılışta sessiz kontrol (sadece yeni sürüm varsa bildirir)."""
        if self.busy:
            return
        self.busy = True
        self.silent = silent
        if not silent:
            self.notify("Güncellemeler kontrol ediliyor…")

        def job():
            try:
                self.bus.checked.emit(fetch_latest())
            except Exception as e:
                self.bus.checked.emit(e)
        threading.Thread(target=job, daemon=True).start()

    def _on_checked(self, res):
        self.busy = False
        if isinstance(res, Exception):
            if not self.silent:
                QMessageBox.warning(None, "Güncelleme", str(res))
            return
        if BUILD_SHA != "dev" and res["sha"] == BUILD_SHA:
            if not self.silent:
                self.notify(f"✓ Zaten en güncel sürümdesin ({current_version()})")
            return
        if not is_frozen():
            if not self.silent:
                QMessageBox.information(None, "Güncelleme",
                                        "Kaynak koddan çalışıyorsun.\nGüncellemek için klasördeki update.bat'a çift tıkla.")
            return
        if self.silent:
            self.notify("🔔 Yeni sürüm var! Ç simgesi → Güncellemeleri kontrol et", 6000)
            return
        mb = round(res["size"] / 1_048_576)
        ok = QMessageBox.question(None, "Güncelleme",
                                  f"Yeni sürüm var ({res['sha'][:7]}).\nŞimdi indirip kurayım mı? (~{mb} MB)\n\n"
                                  "Uygulama kapanıp kendiliğinden yeniden açılacak.")
        if ok == QMessageBox.Yes:
            self._download(res)

    # ---------- indirme ----------
    def _download(self, info):
        self.busy = True
        self.cancelled = False
        self.dlg = QProgressDialog("Yeni sürüm indiriliyor…", "İptal", 0, 100)
        self.dlg.setWindowTitle("Oyun Çevirmen güncelleniyor")
        self.dlg.setWindowModality(Qt.ApplicationModal)
        self.dlg.setMinimumDuration(0)
        self.dlg.canceled.connect(lambda: setattr(self, "cancelled", True))
        self.dlg.show()

        def job():
            try:
                tmp = tempfile.mkdtemp(prefix=TMP_PREFIX)
                zpath = os.path.join(tmp, ASSET)
                with requests.get(info["url"], stream=True, timeout=30) as r:
                    r.raise_for_status()
                    total = int(r.headers.get("Content-Length") or info["size"] or 0)
                    done = 0
                    with open(zpath, "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            if self.cancelled:
                                raise RuntimeError("İptal edildi")
                            f.write(chunk)
                            done += len(chunk)
                            if total:
                                self.bus.progress.emit(int(done * 95 / total))
                out = os.path.join(tmp, "yeni")
                with zipfile.ZipFile(zpath) as z:
                    z.extractall(out)
                src = os.path.join(out, "OyunCevirmen")
                if not os.path.exists(os.path.join(src, "OyunCevirmen.exe")):
                    raise RuntimeError("İndirilen dosya bozuk görünüyor.")
                self.bus.progress.emit(100)
                self.bus.downloaded.emit((tmp, src))
            except Exception as e:
                self.bus.downloaded.emit(e)
        threading.Thread(target=job, daemon=True).start()

    def _on_progress(self, pct):
        if self.dlg:
            self.dlg.setValue(pct)

    def _on_downloaded(self, res):
        self.busy = False
        if self.dlg:
            self.dlg.close()
            self.dlg = None
        if isinstance(res, Exception):
            if str(res) != "İptal edildi":
                QMessageBox.warning(None, "Güncelleme", f"Güncelleme indirilemedi:\n{res}")
            return
        tmp, src = res
        self._install_and_restart(tmp, src)

    # ---------- kurulum ----------
    def _install_and_restart(self, tmp, src):
        """cmd/bat yok. Yeni exe'yi '--apply-update' ile başlatır, o da bizim kapanmamızı bekleyip
        dosyaları kopyalar ve uygulamayı yeniden açar (bkz. selfupdate.py)."""
        new_exe = os.path.join(src, "OyunCevirmen.exe")
        try:
            proc = launch([new_exe, APPLY_FLAG, str(os.getpid()), sys.executable], cwd=src)
        except Exception as e:
            QMessageBox.warning(None, "Güncelleme", f"Güncelleyici başlatılamadı:\n{e}")
            return
        self.busy = True
        self.notify("Güncelleniyor… uygulama birkaç saniye içinde yeniden açılacak", 5000)

        def finish():
            if proc.poll() not in (None, 0):  # güncelleyici hemen çöktüyse kapanma
                self.busy = False
                QMessageBox.warning(None, "Güncelleme", "Güncelleyici açılamadı. Yeni sürümü elle indirebilirsin:\n"
                                    + MANUAL_URL)
                return
            try:
                self.on_exit()
            finally:
                os._exit(0)
        QTimer.singleShot(1200, finish)

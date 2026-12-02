"""Kendini güncelleme adımı. cmd veya .bat kullanmaz, bu yüzden ekranda pencere açılmaz.

Akış:
 1) Eski sürüm yeni sürümü geçici klasöre indirip açar. Sonra yeni exe'yi şöyle başlatır ve kapanır:
        <geçici>\\OyunCevirmen.exe --apply-update <eski_pid> <eski_exe_yolu>
 2) Yeni exe (bu modül) şunları yapar:
    - eski sürümün kapanmasını bekler,
    - kendi dosyalarını eski klasörün üstüne kopyalar,
    - _internal içinde artık kullanılmayan dosyaları siler,
    - uygulamayı yeni haliyle "--updated" ile yeniden açar.
Sadece standart kütüphaneyi kullanır ve Qt yüklenmeden çalışır.
"""
from __future__ import annotations
import ctypes
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

APPLY_FLAG = "--apply-update"
UPDATED_FLAG = "--updated"
ELEVATED_FLAG = "--elevated"
TMP_PREFIX = "OyunCevirmen_update_"
MANUAL_URL = "https://github.com/tolgaonaral-commits/oyun-cevirmen/releases/download/latest/OyunCevirmen-windows.zip"
_DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def _log(msg: str):
    try:
        d = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "OyunCevirmen")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "log.txt"), "a", encoding="utf-8") as f:
            f.write(f"[güncelleme {time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except Exception:
        pass


def _message(text: str):
    if sys.platform == "win32":
        try:
            # MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST
            ctypes.windll.user32.MessageBoxW(None, text, "Oyun Çevirmen — güncelleme", 0x30 | 0x10000 | 0x40000)
            return
        except Exception:
            pass
    print(text, file=sys.stderr)


def clean_env() -> dict:
    """Başlatılan exe'nin kendini bağımsız bir PyInstaller uygulaması olarak açması için."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_") and k != "_MEIPASS2"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def launch(args: list, cwd: str | None = None) -> subprocess.Popen:
    """Konsol penceresi açmadan, bizden bağımsız bir süreç başlatır."""
    kw = dict(cwd=cwd, env=clean_env(), close_fds=True,
              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if sys.platform == "win32":
        kw["creationflags"] = _DETACHED
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(args, **kw)


def wait_for_pid(pid: int, timeout: float = 60) -> bool:
    """Süreç kapanınca True döner. Süre dolarsa False döner."""
    if sys.platform == "win32":
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.WaitForSingleObject.restype = ctypes.c_uint32
        k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not h:
            return True  # zaten kapanmış
        try:
            return k32.WaitForSingleObject(h, int(timeout * 1000)) == 0  # WAIT_OBJECT_0
        finally:
            k32.CloseHandle(h)
    end = time.time() + timeout
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.1)
    return False


def _writable(folder: str) -> bool:
    probe = os.path.join(folder, f".yazma_testi_{os.getpid()}")
    try:
        with open(probe, "w") as f:
            f.write("x")
        os.remove(probe)
        return True
    except OSError:
        return False


def _copy(s: str, d: str, tries: int = 40):
    """Antivirüs veya kapanmakta olan bir süreç dosyayı kısa süre kilitleyebilir, o yüzden tekrar dener."""
    for i in range(tries):
        try:
            shutil.copy2(s, d)
            return
        except OSError:
            if i == tries - 1:
                raise
            time.sleep(0.25)


def copy_tree(src: str, dst: str) -> int:
    n = 0
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        troot = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(troot, exist_ok=True)
        for name in files:
            _copy(os.path.join(root, name), os.path.join(troot, name))
            n += 1
    return n


def prune(src: str, dst: str, sub: str = "_internal") -> int:
    """dst/_internal içinde yeni sürümde artık olmayan dosyaları siler. Kullanıcı dosyalarına dokunmaz."""
    s, d = os.path.join(src, sub), os.path.join(dst, sub)
    if not (os.path.isdir(s) and os.path.isdir(d)):
        return 0
    removed = 0
    for root, dirs, files in os.walk(d, topdown=False):
        rel = os.path.relpath(root, d)
        for name in files:
            if not os.path.exists(os.path.join(s, rel, name)):
                try:
                    os.remove(os.path.join(root, name))
                    removed += 1
                except OSError:
                    pass
        for name in dirs:
            if not os.path.exists(os.path.join(s, rel, name)):
                try:
                    os.rmdir(os.path.join(root, name))
                except OSError:
                    pass
    return removed


def _same(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _run_as_admin(exe: str, args: list) -> bool:
    try:
        r = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, subprocess.list2cmdline(args), None, 1)
        return int(r) > 32
    except Exception:
        return False


def install(pid: int, old_exe: str, src: str, elevated: bool = False) -> int:
    """Güncellemeyi uygular. Testlerden doğrudan çağrılabilir."""
    dst = os.path.dirname(os.path.abspath(old_exe))
    new_exe = os.path.join(src, "OyunCevirmen.exe")
    _log(f"başladı: {src} -> {dst} (eski pid {pid})")
    if _same(src, dst):
        _log("kaynak ve hedef aynı klasör, atlandı")
        return 2
    if not wait_for_pid(pid, 60):
        _log("eski sürüm 60 sn içinde kapanmadı, yine de deneniyor")

    if not _writable(dst):
        if sys.platform == "win32" and not elevated:
            _log("klasöre yazılamıyor, yönetici izni isteniyor")
            if _run_as_admin(new_exe, [APPLY_FLAG, str(pid), old_exe, ELEVATED_FLAG]):
                return 0
        _message(f"Güncelleme kurulamadı: bu klasöre yazma izni yok:\n{dst}\n\n"
                 "Oyun Çevirmen klasörünü Belgeler veya Masaüstü gibi bir yere taşıyıp tekrar dene.")
        return 1

    try:
        n = copy_tree(src, dst)
        # exe'nin adı değiştirilmişse onu da güncelle
        if os.path.basename(old_exe).lower() != "oyuncevirmen.exe" and os.path.exists(new_exe):
            _copy(new_exe, old_exe)
        removed = prune(src, dst)
        _log(f"{n} dosya kopyalandı, {removed} eski dosya silindi")
    except Exception as e:
        _log("HATA: " + traceback.format_exc())
        _message(f"Güncelleme yarıda kaldı:\n{e}\n\n"
                 f"Yeni sürümü elle indirip klasörün üzerine çıkarman gerekebilir:\n{MANUAL_URL}")
        return 1

    target = old_exe if os.path.exists(old_exe) else os.path.join(dst, "OyunCevirmen.exe")
    try:
        if elevated and sys.platform == "win32":
            # Yönetici olarak açmamak için Explorer üzerinden normal kullanıcı olarak başlat
            launch(["explorer.exe", target], cwd=dst)
        else:
            launch([target, UPDATED_FLAG], cwd=dst)
        _log("yeni sürüm başlatıldı")
    except Exception as e:
        _log("yeniden başlatılamadı: " + repr(e))
        _message(f"Güncelleme tamamlandı ama uygulama açılamadı: {e}\nOyunCevirmen.exe'yi kendin açabilirsin.")
    return 0


def apply_update(argv: list) -> int:
    """'OyunCevirmen.exe --apply-update <pid> <eski_exe>' komutunun giriş noktası."""
    try:
        i = argv.index(APPLY_FLAG)
        pid, old_exe = int(argv[i + 1]), argv[i + 2]
    except (ValueError, IndexError):
        _log(f"geçersiz parametreler: {argv!r}")
        return 2
    src = os.path.dirname(os.path.abspath(sys.executable))
    try:
        return install(pid, old_exe, src, elevated=ELEVATED_FLAG in argv)
    except Exception:
        _log("beklenmeyen hata: " + traceback.format_exc())
        return 1


def cleanup_downloads(retries: int = 3, delay: float = 5.0, busy=lambda: False):
    """Önceki güncellemelerden %TEMP%'te kalan klasörleri siler. Arka planda çağrılır.
    busy() True dönerse (yeni bir indirme başladıysa) hiçbir şeye dokunmaz."""
    for attempt in range(retries):
        if busy():
            return
        left = []
        for p in glob.glob(os.path.join(tempfile.gettempdir(), TMP_PREFIX + "*")):
            shutil.rmtree(p, ignore_errors=True)
            if os.path.exists(p):
                left.append(p)
        if not left:
            return
        if attempt < retries - 1:
            time.sleep(delay)

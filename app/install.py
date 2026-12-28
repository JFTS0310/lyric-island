"""裝進電腦、移除。下載的 LyricIsland.exe 就是安裝檔：把自己放到固定的資料夾、加進開始功能表、登記到 Windows 的
「設定 → 應用程式」（移除時也是執行這個 exe，後面加 --uninstall）。

裝在 %LOCALAPPDATA%\\Programs\\LyricIsland：不用系統管理員，程式才能自己更新。放 C:\\Program Files 的話，安裝和每次更新都會跳
「你要允許此應用程式變更你的裝置嗎」。設定、行程、日曆網址在 %APPDATA%\\LyricIsland，跟程式分開，更新和重裝都不會動到。
"""
import ctypes
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg

import updater
import winutil

log = logging.getLogger("install")

TEST = os.environ.get("LYRIC_DATA")   # 開發用：全部放在那個資料夾，不碰真的開始功能表和已經裝好的那份
FROZEN = getattr(sys, "frozen", False)


def _programs():
    """開始功能表的「程式集」資料夾。"""
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 2, None, 0, buf)   # CSIDL_PROGRAMS
    return buf.value or os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs")


DIR = os.path.join(TEST or os.environ.get("LOCALAPPDATA", ""), "Programs", "LyricIsland")
EXE = os.path.join(DIR, "LyricIsland.exe")
MENU = os.path.join(TEST, "Menu") if TEST else _programs()
KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\LyricIsland" + ("-test" if TEST else "")
NAMES = {"zh": "歌詞靈動島", "en": "Lyric Island"}
# 移除時選「資料也刪掉」：只刪程式自己寫的這些，那個資料夾裡有別的東西就留著
OWN = ("config.json", "config.json.tmp", "gcal.txt", "gcal.txt.tmp", "gcal_cache.json", "gcal_cache.json.tmp", "agenda.json", "agenda.json.tmp", "gcal_poke", "link.json", "link.json.tmp", "wordlyrics.json", "log.txt", "fonts", "webview2")


def here():
    """現在跑的就是裝好的那份。"""
    try:
        return FROZEN and os.path.samefile(sys.executable, EXE)
    except OSError:
        return False


def installed():
    """裝好的那份是版本幾，沒裝回 0。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            v = int(winreg.QueryValueEx(k, "DisplayVersion")[0])
    except (OSError, ValueError):
        return 0
    return v if os.path.exists(EXE) else 0


def shortcut(path, target):
    """寫一個捷徑檔（.lnk）。"""
    ole = ctypes.oledll.ole32
    P = ctypes.c_void_p

    def guid(s):
        g = (ctypes.c_byte * 16)()
        ole.CLSIDFromString(ctypes.c_wchar_p(s), g)
        return g

    def call(obj, i, types, *a):   # COM 物件的第 i 個函式
        table = ctypes.cast(obj, ctypes.POINTER(P))[0]
        return ctypes.WINFUNCTYPE(ctypes.HRESULT, P, *types)(ctypes.cast(table, ctypes.POINTER(P))[i])(obj, *a)
    S = ctypes.c_wchar_p
    own = ctypes.windll.ole32.CoInitializeEx(None, 2) >= 0   # 這條執行緒已經用別種方式開過也沒關係
    link, file = P(), P()
    try:
        ole.CoCreateInstance(guid("{00021401-0000-0000-C000-000000000046}"), None, 1,
                             guid("{000214F9-0000-0000-C000-000000000046}"), ctypes.byref(link))   # IShellLinkW
        call(link, 20, [S], target)                          # SetPath
        call(link, 9, [S], os.path.dirname(target))          # SetWorkingDirectory
        call(link, 17, [S, ctypes.c_int], target, 0)         # SetIconLocation
        call(link, 0, [P, P], guid("{0000010B-0000-0000-C000-000000000046}"), ctypes.byref(file))   # 換成 IPersistFile
        call(file, 6, [S, ctypes.c_int], path, 1)            # Save
    finally:
        for o in (file, link):
            if o:
                call(o, 2, [])   # Release；回傳的是計數，不是錯誤碼
        if own:
            ctypes.windll.ole32.CoUninitialize()


def register(version, lang="zh"):
    """登記到 Windows 的「設定 → 應用程式」；第一次還會放進開始功能表（之後使用者自己刪掉就不再放回去）。"""
    first = not installed()
    name = NAMES[lang]
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
        for n, v in (("DisplayName", name), ("DisplayVersion", str(version)), ("DisplayIcon", EXE), ("Publisher", "lyric-island"), ("InstallLocation", DIR),
                     ("UninstallString", f'"{EXE}" --uninstall'), ("QuietUninstallString", f'"{EXE}" --uninstall --quiet'),
                     ("URLInfoAbout", "https://jfts0310.github.io/lyric-island/"), ("InstallDate", time.strftime("%Y%m%d"))):
            winreg.SetValueEx(k, n, 0, winreg.REG_SZ, v)
        for n, v in (("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", os.path.getsize(EXE) // 1024)):
            winreg.SetValueEx(k, n, 0, winreg.REG_DWORD, v)
    if first:
        try:
            os.makedirs(MENU, exist_ok=True)
            shortcut(os.path.join(MENU, name + ".lnk"), EXE)
        except OSError as e:   # 沒有捷徑還是能用，不要因為這樣裝不成
            log.warning("shortcut: %s", e)


def put(version, lang="zh"):
    """把現在這個 exe 裝進去，還不會開它。做不成丟 updater.Fail，原本裝好的那份（有的話）照舊。"""
    up = updater.Updater(version, None, EXE)
    try:
        os.makedirs(DIR, exist_ok=True)
        # 自己讀、自己寫：整個檔案複製的話，「從網路下載的」記號也會跟過去，之後每次開機自動啟動都跳警告
        with open(sys.executable, "rb") as a, open(up.new, "wb") as b:
            shutil.copyfileobj(a, b, 1 << 20)
            b.flush()
            os.fsync(b.fileno())
    except OSError as e:
        up._remove(up.new)
        raise updater.Fail("folder", e) from e
    try:
        up.check(version)
        if os.path.exists(EXE):
            up._remove(up.old)
            updater.swap(EXE, up.new, up.old)
        else:
            updater.move(up.new, EXE)
        register(version, lang)
    except (updater.Fail, OSError) as e:
        up._remove(up.new)
        raise e if isinstance(e, updater.Fail) else updater.Fail("folder", e)
    if not TEST and winutil.autostart_enabled():
        winutil.set_autostart(True, exe=EXE)
    log.info("installed %s", version)


def hand_over():
    """打開裝好的那份；它會等現在這個結束才開始。"""
    updater.spawn([EXE, *[a for a in sys.argv[1:] if a == "--local"], "--moved", "--after", str(updater.outer_pid())], cwd=DIR)


def at_start(version, auto, lang="zh"):
    """剛打開時：這個 exe 不是裝好的那份，就裝起來（auto，或裝好的比較舊）、換成開那一份，回 True（這個可以結束了）。"""
    have = installed()
    if here():
        if have != version:   # 剛更新過，或是使用者自己把 exe 放進這個資料夾
            register(version, lang)
        return False
    if "--moved" in sys.argv:   # 剛從下載的那份換過來，卻認不出自己是裝好的那份：就這樣用，不要一直互相打開
        log.warning("not at %s: %s", EXE, sys.executable)
        return False
    if have < version:
        if not (have or auto):
            return False
        try:
            put(version, lang)
        except updater.Fail as e:   # 裝不成就在原地用
            log.warning("install failed: %s", e)
            return False
    try:
        hand_over()
    except OSError as e:   # 裝好的那份被防毒擋住：先用手上這個
        log.warning("installed copy won't start: %s", e)
        return False
    return True


def _drop(path, tries=1):
    for i in range(tries):
        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            return True
        except FileNotFoundError:
            return True
        except OSError as e:
            if i == tries - 1:
                log.warning("left %s: %s", path, e)
                return False
            time.sleep(.5)


def remove(data=None):
    """移除程式；data 是資料夾的話，裡面程式自己寫的東西也刪掉。島要先結束。"""
    if not TEST:
        winutil.set_autostart(False)
    for n in NAMES.values():
        _drop(os.path.join(MENU, n + ".lnk"))
    if data:
        logging.shutdown()   # log.txt 開著刪不掉；之後也不要再寫，不然又會生出來
        logging.disable()
        for n in OWN:
            _drop(os.path.join(data, n), 20)   # 瀏覽器元件的程序晚幾秒才放開檔案
        try:
            os.rmdir(data)
        except OSError:
            pass
    stem = os.path.splitext(EXE)[0]
    for p in (stem + ".new.exe", stem + ".old"):
        _drop(p)
    if not here():
        _drop(EXE, 10)
    else:
        # 正在跑的 exe 不能刪，可以搬：先搬到暫存資料夾，這個程式結束後再刪。暫存在別的磁碟就搬不過去，留在原地等結束再刪
        temp = tempfile.gettempdir()
        gone = os.path.join(temp, f"LyricIsland-{os.getpid()}.exe")
        try:
            os.chdir(temp)   # 不要站在要刪的資料夾裡
            os.replace(EXE, gone)
        except OSError:
            gone = EXE
        try:
            subprocess.Popen(f'cmd /d /c "for /l %i in (1,1,30) do @(ping -n 2 127.0.0.1 >nul & del /f /q "{gone}" 2>nul & if not exist "{gone}" (rd "{DIR}" 2>nul & exit))"',
                             creationflags=0x08000000, close_fds=True, cwd=temp)
        except OSError as e:
            log.warning("exe left behind: %s", e)
    try:
        os.rmdir(DIR)
    except OSError:
        pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
    except OSError:
        pass


def uninstall(data, tr, stop, quiet=False):
    """「設定 → 應用程式 → 解除安裝」執行到這裡。stop() 請開著的島結束，成功回 True。"""
    title = tr("移除歌詞靈動島", "Remove Lyric Island")
    wipe = False
    if not quiet:
        r = winutil.ask(tr("設定、行程、待辦和捷徑也要一起刪掉嗎？\n\n"
                           "是：全部刪掉，救不回來\n否：只移除程式，以後重裝都還在\n取消：先不移除",
                           "Delete your settings, plans, to-dos and shortcuts too?\n\n"
                           "Yes: delete everything. This can't be undone\nNo: remove the app only and keep them for next time\nCancel: keep the app"), title)
        if r is None:
            return False
        wipe = r
    if not stop():
        if not quiet:
            winutil.message_box(tr("島還開著，沒辦法移除。先在螢幕右下角的圖示按右鍵 → 結束，再移除一次。",
                                   "Lyric Island is still running. Right-click its icon in the bottom-right corner, choose Quit, then remove it again."), title)
        return False
    remove(data if wipe else None)
    return True

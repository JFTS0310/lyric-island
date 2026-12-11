"""逐字時間的歌詞：從 QQ 音樂抓 QRC（每個字都有開始時間和長度），解密後轉成網頁看得懂的格式。

解密照 Lyricify Lyrics Helper（https://github.com/WXRIW/Lyricify-Lyrics-Helper ，Apache-2.0）的
Decrypter/Qrc/DESHelper.cs 改寫：QQ 音樂用的是自己變形的 3DES，再用 zlib 壓縮。
這些是 QQ 音樂的非官方介面，哪天改了就會抓不到；抓不到時網頁照舊用 LRCLIB 的逐行歌詞。
"""
import json
import logging
import re
import urllib.parse
import urllib.request
import zlib

log = logging.getLogger(__name__)
UA = "Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/63.0.3239.132 Safari/537.36"
KEY = b"!@#)(*$%123ZXC!@!@#)(NHL"

# ---------- QQ 音樂的 3DES（照 DESHelper.cs，位元運算一行一行對過） ----------
SBOX = [
    [14, 4, 13, 1, 2, 15, 11, 8, 3, 10, 6, 12, 5, 9, 0, 7, 0, 15, 7, 4, 14, 2, 13, 1, 10, 6, 12, 11, 9, 5, 3, 8,
     4, 1, 14, 8, 13, 6, 2, 11, 15, 12, 9, 7, 3, 10, 5, 0, 15, 12, 8, 2, 4, 9, 1, 7, 5, 11, 3, 14, 10, 0, 6, 13],
    [15, 1, 8, 14, 6, 11, 3, 4, 9, 7, 2, 13, 12, 0, 5, 10, 3, 13, 4, 7, 15, 2, 8, 15, 12, 0, 1, 10, 6, 9, 11, 5,
     0, 14, 7, 11, 10, 4, 13, 1, 5, 8, 12, 6, 9, 3, 2, 15, 13, 8, 10, 1, 3, 15, 4, 2, 11, 6, 7, 12, 0, 5, 14, 9],
    [10, 0, 9, 14, 6, 3, 15, 5, 1, 13, 12, 7, 11, 4, 2, 8, 13, 7, 0, 9, 3, 4, 6, 10, 2, 8, 5, 14, 12, 11, 15, 1,
     13, 6, 4, 9, 8, 15, 3, 0, 11, 1, 2, 12, 5, 10, 14, 7, 1, 10, 13, 0, 6, 9, 8, 7, 4, 15, 14, 3, 11, 5, 2, 12],
    [7, 13, 14, 3, 0, 6, 9, 10, 1, 2, 8, 5, 11, 12, 4, 15, 13, 8, 11, 5, 6, 15, 0, 3, 4, 7, 2, 12, 1, 10, 14, 9,
     10, 6, 9, 0, 12, 11, 7, 13, 15, 1, 3, 14, 5, 2, 8, 4, 3, 15, 0, 6, 10, 10, 13, 8, 9, 4, 5, 11, 12, 7, 2, 14],
    [2, 12, 4, 1, 7, 10, 11, 6, 8, 5, 3, 15, 13, 0, 14, 9, 14, 11, 2, 12, 4, 7, 13, 1, 5, 0, 15, 10, 3, 9, 8, 6,
     4, 2, 1, 11, 10, 13, 7, 8, 15, 9, 12, 5, 6, 3, 0, 14, 11, 8, 12, 7, 1, 14, 2, 13, 6, 15, 0, 9, 10, 4, 5, 3],
    [12, 1, 10, 15, 9, 2, 6, 8, 0, 13, 3, 4, 14, 7, 5, 11, 10, 15, 4, 2, 7, 12, 9, 5, 6, 1, 13, 14, 0, 11, 3, 8,
     9, 14, 15, 5, 2, 8, 12, 3, 7, 0, 4, 10, 1, 13, 11, 6, 4, 3, 2, 12, 9, 5, 15, 10, 11, 14, 1, 7, 6, 0, 8, 13],
    [4, 11, 2, 14, 15, 0, 8, 13, 3, 12, 9, 7, 5, 10, 6, 1, 13, 0, 11, 7, 4, 9, 1, 10, 14, 3, 5, 12, 2, 15, 8, 6,
     1, 4, 11, 13, 12, 3, 7, 14, 10, 15, 6, 8, 0, 5, 9, 2, 6, 11, 13, 8, 1, 4, 10, 7, 9, 5, 0, 15, 14, 2, 3, 12],
    [13, 2, 8, 4, 6, 15, 11, 1, 10, 9, 3, 14, 5, 0, 12, 7, 1, 15, 13, 8, 10, 3, 7, 4, 12, 5, 6, 11, 0, 14, 9, 2,
     7, 11, 4, 1, 9, 12, 14, 2, 0, 6, 10, 13, 15, 3, 5, 8, 2, 1, 14, 7, 4, 10, 8, 13, 15, 12, 9, 0, 3, 5, 6, 11],
]
M32 = 0xFFFFFFFF


def _bitnum(a, b, c, off=0):
    return ((a[off + b // 32 * 4 + 3 - b % 32 // 8] >> (7 - b % 8)) & 1) << c


def _bitnumintr(a, b, c):
    return ((a >> (31 - b)) & 1) << c


def _bitnumintl(a, b, c):
    return (((a << b) & 0x80000000) >> c) & M32


def _sboxbit(a):
    return (a & 0x20) | ((a & 0x1f) >> 1) | ((a & 0x01) << 4)


def _key_schedule(key, off, decrypt):
    shift = [1, 1, 2, 2, 2, 2, 2, 2, 1, 2, 2, 2, 2, 2, 2, 1]
    pc = [56, 48, 40, 32, 24, 16, 8, 0, 57, 49, 41, 33, 25, 17, 9, 1, 58, 50, 42, 34, 26, 18, 10, 2, 59, 51, 43, 35]
    pd = [62, 54, 46, 38, 30, 22, 14, 6, 61, 53, 45, 37, 29, 21, 13, 5, 60, 52, 44, 36, 28, 20, 12, 4, 27, 19, 11, 3]
    comp = [13, 16, 10, 23, 0, 4, 2, 27, 14, 5, 20, 9, 22, 18, 11, 3, 25, 7, 15, 6, 26, 19, 12, 1,
            40, 51, 30, 36, 46, 54, 29, 39, 50, 44, 32, 47, 43, 48, 38, 55, 33, 52, 45, 41, 49, 35, 28, 31]
    C = D = 0
    for i, j in zip(range(28), range(31, 3, -1)):
        C |= _bitnum(key, pc[i], j, off)
        D |= _bitnum(key, pd[i], j, off)
    sched = [[0] * 6 for _ in range(16)]
    for i in range(16):
        C = ((C << shift[i]) | (C >> (28 - shift[i]))) & 0xfffffff0
        D = ((D << shift[i]) | (D >> (28 - shift[i]))) & 0xfffffff0
        g = 15 - i if decrypt else i
        for j in range(24):
            sched[g][j // 8] |= _bitnumintr(C, comp[j], 7 - j % 8)
        for j in range(24, 48):
            sched[g][j // 8] |= _bitnumintr(D, comp[j] - 27, 7 - j % 8)
    return sched


IP0 = [57, 49, 41, 33, 25, 17, 9, 1, 59, 51, 43, 35, 27, 19, 11, 3, 61, 53, 45, 37, 29, 21, 13, 5, 63, 55, 47, 39, 31, 23, 15, 7]
IP1 = [56, 48, 40, 32, 24, 16, 8, 0, 58, 50, 42, 34, 26, 18, 10, 2, 60, 52, 44, 36, 28, 20, 12, 4, 62, 54, 46, 38, 30, 22, 14, 6]
PERM = [15, 6, 19, 20, 28, 11, 27, 16, 0, 14, 22, 25, 4, 17, 30, 9, 1, 7, 23, 13, 31, 26, 2, 8, 18, 12, 29, 5, 21, 10, 3, 24]


def _f(state, key):
    s = state
    t1 = (_bitnumintl(s, 31, 0) | ((s & 0xf0000000) >> 1) | _bitnumintl(s, 4, 5) | _bitnumintl(s, 3, 6) |
          ((s & 0x0f000000) >> 3) | _bitnumintl(s, 8, 11) | _bitnumintl(s, 7, 12) | ((s & 0x00f00000) >> 5) |
          _bitnumintl(s, 12, 17) | _bitnumintl(s, 11, 18) | ((s & 0x000f0000) >> 7) | _bitnumintl(s, 16, 23))
    t2 = (_bitnumintl(s, 15, 0) | ((s & 0x0000f000) << 15) | _bitnumintl(s, 20, 5) | _bitnumintl(s, 19, 6) |
          ((s & 0x00000f00) << 13) | _bitnumintl(s, 24, 11) | _bitnumintl(s, 23, 12) | ((s & 0x000000f0) << 11) |
          _bitnumintl(s, 28, 17) | _bitnumintl(s, 27, 18) | ((s & 0x0000000f) << 9) | _bitnumintl(s, 0, 23))
    t1 &= M32
    t2 &= M32
    L = [(t1 >> 24) & 255, (t1 >> 16) & 255, (t1 >> 8) & 255, (t2 >> 24) & 255, (t2 >> 16) & 255, (t2 >> 8) & 255]
    L = [L[k] ^ key[k] for k in range(6)]
    s = ((SBOX[0][_sboxbit(L[0] >> 2)] << 28) |
         (SBOX[1][_sboxbit(((L[0] & 3) << 4) | (L[1] >> 4))] << 24) |
         (SBOX[2][_sboxbit(((L[1] & 0x0f) << 2) | (L[2] >> 6))] << 20) |
         (SBOX[3][_sboxbit(L[2] & 0x3f)] << 16) |
         (SBOX[4][_sboxbit(L[3] >> 2)] << 12) |
         (SBOX[5][_sboxbit(((L[3] & 3) << 4) | (L[4] >> 4))] << 8) |
         (SBOX[6][_sboxbit(((L[4] & 0x0f) << 2) | (L[5] >> 6))] << 4) |
         SBOX[7][_sboxbit(L[5] & 0x3f)])
    out = 0
    for c, b in enumerate(PERM):
        out |= _bitnumintl(s, b, c)
    return out & M32


def _crypt(block, key):
    s0 = s1 = 0
    for c, b in zip(range(31, -1, -1), IP0):
        s0 |= _bitnum(block, b, c)
    for c, b in zip(range(31, -1, -1), IP1):
        s1 |= _bitnum(block, b, c)
    for i in range(15):
        s0, s1 = s1, _f(s1, key[i]) ^ s0
    s0 = _f(s1, key[15]) ^ s0
    out = bytearray(8)
    # InvIP：第 k 個位元組的第 7..0 位依序取 state[1]/state[0] 的第 (n, n, n+8, n+8, …) 位
    for byte, n in ((3, 7), (2, 6), (1, 5), (0, 4), (7, 3), (6, 2), (5, 1), (4, 0)):
        out[byte] = (_bitnumintr(s1, n, 7) | _bitnumintr(s0, n, 6) | _bitnumintr(s1, n + 8, 5) | _bitnumintr(s0, n + 8, 4) |
                     _bitnumintr(s1, n + 16, 3) | _bitnumintr(s0, n + 16, 2) | _bitnumintr(s1, n + 24, 1) | _bitnumintr(s0, n + 24, 0))
    return bytes(out)


_SCHED = None


def decrypt(hex_text):
    """QQ 音樂 lyric_download 回傳的十六進位字串 → QRC 原文。"""
    global _SCHED
    if _SCHED is None:
        # 解密：三把子金鑰的順序反過來，中間那把用加密的排程（照 TripleDESKeySetup）
        _SCHED = [_key_schedule(KEY, 16, True), _key_schedule(KEY, 8, False), _key_schedule(KEY, 0, True)]
    data = bytes.fromhex(hex_text)
    out = bytearray()
    for i in range(0, len(data) - 7, 8):
        b = data[i:i + 8]
        for k in _SCHED:
            b = _crypt(b, k)
        out += b
    text = zlib.decompress(bytes(out)).decode("utf-8", "replace")
    return text.lstrip("﻿")


# ---------- 搜尋、下載 ----------
def _post(url, body, form=False):
    data = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={
        "User-Agent": UA, "Referer": "https://c.y.qq.com/",
        "Content-Type": "application/x-www-form-urlencoded" if form else "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read().decode("utf-8", "replace")


MOBILE = "music.search.SearchCgiService.DoSearchForQQMusicMobile"


class RateLimited(Exception):
    """QQ 音樂一下查太多次會暫時回 2001，等幾秒再試。"""


def search(keyword):
    """用 QQ 音樂手機版的搜尋（電腦版的匿名搜尋會回 2001）。參數照 Lyricify 的 SearchMobileAsync（使用者 12-10 同意）。"""
    body = {"comm": {"ct": "11", "v": "20080508", "tmeLoginType": "0", "tmeLoginMethod": "0"},
            MOBILE: {"module": "music.search.SearchCgiService", "method": "DoSearchForQQMusicMobile",
                     "param": {"query": keyword, "highlight": 1, "searchid": "", "sub_searchid": 0, "search_type": 0,
                               "nqc_flag": 0, "sin": 0, "ein": 30, "page_num": 1, "num_per_page": 10, "cat": 2, "grp": 1,
                               "remoteplace": "", "from": "", "multi_zhida": 1, "sem": 0, "related_data": "", "ambi_data": ""}}}
    req = urllib.request.Request("https://u6.y.qq.com/cgi-bin/musicu.fcg", data=json.dumps(body).encode(), headers={
        "User-Agent": "QQMusic 20080508(android)", "Accept": "*/*", "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=10) as r:
        j = json.loads(r.read().decode("utf-8", "replace"))
    if (j.get(MOBILE) or {}).get("code") == 2001:
        raise RateLimited()
    songs = (((j.get(MOBILE) or {}).get("data") or {}).get("body") or {}).get("item_song") or []
    clean = lambda x: (x or "").replace("<em>", "").replace("</em>", "")
    return [{"id": s.get("id"), "name": clean(s.get("name") or s.get("title")), "dur": s.get("interval") or 0,
             "artists": [clean(a.get("name")) for a in s.get("singer") or []], "album": clean((s.get("album") or {}).get("name"))}
            for s in songs]


def qrc_of(song_id):
    x = _post("https://c.y.qq.com/qqmusic/fcgi-bin/lyric_download.fcg",
              {"version": "15", "miniversion": "82", "lrctype": "4", "musicid": str(song_id)}, form=True)
    x = x.replace("<!--", "").replace("-->", "")
    m = re.search(r"<content[^>]*>\s*(?:<!\[CDATA\[)?([0-9A-Fa-f]+)", x)
    if not m:
        return None
    text = decrypt(m.group(1))
    m = re.search(r'LyricContent="(.*?)"\s*/>', text, re.S)
    return (m.group(1) if m else text).replace("&#10;", "\n").replace("&quot;", '"').replace("&amp;", "&")


def to_lrc(qrc):
    """QRC「[行開始,行長度]字(開始,長度)字(開始,長度)」→ 網頁的 parseLRC 認得的「[mm:ss.xx]<mm:ss.xx>字<mm:ss.xx>字」。"""
    def ts(ms):
        ms = max(0, int(ms))
        return f"{ms // 60000:02d}:{ms % 60000 / 1000:05.2f}"
    out = []
    for line in qrc.splitlines():
        m = re.match(r"\[(\d+),(\d+)\](.*)", line.strip())
        if not m:
            continue
        words = re.findall(r"(.*?)\((\d+),(\d+)\)", m.group(3))
        if not words:
            continue
        out.append(f"[{ts(m.group(1))}]" + "".join(f"<{ts(st)}>{w}" for w, st, _ in words))
    return "\n".join(out)


def _norm(s):
    return re.sub(r"[\s\-_()（）\[\]【】'\"·・.,，。!?！？]+", "", (s or "").lower())


# Spotify 的歌名常帶版本說明：「Hotel California - 2013 Remaster」「渡口 - Remastered」「Sparkle - Original Version」
# 「汝、星のごとく -たったひとつの光-」「Song (feat. X)」；QQ 音樂上通常只有歌名本身
_SUFFIX = re.compile(r"\s+-\s+.*$|\s*[(（\[【][^)）\]】]*[)）\]】]\s*$|\s+-[^-]+-\s*$")


def base_title(t):
    t = (t or "").strip()
    for _ in range(3):
        b = _SUFFIX.sub("", t).strip()
        if b == t or not b:
            break
        t = b
    return t


def find(title, artist, dur, simp=None):
    """找最符合的歌（歌名一樣、歌手有一個對得上、長度差 4 秒內），回傳逐字歌詞（LRC 格式）或 None。
    simp：(簡體歌名, 簡體歌手)。Windows 給的歌名常是繁體，QQ 音樂存簡體。查太多次會丟 RateLimited。"""
    tries = [(title, artist)]
    if simp and simp[0]:
        tries.insert(0, simp)
    for t, a in list(tries):
        b = base_title(t)
        if b and b != t:
            tries.append((b, a))
    seen = set()
    for t, a in tries:
        q = f"{t} {a}".strip()
        if q in seen:
            continue
        seen.add(q)
        try:
            cands = search(q)
        except RateLimited:
            raise
        except Exception as e:  # noqa: BLE001
            log.info("qq search failed: %s", e)
            return None
        nt, na = _norm(t), _norm(a)
        best = None
        for c in cands:
            if _norm(c["name"]) != nt and not _norm(c["name"]).startswith(nt):
                continue
            if na and not any(_norm(x) and (_norm(x) in na or na in _norm(x)) for x in c["artists"]):
                continue
            if dur and c["dur"] and abs(c["dur"] - dur) > 4:
                continue
            best = c
            break
        if best:
            try:
                q = qrc_of(best["id"])
            except Exception as e:  # noqa: BLE001
                log.info("qq lyric failed: %s", e)
                return None
            lrc = to_lrc(q) if q else ""
            if lrc.count("\n") >= 3:
                return {"lrc": lrc, "source": "QQ", "id": best["id"]}
    return None

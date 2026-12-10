"""聽電腦正在播的聲音（WASAPI loopback），算出整體能量和大鼓、小鼓、鈸的拍點。

網頁每 33ms 來拿一次：e 是 0～1 的能量；kick／snare／hat 是 [到目前為止的次數, 這一下的強度]，
次數變了網頁就觸發一次效果。抓不到聲音裝置時 ok 是 False，網頁改回模擬鼓點。
"""
import collections
import logging
import math
import threading
import time

import numpy as np
import pyaudiowpatch as pyaudio

log = logging.getLogger(__name__)

N, HOP = 1024, 512
# 頻帶（Hz）、門檻倍數、最短間隔（秒）
BANDS = {
    "kick": ([(40, 130)], 1.6, 0.20),
    "snare": ([(1800, 5000)], 2.4, 0.18),
    "hat": ([(6000, 14000)], 2.0, 0.09),
}


class _Band:
    def __init__(self, k, gap):
        self.k, self.gap = k, gap
        self.prev = None
        self.mean, self.var = 0.0, 0.01
        self.last = -9.0
        self.count, self.strength = 0, 0.0

    def feed(self, energy, now, a):
        e = math.log10(1e-10 + energy)
        flux = 0.0 if self.prev is None else max(0.0, e - self.prev)
        self.prev = e
        sd = math.sqrt(self.var)
        thr = self.mean + self.k * sd + 0.02
        hit = flux > thr and now - self.last >= self.gap
        # 平均和變異數用約 1.5 秒的指數平均，音樂變大聲或變小聲時門檻會跟著調
        self.mean += a * (flux - self.mean)
        self.var += a * ((flux - self.mean) ** 2 - self.var)
        if hit:
            self.last = now
            self.count += 1
            self.strength = float(min(1.0, max(0.35, 0.35 + (flux - thr) / (3 * sd + 1e-6))))


class Analyzer:
    """把單聲道的聲音一段一段餵進來，每 HOP 個樣本算一次能量和三個頻帶的拍點。"""

    def __init__(self, sr):
        self.sr = sr
        freqs = np.fft.rfftfreq(N, 1 / sr)
        self.masks = {name: np.zeros_like(freqs, dtype=bool) for name in BANDS}
        for name, (ranges, _, _) in BANDS.items():
            for lo, hi in ranges:
                self.masks[name] |= (freqs >= lo) & (freqs < hi)
        self.win = np.hanning(N).astype(np.float32)
        self.a = HOP / sr / 1.5
        self.ring = np.zeros(N, dtype=np.float32)
        self.have, self.peak, self.st = 0, 1e-3, 0.0
        self.energy = 0.0
        self.bands = {name: _Band(k, gap) for name, (_, k, gap) in BANDS.items()}

    def feed(self, mono, now):
        for i in range(0, len(mono), HOP):
            chunk = mono[i:i + HOP]
            self.ring = np.concatenate([self.ring[len(chunk):], chunk])
            self.have += len(chunk)
            if self.have < HOP:
                continue
            self.have = 0
            t = now + i / self.sr
            rms = float(np.sqrt(np.mean(self.ring ** 2)))
            spec = np.abs(np.fft.rfft(self.ring * self.win)) ** 2
            # 能量：約 0.3 秒的平均音量，跟最近約 8 秒裡最大的比，小聲的歌效果也看得出來
            dt_ = HOP / self.sr
            self.st += (rms - self.st) * (1 - math.exp(-dt_ / 0.3))
            self.peak = max(self.st, self.peak * math.exp(-dt_ / 8))
            target = 0.0 if rms < 2e-4 else min(1.0, self.st / (self.peak + 1e-6))
            self.energy += (target - self.energy) * 0.12
            if rms >= 2e-4:
                for name, band in self.bands.items():
                    band.feed(float(spec[self.masks[name]].sum()), t, self.a)


class BeatDetector:
    def __init__(self):
        self.lock = threading.Lock()
        self.ok = False
        self.an = None
        self.last_audio = 0.0
        self.q = collections.deque(maxlen=200)
        threading.Thread(target=self._run, name="beat", daemon=True).start()

    def snapshot(self):
        with self.lock:
            # 超過 0.3 秒沒有聲音資料（暫停時 Windows 不送資料）：能量慢慢歸零
            an = self.an
            if an is None:
                return {"ok": False, "e": 0, "kick": [0, 0], "snare": [0, 0], "hat": [0, 0]}
            silent = time.monotonic() - self.last_audio > 0.3
            e = 0.0 if silent else an.energy
            return {"ok": self.ok, "e": round(e, 3),
                    **{n: [b.count, round(b.strength, 3)] for n, b in an.bands.items()}}

    def _run(self):
        pa = None
        while True:
            try:
                pa = pa or pyaudio.PyAudio()
                dev = pa.get_default_wasapi_loopback()
                self._listen(pa, dev)
            except Exception as e:  # noqa: BLE001
                log.warning("audio capture failed: %s", e)
                with self.lock:
                    self.ok = False
                try:
                    pa and pa.terminate()
                except Exception:  # noqa: BLE001
                    pass
                pa = None
                time.sleep(3)

    def _listen(self, pa, dev):
        sr, ch = int(dev["defaultSampleRate"]), max(1, int(dev["maxInputChannels"]))
        an = Analyzer(sr)
        with self.lock:
            # 換裝置時沿用原本的次數，網頁才不會把次數變小當成一次拍點
            if self.an is not None:
                for name, band in an.bands.items():
                    band.count = self.an.bands[name].count
            self.an = an

        def cb(data, frames, info, status):
            self.q.append(np.frombuffer(data, dtype=np.float32))
            return (None, pyaudio.paContinue)

        stream = pa.open(format=pyaudio.paFloat32, channels=ch, rate=sr, input=True,
                         input_device_index=dev["index"], frames_per_buffer=HOP, stream_callback=cb)
        log.info("listening to %s (%d Hz, %d ch)", dev["name"], sr, ch)
        with self.lock:
            self.ok = True
        checked = time.monotonic()
        try:
            while stream.is_active():
                # 每 2 秒看一下預設喇叭有沒有換（插耳機之類），換了就重開
                if time.monotonic() - checked > 2:
                    checked = time.monotonic()
                    if pa.get_default_wasapi_loopback()["index"] != dev["index"]:
                        log.info("default output changed")
                        return
                if not self.q:
                    time.sleep(0.005)
                    continue
                x = self.q.popleft()
                mono = x.reshape(-1, ch).mean(axis=1) if ch > 1 else x
                with self.lock:
                    self.last_audio = time.monotonic()
                    an.feed(mono, self.last_audio)
        finally:
            try:
                stream.stop_stream()
                stream.close()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    b = BeatDetector()
    for _ in range(20):
        time.sleep(0.5)
        print(b.snapshot())

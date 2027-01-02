// 住在島上的小貓：島就是牠的紙箱，從左端探出頭，手搭在島的下緣。只管畫；什麼時候換心情由 index.html 的 petMood 決定
// 姿勢都取整成幾格，畫過的就重複用，整天開著也不會一直重算。回傳幾毫秒後要再畫一次
const Pet = (() => {
  const W = 62, UP = 12, DOWN = 8, X = 31, CELL = 2, S = .56, { cat } = Pixel.kit, P = Mochi.pose, half = v => v > .6 ? 1 : v > .15 ? .5 : 0, blink = t => t % 4.6 < .16 || (t % 13.8 > 5 && t % 13.8 < 5.14) ? 0 : 1, flip2 = (t, n) => Math.floor(t * n) % 2;
  const around = t => [[0, 0], [1, 0], [1, 0], [0, 0], [-1, 0], [0, 0]][Math.floor(t / 2.6) % 6];
  const yay = t => ({ p: P.yay(flip2(t, 8) ? .14 : .43), y: 20 - [0, 3, 5, 3][Math.floor(t * 12) % 4], eye: -1, open: 1, up: 1, ms: 70 });
  // free：滑鼠靠近時可以轉頭看
  const MOOD = {
    look: t => ({ p: P.tap(0), look: around(t), eye: blink(t), free: 1, ms: 120 }),
    read: t => ({ p: P.tap(0), look: [1, 0], eye: blink(t), ms: 120 }),   // 島上有話要說：看著字
    // 拍 12 下、停 4 下只點頭，才不會整首歌一直揮
    beat: t => { const n = Math.floor(t * 92 / 60), M = Mochi.hands(t, 92), rest = n % 16 > 11, f = t * 92 / 60 - n; return { p: P.tap(0, rest ? 0 : half(M.L), rest ? 0 : half(M.R), f < .3 ? 1 : 0), look: [.5, 0], eye: rest ? -1 : blink(t), free: !rest, ms: 70 }; },
    scared: t => { const p = P.tap(0), s = flip2(t, 16) ? 1 : -1; p.h[0] += s; p.h[1] += 1; return { p, look: [1, 0], eye: 1, open: 1, ms: 60 }; },
    worry: t => ({ p: P.tap(0), look: [1, 0], eye: blink(t), open: 1, ms: 120 }),
    yay, ring: yay,
    // Claude 在等你：朝小圓那邊招手（side：1 右、-1 左）
    call: (t, o) => { const p = P.tap(0), s = o.side || 1, a = [s * (20.5 + flip2(t, 5) * 2.4), -15 + flip2(t, 5), s * 17, -2, 1]; if (s > 0) p.r = a; else p.l = a; p.h[0] -= s * 2; return { p, look: [s, 0], eye: blink(t), open: 1, ms: 90 }; },
    // 拖著島走：兩手抓緊、耳朵往後貼，頭被甩在後面（v：往哪邊、多快，-2～2）
    hold: (t, o) => { const p = P.tap(0), v = o.v ?? Math.round(Math.sin(t * 3) * 2); p.l = [-8, 1.5, -9, -.5, 0]; p.r = [8, 1.5, 9, -.5, 0]; p.h[0] -= v * 1.8; p.h[1] += 2; p.ear = v ? .45 : .2; return { p, look: [Math.sign(v), 0], eye: 1, open: v ? 1 : 0, ms: 50 }; },
    phew: () => { const p = P.tap(0); p.h[1] += 1; return { p, eye: -1, ms: 120 }; },
    // 計時：下巴靠著、安靜陪著，偶爾瞄一眼時間
    focus: t => { const p = P.droop(0); p.h[1] -= 2; p.r[1] -= 1.5; p.ear = .1; return { p, look: [t % 12 > 10 ? 1 : 0, 0], eye: t % 6 < .2 ? 0 : 1, ms: 200 }; },
    tired: t => ({ p: P.tap(0), look: around(t), eye: t % 5 < .5 ? 0 : 1, half: 1, free: 1, ms: 160 }),
    yawn: t => { const p = P.tap(0), u = t % 2.6, on = u > .3 && u < 2.1; if (on) { p.h[1] -= 1.8; p.ear = .3; } return { p, eye: 0, open: on ? 2 : 0, ms: 100 }; },
    sleep: t => { const p = P.droop(0); if (flip2(t, 1 / 1.6)) p.h[1] += 1; return { p, eye: 0, z: Math.floor(t * 2) % 8, ms: 500 }; },
  };
  // 耳機：右半邊的格子（左半邊照鏡子），外面自動描一圈邊。頭帶從耳朵後面繞過去，只看得到兩耳中間那段
  const BAND = [[0, -9, 4, 2]], CUP = [[9, -2, 3, 6]], LIT = [[11, -1, 1, 3]];
  const phones = (c, p, k, cx, by, low, ink) => {
    const x0 = Math.round(p.h[0] * S), y0 = Math.round(p.h[1] * S), put = (L, col, g = 0) => { c.fillStyle = col; L.forEach(([x, y, w, h]) => [x, -x - w].forEach(a => c.fillRect(cx + (x0 + a - g) * k, by + (y0 + y - g) * k, (w + 2 * g) * k, (h + 2 * g) * k))); };
    put(BAND, ink, 1); put(CUP, ink, 1); put(BAND, "#66758f"); put(CUP, low ? "#e8963a" : "#8fa3c4"); put(LIT, low ? "#ffc885" : "#c3d0e6");
  };
  const REST = P.tap(0), AWAY = [0, 0, 0, 0, 0];
  let was = "";
  const zed = (c, x, y, n) => { c.fillRect(x, y, n, 1); c.fillRect(x, y + n - 1, n, 1); for (let i = 1; i < n - 1; i++) c.fillRect(x + n - 1 - i, y + i, 1, 1); };
  // cv 的底邊往上 DOWN 就是島的下緣；r 是島的圓角，身體不能從圓角外面露出來
  function draw(cv, mood, t, o = {}) {
    const A = MOOD[mood](t, o), d = o.dpr || 1, h = o.h || 38, k = Math.max(1, Math.floor(CELL * d)); if (o.see && A.free) { A.look = o.see; A.p.h[0] += o.see[0] * 1.8; A.p.h[1] += Math.min(0, o.see[1]) * 1.8; A.half = 0; if (A.eye > 0) A.eye = 1; }
    const key = [mood, JSON.stringify(A), o.coat, d, h, o.r, o.ink, o.ears].join("|"); if (key === was && !o.force) return A.ms; was = key;
    const w = Math.round((o.w || W) * d), H = Math.round((UP + 38 + DOWN) * d); if (cv.width !== w || cv.height !== H) { cv.width = w; cv.height = H; }
    const c = cv.getContext("2d"), by = H - Math.round(DOWN * d), cx = Math.round((X + Math.max(0, (o.r ?? 19) - 19) * .5) * d), y = by + Math.round((A.y || 0) * d), q = { coat: o.coat, look: A.look || [0, 0], eye: A.eye, open: A.open, half: A.half }; c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, w, H); c.save(); c.beginPath();
    const r = Math.min(o.r ?? 19, h / 2) * d; c.moveTo(0, 0); c.lineTo(w, 0); c.lineTo(w, by); c.lineTo(r, by); c.arcTo(0, by, 0, by - r, r); c.closePath(); c.clip();
    cat(c, A.up ? A.p : { ...A.p, l: AWAY, r: AWAY }, { ...q, part: A.up ? undefined : "body" }, cx, y, k); if (o.ears) phones(c, A.p, k, cx, y, o.ears === "low", (Mochi.COATS[o.coat] || Mochi.COATS.calico).ink); c.restore();
    if (!A.up) cat(c, { ...REST, l: A.p.l, r: A.p.r }, { coat: o.coat, part: "arms" }, cx, by, k);   // 手和身體分開記：手怎麼動都不用重算臉
    if (A.z != null) { c.fillStyle = o.ink || "#fff"; c.setTransform(k, 0, 0, k, 0, 0); const m = by / k, u = A.z; [0, 4].forEach(s => { const v = (u + s) % 8; if (v > 5) return; c.globalAlpha = 1 - v * .15; zed(c, Math.round(cx / k) + 10 + (v >> 1), Math.round(m - 14 - v), v < 3 ? 3 : 4); }); c.globalAlpha = 1; }
    return A.ms;
  }
  return { draw, W, H: UP + 38 + DOWN, DOWN, MOODS: Object.keys(MOOD), reset: () => was = "" };
})();

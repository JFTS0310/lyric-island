// 住在島上的小貓：島就是牠的紙箱，從左端探出頭，手搭在島的下緣。只管畫；什麼時候換心情由 index.html 的 petTick 決定
// 姿勢都取整成幾格，畫過的就重複用，整天開著也不會一直重算。回傳幾毫秒後要再畫一次
const Pet = (() => {
  const W = 62, UP = 12, DOWN = 8, X = 31, CELL = 2, { cat } = Pixel.kit, P = Mochi.pose, half = v => v > .6 ? 1 : v > .15 ? .5 : 0, blink = t => t % 4.6 < .16 || (t % 13.8 > 5 && t % 13.8 < 5.14) ? 0 : 1;
  const MOOD = {
    look: t => { const i = Math.floor(t / 2.6) % 6; return { p: P.tap(0), look: [[0, 0], [1, 0], [1, 0], [0, 0], [-1, 0], [0, 0]][i], eye: blink(t), ms: 120 }; },
    read: t => ({ p: P.tap(0), look: [1, 0], eye: blink(t), ms: 120 }),   // 島上有話要說：看著字
    // 拍 12 下、停 4 下只點頭，才不會整首歌一直揮
    beat: t => { const n = Math.floor(t * 92 / 60), M = Mochi.hands(t, 92), rest = n % 16 > 11, f = t * 92 / 60 - n; return { p: P.tap(0, rest ? 0 : half(M.L), rest ? 0 : half(M.R), f < .3 ? 1 : 0), look: [.5, 0], eye: rest ? -1 : blink(t), ms: 70 }; },
    scared: t => { const p = P.tap(0), s = Math.floor(t * 16) % 2 ? 1 : -1; p.h[0] += s; p.h[1] += 1; return { p, look: [1, 0], eye: 1, open: 1, ms: 60 }; },
    worry: t => ({ p: P.tap(0), look: [1, 0], eye: blink(t), open: 1, ms: 120 }),
    yay: t => { const s = Math.floor(t * 8) % 2; return { p: P.yay(s ? .14 : .43), y: 20 - [0, 3, 5, 3][Math.floor(t * 12) % 4], eye: -1, open: 1, up: 1, ms: 70 }; },
    sleep: t => { const p = P.droop(0); if (Math.floor(t / 1.6) % 2) p.h[1] += 1; return { p, eye: 0, z: Math.floor(t * 2) % 8, ms: 500 }; },
  };
  let was = "";
  const zed = (c, x, y, n) => { c.fillRect(x, y, n, 1); c.fillRect(x, y + n - 1, n, 1); for (let i = 1; i < n - 1; i++) c.fillRect(x + n - 1 - i, y + i, 1, 1); };
  // cv 的底邊往上 DOWN 就是島的下緣；r 是島的圓角，身體不能從圓角外面露出來
  function draw(cv, mood, t, o = {}) {
    const A = MOOD[mood](t), d = o.dpr || 1, h = o.h || 38, k = Math.max(1, Math.floor(CELL * d)), key = [mood, JSON.stringify(A), o.coat, d, h, o.r, o.ink].join("|"); if (key === was && !o.force) return A.ms; was = key;
    const w = Math.round(W * d), H = Math.round((UP + 38 + DOWN) * d); if (cv.width !== w || cv.height !== H) { cv.width = w; cv.height = H; }
    const c = cv.getContext("2d"), by = H - Math.round(DOWN * d), cx = Math.round((X + Math.max(0, (o.r ?? 19) - 19) * .5) * d), q = { coat: o.coat, look: A.look || [0, 0], eye: A.eye, open: A.open }; c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, w, H); c.save(); c.beginPath();
    const r = Math.min(o.r ?? 19, h / 2) * d; c.moveTo(0, 0); c.lineTo(w, 0); c.lineTo(w, by); c.lineTo(r, by); c.arcTo(0, by, 0, by - r, r); c.closePath(); c.clip();
    cat(c, A.p, { ...q, part: A.up ? undefined : "body" }, cx, by + Math.round((A.y || 0) * d), k); c.restore(); if (!A.up) cat(c, A.p, { ...q, part: "arms" }, cx, by, k);
    if (A.z != null) { c.fillStyle = o.ink || "#fff"; c.setTransform(k, 0, 0, k, 0, 0); const m = by / k, u = A.z; [0, 4].forEach(s => { const v = (u + s) % 8; if (v > 5) return; c.globalAlpha = 1 - v * .15; zed(c, Math.round(cx / k) + 10 + (v >> 1), Math.round(m - 14 - v), v < 3 ? 3 : 4); }); c.globalAlpha = 1; }
    return A.ms;
  }
  return { draw, W, H: UP + 38 + DOWN, DOWN, MOODS: Object.keys(MOOD), reset: () => was = "" };
})();

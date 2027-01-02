// 捲動歌詞（跟島展開的「Lyricify 舞台」同一種看法）：
// 一次看到前後好幾句，換句時彈一下往上捲；唱到哪個字就亮到哪個字，那個字微微發光、浮起來；離得越遠越淡、越糊。
// 貓的風格用像素字，優雅的風格用襯線字，兩種都走這裡
const Roll = (() => {
  const { clamp, lerp, ease, canvas } = Kit; let cache = {}; const memo = (k, f) => cache[k] || (cache[k] = f()), reset = () => cache = {};
  const spring = u => u <= 0 ? 0 : 1 - Math.exp(-6 * u) * (Math.cos(4.6 * u) + .95 * Math.sin(4.6 * u));
  const mg = canvas(4, 4).getContext("2d");

  // 兩種字：排版都回傳畫面上的像素；put 在 (x, 基線 y) 畫一個字，fill 可以是顏色，也可以是「給寬度、回傳漸層」的函式
  const pix = (px, k) => { const { glyph, wrap, path } = Pixel.kit, u = px * k; return { key: "x" + u, size: 11 * u, lay: (s, w) => { const a = wrap(s, w / u), rows = a[0].rows; return { rows, h: ((rows - 1) * 16 + 11) * u, ch: a.map(q => ({ ch: q.ch, x: q.x * u, y: (q.y + 9.5) * u, w: glyph(q.ch).w * u, r: q.y / 16 })) }; }, put: (g, q, x, y, fill, s = 1) => { g.save(); g.translate(x, y); g.scale(u * s, u * s); g.fillStyle = typeof fill === "function" ? fill(g, q.w / u) : fill; g.fill(path(q.ch)); g.restore(); } }; };
  const font = (f, size, lh = 1.3) => ({ key: f(size), size, lay: (s, w) => { const q = Kit.layout(mg, s, f, [size], w, 9, lh); return { rows: Math.round(q.h / size / lh + .2), h: q.h * 1.02, ch: q.chars.map(v => ({ ...v, y: v.y + size * .86, r: Math.round(v.y / size / lh) })) }; }, put: (g, q, x, y, fill) => { g.font = f(size); g.textAlign = "left"; g.textBaseline = "alphabetic"; g.fillStyle = typeof fill === "function" ? (g.save(), g.translate(x, 0), fill(g, q.w)) : fill; if (typeof fill === "function") { g.fillText(q.ch, 0, y); g.restore(); } else g.fillText(q.ch, x, y); } });

  // 整首先排好：每句的高度、每個字什麼時候唱到（沒有逐字時間就照字寬平均分）。中間 4 秒以上沒有人唱，放一排三個點（dots）
  const plan = (song, type, w, gap, id) => memo(`${id}|${type.key}|${Math.round(w)}`, () => { let y = 0; return song.lines.filter((l, i, A) => l.x || (l.end - l.t > 4 && A.slice(i).some(v => v.x))).map(l => { if (!l.x) { const o = { l, dots: 1, rows: 1, ch: [], y, h: type.size * .5, tot: 0, wide: 0, dur: l.end - l.t }; y += o.h + gap; return o; } let q = type.lay(l.x, w); if (q.rows > 1) { const all = q.ch.reduce((a, v) => a + v.w, 0); for (const f of [1.06, 1.16, 1.28]) { const r = type.lay(l.x, Math.min(w, all / q.rows * f)); if (r.rows === q.rows) { q = r; break; } } } const rw = [], n = q.ch.length; let u = 0; q.ch.forEach(v => { rw[v.r] = Math.max(rw[v.r] || 0, v.x + v.w); }); q.ch.forEach(v => { v.rw = rw[v.r]; v.u = u; u += v.w; }); const o = { ...q, l, y, tot: u, wide: Math.max(...rw), dur: Math.min((l.end - l.t) * .9, n * (/[\u2e80-\u9fff]/.test(l.x) ? .36 : .11) + .5), ct: l.ct && l.ct.length === n ? l.ct : null }; y += q.h + gap; return o; }); });
  // 亮到整句的哪裡。有逐字時間的照真的時間走，一個字一個字推過去
  const cut = (v, t, size) => { const so = size * 1.1, T = v.ct; if (!T) return (v.tot + so) * clamp((t - v.l.t) / v.dur); if (t < T[0]) return so * .5 * clamp((t - T[0] + .15) / .15); let i = T.length - 1; while (i && T[i] > t) i--; const end = i + 1 < T.length ? T[i + 1] : Math.min(v.l.end, T[i] + Math.max(.35, i ? (T[i] - T[0]) / i : 0)), k = v.ch[i]; return k.u + k.w * clamp((t - T[i]) / Math.max(.05, end - T[i])) + so * (.5 + .5 * clamp((t - end) / .25) * (i + 1 === T.length)); };
  const sprite = (v, i, type, ink, lv, id, align, w) => memo(`s|${id}|${type.key}|${i}|${lv}|${ink}`, () => { const P = type.size * .9, s = lv ? .5 : 1, q = canvas((w + P * 2) * s, (v.h + P * 2) * s), g = q.getContext("2d"); g.scale(s, s); if (lv) g.filter = `blur(${(type.size * [0, .045, .1, .17][lv] * s).toFixed(1)}px)`; v.ch.forEach(k => type.put(g, k, P + k.x + align * (w - k.rw), P + k.y, ink)); q.P = P; q.s = s; return q; });

  // o：x、y（正在唱的那句的上緣）、w、top、bottom（超出就淡掉）、align 0 靠左 .5 置中、near 其他句縮到多小、dim 沒唱到的字多淡、glow 光的顏色、blur 糊不糊
  const beads = (c, x, y, r, k, t, rgba, square) => { const R = r * (1 + Math.sin(t * 2.6) * .1); for (let i = 0; i < 3; i++) { c.fillStyle = rgba(lerp(.3, 1, clamp(k * 3 - i))); const X = x + i * r * 3.4; c.beginPath(); square ? c.rect(X - R, y - R, R * 2, R * 2) : c.arc(X, y, R, 0, 7); c.fill(); } };
  const draw = (c, o) => {
    const { song, t, type, id, x, y, w, align = 0, ink, near = .8, dim = .34, glow, gap = type.size * .85, top = y - 1e4, bottom = y + 1e4, fade = type.size * 1.4, blur = 1, float = .05, far = .5, a: A0 = 1 } = o, L = plan(song, type, w, gap, id), LEAD = .14; if (!L.length) return;
    const at = (s, d) => { let i = L.findLastIndex(v => s >= v.l.t - LEAD); if (i < 0) return L[0].y - 0; const k = spring((s - L[i].l.t + LEAD - d) / 1.05), from = i ? L[i - 1].y : L[0].y; return lerp(from, L[i].y, k); }, cur = L.findLastIndex(v => t >= v.l.t - LEAD), endAt = song.lines.at(-1).x ? song.dur : song.lines.at(-1).t, bye = ease(clamp((t - endAt) / 1.6)), K = blur ? 3 : 0;
    L.forEach((v, i) => {
      if (v.dots) { if (i === cur) { const k = ease(clamp((t - v.l.t) / .6)) * (1 - ease(clamp((t - v.l.end + .5) / .4))), r = type.size * .12; beads(c, x + align * w - align * r * 6.8 + r, y + v.h / 2 + v.y - at(t, 0), r, (t - v.l.t) / (v.dur - .6), t, q => o.rgba(q * k * A0), o.square); } return; }
      const off = v.y - at(t, clamp(i - cur, 0, 6) * .045), Y = y + off, mid = Y + v.h / 2; if (mid < top - type.size || mid > bottom + type.size) return;
      const into = i === cur ? ease(clamp((t - v.l.t + LEAD) / .4)) : i === cur - 1 ? 1 - ease(clamp((t - L[cur].l.t + LEAD) / .4)) : 0, D = Math.abs(off) / (v.h + gap), s = lerp(near, 1, into), edge = clamp((mid - top) / fade) * clamp((bottom - mid) / fade), a = edge * (1 - bye) * A0; if (a < .01) return;
      c.save(); c.translate(x + align * w, mid); c.scale(s, s); c.translate(-align * w, -v.h / 2);
      if (into < 1) { const lv = clamp(D * 1.1 - .1, 0, K), lo = Math.floor(lv), f = lv - lo, al = a * (1 - into) * far * Math.pow(.8, Math.max(0, D - 1)); [[lo, 1 - f], [lo + 1, f]].forEach(([n, k]) => { if (k < .02 || n > K) return; const q = sprite(v, i, type, ink, n, id, align, w); c.globalAlpha = al * k; c.drawImage(q, -q.P, -q.P, q.width / q.s, q.height / q.s); }); }
      if (into > 0) { const hd = cut(v, t, type.size), soft = type.size * 1.1, lit = u => lerp(dim, 1, ease(clamp((hd - u) / soft))); v.ch.forEach(k => {
        if (!k.ch.trim()) return; const l = lit(k.u), r = lit(k.u + k.w), up = ease(clamp((hd - k.u) / (type.size * 2.2))), X = k.x + align * (w - k.rw), yy = k.y - up * type.size * float, g = glow ? Math.sin(Math.PI * clamp((hd - k.u + k.w * .2) / (type.size * 4.2))) : 0; c.globalAlpha = a * into;
        if (g > .03) { c.shadowColor = glow.replace("$", (g * .8).toFixed(3)); c.shadowBlur = type.size * .55 * g; }
        type.put(c, k, X, yy, Math.abs(l - r) < .015 ? o.rgba(l) : (q, W) => { const m = q.createLinearGradient(0, 0, W, 0); m.addColorStop(0, o.rgba(l)); m.addColorStop(1, o.rgba(r)); return m; }); c.shadowColor = "transparent"; c.shadowBlur = 0; }); }
      c.restore();
    });
    c.globalAlpha = 1;
  };
  // 前奏：三個點慢慢亮起來，快唱的時候縮掉
  const dots = (c, song, t, x, y, r, rgba, square) => { const l = song.lines.find(v => v.x), T = l ? l.t : 0; if (!l || song.none || t > T || T < 2) return; const k = clamp(t / (T - .5)), a = ease(clamp(t / .5)) * (1 - ease(clamp((t - T + .55) / .45))); beads(c, x, y, r, k, t, q => rgba(a * q), square); };
  return { draw, dots, plan, cut, pix, font, spring, reset, memo };
})();

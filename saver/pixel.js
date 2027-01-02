// 像素工具：像素字、把貓貼上去、紙箱、打拍子的小記號、睡覺的 z
const Pixel = (() => {
  const { canvas } = Kit;
  // 字：放大 8 倍畫，取每一格正中間那一點，有就是有、沒有就是沒有。直接用 12px 畫會被系統的字型平滑糊掉
  const Z = 8, gc = canvas(30 * Z, 20 * Z), gg = gc.getContext("2d", { willReadFrequently: true }); let gl = {};
  const glyph = ch => gl[ch] || (gl[ch] = (() => { gg.clearRect(0, 0, gc.width, gc.height); gg.font = `${12 * Z}px "Cubic 11", "Microsoft JhengHei"`; gg.textBaseline = "alphabetic"; gg.fillStyle = "#fff"; gg.fillText(ch, 2 * Z, 14 * Z); const d = gg.getImageData(0, 0, gc.width, gc.height).data, p = []; for (let y = 0; y < 20; y++) for (let x = 0; x < 30; x++) if (d[((y * Z + Z / 2) * gc.width + x * Z + Z / 2) * 4 + 3] > 127) p.push([x - 2, y - 14]); return { p, w: Math.round(gg.measureText(ch).width / Z) }; })());
  // 換成平滑的字體時，一格一樣是 1/12 個字，只是不取格子、直接畫字；貓、紙箱、z 還是像素
  const soft = () => !Kit.type.face.pixel, mg = canvas(4, 4).getContext("2d"), wide = (s, w = 500) => { mg.font = Kit.font(w)(96); return mg.measureText(s).width / 8; }; let sg = {};
  const any = ch => soft() ? sg[Kit.type.key + ch] || (sg[Kit.type.key + ch] = { w: wide(ch) }) : glyph(ch);
  const width = s => soft() ? wide(s) : [...s].reduce((a, c) => a + glyph(c).w, 0);
  const text = (g, s, x, y, col, k = 1, shadow) => { for (const ch of s) { const q = glyph(ch); if (shadow) { g.fillStyle = shadow; q.p.forEach(([a, b]) => g.fillRect(x + (a + 1) * k, y + (b + 1) * k, k, k)); } g.fillStyle = col; q.p.forEach(([a, b]) => g.fillRect(x + a * k, y + b * k, k, k)); x += q.w * k; } return x; };
  const say = (g, s, x, y, col, k = 1, w = 500) => { if (!soft()) return text(g, s, x, y, col, k); g.font = Kit.font(w)(12 * k); g.textAlign = "left"; g.textBaseline = "alphabetic"; g.fillStyle = col; g.fillText(s, x, y); return x + g.measureText(s).width; };
  const wrap = (s, w) => { const rows = [[]]; let x = 0; for (const k of s.match(/[\u2e80-\u9fff\uff00-\uffef]|[^\s\u2e80-\u9fff\uff00-\uffef]+|\s+/g) || []) { const v = width(k); if (!k.trim()) { if (x) x += v; continue; } if (x && x + v > w) { rows.push([]); x = 0; } for (const ch of k) { rows.at(-1).push([ch, x]); x += any(ch).w; } } return rows.flatMap((r, i) => r.map(([ch, x]) => ({ ch, x, y: i * 16 }))).concat([]).map(o => (o.rows = rows.length, o)); };

  const CAT = .56, sp = new Map(), sprite = (p, o) => { const k = JSON.stringify([p, o]); let c = sp.get(k); if (!c) { if (sp.size > 40) sp.delete(sp.keys().next().value); sp.set(k, c = Mochi.pixel(p, { s: CAT, ...o })); } return c; };
  const cat = (g, p, o, x, y, k = 2) => { g.imageSmoothingEnabled = false; g.drawImage(sprite(p, o), Math.round(x) - Mochi.OX * k, Math.round(y) - Mochi.OY * k, Mochi.W * k, Mochi.H * k); };
  const box = (g, x, y, w, h, c, ink = "#2a1b1d") => { g.fillStyle = ink; g.fillRect(x - 2, y - 2, w + 4, h + 4); g.fillStyle = c; g.fillRect(x, y, w, h); };
  const PAW = [".ab.ab.", "ab.b.ab", "..bbb..", ".bbbbb.", ".bb.bb."];
  const hitMarks = (g, x, y, s, col) => { g.fillStyle = col; [[6, -6], [10, -2], [9, 3]].forEach(([a, b]) => g.fillRect(x + s * a, y + b, 2, 2)); g.fillRect(x + s * 8, y - 8, 2, 2); g.fillRect(x + s * 13, y - 3, 2, 2); };

  const zzz = (g, nq, x, y, col) => [0, 1].forEach(i => { const k = (nq * .25 + i / 2) % 1; if (k < .85) text(g, k < .4 ? "z" : "Z", Math.round(x - k * 12 - Math.round(Math.sin(k * 9))), Math.round(y - k * 22), col); });
  // 一個字做成一條路徑（一格＝1），要轉、要放大時用；整個字一次填滿，斜的邊緣才平順
  let gp = {}; const path = ch => gp[ch] || (gp[ch] = (() => { const P = new Path2D(), m = new Map(); glyph(ch).p.forEach(([x, y]) => m.has(y) ? m.get(y).push(x) : m.set(y, [x])); m.forEach((xs, y) => { xs.sort((a, b) => a - b); for (let i = 0; i < xs.length;) { let j = i; while (xs[j + 1] === xs[j] + 1) j++; P.rect(xs[i], y, xs[j] - xs[i] + 1, 1.04); i = j + 1; } }); return P; })());
  // 座標已經放大到「一格＝1」時，在 (0, 基線 0) 填一個字
  const fill = (g, ch) => { if (!soft()) { g.fill(path(ch)); return; } g.save(); g.scale(.125, .125); g.font = Kit.font(600)(96); g.textAlign = "left"; g.textBaseline = "alphabetic"; g.fillText(ch, 0, 0); g.restore(); };
  return { kit: { glyph: any, soft, wide, say, fill, width, wrap, text, path, cat, zzz, box, PAW, hitMarks }, reset: () => { gl = {}; gp = {}; sg = {}; sp.clear(); } };
})();

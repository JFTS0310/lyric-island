// 麻糬貓（第 2 版）：頭大、沒脖子、粗外框、五官小又低。一個單位＝像素版的一格，腳底是 0，往上是負的
// Mochi.pixel(pose, o) 回傳像素圖；Mochi.sticker(ctx, pose, o, 倍數) 畫成貼紙風的粗線條。兩種用同一份形狀
const Mochi = (() => {
  const TAU = Math.PI * 2, sin = Math.sin, cos = Math.cos, lerp = (a, b, k) => a + (b - a) * k, clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), ease = x => x * x * (3 - 2 * x);
  const COATS = {
    calico: { name: "三花", base: "#f5eee2", ink: "#2a1b1d", ear: "#d9aba1", a: "#cb9562", b: "#54453d", eye: "#2a1b1d", nose: "#c48982", blush: "#ecd2c3", pad: "#d6a095", box: 1 },
    black: { name: "黑貓", base: "#3d3b47", ink: "#131219", ear: "#6f5b64", eye: "#d8b06a", nose: "#b88a88", blush: "#4d4450", pad: "#b88a88", muzzle: "#fffaf2", sock: "#fffaf2", sleepy: 1 },
    orange: { name: "橘貓", base: "#d9a871", ink: "#33201a", ear: "#dcb19c", a: "#b98250", eye: "#33201a", nose: "#b57264", blush: "#cf9670", pad: "#c48d7c", muzzle: "#f4ead9", sock: "#f4ead9", stripes: 1 },
    gray: { name: "灰白", base: "#f4efe8", ink: "#26242c", ear: "#d6acac", a: "#84828c", b: "#84828c", eye: "#26242c", nose: "#c08a8d", blush: "#ead2cf", pad: "#cfa1a2", mask: 1 },
  };
  // 姿勢的數字都可以混（mix）。b：[中心x, 底的一半寬, 上面的一半寬, 高, 底離地]；h：頭 [x, y, 歪頭, 壓扁]；手腳 [x, y, 從哪裡伸出來x, y, 露出肉球0/1]；t：尾巴 [x, y, 角度, 彎, 擺, 長]
  const B = {
    sit: { b: [0, 15, 12, 25, 0], h: [0, -29, 0, 1], l: [-5, -2, -5, -7.5, 0], r: [5, -2, 5, -7.5, 0], f: [-12.5, -2, 12.5, -2, 0], t: [13, -4, -.2, -1.5, .25, 22], ear: 0, rot: 0, y: 0, puff: 0, back: 0 },
    loaf: { b: [2, 21, 17, 17, 0], h: [-3, -19, 0, 1], l: [-9, -1.6, -9, -4, 0], r: [1, -1.6, 1, -4, 0], f: [0, 9, 0, 9, 0], t: [21, -3, -.1, -1.2, .25, 15], ear: 0, rot: 0, y: 0, puff: 0, back: 0 },
    sleep: { b: [5, 22, 17, 16, 0], h: [-7, -11.5, -.06, .93], l: [-7, -.6, -7, -1, 0], r: [-7, -.6, -7, -1, 0], f: [0, 9, 0, 9, 0], t: [24, -3, -.15, -1.1, .1, 16], ear: .35, rot: 0, y: 0, puff: 0, back: 0 },
    stand: { b: [8, 17, 15, 18, 5], h: [-8, -25, 0, 1], l: [-4, -1.8, -3, -9, 0], r: [18, -1.8, 18, -9, 0], f: [2, -1.8, 23, -1.8, 1], t: [23, -18, -1.1, -.6, .3, 19], ear: 0, rot: 0, y: 0, puff: 0, back: 0 },
    yay: { b: [0, 11, 11, 29, 2], h: [0, -33, 0, 1], l: [-24, -38, -9, -20, 1], r: [24, -38, 9, -20, 1], f: [-7, -1.5, 7, -1.5, 0], t: [10, -7, .1, -1.1, .3, 18], ear: 0, rot: 0, y: 0, puff: 0, back: 1 },
    peek: { b: [0, 17, 15, 9, -6], h: [0, -12, 0, 1], l: [-10, .5, -10, -.5, 0], r: [10, .5, 10, -.5, 0], f: [0, 9, 0, 9, 0], t: [0, 30, 0, 0, 0, 1], ear: 0, rot: 0, y: 0, puff: 0, back: 0 },
  };
  const copy = o => JSON.parse(JSON.stringify(o)), mix = (a, b, k) => { const o = {}; for (const i in a) o[i] = Array.isArray(a[i]) ? a[i].map((v, j) => lerp(v, b[i][j], k)) : lerp(a[i], b[i], k); return o; };
  const pose = {
    sit: (t, beat = 0) => { const p = copy(B.sit); p.h[1] += beat * 2.4; p.h[2] = beat * .03; p.b[3] -= beat * 1.2; p.b[1] += beat * .6 + .3 * sin(t * 1.8); return p; },
    loaf: (t, beat = 0) => { const p = copy(B.loaf); p.h[1] += beat * 1.8; p.b[1] += .5 * sin(t * 1.6); return p; },
    sleep: t => { const p = copy(B.sleep), s = sin(t * 1.2); p.b[3] += .9 * s; p.b[1] += .6 * s; p.h[1] -= .3 * s; return p; },
    walk: ph => { const p = copy(B.stand), a = ph * TAU, s = (k, q) => { p[k][0] += cos(a + q) * 3.4; p[k][1] -= Math.max(0, sin(a + q)) * 3; }; s("l", 0); s("r", 2.2); p.f[0] += cos(a + Math.PI) * 3.4; p.f[1] -= Math.max(0, sin(a + Math.PI)) * 3; p.f[2] += cos(a + Math.PI + 2.2) * 3.4; p.f[3] -= Math.max(0, sin(a + Math.PI + 2.2)) * 3; p.h[1] += sin(a * 2) * 1; p.b[3] += sin(a * 2 + 1) * .6; p.h[2] = sin(a) * .05; return p; },
    yay: t => { const p = copy(B.yay), s = sin(t * 11); p.l[1] += s * 2.5; p.r[1] -= s * 2.5; p.h[2] = s * .06; return p; },
    jump: k => { const a = sin(clamp((k - .15) / .7) * Math.PI), c = clamp(1 - k / .15) + clamp((k - .85) / .15), p = mix(mix(B.sit, B.yay, ease(clamp((k - .05) / .2)) * (1 - ease(clamp((k - .8) / .2)))), B.loaf, c * .25); p.y = -a * 16; return p; },
    // 趴在邊邊：兩隻手輪流拍，左右是拍子
    tap: (t, L = 0, R = 0, beat = 0) => { const p = copy(B.peek); p.h[1] += beat * 1.5; p.h[2] = (R - L) * .05; p.l = [-10 - L * 11, .5 - L * 15, -10 - L * 5, -.5 - L * 1.5, 0]; p.r = [10 + R * 11, .5 - R * 15, 10 + R * 5, -.5 - R * 1.5, 0]; p.l[4] = L > .55 ? 1 : 0; p.r[4] = R > .55 ? 1 : 0; return p; },
    keys: (L, R, beat = 0) => { const p = copy(B.sit); p.h[1] += beat * 1.8; p.h[2] = (R - L) * .04; p.l = [-7, -L * 8, -6, -8 - L * 2, 0]; p.r = [7, -R * 8, 6, -8 - R * 2, 0]; return p; },
    wave: t => { const p = copy(B.peek); p.l = [-22 + sin(t * 9) * 1.8, -16, -15, -2, 1]; p.h[2] = -.05; return p; },
    droop: t => { const p = copy(B.peek); p.h[1] += 2.4 + .4 * sin(t * 1.2); p.h[3] = .95; p.ear = .3; p.r[1] += 1.5; return p; },   // 下巴靠在邊上睡
    scared: t => { const p = copy(B.stand), j = sin(t * 50) * .5; p.b[3] = 23; p.h = [-9 + j, -26, .05, 1]; p.ear = -.25; p.t = [22, -22, -1.5, -.1, .03, 21]; p.puff = 1; return p; },
  };

  // 把姿勢變成一層一層的形狀：{ f：畫形狀, col, deco：只畫在形狀裡面的花色 }
  const layers = (p, o) => {
    const C = COATS[o.coat] || COATS.calico, t = o.t || 0, L = [], [bx, bw, bt, bh, by] = p.b, [hx, hy, tilt, hs] = p.h, el = (c, x, y, rx, ry, r = 0) => { c.moveTo(x + rx * cos(r), y + rx * sin(r)); c.ellipse(x, y, Math.max(.01, rx), Math.max(.01, ry), r, 0, TAU); };
    const fuzz = (c, x, y, r, n) => { for (let i = 0; i < n; i++) { const a = -Math.PI * i / (n - 1); c.moveTo(x + cos(a - .2) * r * .8, y + sin(a - .2) * r * .8); c.lineTo(x + cos(a) * (r + 2.6), y + sin(a) * (r + 2.6)); c.lineTo(x + cos(a + .2) * r * .8, y + sin(a + .2) * r * .8); } };
    const limb = ([x, y, sx, sy, pad], w = 7.6) => ({ line: [[sx, sy], [x, y]], w, col: C.sock || C.base, arm: C.sock ? C.base : 0, deco: c => { if (!pad) return; c.fillStyle = C.pad; c.beginPath(); el(c, x, y + .6, 2, 1.7); c.fill(); [-2.3, 0, 2.3].forEach(d => { c.beginPath(); el(c, x + d, y - 2.2 + Math.abs(d) * .3, .9, .95); c.fill(); }); } });
    const paw = (x, y) => ({ f: c => el(c, x, y, 4.8, 3.3), col: C.sock || C.base });

    // 尾巴
    if (p.t[5] > 2) { const [tx, ty, ta, tc, ts, tl] = p.t, pts = [[tx, ty]]; let x = tx, y = ty; for (let i = 1; i <= 12; i++) { const u = i / 12, a = ta + tc * u + ts * 2 * sin(t * 2.4 - u * 2) * u; x += cos(a) * tl / 12; y += sin(a) * tl / 12; pts.push([x, y]); } L.push({ line: pts, w: 6.4 + p.puff * 4, col: C.base, deco: c => { if (!C.a) return; c.strokeStyle = C.stripes ? C.a : C.b || C.a; c.lineWidth = 14; c.lineCap = "butt"; (C.stripes ? [[4, 5], [7, 8], [10.5, 12]] : [[7, 12]]).forEach(([a, b]) => { c.beginPath(); pts.slice(Math.floor(a), Math.ceil(b) + 1).forEach((q, i) => i ? c.lineTo(...q) : c.moveTo(...q)); c.stroke(); }); } }); }
    if (p.f[1] < 5) { if (p.f[4] > .5) L.push(limb([p.f[0], p.f[1], p.f[0], -10, 0]), limb([p.f[2], p.f[3], p.f[2], -10, 0])); else L.push(paw(p.f[0], p.f[1]), paw(p.f[2], p.f[3])); }
    const arms = [p.l, p.r].map(a => limb(a)), side = p.f[4] > .5;

    // 身體和頭連成一塊，中間沒有線
    const bot = -by, top = -by - bh, body = c => { c.moveTo(bx - bt, top); c.bezierCurveTo(bx - bw - 1, top + bh * .35, bx - bw - 1.5, bot, bx - bw + 5, bot); c.lineTo(bx + bw - 5, bot); c.bezierCurveTo(bx + bw + 1.5, bot, bx + bw + 1, top + bh * .35, bx + bt, top); c.closePath(); };
    const E = p.ear, onHead = f => c => { c.save(); c.translate(hx, hy); c.rotate(tilt); c.scale(1, hs); f(c); c.restore(); };
    const skull = onHead(c => { c.moveTo(-9, -11.5); c.quadraticCurveTo(0, -12.7, 9, -11.5); c.bezierCurveTo(15, -9.5, 18.6, -2, 18.8, 3.5); c.bezierCurveTo(19, 9.5, 12, 12.8, 0, 12.8); c.bezierCurveTo(-12, 12.8, -19, 9.5, -18.8, 3.5); c.bezierCurveTo(-18.6, -2, -15, -9.5, -9, -11.5); c.closePath(); });
    const ears = [-1, 1].map(s => onHead(c => { const X = s * (15 + E * 5), Y = -19.5 + E * 7; c.moveTo(s * 4.6, -11); c.lineTo(X - s * 2.6, Y + .6); c.quadraticCurveTo(X, Y - 1, X + s * 1.2, Y + 1.6); c.lineTo(s * 17.4, -2); c.lineTo(s * 8, -4); c.closePath(); }));
    if (p.back > .5) L.push(...arms);
    L.push({ f: [body, skull, ...ears, ...(p.puff > .5 ? [c => fuzz(c, bx, top + bh * .5, bw * .9, 15)] : [])], col: C.base, deco: c => {
      const inHead = f => { c.save(); c.translate(hx, hy); c.rotate(tilt); c.scale(1, hs); f(); c.restore(); }, dot = (x, y, rx, ry, col, r = 0) => { c.fillStyle = col; c.beginPath(); el(c, x, y, rx, ry, r); c.fill(); }, poly = (pts, col) => { c.fillStyle = col; c.beginPath(); pts.forEach((q, i) => i ? c.lineTo(...q) : c.moveTo(...q)); c.fill(); };
      if (C.box) { dot(bx + bw * .75, bot - bh * .5, 9, bh * .42, C.a, -.2); dot(bx - bw * .9, bot - bh * .15, 7, 6, C.b); inHead(() => { poly([[3, -24], [24, -24], [24, -1], [15.5, 1.5], [12, -5], [6, -8]], C.a); poly([[24, -3], [24, 9], [17, 7], [14, 0]], C.b); poly([[-24, -24], [-9.5, -24], [-10.5, -9], [-17, -5], [-24, -3]], C.base); }); }
      if (C.mask) { dot(bx + bw * .7, bot - bh * .55, 10, bh * .5, C.a, -.2); inHead(() => { poly([[-24, -24], [-3, -24], [-2.6, -7], [-7, -1], [-16, 3], [-24, 3]], C.a); poly([[24, -24], [3, -24], [2.6, -7], [7, -1], [16, 3], [24, 3]], C.a); }); }
      if (C.stripes) { inHead(() => [-5.5, 0, 5.5].forEach(x => poly([[x - 1.3, -15], [x + 1.3, -15], [x * .9 + .8, x ? -7 : -5.6], [x * .9 - .8, x ? -7 : -5.6]], C.a))); [0, 1].forEach(i => dot(bx + bw + 1, bot - bh * (.3 + i * .3), 7, 1.5, C.a, .15)); if (side) [-4, 2, 8].forEach(d => dot(bx + d, top, 1.5, 7, C.a)); }
      if (C.muzzle) { inHead(() => dot((o.look || [0, 0])[0] * 2, 8, 6.4, 4.2, C.muzzle)); if (!side && bh > 20) dot(bx, bot - bh * .52, 6.5, 6.5, C.muzzle); }
      inHead(() => [-1, 1].forEach(s => { const X = s * (14.6 + E * 5), Y = -15.6 + E * 6; poly([[s * 9.4, -10.5], [X - s * .6, Y], [s * 15.6, -5.6]], C.ear); }));
    } });
    if (o.part === "arms") return { L: arms, C };
    if (o.part !== "body" && p.back <= .5) L.push(...arms);
    return { L, C };
  };

  // 眼睛：1 張開、0 閉著、-1 開心瞇起來；黑貓平常就半閉
  const faceAt = p => { const [hx, hy, a, s] = p.h; return (x, y) => [hx + x * cos(a) - y * s * sin(a), hy + x * sin(a) + y * s * cos(a)]; };

  const K = 4, W = 84, H = 84, OX = 42, OY = 62, big = document.createElement("canvas"); big.width = W * K; big.height = H * K; const g = big.getContext("2d", { willReadFrequently: true }), hex = s => [1, 3, 5].map(i => parseInt(s.slice(i, i + 2), 16));
  const shape = (c, l, grow = 0) => { c.lineCap = c.lineJoin = "round"; if (l.line) { c.beginPath(); l.line.forEach((q, i) => i ? c.lineTo(...q) : c.moveTo(...q)); c.lineWidth = l.w + grow * 2; c.stroke(); } else (Array.isArray(l.f) ? l.f : [l.f]).forEach(f => { c.beginPath(); f(c); grow ? (c.lineWidth = grow * 2, c.stroke()) : c.fill(); }); };
  const paint = (c, l) => { c.globalCompositeOperation = "source-over"; c.fillStyle = c.strokeStyle = l.col; shape(c, l); c.globalCompositeOperation = "source-atop"; if (l.arm) { const [a, b] = l.line, d = Math.hypot(b[0] - a[0], b[1] - a[1]); if (d > 8) { const k = 1 - 5.5 / d; c.strokeStyle = l.arm; c.lineCap = "butt"; c.lineWidth = l.w + 2; c.beginPath(); c.moveTo(lerp(a[0], b[0], -.6), lerp(a[1], b[1], -.6)); c.lineTo(lerp(a[0], b[0], k), lerp(a[1], b[1], k)); c.stroke(); } } if (l.deco) l.deco(c); c.globalCompositeOperation = "source-over"; };

  const tiny = (c, out, p, o, C, at, dot, S, f) => {
    const k = o.look || [0, 0], [x0, y0] = at(0, 0), lx = Math.round(k[0] * 1.3) * f, ly = Math.round(k[1]), cx = Math.round(OX + f * x0 * S) + lx, cy = Math.round(OY + Math.round(p.y * S) + y0 * S) + ly, e = o.eye ?? 1, tl = Math.round(f * p.h[2] * 5), ec = C.eye;
    [-1, 1].forEach(s => { const X = cx + (s < 0 ? -5 : 4), Y = cy + s * tl; dot(X + (s < 0 ? -1 : 0), Y + 3, C.blush, 2, 1); if (e > .15) { if (C.sleepy || o.half) { dot(X + (s < 0 ? -1 : 0), Y + 1, ec, 2, 1); } else dot(X, Y, ec, 1, 2); } else if (e < 0) { dot(X - 1, Y + 1, ec); dot(X, Y, ec); dot(X + 1, Y + 1, ec); } else dot(X - 1, Y + 1, ec, 3, 1); });
    dot(cx - 1, cy + 2, C.nose, 2, 1); if (o.open === 2) { dot(cx - 2, cy + 3, C.ink, 4, 4); dot(cx - 1, cy + 5, C.nose, 2, 1); } else if (o.open) dot(cx - 1, cy + 3, C.ink, 2, 2); return out;
  };
  const pixel = (p, o = {}) => {
    const { L, C } = layers(p, o), S = o.s || 1, f = o.flip ? -1 : 1, pal = [...new Set(Object.values(C).filter(v => typeof v === "string" && v[0] === "#"))], rgb = pal.map(hex), out = document.createElement("canvas"), cell = new Array(W * H).fill(null), ink = C.ink; out.width = W; out.height = H;
    for (const l of L) {
      g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, W * K, H * K); g.setTransform(f * K * S, 0, 0, K * S, OX * K, (OY + Math.round(p.y * S)) * K); paint(g, l);
      const d = g.getImageData(0, 0, W * K, H * K).data, m = new Uint8Array(W * H), col = new Array(W * H);
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { const n = {}; let on = 0; for (let j = 0; j < K; j++) for (let i = 0; i < K; i++) { const q = ((y * K + j) * W * K + x * K + i) * 4; if (d[q + 3] < 128) continue; on++; let b = 0, e0 = 1e9; for (let z = 0; z < rgb.length; z++) { const e = Math.abs(rgb[z][0] - d[q]) + Math.abs(rgb[z][1] - d[q + 1]) + Math.abs(rgb[z][2] - d[q + 2]); if (e < e0) { e0 = e; b = z; if (!e) break; } } n[b] = (n[b] || 0) + 1; } if (on >= 8) { m[y * W + x] = 1; col[y * W + x] = pal[Object.keys(n).reduce((a, b) => n[a] >= n[b] ? a : b)]; } }
      for (let y = 1; y < H - 1; y++) for (let x = 1; x < W - 1; x++) { const q = y * W + x; if (m[q]) cell[q] = col[q]; else if (m[q - 1] || m[q + 1] || m[q - W] || m[q + W]) { if (!(l.soft && cell[q] && m[q + W])) cell[q] = ink; } }
    }
    const c = out.getContext("2d"); cell.forEach((v, i) => { if (v) { c.fillStyle = v; c.fillRect(i % W, i / W | 0, 1, 1); } });
    const at = faceAt(p), dot = (x, y, col, w = 1, h = 1) => { c.fillStyle = col; c.fillRect(x, y, w, h); };
    if (o.part === "arms") return out;
    if (S < .8) return tiny(c, out, p, o, C, at, dot, S, f);
    const k = o.look || [0, 0], lx = Math.round(k[0] * 2), ly = Math.round(k[1] * 1.3), [cx0, cy0] = at(0, 0), cx = Math.round(OX + f * cx0), cy = Math.round(OY + Math.round(p.y) + cy0), e = o.eye ?? 1, tl = Math.round(f * p.h[2] * 9), ey = cy + 2 + ly;
    [-1, 1].forEach(s => { const X = cx + lx * f + s * 8, Y = ey + s * tl; dot(X + s * 2 - 1, Y + 4, C.blush, 3, 2);
      if (e > .15 && !C.sleepy) { dot(X - 1, Y - 1, C.eye, 3, 3); dot(X - 1, Y - 1, "#fff"); } else if (e > .15) { dot(X - 2, Y, C.ink, 5, 1); dot(X - 2, Y + 1, C.eye, 5, 1); dot(X - 1, Y + 2, C.eye, 3, 1); } else if (e < 0) [[-2, 1], [-1, 0], [0, -1], [1, 0], [2, 1]].forEach(([a, b]) => dot(X + a, Y + b, C.sleepy ? C.eye : C.eye)); else [[-2, 0], [-1, 1], [0, 1], [1, 1], [2, 0]].forEach(([a, b]) => dot(X + a, Y + b, C.eye)); });
    const nx = cx + lx * f, ny = ey + 3, mo = C.muzzle ? "#6b4a46" : C.ink; dot(nx - 1, ny, C.nose, 2, 1); if (o.open) { dot(nx - 2, ny + 2, mo, 4, 3); dot(nx - 1, ny + 3, C.nose, 2, 2); } else [[-3, 1], [-2, 2], [-1, 1], [0, 1], [1, 2], [2, 1]].forEach(([a, b]) => dot(nx + a, ny + b, mo));
    return out;
  };

  const lay = document.createElement("canvas"), lg = lay.getContext("2d");
  const sticker = (c, p, o = {}, k = 4) => {
    const { L, C } = layers(p, o), f = o.flip ? -1 : 1, w = Math.ceil(W * k), h = Math.ceil(H * k), lw = 1.25; if (lay.width < w || lay.height < h) { lay.width = w; lay.height = h; } c.save(); c.translate(-OX * k, -OY * k);
    for (const l of L) { c.save(); c.translate(OX * k, (OY + p.y) * k); c.scale(f * k, k); c.strokeStyle = C.ink; shape(c, l, lw); c.restore(); lg.setTransform(1, 0, 0, 1, 0, 0); lg.clearRect(0, 0, w, h); lg.setTransform(f * k, 0, 0, k, OX * k, (OY + p.y) * k); paint(lg, l); c.drawImage(lay, 0, 0, w, h, 0, 0, w, h); }
    if (o.part === "arms") return c.restore();
    c.translate(OX * k, (OY + p.y) * k); c.scale(k, k); const [x0, y0] = p.h; c.translate(f * x0, y0); c.rotate(f * p.h[2]); const q = o.look || [0, 0], lx = f * q[0] * 2.2, ly = q[1] * 1.4, e = o.eye ?? 1, ell = (x, y, rx, ry, col) => { c.fillStyle = col; c.beginPath(); c.ellipse(x, y, rx, ry, 0, 0, TAU); c.fill(); }; c.lineCap = c.lineJoin = "round";
    [-1, 1].forEach(s => { const X = lx + s * 8, Y = 3 + ly; ell(X + s * 2.6, Y + 3.6, 2.5, 1.5, C.blush); c.strokeStyle = C.eye; c.lineWidth = 1.1; if (e > .15 && !C.sleepy) { ell(X, Y, 1.75, 1.95 * Math.max(e, .3), C.eye); ell(X - .5, Y - .7, .55, .55, "#fff"); } else if (e > .15) { c.beginPath(); c.moveTo(X - 2.5, Y); c.quadraticCurveTo(X, Y + .9, X + 2.5, Y); c.stroke(); } else { c.beginPath(); c.arc(X, Y + (e < 0 ? 1.2 : -.9), 2, e < 0 ? Math.PI * 1.12 : Math.PI * .12, e < 0 ? Math.PI * 1.88 : Math.PI * .88); c.stroke(); } });
    const ny = 5.6 + ly; ell(lx, ny, 1, .7, C.nose); c.strokeStyle = C.muzzle ? "#6b4a46" : C.ink; c.lineWidth = .85; if (o.open) { c.fillStyle = C.ink; c.beginPath(); c.ellipse(lx, ny + 2.6, 1.7, 1.9, 0, 0, TAU); c.fill(); ell(lx, ny + 3.3, 1.1, .9, C.nose); } else { c.beginPath(); c.moveTo(lx - 2.7, ny + 1.1); c.quadraticCurveTo(lx - 1.3, ny + 2.8, lx, ny + 1.2); c.quadraticCurveTo(lx + 1.3, ny + 2.8, lx + 2.7, ny + 1.1); c.stroke(); }
    if (C.sleepy) { c.strokeStyle = "rgba(255,255,255,.55)"; c.lineWidth = .4; [-1, 1].forEach(s => [-1, .6, 2.2].forEach((d, i) => { c.beginPath(); c.moveTo(s * 12, 6 + d); c.lineTo(s * 20, 4.6 + d * 1.7); c.stroke(); })); }
    c.restore();
  };
  const hands = (t, bpm) => { const b = t * bpm / 60, n = Math.floor(b), f = b - n, up = ease(clamp((f - .35) / .4)) * (1 - clamp((f - .9) / .1)); return { L: n % 2 ? up : 0, R: n % 2 ? 0 : up, hit: f < .22 ? (n % 2 ? 1 : -1) : 0 }; };   // hit：剛打下去的是哪一邊
  return { hands, COATS, pose, mix, pixel, sticker, W, H, OX, OY, clamp, ease, lerp };
})();

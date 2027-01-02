// 待機畫面共用的：數學、封面取色、排字、把島手上的歌整理成畫面要的樣子。
// 設定裡的小圖用的假歌也在這裡（歌名、歌詞、封面都是自己編的）
const Kit = (() => {
  const TAU = Math.PI * 2, clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), lerp = (a, b, k) => a + (b - a) * k, ease = x => x * x * (3 - 2 * x), out = x => 1 - Math.pow(1 - x, 3);
  const rng = s => () => { s |= 0; s = s + 0x6D2B79F5 | 0; let t = Math.imul(s ^ s >>> 15, 1 | s); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  const canvas = (w, h) => { const c = document.createElement("canvas"); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h)); return c; };
  const hsl = (h, s, l, a = 1) => `hsla(${h},${(s * 100).toFixed(1)}%,${(l * 100).toFixed(1)}%,${a})`;
  const beat = (t, bpm) => { const f = ((t * bpm / 60) % 1 + 1) % 1; return f < .12 ? ease(f / .12) : Math.pow(1 - (f - .12) / .88, 2.4); };

  // 封面的兩個主色：照鮮豔程度加權找最多的色相，再找一個差得夠遠的。黑白封面就用夜晚的藍。
  // 畫面只用一個主色的深淺（h、s，h2 是靠很近的鄰居），第二個顏色（hz、s2）只淡淡地留在亮處：顏色一多、一鮮豔就像給小孩看的
  const palette = img => {
    const c = canvas(28, 28), g = c.getContext("2d", { willReadFrequently: true }); g.drawImage(img, 0, 0, 28, 28); const d = g.getImageData(0, 0, 28, 28).data, bin = Array.from({ length: 24 }, () => [0, 0, 0, 0]); let all = 0;
    for (let i = 0; i < d.length; i += 4) {
      const r = d[i] / 255, gg = d[i + 1] / 255, b = d[i + 2] / 255, mx = Math.max(r, gg, b), mn = Math.min(r, gg, b), l = (mx + mn) / 2, df = mx - mn; if (df < .06) continue;
      const s = df / (1 - Math.abs(2 * l - 1) + .001), h = (mx === r ? (gg - b) / df + 6 : mx === gg ? (b - r) / df + 2 : (r - gg) / df + 4) % 6 * 60, w = s * (1 - Math.abs(l - .5) * 1.2); if (w <= 0) continue;
      const k = bin[Math.floor(h / 15) % 24], a = h / 180 * Math.PI; k[0] += w; k[1] += Math.cos(a) * w; k[2] += Math.sin(a) * w; k[3] += s * w; all += w;
    }
    if (all < 12) return { h: 222, s: .17, h2: 238, hz: 32, s2: .13 };
    const hue = k => (Math.atan2(k[2], k[1]) * 180 / Math.PI + 360) % 360, top = bin.map((k, i) => [k, i]).sort((a, b) => b[0][0] - a[0][0]), A = top[0][0], h = hue(A), B = top.find(([k]) => k[0] > all * .03 && Math.abs((hue(k) - h + 540) % 360 - 180) > 50);
    const h2 = B ? hue(B[0]) : (h + 40) % 360;
    const warm = h > 20 && h < 78, main = warm ? Math.min(h, 34) : h;   // 黃色壓暗會變成髒髒的綠，往棕的靠
    return { h: main, s: clamp(A[3] / A[0] * .48, .12, .34), h2: warm ? main - 14 : main + clamp((h2 - h + 540) % 360 - 180, -22, 22), hz: h2 > 28 && h2 < 110 ? 28 : h2, s2: B ? clamp(B[0][3] / B[0][0] * .32, .1, .24) : .15 };
  };

  const cover = f => { const c = canvas(640, 640); f(c.getContext("2d")); return c; };
  const songs = [
    { title: "末班車開往海邊", artist: "晚安電台", bpm: 84, dur: 62, seed: 11, lines: [[3.6, "末班車經過沒有人的站"], [8.2, "你把整個夏天摺進口袋"], [12.8, "窗外的海一直沒有睡"], [17.2, "它把路燈一盞一盞背起來"], [22.4, "如果你也聽見了"], [26.2, "就在原地等我一下"], [30.6, "我帶著風 和一點點鹽"], [35.2, "從很遠的地方回家"], [40.2, "月亮停在屋頂上"], [44.4, "像一張還沒播完的唱片"], [49.2, "我們不說話 就坐著聽"], [55.5, ""]],
      art: () => cover(g => { const s = g.createLinearGradient(0, 0, 0, 640); s.addColorStop(0, "#1d2c39"); s.addColorStop(.58, "#667c87"); s.addColorStop(.581, "#22333f"); s.addColorStop(1, "#131d26"); g.fillStyle = s; g.fillRect(0, 0, 640, 640); g.fillStyle = "#dcb591"; g.beginPath(); g.arc(400, 372, 118, Math.PI, 0); g.fill(); for (let i = 0; i < 9; i++) { g.fillStyle = `rgba(220,181,145,${.75 - i * .07})`; g.fillRect(400 - 105 + i * 9 + (i % 2) * 14, 386 + i * 24, 210 - i * 18, 9); } g.fillStyle = "#e7e0d4"; g.fillRect(64, 318, 176, 50); g.fillStyle = "#1d2c39"; for (let i = 0; i < 5; i++) g.fillRect(76 + i * 32, 328, 22, 18); g.fillStyle = "#e7e0d4"; g.fillRect(0, 370, 640, 3); }) },
    { title: "Static and Rain", artist: "The Low Tides", bpm: 72, dur: 54, seed: 29, lines: [[3.4, "Turn the dial until the static sounds like rain"], [9.2, "There's a kitchen light still burning down the lane"], [15, "And nobody's calling"], [18.6, "So let it play again"], [23.4, "We were counting all the windows going dark"], [29, "Till the only one left open was the stars"], [35, "Stay a little longer"], [39.2, "There's nowhere we have to be"], [44.6, "Just the hum of the night and me"], [50, ""]],
      art: () => cover(g => { g.fillStyle = "#3b3742"; g.fillRect(0, 0, 640, 640); const r = rng(4); for (let i = 0; i < 150; i++) { g.strokeStyle = `rgba(208,203,218,${.12 + r() * .4})`; g.lineWidth = 2 + r() * 3; const x = r() * 700, y = r() * 640; g.beginPath(); g.moveTo(x, y); g.lineTo(x - 16, y + 46 + r() * 40); g.stroke(); } g.fillStyle = "#201e26"; g.fillRect(150, 270, 340, 230); g.fillStyle = "#d0bb92"; g.fillRect(186, 306, 150, 76); g.beginPath(); g.arc(420, 384, 46, 0, TAU); g.fill(); g.fillStyle = "#3b3742"; g.beginPath(); g.arc(420, 384, 12, 0, TAU); g.fill(); g.strokeStyle = "#201e26"; g.lineWidth = 9; g.beginPath(); g.moveTo(440, 270); g.lineTo(540, 120); g.stroke(); }) },
  ];
  // 島的歌詞是 [幾秒, 文字, 每個字幾秒]，"♪" 是沒有人唱。off：使用者調的歌詞時間。沒有逐句時間的歌 none＝1，畫面改放歌名或時鐘；wait＝還在找
  const song = o => {
    const L = o.lrc || [], off = o.off || 0, lines = [];
    L.forEach(([t, x, ct], i) => {
      const at = Math.max(0, t - off), end = i + 1 < L.length ? L[i + 1][0] - off : o.dur, cs = [...x]; if (x === "♪") x = ""; if (!x && !lines.length) return;
      lines.push({ t: at, x, end: Math.max(at + .2, end), ct: x && ct && ct.length === cs.length ? ct.map(v => v - off).filter((v, n) => cs[n].trim()) : null });
    });
    const none = !o.wait && !lines.some(l => l.x); if (none) lines.splice(0, lines.length, { t: 0, x: o.title, end: o.dur }, { t: o.dur, x: "", end: o.dur });
    return { title: o.title, artist: o.artist || "", dur: o.dur, bpm: o.bpm || 76, calm: !o.bpm, lines, none, art: o.art, pal: palette(o.art) };
  };
  const demo = en => { const s = songs[en ? 1 : 0]; return s.ok || (s.ok = song({ ...s, art: s.art(), lrc: s.lines })); };
  const info = { next: null, en: false };   // next：下一個行程 { when, name }，沒有就是 null；en：介面是英文

  // 把一句話排成幾行，回傳每個字的位置；中文可以從任何地方換行，英文整個單字一起換
  const layout = (g, text, font, sizes, width, maxLines, lh = 1.28) => {
    const toks = text.match(/[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]|[^\s\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]+|\s+/g) || []; let best;
    for (const px of sizes) {
      g.font = font(px); const W = x => g.measureText(x).width, rows = [{ w: 0, c: [] }]; let x = 0;
      for (const k of toks) {
        const w = W(k); if (!k.trim()) { if (x) x += w; continue; }
        if (x && x + w > width) { rows.push({ w: 0, c: [] }); x = 0; }
        const r = rows.at(-1); [...k].forEach((ch, n, a) => r.c.push({ ch, x: x + W(a.slice(0, n + 1).join("")) - W(ch), w: W(ch) })); x += w; r.w = x;
      }
      best = { px, h: (rows.length - 1) * px * lh + px, wide: Math.max(...rows.map(r => r.w)), chars: rows.flatMap((r, i) => r.c.map(c => ({ ...c, y: i * px * lh }))) };
      if (rows.length <= maxLines) break;
    }
    return best;
  };
  // 字體：八種樣子都能換。wt：畫面上要的粗細（200 時鐘、400 小字、500 內文、600 正在唱的）在這套字裡用哪一個；css：跟 Google Fonts 要的；沒有 css 的是自己附的
  const FACES = {
    serif: { fam: '"Noto Serif TC"', css: "Noto+Serif+TC:wght@200;400;500;600", wt: { 200: 200, 400: 400, 500: 500, 600: 600 } },
    ming: { fam: '"Cactus Classical Serif"', css: "Cactus+Classical+Serif", wt: { 200: 400, 400: 400, 500: 400, 600: 400 } },
    kai: { fam: '"LXGW WenKai TC"', css: "LXGW+WenKai+TC:wght@300;400;700", wt: { 200: 300, 400: 400, 500: 400, 600: 700 } },
    sans: { fam: '"Noto Sans TC"', css: "Noto+Sans+TC:wght@200;400;500;700", wt: { 200: 200, 400: 400, 500: 500, 600: 700 } },
    round: { fam: '"Chiron GoRound TC"', css: "Chiron+GoRound+TC:wght@200;400;500;600", wt: { 200: 200, 400: 400, 500: 500, 600: 600 } },
    pixel: { fam: '"Cubic 11"', pixel: 1, wt: { 200: 400, 400: 400, 500: 400, 600: 400 } },
  };
  const type = { face: FACES.serif, key: "serif", use: k => { type.key = FACES[k] ? k : "serif"; type.face = FACES[type.key]; } }, font = w => s => `${type.face.wt[w]} ${s.toFixed(2)}px ${type.face.fam}, "Microsoft JhengHei", serif`;
  const clock = d => String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  const day = d => info.en ? d.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" }) : `${d.getMonth() + 1} 月 ${d.getDate()} 日 星期${"日一二三四五六"[d.getDay()]}`;
  const next = () => info.next ? info.next.when + "　" + info.next.name : "";
  // 放不下就截掉，最後補「…」。W：量寬度的函式
  const clip = (s, W, w) => { if (W(s) <= w) return s; const a = [...s]; while (a.length > 1 && W(a.join("").trimEnd() + "…") > w) a.pop(); return a.join("").trimEnd() + "…"; };
  const blink = t => { const f = (t + Math.sin(Math.floor(t / 4.3) * 7.1) * .9) % 4.3; return f > 4 && f < 4.14 ? 0 : 1; };
  return { FACES, type, font, TAU, clamp, lerp, ease, out, rng, canvas, hsl, beat, palette, song, demo, info, next, clip, layout, clock, day, blink };
})();

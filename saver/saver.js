// 待機畫面：沒人用電腦時蓋滿螢幕。島（index.html）決定什麼時候出現、給現在播到哪；這裡準備字型和封面、畫、換歌時淡入淡出。
// 每一格都只由「播到第幾秒」算出來，快轉、暫停、換歌都不用另外處理
const Saver = (() => {
  const { ease, clamp, canvas } = Kit;
  const STYLES = { stage: Elegant, sun: Elegant, window: Elegant, column: Elegant, plain: Simple, box: Simple, vinyl: Simple, flow: Simple }, CATS = { plain: 1, box: 1, vinyl: 1, flow: 1 };
  const wait = ms => new Promise(r => setTimeout(r, ms)), clear = () => [Roll, Simple, Elegant].forEach(s => s.reset());
  const paint = (c, W, H, t, now, song, o) => (STYLES[o.style] || Elegant).draw(c, W, H, t, now, song, { scene: STYLES[o.style] ? o.style : "stage", coat: o.coat || undefined, date: o.date });

  /* ---------- 字型、封面 ---------- */
  const here = document.currentScript.src.replace(/[^/]*$/, "");
  const sheets = {}, sheet = k => sheets[k] ||= new Promise(res => { const l = document.createElement("link"); l.rel = "stylesheet"; l.href = `https://fonts.googleapis.com/css2?family=${Kit.FACES[k].css}&display=swap`; l.onload = () => res(); l.onerror = () => { delete sheets[k]; l.remove(); res(); }; document.head.append(l); });   // 沒有網路：下次再要一次
  const DEF = { stage: "serif", sun: "serif", window: "serif", column: "serif", plain: "pixel", box: "pixel", vinyl: "pixel", flow: "pixel" }, faceOf = (style, face) => Kit.FACES[face] ? face : DEF[style] || "serif";   // 沒有指定字體時用的
  const pixel = new FontFace("Cubic 11", `url("${here}Cubic_11.woff2")`); document.fonts.add(pixel);
  // 畫布不會等字型：先要好這首歌用到的字，晚到的話重畫一次
  const fonts = async (face, words) => {
    if (Kit.FACES[face].pixel) { if (pixel.status !== "loaded") { await pixel.load().catch(() => 0); Pixel.reset(); clear(); } return; }
    await sheet(face); const text = [...new Set(words + "0123456789: …" + Kit.day(new Date()) + "零十時分")].sort().join("");
    const { wt, fam } = Kit.FACES[face]; await Promise.all([...new Set([200, 400, 500, 600].map(w => wt[w]))].map(w => document.fonts.load(`${w} 40px ${fam}`, text))).catch(() => 0);
  };
  const blank = title => { let h = 0; for (const ch of title) h = (h * 31 + ch.codePointAt(0)) % 360; const c = canvas(480, 480), g = c.getContext("2d"), q = g.createLinearGradient(0, 0, 480, 480); q.addColorStop(0, `hsl(${h} 42% 46%)`); q.addColorStop(1, `hsl(${(h + 50) % 360} 46% 24%)`); g.fillStyle = q; g.fillRect(0, 0, 480, 480); g.fillStyle = "rgba(255,255,255,.9)"; g.beginPath(); g.ellipse(205, 322, 46, 36, -.35, 0, 7); g.fill(); g.fillRect(236, 140, 14, 184); g.beginPath(); g.moveTo(250, 140); g.quadraticCurveTo(262, 196, 322, 214); g.quadraticCurveTo(296, 176, 250, 168); g.fill(); return c; };   // 沒有封面
  const picture = url => new Promise(res => { if (!url) return res(null); const i = new Image(); i.crossOrigin = "anonymous"; i.onload = () => { const s = Math.min(i.naturalWidth, i.naturalHeight), c = canvas(640, 640), g = c.getContext("2d"); g.imageSmoothingQuality = "high"; g.drawImage(i, (i.naturalWidth - s) / 2, (i.naturalHeight - s) / 2, s, s, 0, 0, 640, 640); res(c); }; i.onerror = () => res(null); i.src = url; });
  const ready = async (face, m) => {
    const words = m ? m.title + m.artist + (m.lrc || []).map(l => l[1]).join("") : "", f = fonts(face, words + Kit.next()), art = m && (await Promise.race([picture(m.art), wait(1500)]) || blank(m.title));
    let late = true; await Promise.race([f.then(() => { late = false; }), wait(1600)]); if (late) f.then(clear);
    return m ? Kit.song({ ...m, art }) : null;
  };

  /* ---------- 蓋滿螢幕的那一張 ---------- */
  let o = null, box, cv, c, raf = 0, turn = 0, want, has, id, cur, old = null, since = 0, last = 0, held = 0, first = null, warmed = 0, pre = null, tag, scale = 1, gaps = [], prev = 0, live = "serif";
  const size = () => { const m = Math.round(innerHeight * .016); cv._m = m; cv.width = Math.round((innerWidth + m * 2) * devicePixelRatio * scale); cv.height = Math.round((innerHeight + m * 2) * devicePixelRatio * scale); cv.style.cssText = `position:absolute;left:${-m}px;top:${-m}px;width:${innerWidth + m * 2}px;height:${innerHeight + m * 2}px;display:block;will-change:transform`; clear(); old = null; };
  const frame = now => {
    if (!o) return; raf = requestAnimationFrame(frame); if (o.rest && o.rest() && now - last < 1000) { prev = 0; return; }   // 螢幕關著：一秒畫一次就好
    try {
      const s = o.get(), k = s ? s.key : "-", stop = !!(s && s.paused); if (tag._on !== stop) { tag._on = stop; tag.style.opacity = stop ? 1 : 0; tag.style.transitionDelay = stop ? ".8s" : "0s"; }
      if (k !== want) { want = k; const my = ++turn, st = faceOf(o.style, o.face); (pre && pre.k === k + st ? pre.p : ready(st, s && s.make())).then(v => { if (my !== turn || !o) return; if (cur !== undefined && cv.width) { old = canvas(cv.width, cv.height); old.getContext("2d").drawImage(cv, 0, 0); } live = st; clear(); cur = v; has = k; id = s && s.id; pre = null; since = performance.now(); }).catch(e => o && o.fail(e)); }
      if (cur === undefined) { prev = 0; return; }
      if (now - last < (cur ? 5 : 12)) return; last = now;   // 跟著螢幕的更新率畫；沒放歌時動得很慢，一半就夠
      if (s && s.id === id) held = s.t;   // 下一首還在準備：這一首的歌詞先停著，背景照常動
      if (prev && cur) { gaps.push(now - prev); if (gaps.length === 90) { const g = gaps.sort((a, b) => a - b)[45]; gaps = []; if (g > 42 && scale > .5) { scale *= .75; size(); } } } prev = now;   // 這台畫不動：畫小一點再放大
      const m = cv._m, x = (Math.sin(now / 97e3) * m).toFixed(2), y = (Math.sin(now / 71e3) * m).toFixed(2), tr = `translate(${x}px,${y}px)`; if (cv._t !== tr) cv.style.transform = cv._t = tr;   // 整張慢慢漂，OLED 才不會烙印。不取整，不然每幾秒整個畫面會跳一格
      Kit.type.use(live); paint(c, cv.width, cv.height, cur ? clamp(held, 0, cur.dur - .01) : now / 1000, now / 1000, cur, o);
      if (old) { const q = ease(clamp((performance.now() - since) / 700)); if (q < 1) { c.globalAlpha = 1 - q; c.drawImage(old, 0, 0, cv.width, cv.height); c.globalAlpha = 1; } else old = null; }
      if (first && ++warmed > 4) { first(); first = null; box.style.opacity = 1; }   // 前幾格最花時間（字、顯示卡的程式第一次用），畫完才淡入
    } catch (e) { const f = o.fail; gaps = []; cancelAnimationFrame(raf); f(e); }   // 壞了就停，收起來的那 0.3 秒不要一直重複壞
  };
  // 還沒蓋上螢幕就先把字型、封面、歌詞準備好（最多 1.6 秒），蓋上去馬上有畫面
  const warm = opt => { const s = opt.get(), st = faceOf(opt.style, opt.face), k = (s ? s.key : "-") + st; pre = { k, p: ready(st, s && s.make()) }; return pre.p.catch(() => { pre = null; }); };
  // opt：style、coat、get()＝{ key, id, t, paused, make() } 或 null（沒放歌）、rest()＝不用畫、fail(錯誤)、stop＝「已暫停」。前幾格畫好才回來
  const show = opt => { o = opt; want = has = id = cur = undefined; old = null; last = prev = held = warmed = 0; gaps = []; box = document.createElement("div"); box.id = "saver"; box.setAttribute("aria-hidden", "true"); cv = document.createElement("canvas"); tag = document.createElement("div"); tag.className = "sv-stop"; tag.textContent = opt.stop || ""; box.append(cv, tag); document.body.append(box); c = cv.getContext("2d", { alpha: false }); size(); addEventListener("resize", size); return new Promise(r => { first = r; raf = requestAnimationFrame(frame); }); };
  const set = (style, coat, face) => { if (!o || (o.style === style && o.coat === coat && o.face === face)) return; Object.assign(o, { style, coat, face }); want = undefined; };
  const hide = async () => { if (!o) return; const b = box; b.style.opacity = 0; await wait(300); if (b !== box || !o) return; o = pre = null; turn++; cancelAnimationFrame(raf); removeEventListener("resize", size); b.remove(); cv.width = cv.height = 1; cur = old = null; clear(); };

  // 設定裡的小圖：同一份程式畫一格假歌
  const SHOT = { stage: 20.4, sun: 20.4, window: 20.4, column: 20.4, plain: 20.4, box: 18.8, vinyl: 20.4, flow: 19.6 };
  const thumb = async (el, style, coat, face) => { const s = Kit.demo(Kit.info.en), t = SHOT[style], fc = faceOf(style, face); await fonts(fc, s.title + s.artist + s.lines.map(l => l.x).join("")); Kit.type.use(fc); clear(); paint(el.getContext("2d"), el.width, el.height, t, t, s, { style, coat, date: new Date(2027, 0, 2, 10, 18) }); clear(); };
  return { show, warm, hide, set, thumb, faceOf, fonts, STYLES: Object.keys(STYLES), CATS };
})();

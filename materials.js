// 歌詞靈動島：特殊背景的繪圖程式（由 index.html 的 loadMaterials() 在選到這些背景時才載入）。
// 用到的變數和函式（island、desk、S、BD、bdCanvas、auto、COVER_RGB、COVER_PAL、spArtImg、ptr、rng、hex2rgb、rgba…）都在 index.html 裡。
// 液態玻璃用的兩個離屏緩衝區（銳利原圖＋柔焦護字層）與紙墨消光噪點磚
const lqSharp = document.createElement("canvas"), lqSharpCtx = lqSharp.getContext("2d", { willReadFrequently: true });
const lqFrost = document.createElement("canvas"), lqFrostCtx = lqFrost.getContext("2d", { willReadFrequently: true });
let grainTile = null;
function getGrainTile() {
  if (grainTile) return grainTile;
  const c = document.createElement("canvas"); c.width = c.height = 128;
  const g = c.getContext("2d"), im = g.createImageData(128, 128), d = im.data, r = rng(9021);
  for (let i = 0; i < d.length; i += 4) {
    const v = r() > .5 ? 255 : 0, a = Math.round((r() * r()) * 26);
    d[i] = v; d[i + 1] = v; d[i + 2] = v; d[i + 3] = a;
  }
  g.putImageData(im, 0, 0);
  return grainTile = c;
}

const sstep = (a, b, x) => { const k = Math.max(0, Math.min(1, (x - a) / (b - a))); return k * k * (3 - 2 * k); };
function bilerp(data, sw, sh, fx, fy, ch) {
  const x = Math.max(0, Math.min(sw - 1.001, fx)), y = Math.max(0, Math.min(sh - 1.001, fy));
  const x0 = x | 0, y0 = y | 0, tx = x - x0, ty = y - y0;
  const i00 = (y0 * sw + x0) * 4 + ch, i10 = i00 + 4, i01 = i00 + sw * 4, i11 = i01 + 4;
  return (data[i00] * (1 - tx) + data[i10] * tx) * (1 - ty) + (data[i01] * (1 - tx) + data[i11] * tx) * ty;
}

function renderCoverFluid(cv, W, H, now) {
  const still = document.body.classList.contains("still");
  if (!bgDirty && !still && now - lastFluidAt < 66) return;
  if (!bgDirty && still && lastFluidAt > -1e8) return;
  lastFluidAt = now;
  const cW = H > 80 ? 112 : 96, cH = H > 80 ? 64 : 36;
  if (cv.width !== cW || cv.height !== cH) { cv.width = cW; cv.height = cH; }
  const pal = (COVER_PAL.length >= 4 ? COVER_PAL : ALBUMS[0].cover.map(hex2rgb)).map((rgb, k) => {
    const [h, s, l] = rgb2hsl(rgb);
    const sat = s < .08 ? s : Math.min(.88, Math.max(s * 1.25, .54));
    const tgtL = [.36, .15, .44, .26][k];
    return hsl2rgb(h, sat, l * .25 + tgtL * .75);
  });
  const baseDark = (() => { const [h, s] = rgb2hsl(pal[1]); return hsl2rgb(h, Math.min(s, .55), .09); })();
  const tau = still ? 1.85 : now * .00055;
  const g = cv.getContext("2d"), out = g.createImageData(cW, cH), od = out.data;

  for (let y = 0; y < cH; y++) {
    const v = y / (cH - 1);
    for (let x = 0; x < cW; x++) {
      const u = x / (cW - 1);
      // 雙層流體旋度扭曲（Domain Warping），呈現 Apple Music 絲綢流光感
      const wx = u + .26 * Math.sin(v * 3.1 + tau * 1.3) + .14 * Math.cos((u + v) * 4.4 - tau * .9);
      const wy = v + .24 * Math.cos(u * 2.8 - tau * 1.1) + .14 * Math.sin((u - v) * 4.0 + tau * 1.2);
      const w1 = .5 + .5 * Math.sin(wx * 3.4 + tau);
      const w2 = .5 + .5 * Math.cos(wy * 3.2 - tau * .8);
      const w3 = Math.pow(.5 + .5 * Math.sin((wx - wy) * 2.7 + tau * 1.15), 1.6);
      // 左側專輯封面處自然湧出主色光暈
      const leftGlow = Math.exp(-((u - .12) * (u - .12) * 5.5 + (v - .45) * (v - .45) * 2.2));

      let r = baseDark[0], gg = baseDark[1], b = baseDark[2];
      r = r * (1 - w1 * .72) + pal[0][0] * (w1 * .72);
      gg = gg * (1 - w1 * .72) + pal[0][1] * (w1 * .72);
      b = b * (1 - w1 * .72) + pal[0][2] * (w1 * .72);

      r = r * (1 - w2 * .52) + pal[3][0] * (w2 * .52);
      gg = gg * (1 - w2 * .52) + pal[3][1] * (w2 * .52);
      b = b * (1 - w2 * .52) + pal[3][2] * (w2 * .52);

      const silk = w3 * .44 + leftGlow * .38;
      const k3 = Math.min(.78, silk);
      r = r * (1 - k3) + pal[2][0] * k3;
      gg = gg * (1 - k3) + pal[2][1] * k3;
      b = b * (1 - k3) + pal[2][2] * k3;

      // 中央至右側歌詞閱讀帶自動壓穩明度，確保白字對比恆大於 5.5 : 1
      const readZone = sstep(.18, .45, u);
      const curL = lum([r, gg, b]);
      const maxL = .26 - readZone * .09;
      if (curL > maxL) {
        const scale = Math.pow(maxL / Math.max(.01, curL), .52);
        r *= scale; gg *= scale; b *= scale;
      }
      const idx = (y * cW + x) * 4;
      od[idx] = r; od[idx + 1] = gg; od[idx + 2] = b; od[idx + 3] = 255;
    }
  }
  g.putImageData(out, 0, 0);
}

function renderCoverBlur(cv, W, H, now) {
  const still = document.body.classList.contains("still");
  // 不會動：只在換歌、島的大小停下來時畫一次
  const bk = [Math.round(W), Math.round(H), albumIdx, !!spArtImg].join("|");
  if (!bgDirty && bk === renderCoverBlur.key) return;
  if (performance.now() < sizingUntil) return;
  renderCoverBlur.key = bk;
  lastBlurAt = now;
  const cW = Math.max(4, Math.round(W)), cH = Math.max(4, Math.round(H));
  if (cv.width !== cW || cv.height !== cH) { cv.width = cW; cv.height = cH; }
  const g = cv.getContext("2d");
  const art = (spTrack && spArtImg) ? spArtImg : getDemoArt(albumIdx).canvas;
  const side = Math.max(cW, cH) * 1.42;
  const driftX = 0, driftY = 0;
  g.save();
  g.fillStyle = "#0b0d12"; g.fillRect(0, 0, cW, cH);
  g.filter = `blur(${H > 80 ? 22 : 16}px) saturate(.85)`;
  g.drawImage(art, (cW - side) * .42 + driftX, (cH - side) * .46 + driftY, side, side);
  g.filter = "none";
  // 不對稱遮罩：左邊封面區保留透光呼吸感，歌詞閱讀區加深維持高對比
  const vg = g.createLinearGradient(0, 0, cW, 0);
  vg.addColorStop(0, "rgba(8,10,15,.22)");
  vg.addColorStop(.26, "rgba(8,10,15,.46)");
  vg.addColorStop(.65, "rgba(8,10,15,.62)");
  vg.addColorStop(1, "rgba(8,10,15,.58)");
  g.fillStyle = vg; g.fillRect(0, 0, cW, cH);
  g.restore();
}

function renderGrain(cv, W, H) {
  const dark = !auto.darkText;
  const key = [Math.round(W), Math.round(H), dark ? 1 : 0, albumIdx, COVER_RGB.join(",")].join("|");
  if (key === grKey && !bgDirty) return;
  if (performance.now() < sizingUntil) return;   // 島變大變小的途中畫了會被拉伸
  grKey = key;
  const sc = Math.min(2, window.devicePixelRatio || 1.5);
  const cW = Math.max(4, Math.round(W * sc)), cH = Math.max(4, Math.round(H * sc));
  if (cv.width !== cW || cv.height !== cH) { cv.width = cW; cv.height = cH; }
  const g = cv.getContext("2d");
  g.save();
  g.fillStyle = dark ? "#1b1b1a" : "#efefed";
  g.fillRect(0, 0, cW, cH);
  // 左上至左下角淡墨／水彩封面色暈染（低彩度、不搶字）
  const [h, s] = rgb2hsl(COVER_RGB);
  const wash1 = hsl2rgb(h, Math.min(s, .44), dark ? .30 : .78);
  const wash2 = hsl2rgb(h + 24, Math.min(s, .36), dark ? .22 : .84);
  const rg1 = g.createRadialGradient(cW * .12, cH * .38, 0, cW * .12, cH * .38, Math.max(cW * .56, cH * .9));
  rg1.addColorStop(0, rgba(wash1, .2));
  rg1.addColorStop(1, rgba(wash1, 0));
  g.fillStyle = rg1; g.fillRect(0, 0, cW, cH);
  const rg2 = g.createRadialGradient(cW * .88, cH * .82, 0, cW * .88, cH * .82, cW * .42);
  rg2.addColorStop(0, rgba(wash2, dark ? .20 : .26));
  rg2.addColorStop(1, rgba(wash2, 0));
  g.fillStyle = rg2; g.fillRect(0, 0, cW, cH);
  // 疊上單色類比微粒（紙張纖維／底片暗房質感）
  const pat = g.createPattern(getGrainTile(), "repeat");
  g.globalCompositeOperation = dark ? "screen" : "multiply";
  g.fillStyle = pat; g.fillRect(0, 0, cW, cH);
  g.restore();
}

// 參考 lyricify.app 首頁 showcase2.png 的絨霧封面 Mesh：左偏冷紫／主色絨霧、右過渡至柔和暖灰褐，柔焦不死黑且白字清晰
function renderLyricifyMesh(cv, W, H, now) {
  const still = document.body.classList.contains("still");
  if (!bgDirty && !still && now - lastLyricifyAt < 100) return;
  if (!bgDirty && still && lastLyricifyAt > -1e8) return;
  lastLyricifyAt = now;
  const cW = H > 80 ? 112 : 88, cH = H > 80 ? 64 : 32;
  if (cv.width !== cW || cv.height !== cH) { cv.width = cW; cv.height = cH; }
  const raw = COVER_PAL.length >= 4 ? COVER_PAL : ALBUMS[0].cover.map(hex2rgb);
  const [h0, s0] = rgb2hsl(raw[0]), [h1, s1] = rgb2hsl(raw[1]), [h2, s2] = rgb2hsl(raw[2]);
  // 調製 Lyricify 標誌性的粉霧絨面色調（中低飽和度、中暗絨霧明度 .24~.33）
  const cLeftTop = hsl2rgb(h0, Math.min(.46, Math.max(.26, s0 * .78)), .32);
  const cLeftBot = hsl2rgb(h1, Math.min(.42, Math.max(.22, s1 * .72)), .24);
  const cRightTop = hsl2rgb(h2 + 28, Math.min(.26, Math.max(.14, s2 * .45)), .29);
  const cRightBot = hsl2rgb(h0 + 42, Math.min(.22, Math.max(.12, s0 * .38)), .23);
  const cGlow = hsl2rgb(h2, Math.min(.54, Math.max(.32, s2 * .85)), .38);

  const tau = still ? 1.2 : now * .00038;
  const g = cv.getContext("2d"), out = g.createImageData(cW, cH), od = out.data;
  for (let y = 0; y < cH; y++) {
    const v = y / (cH - 1);
    for (let x = 0; x < cW; x++) {
      const u = x / (cW - 1);
      const su = Math.min(1, Math.max(0, u + .10 * Math.sin(v * 2.6 + tau) + .06 * Math.cos(u * 3.0 - tau * .8)));
      const sv = Math.min(1, Math.max(0, v + .10 * Math.cos(u * 2.4 - tau * .9)));
      // 雙線性四角絨霧漸層融合
      const topR = cLeftTop[0] * (1 - su) + cRightTop[0] * su;
      const topG = cLeftTop[1] * (1 - su) + cRightTop[1] * su;
      const topB = cLeftTop[2] * (1 - su) + cRightTop[2] * su;
      const botR = cLeftBot[0] * (1 - su) + cRightBot[0] * su;
      const botG = cLeftBot[1] * (1 - su) + cRightBot[1] * su;
      const botB = cLeftBot[2] * (1 - su) + cRightBot[2] * su;
      let r = topR * (1 - sv) + botR * sv;
      let gg = topG * (1 - sv) + botG * sv;
      let b = topB * (1 - sv) + botB * sv;

      // 左側專輯封面後方柔和光暈（襯托懸浮封面陰影）
      const gx = .18 + .05 * Math.sin(tau), gy = .40 + .05 * Math.cos(tau * .8);
      const glow = Math.exp(-((u - gx) * (u - gx) * 5.2 + (v - gy) * (v - gy) * 3.4)) * .34;
      r = r * (1 - glow) + cGlow[0] * glow;
      gg = gg * (1 - glow) + cGlow[1] * glow;
      b = b * (1 - glow) + cGlow[2] * glow;

      // 右側歌詞舞台明度上限保護（維持絨霧通透感同時確保白字對比 >= 4.7:1）
      const readK = sstep(.26, .48, u);
      const curL = lum([r, gg, b]), capL = .28 - readK * .045;
      if (curL > capL) {
        const sc = Math.pow(capL / Math.max(.01, curL), .5);
        r *= sc; gg *= sc; b *= sc;
      }
      const idx = (y * cW + x) * 4;
      od[idx] = r; od[idx + 1] = gg; od[idx + 2] = b; od[idx + 3] = 255;
    }
  }
  g.putImageData(out, 0, 0);
}


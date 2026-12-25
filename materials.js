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
  const art = spArtImg || getDemoArt(albumIdx).canvas;   // 沒播歌時留著上一首的，跟兩邊小圓同一色
  const side = Math.max(cW, cH) * 1.42;
  const driftX = 0, driftY = 0;
  g.save();
  g.fillStyle = "#0b0d12"; g.fillRect(0, 0, cW, cH);
  g.filter = `blur(${Math.round(Math.max(16, side * .09))}px) saturate(.85)`;   // 跟著圖的大小，展開時才看不出封面裡的形狀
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


// ---------- 液態玻璃（WebGL） ----------
// 島的邊緣像一圈透鏡：越靠邊把後面的畫面往裡折得越多、中間微微放大，外圈清楚、往內變成柔焦玻璃，再疊底色和邊緣反光。
// 公式照 Antigravity 的版本，改在顯示卡上一個像素一個像素算。後面的畫面整張當貼圖，畫面變了才重新上傳；
// 島移動、變大變小時只改座標，每格畫面都跟得上，也能把島外 34px 的東西折進來。
const LQ_VS = `#version 300 es
in vec2 p; void main() { gl_Position = vec4(p, 0., 1.); }`;
const LQ_FS = `#version 300 es
precision highp float;
uniform sampler2D tex;
uniform vec2 srcSize, origin, isl, tintScale;
uniform float scale, R, bezel, maxDisp, blurPx, coreA, rimA, dark, dpr, satK;
uniform vec3 tint;
out vec4 o;
vec2 uv(vec2 cssPos) { return clamp((origin + cssPos) * scale / srcSize, vec2(.001), vec2(.999)); }
vec3 at(vec2 cssPos, float l) { return textureLod(tex, uv(cssPos), l).rgb; }
float sstep(float a, float b, float x) { float k = clamp((x - a) / (b - a), 0., 1.); return k * k * (3. - 2. * k); }
vec3 sat(vec3 c, float s) { float l = dot(c, vec3(.2126, .7152, .0722)); return mix(vec3(l), c, s); }
void main() {
  vec2 x = vec2(gl_FragCoord.x, isl.y * dpr - gl_FragCoord.y) / dpr;
  vec2 h = isl * .5, b = h - R, a = abs(x - h) - b, sg = sign(x - h);
  vec2 oo = max(a, 0.);
  float outL = length(oo), sdf = outL + min(max(a.x, a.y), 0.) - R;
  if (sdf > .5) { o = vec4(0.); return; }
  float u = max(-sdf, 0.);
  vec2 n = outL > 1e-4 ? oo / outL * sg : (a.x > a.y ? vec2(sg.x, 0.) : vec2(0., sg.y));
  float bt = u < bezel ? 1. - u / bezel : 0.;
  float slope = bt * bt * (2.25 - 1.25 * bt), disp = maxDisp * slope, mag = .065 * (1. - bt * .35);
  vec2 v = -n * disp - (x - h) * mag;
  // 清楚的那層：三個顏色各偏一點點（很細的色散）。越靠邊壓縮得越多，改取縮小過的貼圖，後面有字時才不會拉成一條一條的彩色直線
  float sl = clamp(log2(max(1., scale)) + 2.8 * smoothstep(0., .55, bt), 0., 4.5);
  vec3 sharp = sat(vec3(at(x + v * .985, sl).r, at(x + v, sl).g, at(x + v * 1.015, sl).b), 1.12 * satK);
  // 柔焦那層：先取縮小過的貼圖（mipmap，本身就是模糊的），再在圓盤上取 12 點平均，才不會有一圈一圈的花紋
  vec2 f = x - (x - h) * mag * .6; vec3 fr = vec3(0.);
  float lod = log2(max(1., blurPx * scale * .45));
  for (int i = 0; i < 12; i++) { float t = float(i) * 2.39996, r = sqrt((float(i) + .5) / 12.) * blurPx; fr += textureLod(tex, uv(f + vec2(cos(t), sin(t)) * r), lod).rgb; }
  fr = sat(fr / 12., 1.38 * satK);
  float clr = .08 + .80 * sstep(.18, .72, bt);
  vec3 c = mix(fr, sharp, clr);
  float lip = sstep(.68, .98, bt), veil = mix(coreA, rimA, lip);
  c = mix(c, tint, veil);
  if (bt > .32) {
    vec2 L = vec2(-.52, -.85); float ndl = -dot(n, L);
    float s1 = pow(max(0., ndl), 3.6) * pow(bt, 2.6) * (dark > .5 ? .56 : .44);
    float s2 = pow(max(0., -ndl), 4.4) * pow(bt, 3.) * .18, fres = pow(bt, 4.) * (dark > .5 ? .2 : .12);
    c += s1 + s2 + fres;
  }
  o = vec4(clamp(c, 0., 1.), clamp(.5 - sdf, 0., 1.));
}`;
let lqGL = null, lqNo = false, lqWait = 0;
function lqInit() {
  const cv = $("lqCanvas"), gl = cv.getContext("webgl2", { premultipliedAlpha: false, antialias: false });
  if (!gl || gl.isContextLost()) return null;
  const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const pr = gl.createProgram();
  gl.attachShader(pr, sh(gl.VERTEX_SHADER, LQ_VS)); gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, LQ_FS)); gl.linkProgram(pr);
  if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) return null;
  gl.useProgram(pr);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(pr, "p"); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex);
  [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T].forEach(k => gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE));
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  const U = {}; ["srcSize", "origin", "isl", "scale", "R", "bezel", "maxDisp", "blurPx", "coreA", "rimA", "dark", "dpr", "tint", "satK"].forEach(k => U[k] = gl.getUniformLocation(pr, k));
  cv.addEventListener("webglcontextlost", e => { e.preventDefault(); lqGL = null; markBgDirty(); });
  cv.addEventListener("webglcontextrestored", () => { lqWait = 0; markBgDirty(); });
  return { gl, cv, U, srcKey: "", drawKey: "", box: [0, 0, 0, 0] };
}
function renderLiquidGL() {
  const src = APP ? (BD.on && bdCanvas.width ? bdCanvas : null) : $("wall");
  if (!src || !src.width) return;
  if (!lqGL && performance.now() > lqWait) { lqGL = lqInit(); lqWait = performance.now() + 2000; }   // 畫不出來時兩秒試一次就好
  // 顯示卡畫不出來：島改用模糊過的截圖（CSS 的 lq-no），不然整個透明、字看不清楚
  if (document.documentElement.classList.toggle("lq-no", !lqGL) !== lqNo) { lqNo = !lqGL; if (APP) appKick(100); }
  if (!lqGL) return;
  const { gl, cv, U } = lqGL, dpr = window.devicePixelRatio || 1;
  const W = island.offsetWidth, H = island.offsetHeight;
  if (W < 4 || H < 4) return;
  const ir = island.getBoundingClientRect(), dr = desk.getBoundingClientRect();
  const ox = APP ? ir.left - BD.rect[0] : ir.left - dr.left, oy = APP ? ir.top - BD.rect[1] : ir.top - dr.top;
  const scale = src.width / (APP ? (BD.rect[2] - BD.rect[0] || 1) : (desk.clientWidth || 1));
  // 後面的畫面變了才重新上傳（網頁：換桌布；電腦版：新的一張截圖）
  const sk = APP ? "bd" + BD.v : wallId + "|" + src.width + "x" + src.height + "|" + (drawWall.v || 0);
  // 電腦版收著時只拿島旁邊那一塊（透鏡、柔焦會用到島外約 60px，沿 32 點切，縮小的貼圖才跟整張的一樣）；
  // 展開、收起的途中拿整張，不用邊變大邊重拿
  const all = [0, 0, src.width, src.height], small = APP && H < 60 && !island.classList.contains("open");
  const box = m => !small ? all : [ox - m, oy - m, ox + W + m, oy + H + m].map((v, i) => Math.max(0, Math.min(all[2 + i % 2], (i < 2 ? Math.floor : Math.ceil)(v * scale / 32) * 32)));
  const nb = box(62);
  if (sk !== lqGL.srcKey || nb.some((v, i) => i < 2 ? v < lqGL.box[i] : v > lqGL.box[i])) {
    const b = box(94), [x, y, x1, y1] = lqGL.box = b[2] - b[0] > 8 && b[3] - b[1] > 8 ? b : all;
    lqGL.srcKey = sk;
    gl.pixelStorei(gl.UNPACK_SKIP_PIXELS, x); gl.pixelStorei(gl.UNPACK_SKIP_ROWS, y);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, x1 - x, y1 - y, 0, gl.RGBA, gl.UNSIGNED_BYTE, src);
    gl.generateMipmap(gl.TEXTURE_2D);
  }
  const B = lqGL.box;
  const rad = Math.min(parseFloat(getComputedStyle(island).borderTopLeftRadius) || 0, W / 2, H / 2);
  const tint = auto.tint || (auto.darkText ? [252, 253, 255] : [14, 17, 24]), coreA = auto.tintA ?? .18;
  const dk = [sk, B.join(), ox.toFixed(1), oy.toFixed(1), W, H, rad.toFixed(1), tint.join(), coreA.toFixed(2), S.blur, dpr].join("|");
  if (dk === lqGL.drawKey) return;
  lqGL.drawKey = dk;
  const cw = Math.round(W * dpr), ch = Math.round(H * dpr);
  if (cv.width !== cw || cv.height !== ch) { cv.width = cw; cv.height = ch; }
  gl.viewport(0, 0, cw, ch);
  const big = H > 80;
  gl.uniform2f(U.srcSize, B[2] - B[0], B[3] - B[1]); gl.uniform2f(U.origin, ox - B[0] / scale, oy - B[1] / scale); gl.uniform2f(U.isl, W, H);
  gl.uniform1f(U.scale, scale); gl.uniform1f(U.R, rad); gl.uniform1f(U.dpr, dpr);
  gl.uniform1f(U.bezel, big ? Math.min(23, Math.min(W, H) / 2 * .68) : Math.min(11.5, Math.min(W, H) / 2 * .6));
  gl.uniform1f(U.maxDisp, big ? 22 : 15.5);
  gl.uniform1f(U.blurPx, Math.max(5, (S.blur ?? 16) * .95));
  gl.uniform1f(U.coreA, coreA); gl.uniform1f(U.rimA, Math.max(coreA * .62, Math.min(coreA, .18)));
  gl.uniform1f(U.dark, auto.darkText ? 1 : 0); gl.uniform1f(U.satK, APP ? 1.2 : 1);   // 電腦版截來的圖沒有先加飽和度
  gl.uniform3f(U.tint, tint[0] / 255, tint[1] / 255, tint[2] / 255);
  gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
}

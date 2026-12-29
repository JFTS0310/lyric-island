// Mac 版專用。App 在網頁跑完之後才放進來，網站和 Windows 版沒有這一段。
// 每一塊各自 try：網站的網頁改版後對不上，頂多那一塊沒作用，不會弄壞整個島。
(() => {
  if (window.top !== window || !window.pywebview) return;
  const part = f => { try { f(); } catch (e) { console.warn("mac.js", e); } };
  const api = window.pywebview.api, first = 1000;   // Mac 版本號從 1001 起，跟 Windows 的 16 分得開
  const st = window.__mac = { outline: false, spotify: "ok" };

  // ---------- 說明文字換成 Mac 的說法：[原文, 中文, 英文] ----------
  const NO_GLASS = ["Mac 版還沒有毛玻璃，玻璃類的樣式都是深色底。", "The Mac version has no frosted glass yet, so glass styles use a dark background."];
  const LOCAL = ["這個網址等同密碼，不要傳給別人。只存在這台電腦，不會上傳。", "Treat this link like a password and don't share it. It stays on this computer and is never uploaded."];
  const SAY = [
    ["從右下角圖示叫回來", "從右上角的音符圖示叫回來", "Use the note icon in the menu bar"],
    ["要叫回來，點工作列右下角的圖示", "要叫回來，點右上角選單列的音符圖示", "To bring it back, click the note icon in the menu bar"],
    ["設定：滑鼠移到島上，按最右下角的圖示", "設定：滑鼠移到島上，按島右下角的圖示", "Settings: point at the island and click its last icon"],
    ["螢幕右下角的圖示按右鍵", "按右上角選單列的音符圖示，選「結束」", "Click the note icon in the menu bar, then Quit"],
    ["先關掉「開機自動啟動」，在右下角的圖示按右鍵「結束」，再刪掉 LyricIsland.exe。設定、行程、日曆網址在 %APPDATA%\\LyricIsland，不要了也一起刪",
      "先關掉「登入時自動啟動」，按選單列的音符圖示「結束」，再把「應用程式」裡的歌詞靈動島丟到垃圾桶", "Turn off “Open at login”, quit from the note icon in the menu bar, then move the app to the Trash"],
    ["在島上按右鍵（要版本 14）", "在島上按右鍵", "Right-click the island"],
    ["開機自動啟動", "登入時自動啟動", "Open at login"],
    ["下方置中（工作列上面）", "下方置中（Dock 上面）", "Bottom center (above the Dock)"],
    ["下載後，先從螢幕右下角的圖示結束現在這個，再開新的。設定都會留著。", "按一下自動下載、換好、重開。設定都會留著。", "One click downloads, swaps and restarts. Your settings stay."],
    ["存到「下載」了。在另一台電腦的這裡按「從檔案加入」。", "選好位置就會存。", "Choose where to save it."],
    ["Lyricify 舞台、封面流體、模糊封面、黑曜光暈、紙墨消光：截圖、錄影拍得到島。其他樣式是玻璃，要先把「毛玻璃背景」關掉（在「程式」頁或右下角圖示的選單）。", ...NO_GLASS],
    ["「程式」頁的「毛玻璃背景」關著，現在是固定的深色底，底色濃度和模糊用不到。", ...NO_GLASS],
    ["這個網址等同密碼，不要傳給別人。只存在這台電腦的 %APPDATA%\\LyricIsland\\gcal.txt，不會上傳。", ...LOCAL],
    ["自己打的行程和捷徑只存在這台電腦，不會同步到別台。", "自己打的行程和捷徑只存在這台 Mac，不會同步到別台。", "Events and shortcuts you add stay on this Mac and don't sync."],
    ["版本 {n}", "Mac 測試版 {n}", "Mac beta {n}"],
  ];
  const map = new Map(SAY.map(([a, zh]) => [a, zh]));
  part(() => {
    for (const [, zh, en] of SAY) EN[zh] = en;
    const old = window.T;
    window.T = (zh, v) => old(map.get(zh) || zh, v && v.n > first && /版本|新版/.test(zh) ? { ...v, n: `0.${v.n - first}` } : v);
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) {
      const src = n.__zh ?? n.nodeValue, k = src.trim(), to = map.get(k);
      if (!to || n.parentElement.closest("script, style")) continue;
      n.__zh = src.replace(k, () => to); n.nodeValue = src.replace(k, () => window.T(k));
    }
  });

  // 「加學校或別家的」：網頁用連動的功能判斷是不是新版程式，Mac 還沒有連動，但這個能用
  part(() => {
    const old = window.renderGcal, show = () => { document.getElementById("icsAdd").hidden = false; };
    window.renderGcal = (...a) => { const r = old(...a); show(); return r; }; show();
  });

  // ---------- 捷徑預設是空的；自己加過的不動 ----------
  part(() => {
    DEFAULT_LINKS.length = 0;
    if (!Array.isArray(store.get("links", null))) { loadLinks(); renderLinks(); if (APPSET) renderLinkEditor(); }
    const r = document.getElementById("lkReset"); if (r) r.hidden = true;   // 預設是空的，按了只會清光
  });

  // ---------- 兩側歌詞的深色描邊（預設不開）----------
  part(() => {
    const s = document.createElement("style");
    s.textContent = `.mac-outline .sidebox { -webkit-text-stroke: .11em rgba(20, 22, 28, .92); paint-order: stroke fill; text-shadow: 0 1px 6px rgba(0, 0, 0, .45); }
      .mac-ask { margin: 0; font-size: 13px; line-height: 1.6; color: var(--fg); }`;
    document.head.append(s);
  });

  // ---------- 設定裡多兩個開關 ----------
  part(() => {
    if (!APPSET) return;
    const add = (after, key, zh, en, note, noteEn) => {
      EN[zh] = en; EN[note] = noteEn;
      const l = document.createElement("label"), i = document.createElement("input"), p = document.createElement("p");
      l.className = "check"; i.type = "checkbox"; i.dataset.pref = key;
      const t = document.createTextNode(window.T(zh)); t.__zh = zh; l.append(i, t);
      p.className = "note"; const u = document.createTextNode(window.T(note)); u.__zh = note; p.append(u);
      after.after(l, p);
      i.addEventListener("change", async () => { await api.set_pref(key, i.checked); syncPrefs(); });
    };
    add(document.querySelector('[data-pref="hideIdle"]').closest(".check"), "hideFull", "全螢幕時隱藏島", "Hide in full screen", "看影片、簡報時整個收起來，離開全螢幕就回來", "Hides during videos and slides, back when you leave full screen");
    add(document.getElementById("sideInk").closest(".row"), "outline", "兩側歌詞加深色描邊", "Dark outline on side lyrics", "後面是白色視窗時比較看得清楚", "Easier to read over white windows");
    syncPrefs();
  });

  // ---------- 讀不到 Spotify 時，直接說原因 ----------
  const ask = () => st.spotify === "ask"
    ? ["等你按「允許」", "在跳出的視窗按「允許」，才讀得到 Spotify 正在播的歌", "Waiting for your OK", "Click Allow in the window that popped up so the island can see what Spotify is playing"]
    : ["讀不到 Spotify", "到系統設定的「隱私權與安全性 → 自動化」，打開歌詞靈動島底下的 Spotify", "Can't read Spotify", "In System Settings → Privacy & Security → Automation, turn on Spotify under Lyric Island"];
  const en = () => document.documentElement.lang === "en";
  part(() => {
    if (!APP) return;
    const old = window.renderIdle, title = document.getElementById("ixTitle"), btn = document.getElementById("ixResume"), box = document.getElementById("ixEmpty");
    const p = document.createElement("p"); p.className = "mac-ask"; p.style.margin = "8px 0 6px"; p.hidden = true; document.getElementById("ixEvents").before(p);
    window.renderIdle = (...a) => {
      const r = old(...a), bad = st.spotify !== "ok"; p.hidden = !bad;
      if (!bad) return r;
      const m = ask(), k = en() ? 2 : 0;
      title.textContent = m[k]; p.textContent = m[k + 1]; document.getElementById("icText").textContent = m[k];
      box.hidden = st.spotify === "ask"; btn.textContent = en() ? "Open System Settings" : "打開系統設定";
      return r;
    };
    btn.addEventListener("click", e => { if (st.spotify !== "ok") { e.stopImmediatePropagation(); e.preventDefault(); api.allow(); } }, true);
  });

  // App 那邊的狀態變了會叫這個
  window.macState = s => {
    const was = st.spotify; Object.assign(st, s);
    document.documentElement.classList.toggle("mac-outline", !!st.outline);
    if (was !== st.spotify) part(() => { if (APP) { renderIdle(); fit(); } });
  };
  api.mac().then(s => s && window.macState(s)).catch(() => {});
})();

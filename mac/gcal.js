// 行事曆的整理：跟 app/gcal.py 的 parse 同一套規則、同樣的輸出（id 也一樣，備份換電腦時打過的勾才對得上）。
// 在 App 的 JavaScriptCore 裡跑，不在網頁裡。重複規則用 vendor/ical.js 展開；sha1 由 App 給。
// 改規則時兩邊一起改，用 mac/tests/run.py 對答案（同一份 app/tests/test_gcal.py）。
var GC = (() => {
  const DAY = 864e5, DAYS = 42, FAR = 125;
  const WIN = Object.fromEntries("AUS Central*=Australia/Darwin;AUS Eastern*=Australia/Sydney;Afghanistan*=Asia/Kabul;Alaskan*=America/Anchorage;Aleutian*=America/Adak;Altai*=Asia/Barnaul;Arab*=Asia/Riyadh;Arabian*=Asia/Dubai;Arabic*=Asia/Baghdad;Argentina*=America/Buenos_Aires;Astrakhan*=Europe/Astrakhan;Atlantic*=America/Halifax;Aus Central W.*=Australia/Eucla;Azerbaijan*=Asia/Baku;Azores*=Atlantic/Azores;Bahia*=America/Bahia;Bangladesh*=Asia/Dhaka;Belarus*=Europe/Minsk;Bougainville*=Pacific/Bougainville;Canada Central*=America/Regina;Cape Verde*=Atlantic/Cape_Verde;Caucasus*=Asia/Yerevan;Cen. Australia*=Australia/Adelaide;Central America*=America/Guatemala;Central Asia*=Asia/Bishkek;Central Brazilian*=America/Cuiaba;Central Europe*=Europe/Budapest;Central European*=Europe/Warsaw;Central Pacific*=Pacific/Guadalcanal;Central*=America/Chicago;Central* (Mexico)=America/Mexico_City;Chatham Islands*=Pacific/Chatham;China*=Asia/Shanghai;Cuba*=America/Havana;Dateline*=Etc/GMT+12;E. Africa*=Africa/Nairobi;E. Australia*=Australia/Brisbane;E. Europe*=Europe/Chisinau;E. South America*=America/Sao_Paulo;Easter Island*=Pacific/Easter;Eastern*=America/New_York;Eastern* (Mexico)=America/Cancun;Egypt*=Africa/Cairo;Ekaterinburg*=Asia/Yekaterinburg;FLE*=Europe/Kiev;Fiji*=Pacific/Fiji;GMT*=Europe/London;GTB*=Europe/Bucharest;Georgian*=Asia/Tbilisi;Greenland*=America/Godthab;Greenwich*=Atlantic/Reykjavik;Haiti*=America/Port-au-Prince;Hawaiian*=Pacific/Honolulu;India*=Asia/Calcutta;Iran*=Asia/Tehran;Israel*=Asia/Jerusalem;Jordan*=Asia/Amman;Kaliningrad*=Europe/Kaliningrad;Korea*=Asia/Seoul;Libya*=Africa/Tripoli;Line Islands*=Pacific/Kiritimati;Lord Howe*=Australia/Lord_Howe;Magadan*=Asia/Magadan;Magallanes*=America/Punta_Arenas;Marquesas*=Pacific/Marquesas;Mauritius*=Indian/Mauritius;Middle East*=Asia/Beirut;Montevideo*=America/Montevideo;Morocco*=Africa/Casablanca;Mountain*=America/Denver;Mountain* (Mexico)=America/Mazatlan;Myanmar*=Asia/Rangoon;N. Central Asia*=Asia/Novosibirsk;Namibia*=Africa/Windhoek;Nepal*=Asia/Katmandu;New Zealand*=Pacific/Auckland;Newfoundland*=America/St_Johns;Norfolk*=Pacific/Norfolk;North Asia East*=Asia/Irkutsk;North Asia*=Asia/Krasnoyarsk;North Korea*=Asia/Pyongyang;Omsk*=Asia/Omsk;Pacific SA*=America/Santiago;Pacific*=America/Los_Angeles;Pacific* (Mexico)=America/Tijuana;Pakistan*=Asia/Karachi;Paraguay*=America/Asuncion;Qyzylorda*=Asia/Qyzylorda;Romance*=Europe/Paris;Russia Time Zone 10=Asia/Srednekolymsk;Russia Time Zone 11=Asia/Kamchatka;Russia Time Zone 3=Europe/Samara;Russian*=Europe/Moscow;SA Eastern*=America/Cayenne;SA Pacific*=America/Bogota;SA Western*=America/La_Paz;SE Asia*=Asia/Bangkok;Saint Pierre*=America/Miquelon;Sakhalin*=Asia/Sakhalin;Samoa*=Pacific/Apia;Sao Tome*=Africa/Sao_Tome;Saratov*=Europe/Saratov;Singapore*=Asia/Singapore;South Africa*=Africa/Johannesburg;South Sudan*=Africa/Juba;Sri Lanka*=Asia/Colombo;Sudan*=Africa/Khartoum;Syria*=Asia/Damascus;Taipei*=Asia/Taipei;Tasmania*=Australia/Hobart;Tocantins*=America/Araguaina;Tokyo*=Asia/Tokyo;Tomsk*=Asia/Tomsk;Tonga*=Pacific/Tongatapu;Transbaikal*=Asia/Chita;Turkey*=Europe/Istanbul;Turks And Caicos*=America/Grand_Turk;US Eastern*=America/Indianapolis;US Mountain*=America/Phoenix;UTC=Etc/UTC;UTC+12=Etc/GMT-12;UTC+13=Etc/GMT-13;UTC-02=Etc/GMT+2;UTC-08=Etc/GMT+8;UTC-09=Etc/GMT+9;UTC-11=Etc/GMT+11;Ulaanbaatar*=Asia/Ulaanbaatar;Venezuela*=America/Caracas;Vladivostok*=Asia/Vladivostok;Volgograd*=Europe/Volgograd;W. Australia*=Australia/Perth;W. Central Africa*=Africa/Lagos;W. Europe*=Europe/Berlin;W. Mongolia*=Asia/Hovd;West Asia*=Asia/Tashkent;West Bank*=Asia/Hebron;West Pacific*=Pacific/Port_Moresby;Yakutsk*=Asia/Yakutsk;Yukon*=America/Whitehorse".split(";").map(x => { const [k, v] = x.split("="); return [k.replace("*", " Standard Time"), v]; }));
  const NO_CLASS = /停課|取消|放假|不上課|no class|cancel/i, AHEAD = /提前提醒\s*(?:[:：]\s*)?(\d{1,2})\s*天/, CUT = /截止|繳|期限|deadline|due\b/i;
  const GOOGLE = /^https:\/\/calendar\.google\.com\/calendar\/ical\/([^\/\s?#]+)\/(?:private-[\w-]+|public)\/basic\.ics$/;
  const ICS = /^https:\/\/(?!calendar\.google\.com\/)(?:[\w-]+\.)+[a-z]{2,24}(?::\d{1,5})?\/[^\s<>"'\\]{4,2000}$/i;
  const LOOKS = /\.ics(?:[?#]|$)|\/calendar\/export_execute\.php\?|\/export\/ical/i;
  const REST = "[^\\s<>\"'\\\\\\u3000-\\u303f\\u4e00-\\u9fff\\uff00-\\uffef]";
  // 只認「進會議室」的網址：電話撥入、錄影、說明頁、下載頁都不算
  const MEET = new RegExp("https://(?:meet\\.google\\.com/(?:[a-z]{3}-[a-z]{4}-[a-z]{3}|lookup/[\\w-]+)"
    + `|(?:[\\w-]+\\.)*zoom\\.us/(?:j|w|s|my|wc/join|wc(?=/\\d))/${REST}+`
    + `|teams\\.(?:microsoft\\.com|live\\.com|cloud\\.microsoft)/(?:l/meetup-join|meet)/${REST}+`
    + `|(?:[\\w-]+\\.)*webex\\.com/(?:(?:meet|join)/|[\\w-]+/j\\.php)${REST}*)`, "i");
  const WRAPS = [/https:\/\/[\w.-]+\.safelinks\.protection\.outlook\.com\/[^\s<>"']*?[?&]url=([^&\s<>"']+)[^\s<>"']*/gi,
    /https:\/\/www\.google\.com\/url\?(?:[^\s<>"']*?&)?q=([^&\s<>"']+)[^\s<>"']*/gi];
  const MOODLE = [
    [/^(?:(.+?)\s*已經過期無法計分|(.+?) is due to be graded)$/i, "評分截止", "grading due"],
    [/^(?:這 ?SCORM ?活動在'(.+)'關閉|(.+?)\s*(?:已經過期|已?到期|已?關閉|應該要完成)|(.+?) (?:is due|closes|should be completed))$/i, "截止", "due"],
    [/^(?:這 ?SCORM ?活動在'(.+)'啟用|(.+?)\s*(?:已?開啟|啟用)|(.+?) opens)$/i, "開放", "opens"]];

  // ---------- 網址 ----------
  function readUrls(text) {
    const urls = []; let bad = 0;
    for (let line of text.split(/\r\n|\r|\n/)) {
      line = line.trim().replace(/^["'<>]+|["'<>]+$/g, "").replace(/^webcal:\/\//, "https://");
      if (!line || line[0] === "#") continue;
      if (!GOOGLE.test(line) && !ICS.test(line)) bad++; else if (!urls.includes(line)) urls.push(line);
    }
    return [urls, bad];
  }
  const unq = s => { try { return decodeURIComponent(s); } catch { return s; } };
  const isGoogle = u => GOOGLE.test(u), looks = u => isGoogle(u) || LOOKS.test(u);
  const who = u => { const m = GOOGLE.exec(u); return m ? unq(m[1]) : /^https:\/\/([^\/:]+)/i.exec(u)[1].toLowerCase() + "/" + sha1(u).slice(0, 4); };
  function calname(text, owner) {
    const m = /^X-WR-CALNAME(?:;[^:\r\n]*)?:(.*?)\r?$/m.exec(text.slice(0, 4000));
    return cut(m ? m[1].replace(/\\(.)/g, "$1").trim() : "", 60) || (text.slice(0, 600).includes("Moodle") ? "Moodle " : "") + owner.split("/")[0];
  }

  // ---------- 時間：都用「牆上的時間當成 UTC」的毫秒數來算 ----------
  const pad = (n, k = 2) => String(n).padStart(k, "0"), cut = (s, n) => [...s].slice(0, n).join(""), sp = s => s.split(/\s+/).filter(Boolean).join(" ");
  const ymd = w => new Date(w).toISOString().slice(0, 10), hm = w => new Date(w).toISOString().slice(11, 16), iso = w => new Date(w).toISOString().slice(0, 19);
  const day0 = w => Math.floor(w / DAY) * DAY;
  const local = u => { const d = new Date(u); return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours(), d.getMinutes(), d.getSeconds()); };
  const zoneOf = offset => ({ wall: u => u + offset(u), unix: w => { const t = w - offset(w); return w - offset(t); }, off: offset });
  const UTC = zoneOf(() => 0), HERE = { wall: local, unix: w => { const d = new Date(w); return +new Date(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), d.getUTCHours(), d.getUTCMinutes(), d.getUTCSeconds()); } };
  const named = {};
  function intl(id) {
    if (id in named) return named[id];
    let f; try { f = new Intl.DateTimeFormat("en-US", { timeZone: id, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric" }); } catch { return named[id] = null; }
    const memo = new Map();
    return named[id] = zoneOf(u => {
      const k = Math.floor(u / 9e5); let o = memo.get(k);   // 每 15 分鐘算一次就夠
      if (o === undefined) { const p = {}; for (const x of f.formatToParts(k * 9e5)) p[x.type] = +x.value; memo.set(k, o = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - k * 9e5); }
      return o;
    });
  }

  // ---------- 讀 .ics ----------
  function lines(text) {   // 折行接回去，拆成 [名稱, 參數, 值]
    const out = [];
    for (const l of text.replace(/\r?\n[ \t]/g, "").split(/\r\n|\r|\n/)) {
      const m = /^([\w.-]+)((?:;[\w-]+=(?:"[^"]*"|[^";:,]*)(?:,(?:"[^"]*"|[^";:,]*))*)*):([\s\S]*)$/.exec(l);
      if (!m) continue;
      const p = {}; if (m[2]) for (const x of m[2].matchAll(/;([\w-]+)=((?:"[^"]*"|[^";])*)/g)) p[x[1].toUpperCase()] = x[2].replace(/"/g, "");
      out.push([m[1].toUpperCase(), p, m[3]]);
    }
    return out;
  }
  const plain = s => s.replace(/\\([\\;,nN])/g, (_, c) => c === "n" || c === "N" ? "\n" : c);
  function read(text) {
    const cal = { prod: "", events: [], zones: {} }, stack = []; let ev = null, tz = null;
    for (const [k, p, v] of lines(text)) {
      if (k === "BEGIN") { stack.push(v.trim().toUpperCase()); if (stack.at(-1) === "VEVENT" && !ev) ev = { depth: stack.length, p: {} }; if (stack.at(-1) === "VTIMEZONE") tz = []; }
      if (tz) tz.push([k, p, v]);
      if (k === "END") {
        const was = stack.pop();
        if (ev && stack.length < ev.depth) { cal.events.push(ev.p); ev = null; }
        if (was === "VTIMEZONE" && tz) { const id = tz.find(x => x[0] === "TZID"); if (id) cal.zones[id[2]] = tz; tz = null; }
      } else if (k !== "BEGIN" && ev && stack.length === ev.depth) (ev.p[k] = ev.p[k] || []).push([p, v]);   // 活動裡面的提醒用不到
      else if (k === "PRODID" && stack.length === 1) cal.prod = v;
    }
    return cal;
  }
  function custom(rows) {   // 檔案自己定義的時區
    const z = new ICAL.Timezone(new ICAL.Component(ICAL.parse(rows.map(([k, p, v]) => `${k}${Object.entries(p).map(([a, b]) => `;${a}=${b}`).join("")}:${v}`).join("\r\n"))));
    return zoneOf(u => { const d = new Date(u); return 1000 * z.utcOffset(new ICAL.Time({ year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate(), hour: d.getUTCHours(), minute: d.getUTCMinutes(), second: d.getUTCSeconds() })); });
  }
  function zone(cal, id) {
    id = id.replace(/^\/+/, "");
    const z = intl(id) || (WIN[id] && intl(WIN[id])); if (z) return z;
    const c = cal.made = cal.made || {};
    if (!(id in c)) { try { c[id] = cal.zones[id] ? custom(cal.zones[id]) : HERE; } catch { c[id] = HERE; } }
    return c[id];
  }
  /** 一個時間 → {w 牆上時間, z 時區, day 是不是整天} */
  function time(cal, [p, v]) {
    const m = /^(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)?(Z)?)?/.exec(v.trim()); if (!m) throw Error("time");
    const w = Date.UTC(+m[1], m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0));
    return { w, day: !m[4], z: !m[4] ? HERE : m[7] ? UTC : p.TZID ? zone(cal, p.TZID) : HERE };
  }
  const span = v => { const m = /^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$/.exec(v.trim()); return m ? (m[1] === "-" ? -1 : 1) * ((+m[2] || 0) * 7 * DAY + (+m[3] || 0) * DAY + (+m[4] || 0) * 36e5 + (+m[5] || 0) * 6e4 + (+m[6] || 0) * 1e3) : 0; };
  const same = (t, z) => t.day || t.z === z ? t.w : z.wall(t.z.unix(t.w));   // 換到活動自己的時區

  const rule = v => Object.fromEntries(v.trim().split(";").filter(Boolean).map(x => { const i = x.indexOf("="); return [x.slice(0, i).toUpperCase(), x.slice(i + 1)]; }));
  /** 算不完的（一天超過 24 次、間隔 0）回傳 false：不展開，只留第一次 */
  const calm = r => !["SECONDLY", "MINUTELY", "HOURLY"].includes((r.FREQ || "").toUpperCase()) && !(r.INTERVAL || "").split(",").some(x => x !== "" && +x === 0)
    && ["BYHOUR", "BYMINUTE", "BYSECOND"].reduce((n, k) => n * (r[k] ? r[k].split(",").length : 1), 1) <= 24;
  const LONG = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  const never = r => r.BYMONTH && r.BYMONTHDAY && r.BYMONTH.split(",").every(m => r.BYMONTHDAY.split(",").every(d => Math.abs(+d) > (LONG[m - 1] || 0)));   // 2 月 30 日：會一直找下去

  /** 一個活動的每一次開始時間（牆上時間），到 end 為止 */
  function starts(cal, ev, s, end) {
    const out = new Set([s.w]), rules = (ev.RRULE || []).map(x => rule(x[1])).filter(calm);
    for (const r of rules) {
      if (never(r)) continue;
      // 「每年、5 號」沒寫月份：Google 當成開始那個月，照標準卻是每個月 5 號
      if ((r.FREQ || "").toUpperCase() === "YEARLY" && r.BYMONTHDAY && !r.BYMONTH && !r.BYWEEKNO && !r.BYYEARDAY) r.BYMONTH = String(new Date(s.w).getUTCMonth() + 1);
      let until = Infinity;
      if (r.UNTIL) { const u = time(cal, [{}, r.UNTIL]); until = u.day ? u.w + (s.day ? 0 : DAY - 1) : same(u, s.z); if (s.day) until = day0(until); }
      const d = new Date(s.w), t = new ICAL.Time({ year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate(), hour: d.getUTCHours(), minute: d.getUTCMinutes(), second: d.getUTCSeconds(), isDate: s.day });
      const it = ICAL.Recur.fromString(Object.entries(r).filter(([k]) => k !== "UNTIL" && k !== "COUNT").map(x => x.join("=")).join(";")).iterator(t);
      let left = +r.COUNT || Infinity;   // 開始那天不符合規則時另外多算一次，跟 Windows 版一樣
      if (until < s.w) { out.delete(s.w); continue; }   // 整串都刪掉的
      for (let i = 0, n; i < 40000 && (n = it.next()); i++) {
        const w = Date.UTC(n.year, n.month - 1, n.day, n.hour, n.minute, n.second);
        if (w > until || w > end || left-- <= 0) break;
        out.add(w);
      }
    }
    for (const [p, v] of ev.RDATE || []) for (const x of v.split(",")) out.add(same(time(cal, [p, x]), s.z));
    for (const [p, v] of ev.EXDATE || []) for (const x of v.split(",")) { const t = time(cal, [p, x]); if (t.day && !s.day) { for (const w of [...out]) if (day0(w) === t.w) out.delete(w); } else out.delete(s.day ? day0(same(t, s.z)) : same(t, s.z)); }
    return out;
  }
  const one = (ev, k) => ev[k] ? plain(ev[k][0][1]) : "";

  function few(cal, ev) {   // 只重複幾次的（7 次以內，或兩週內就結束）
    if (!ev.RRULE) return false;
    try {
      const r = rule(ev.RRULE[0][1]); if (r.COUNT) return +r.COUNT <= 7;
      return !!r.UNTIL && day0(time(cal, [{}, r.UNTIL]).w) - day0(time(cal, ev.DTSTART[0]).w) < 14 * DAY;
    } catch { return false; }
  }
  const HTML = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: "\u00a0" };
  function meet(ev) {
    for (const k of ["X-GOOGLE-CONFERENCE", "LOCATION", "DESCRIPTION"]) {
      let s = one(ev, k).slice(0, 20000).replace(/&(?:#(\d{1,7})|#x([\da-f]{1,6})|(\w+));/gi, (a, d, h, n) => { try { return n ? HTML[n.toLowerCase()] || a : String.fromCodePoint(d ? +d : parseInt(h, 16)); } catch { return a; } });
      for (const re of WRAPS) s = s.replace(re, (_, u) => unq(u));
      const m = MEET.exec(s); if (m) return m[0].replace(/[.,;:!?(\[{<)\]}>、。，；：！？）】」』]+$/, "").slice(0, 600);
    }
    return "";
  }
  function school(ev, name, moodle, point) {   // Moodle、Canvas：[名稱, 課名]，期限類寫清楚是「截止」
    const uid = one(ev, "UID"), zhs = /[\u4e00-\u9fff]/;
    if (moodle) {
      const course = (ev.CATEGORIES || []).flatMap(x => x[1].split(/(?<!\\),/).map(plain)).join(" ");
      for (const [re, zh, en] of MOODLE) {
        const m = re.exec(name); if (!m || !point) continue;
        name = m.slice(1).find(Boolean);
        if (!(zh === "截止" && CUT.test(name))) name += " " + (zhs.test(name + course) ? zh : en);
        break;
      }
      return [name, course];
    }
    if (uid.startsWith("event-")) {
      const m = /^(.*\S)\s*\[([^\[\]]{1,60})\]$/.exec(name), course = m ? m[2] : ""; if (m) name = m[1];
      if (uid.includes("assignment") && !CUT.test(name)) name += zhs.test(name + course) ? " 截止" : " due";
      return [name, course];
    }
    return [name, ""];
  }

  /** 展開成 today 起 days 天內的行程，跨日的一天一筆；之後到第 far 天只留單次活動。today 是 "2026-12-14" */
  function parse(text, today, owner, days = DAYS, far = FAR, back = 0) {
    const cal = read(text), moodle = cal.prod.includes("Moodle"), t0 = Date.parse(today + "T00:00:00Z");
    const since = t0 - back * DAY, last = t0 + (days - 1) * DAY, endFar = t0 + (Math.max(far, days) - 1) * DAY, limit = endFar + 3 * DAY;
    const repeats = new Set(), names = {}, moved = {}, uidOf = ev => one(ev, "UID"), out = [];
    for (const ev of cal.events) {
      if (ev.RRULE && !ev.RRULE.every(x => calm(rule(x[1])))) delete ev.RRULE;
      const u = uidOf(ev);
      if (ev.RRULE || ev.RDATE || ev["RECURRENCE-ID"]) repeats.add(u);
      if (!ev["RECURRENCE-ID"]) names[u] = one(ev, "SUMMARY").trim();
      else try { const t = time(cal, ev["RECURRENCE-ID"][0]); (moved[u] = moved[u] || new Set()).add(t.day ? "d" + t.w : t.z.unix(t.w)); } catch {}
    }
    for (const ev of cal.events) if (few(cal, ev)) repeats.delete(uidOf(ev));
    const item = (ev, s, w, len) => {
      if (one(ev, "STATUS").trim().toUpperCase() === "CANCELLED") return;
      if ((ev.ATTENDEE || []).some(([p, v]) => v.trim().toLowerCase() === "mailto:" + owner && (p.PARTSTAT || "").toUpperCase() === "DECLINED")) return;
      const timed = !s.day, u0 = timed ? s.z.unix(w) : 0;
      const start = timed ? local(u0) : w, end = timed ? local(s.z.unix(w + len)) : w + len, d0 = day0(start);
      const d1 = timed ? (end > start ? day0(end - 1) : d0) : end > start ? day0(end) - DAY : d0;
      const uid = uidOf(ev), name = one(ev, "SUMMARY").trim(), rid = ev["RECURRENCE-ID"];
      // 每週的課只把其中一次改名（「電子學 期末考」）：那次當成單次的事，提醒也跟整串分開
      const own = repeats.has(uid) && rid && name !== (names[uid] ?? name) && !NO_CLASS.test(name);
      let tag = "";
      if (own) { const t = time(cal, rid[0]), o = t.day || t.z === HERE ? null : (t.w - t.z.unix(t.w)) / 6e4; tag = "|" + (t.day ? ymd(t.w) : iso(t.w) + (o === null ? "" : `${o < 0 ? "-" : "+"}${pad(Math.floor(Math.abs(o) / 60))}:${pad(Math.abs(o) % 60)}`)); }
      const [title, course] = school(ev, sp(name), moodle, start === end), desc = one(ev, "DESCRIPTION");
      const base = { id: "g" + sha1(`${owner}|${uid}|${timed ? iso(start) : ymd(start)}`).slice(0, 12), k: "g" + sha1(`${owner}|${uid}${tag}`).slice(0, 12), d0: ymd(d0),
        r: repeats.has(uid) && !own, title: cut(sp(title), 80), note: cut([course, sp(one(ev, "LOCATION"))].filter(Boolean).join("・"), 80) };
      const until = base.r ? last : endFar; if (d0 > until || d1 < since) return;
      const u = meet(ev); if (u) base.u = u;   // 只給網頁的「加入會議」
      const m = AHEAD.exec(desc); if (m) base.ah = Math.min(+m[1], 60);
      // 「16:00～17:00 截止」真正的期限是結束時間：說明寫了、xx:59、或長度是自己拉的才算
      if (timed) {
        const e = new Date(end), h = e.getUTCHours(), mi = e.getUTCMinutes(), c = `(?<!\\d)(?:0?${h}${end === day0(end) ? "|24" : ""})[:：]${pad(mi)}(?!\\d)`;
        if (mi === 59 || ![18e5, 36e5].includes(end - start) || new RegExp(`(?:期限|截止|due)[^\\d\\n]{0,6}${c}|${c}\\s*(?:前|截止|止)`, "i").test(desc)) base.sure = 1;
      }
      const night = end === day0(end), late = timed && d1 - d0 === DAY && !night && end - day0(end) <= 6 * 36e5, et = timed ? (night ? "24:00" : hm(end)) : "";
      for (let day = Math.max(d0, since); day <= Math.min(d1, until); day += DAY) {
        const first = timed && day === d0, e = { ...base, date: ymd(day), time: first ? hm(start) : "", end: !first ? "" : d1 > d0 || day0(end) > d0 ? "24:00" : hm(end) };
        if (first && d1 > d0) { e.et = et; e.to = ymd(d1); }
        else if (late && day === d1) { e.time = "00:00"; e.end = hm(end); }
        else if (d1 > d0) { e.to = ymd(d1); if (timed && day === d1) e.et = et; }
        out.push(e);
      }
    };
    let bad = 0;
    for (const ev of cal.events) {
      try {
        const s = time(cal, ev.DTSTART[0]); let len = s.day ? DAY : 0;
        if (ev.DTEND) { const e = time(cal, ev.DTEND[0]); len = s.day || e.day ? e.w - day0(s.w) || len : same(e, s.z) - s.w; } else if (ev.DURATION) len = span(ev.DURATION[0][1]);
        if (ev["RECURRENCE-ID"]) { item(ev, s, s.w, len); continue; }
        const gone = moved[uidOf(ev)];
        for (const w of starts(cal, ev, s, limit)) if (w <= limit && w + len >= since - 2 * DAY && !(gone && gone.has(s.day ? "d" + w : s.z.unix(w)))) item(ev, s, w, len);
      } catch { bad++; }
    }
    return { events: out.sort(order), bad };
  }
  const by = (a, b) => a < b ? -1 : a > b ? 1 : 0, order = (a, b) => by(a.date, b.date) || by(a.time || "99:99", b.time || "99:99") || by(a.title, b.title);

  /** 好幾個日曆合在一起（c：第幾個）；別的日曆已經有同一天、同時間、同名稱的不重複列 */
  function merge(lists) {
    const out = [], seen = new Map();
    lists.forEach((l, i) => l.forEach(e => {
      const sig = JSON.stringify([e.date, e.time, e.end, e.title.toLowerCase()]); if (!seen.has(sig)) seen.set(sig, [i, out.length]);
      const f = seen.get(sig);
      if (f[0] === i) out.push({ ...e, c: i }); else if (e.ah && !out[f[1]].ah) out[f[1]] = { ...out[f[1]], ah: e.ah, ...(e.sure ? { sure: 1 } : {}) };
    }));
    return out.sort(order);
  }
  return { readUrls, isGoogle, looks, who, calname, parse, merge, meet: text => meet(read(text).events[0]) };
})();

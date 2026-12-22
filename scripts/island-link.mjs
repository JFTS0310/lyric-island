#!/usr/bin/env node
// 把行程 JSON 轉成「點開就匯入」的連結。
// 用法：node scripts/island-link.mjs events.json [--replace] [--base 網址]
//   或：echo '[{"date":"2026-12-12","time":"14:00","title":"電子學考試"}]' | node scripts/island-link.mjs
import { readFileSync } from "node:fs";

const args = process.argv.slice(2);
const replace = args.includes("--replace");
const bi = args.indexOf("--base");
const base = bi >= 0 ? args[bi + 1] : "https://jfts0310.github.io/lyric-island/";
const file = args.find((a, i) => !a.startsWith("--") && args[i - 1] !== "--base");

const items = JSON.parse(readFileSync(file ?? 0, "utf8"));
if (!Array.isArray(items)) throw new Error("要是一個 JSON 陣列");
items.forEach((e, i) => {
  const n = `第 ${i + 1} 筆`;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(e?.date ?? "")) throw new Error(`${n}的 date 要是 YYYY-MM-DD`);
  const [y, m, d] = e.date.split("-").map(Number), x = new Date(Date.UTC(y, m - 1, d));
  if (x.getUTCMonth() !== m - 1 || x.getUTCDate() !== d) throw new Error(`${n}的 date 沒有這一天：${e.date}`);
  if (e.time && !/^([01]\d|2[0-3]):[0-5]\d$/.test(e.time)) throw new Error(`${n}的 time 要是 HH:MM，沒有時間就給 ""`);
  if (!String(e.title ?? "").trim()) throw new Error(`${n}沒有 title`);
});
const payload = Buffer.from(JSON.stringify(items)).toString("base64url");
console.log(`${base}#${replace ? "replace" : "add"}=${payload}`);

// 給 run.py 用：一行一個要求（JSON），回一行答案。跟 App 裡一樣，只多一個 sha1
const fs = require("fs"), vm = require("vm"), dir = __dirname + "/../";
globalThis.sha1 = s => require("crypto").createHash("sha1").update(s, "utf8").digest("hex");
for (const f of ["vendor/ical.js", "gcal.js"]) vm.runInThisContext(fs.readFileSync(dir + f, "utf8"), f);
require("readline").createInterface({ input: process.stdin }).on("line", l => {
  let r; try { const [f, a] = JSON.parse(l); r = { ok: GC[f](...a) }; } catch (e) { r = { err: String(e.stack) }; }
  process.stdout.write(JSON.stringify(r) + "\n");
});

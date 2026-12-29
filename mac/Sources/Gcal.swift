import AppKit
import CryptoKit
import JavaScriptCore

/// 行事曆（唯讀），跟 app/gcal.py 同一套：使用者把 iCal 網址存在 gcal.txt，這裡定時去抓，用 gcal.js 整理成網頁要的行程。
/// 私人 iCal 網址等同密碼：只留在這台電腦（只有自己的帳號讀得到），不給網頁、不寫進 log。
final class Gcal {
    private enum Got { case text(String), http(Int), notCalendar, offline }
    private struct Cal { var text: String?, bad = 0, asked = Date.distantPast }

    private let dir: URL, file: URL, cache: URL
    private let q = DispatchQueue(label: "gcal", qos: .utility)   // 檔案、JS、下面這些變數都只在這裡碰
    private lazy var js = Gcal.engine()
    private var cals: [String: Cal] = [:], good: Date?, saved = Date.distantPast, fails = 0
    private var parsed: [String: (mark: String, events: [[String: Any]])] = [:]
    private var text: String?, due = Date.distantPast, busy = false, again = false, removed: Set<String> = []
    private var timer: DispatchSourceTimer?

    // 給網頁的（主執行緒）
    private var snap: [String: Any] = [:], ver = 0
    private var watchState = "off", watchID = 0

    /// 測試時用另一個剪貼簿，不動使用者的
    static let board = debugDir == nil ? NSPasteboard.general : NSPasteboard(name: .init("LyricIslandDebug"))

    static let help = """
    # 把 Google 行事曆的「iCal 格式的私人網址」貼在最下面，一行一個，存檔後幾秒內島就會讀到。
    # 在哪裡找：電腦開 Google 日曆 → 右上角齒輪「設定」→ 左邊點你的日曆 → 最下面「整合日曆」→「iCal 格式的私人網址」→ 複製。
    # 別家的也可以，只要給得出 .ics 網址：Moodle、Canvas、Outlook、Todoist、iCloud。
    # 這個網址等同密碼，拿到的人看得到你所有行程，不要傳給別人。不小心外流時，在同一個地方按「重設」，再貼新的。
    # 開頭是 # 的行不會讀。不想連動了就把網址刪掉。


    """

    init() {
        // 測試時用自己的資料夾，不碰使用者真的日曆
        dir = debugDir.map { URL(fileURLWithPath: $0).appendingPathComponent("data") }
            ?? FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("LyricIsland")
        file = dir.appendingPathComponent("gcal.txt"); cache = dir.appendingPathComponent("gcal_cache.json")
    }

    func start() {
        q.async {
            if let d = try? Data(contentsOf: self.cache), let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] {
                for (k, v) in o["texts"] as? [String: String] ?? [:] { self.cals[k] = Cal(text: v) }
                self.good = (o["at"] as? Double).map { Date(timeIntervalSince1970: $0) }
            }
            // 每 5 秒看一次設定檔有沒有改、該不該重抓；用時鐘比，睡眠醒來會馬上抓
            let t = DispatchSource.makeTimerSource(queue: self.q)
            t.schedule(deadline: .now(), repeating: 5, leeway: .seconds(2))
            t.setEventHandler { [weak self] in self?.tick() }
            t.resume(); self.timer = t
        }
    }

    // MARK: 網頁叫的（主執行緒）

    /// have：網頁手上的版本，沒變（或還沒讀完第一次）就回空的
    func get(_ have: Int?) -> Any { ver == 0 || ver == have ? NSNull() : snap.merging(["v": ver]) { $1 } }

    func reload() { q.async { self.refresh(asked: true) } }

    func openFile() {
        q.async {
            if !FileManager.default.fileExists(atPath: self.file.path) { self.write(Data(Self.help.utf8), self.file) }
            DispatchQueue.main.async { NSWorkspace.shared.open([self.file], withApplicationAt: URL(fileURLWithPath: "/System/Applications/TextEdit.app"), configuration: .init()) }
        }
    }

    func clear(_ done: @escaping () -> Void) {
        q.async {
            self.removed.formUnion(self.urls(self.readFile() ?? "").0)
            for f in [self.file, self.cache] { try? FileManager.default.removeItem(at: f) }
            self.cals = [:]; self.parsed = [:]; self.good = nil
            self.refresh(asked: true); DispatchQueue.main.async(execute: done)
        }
    }

    func remove(_ id: String, _ done: @escaping (Bool) -> Void) {
        q.async {
            let old = (self.readFile() ?? "").components(separatedBy: "\n")
            let keep = old.filter { l in
                guard let u = self.urls(l).0.first, self.who(u) == id else { return true }
                self.removed.insert(u); return false
            }
            let hit = keep.count < old.count
            if hit { self.write(Data(keep.joined(separator: "\n").utf8), self.file); self.refresh(asked: true) }
            DispatchQueue.main.async { done(hit) }
        }
    }

    /// 加一個網址。ok＝加好了，same＝本來就有，bad＝不是日曆的網址，net＝連不上那個網站。
    /// 別家的先抓抓看：隨便一個網頁的網址也是 https 開頭。auto：在看剪貼簿，不像日曆的連抓都不要抓
    func add(_ s: String, auto: Bool = false, _ done: @escaping (String) -> Void) {
        let end = { (r: String) in DispatchQueue.main.async { done(r) } }
        q.async {
            var new = self.urls(String(s.prefix(5000))).0
            if auto { new = new.filter { self.call("looks", $0) as? Bool == true } }
            guard !new.isEmpty, let old = self.readFile() else { return end("bad") }   // 檔案讀不到：不能當成空的，不然會蓋掉原本的網址
            let have = self.urls(old).0
            new.removeAll { have.contains($0) }
            if new.isEmpty { return end("same") }
            if auto, !self.removed.isDisjoint(with: new) { return end("bad") }   // 剛移除的還留在剪貼簿，不要又加回來
            self.check(new.filter { !self.google($0) }) { r in
                if let r { return end(r) }
                // 同一個日曆重設過網址：舊的換掉。重讀檔案：剛才在抓的時候，使用者可能改過
                guard let now = self.readFile() else { return end("bad") }
                let ids = Set(new.map(self.who))
                let keep = (now.isEmpty ? Self.help : now).components(separatedBy: "\n").filter { l in self.urls(l).0.first.map { !ids.contains(self.who($0)) } ?? true }
                let body = keep.joined(separator: "\n").trimmingCharacters(in: .newlines) + "\n" + new.joined(separator: "\n") + "\n"
                guard self.write(Data(body.utf8), self.file) else { return end("bad") }
                self.removed.subtract(new)
                self.refresh(asked: true); end("ok")
            }
        }
    }

    private func check(_ list: [String], _ done: @escaping (String?) -> Void) {
        guard let u = list.first else { return done(nil) }
        fetch(u, 10) { r in
            switch r {
            case .text: self.check(Array(list.dropFirst()), done)
            case .offline: done("net")
            default: done("bad")
            }
        }
    }

    /// 使用者按了「連上」之後的 4 分鐘，複製到日曆的網址就自動加進來。只認得日曆的網址，其他內容看過就丟
    func watch() {
        watchID += 1; watchState = "wait"
        let me = watchID, end = Date().addingTimeInterval(240), first = Self.board.changeCount
        var seen = first - 1, checking = false
        _ = Timer.common(1, repeats: true) { [weak self] t in
            guard let self, self.watchID == me, self.watchState == "wait" else { t.invalidate(); return }
            if Date() > end { self.watchState = "off"; t.invalidate(); return }
            let n = Self.board.changeCount
            guard n != seen, !checking else { return }
            seen = n
            guard let s = Self.board.string(forType: .string) else { return }
            checking = true
            self.add(s, auto: true) { r in
                checking = false
                // 剪貼簿裡本來就放著上一個日曆的網址時，繼續等新的
                if self.watchID == me, self.watchState == "wait", r != "bad", !(r == "same" && n == first) { self.watchState = r }
            }
        }
    }

    func watching(stop: Bool) -> String {
        if stop { watchID += 1; watchState = "off" }
        return watchState
    }

    // MARK: 定時抓

    private func tick() {
        guard let now = readFile() else { return }
        if now != text { refresh(asked: true) } else if Date() >= due { refresh(asked: false) }
    }

    /// asked：有人在等，別家的也馬上抓；不然別家的 15 分鐘一次，Google 5 分鐘一次
    private func refresh(asked: Bool) {
        if busy { again = again || asked; return }
        guard let now = readFile() else { return }
        busy = true; text = now
        let (list, bad) = urls(now), keys = list.map(key)
        var got: [String: Got] = [:]
        let g = DispatchGroup()
        for (u, k) in zip(list, keys) {
            if !asked, !google(u), let c = cals[k], c.text != nil, Date().timeIntervalSince(c.asked) < 900 { continue }
            g.enter(); fetch(u, 20) { got[k] = $0; g.leave() }
        }
        g.notify(queue: q) { self.finish(list, keys, bad, got) }
    }

    private func finish(_ list: [String], _ keys: [String], _ badLines: Int, _ got: [String: Got]) {
        var dirty = false, error = "", per: [[[String: Any]]] = [], info: [[String: Any]] = []
        for k in cals.keys where !keys.contains(k) { cals[k] = nil; parsed[k] = nil; dirty = true }
        let f = DateFormatter(); f.locale = .init(identifier: "en_US_POSIX"); f.calendar = .init(identifier: .gregorian); f.dateFormat = "yyyy-MM-dd"
        let today = f.string(from: Date()), back = (Calendar(identifier: .gregorian).component(.weekday, from: Date()) + 5) % 7 + 7   // 往前讀到上週一
        for (u, k) in zip(list, keys) {
            var c = cals[k] ?? Cal(), st = "ok"
            switch got[k] {
            case .text(let t)?:
                c.bad = 0; c.asked = Date()
                // DTSTAMP 每次抓都不一樣，不算有改
                let new = t.replacingOccurrences(of: "(?m)^DTSTAMP.*\\r?\\n", with: "", options: .regularExpression)
                if new != c.text { c.text = new; dirty = true }
            case .http(let code)?:
                log("calendar http \(code)")
                let no = [401, 403, 404, 410].contains(code)
                c.bad = no ? c.bad + 1 : 0
                if no, c.text == nil || c.bad >= 3 { st = "gone"; if c.text != nil { c.text = nil; dirty = true } } else { st = "offline" }   // 原本讀得到的，連續 3 次才算真的不能用
            case .notCalendar?: log("calendar: not a calendar"); st = "wifi"
            case .offline?: st = "offline"
            case nil: break
            }
            cals[k] = c
            let isGoogle = google(u), owner = who(u), site = owner.components(separatedBy: "/")[0]
            var mine: [[String: Any]] = []
            if let t = c.text {
                let mark = "\(t.hashValue) \(today) \(TimeZone.current.identifier)"
                if let p = parsed[k], p.mark == mark { mine = p.events } else if let r = call("parse", t, today, (isGoogle ? owner : site).lowercased(), 42, 125, back) as? [String: Any], let e = r["events"] as? [[String: Any]] {
                    mine = e; parsed[k] = (mark, e)
                    if let n = r["bad"] as? Int, n > 0 { log("calendar: skipped \(n) unreadable events") }
                } else { log("calendar: parse failed"); if st == "ok" { st = "parse" } }
            }
            per.append(mine)
            info.append(["id": owner, "name": call("calname", c.text ?? "", owner) as? String ?? owner, "state": st,
                         "n": Set(mine.compactMap { $0["k"] as? String }).count, "site": isGoogle ? "" : site])
            if st != "ok", error != "gone" { error = st == "gone" || error.isEmpty ? st : error }
        }
        fails = error.isEmpty ? 0 : fails + 1
        let whole = !list.isEmpty && !got.values.contains { if case .text = $0 { return false } else { return true } }
        if whole { good = Date() }
        if dirty || (whole && Date().timeIntervalSince(saved) > 1800) { save() }
        // 剛開機 Wi-Fi 常常還沒連上：前幾次快點再試
        due = Date().addingTimeInterval(error.isEmpty ? 300 : fails < 4 && !cals.values.contains { $0.bad > 0 } ? 10 : 60)

        f.dateFormat = good.map { Calendar.current.isDateInToday($0) } == true ? "HH:mm" : "MM/dd HH:mm"
        let events = (call("merge", per) as? [[String: Any]] ?? []).prefix(1500)
        let new: [String: Any] = ["state": error.isEmpty ? badLines > 0 ? "bad" : list.isEmpty ? "none" : "ok" : error, "events": Array(events), "cals": list.count,
                                  "at": list.isEmpty ? "" : good.map(f.string) ?? "", "list": info,
                                  "stale": !list.isEmpty && fails >= 4 && good.map { Date().timeIntervalSince($0) > 86400 } == true]
        DispatchQueue.main.async { if self.ver == 0 || !(self.snap as NSDictionary).isEqual(to: new) { self.snap = new; self.ver += 1 } }
        busy = false
        if again || readFile().map({ $0 != text }) == true { again = false; refresh(asked: true) }
    }

    // MARK: 檔案

    /// 沒有檔案是空字串；讀不到（被鎖、沒權限）是 nil
    private func readFile() -> String? {
        guard FileManager.default.fileExists(atPath: file.path) else { return "" }
        return (try? Data(contentsOf: file)).map { String(decoding: $0, as: UTF8.self).replacingOccurrences(of: "\u{feff}", with: "").replacingOccurrences(of: "\r\n", with: "\n") }
    }

    @discardableResult private func write(_ d: Data, _ to: URL) -> Bool {
        let fm = FileManager.default, tmp = to.appendingPathExtension("tmp")
        try? fm.createDirectory(at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        try? fm.removeItem(at: tmp)
        guard fm.createFile(atPath: tmp.path, contents: d, attributes: [.posixPermissions: 0o600]), rename(tmp.path, to.path) == 0 else { log("calendar: cannot write"); return false }
        return true
    }

    private func save() {
        saved = Date()
        let o: [String: Any] = ["texts": cals.compactMapValues(\.text), "at": good?.timeIntervalSince1970 ?? 0]
        if let d = try? JSONSerialization.data(withJSONObject: o) { write(d, cache) }
    }

    // MARK: 網路

    /// 開發模式可以把日曆網址換成本機的假來源
    private static let fake = debugDir != nil ? ProcessInfo.processInfo.environment["LYRIC_ICS_BASE"] : nil

    private func fetch(_ url: String, _ seconds: Double, _ done: @escaping (Got) -> Void) {
        guard let u = URL(string: Self.fake.map { $0 + key(url) } ?? url) else { return done(.notCalendar) }
        var r = URLRequest(url: u, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: seconds)
        r.setValue("LyricIsland", forHTTPHeaderField: "User-Agent")
        Fetch(r, seconds * 3) { got in self.q.async { done(got) } }
    }

    private final class Fetch: NSObject, URLSessionDataDelegate {
        private var data = Data(), code = 0, unsafe = false, big = false
        private let done: (Got) -> Void
        init(_ r: URLRequest, _ total: Double, _ done: @escaping (Got) -> Void) {
            self.done = done; super.init()
            let c = URLSessionConfiguration.ephemeral; c.timeoutIntervalForResource = total   // 一直給一點點的，總共也不能等太久
            let s = URLSession(configuration: c, delegate: self, delegateQueue: nil)
            s.dataTask(with: r).resume(); s.finishTasksAndInvalidate()
        }
        func urlSession(_ s: URLSession, task: URLSessionTask, willPerformHTTPRedirection r: HTTPURLResponse, newRequest n: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
            // 網址等同密碼，不能轉到沒加密的
            if n.url?.scheme?.lowercased() == "https" { completionHandler(n) } else { unsafe = true; completionHandler(nil) }
        }
        func urlSession(_ s: URLSession, dataTask t: URLSessionDataTask, didReceive r: URLResponse, completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
            code = (r as? HTTPURLResponse)?.statusCode ?? 0; completionHandler(.allow)
        }
        func urlSession(_ s: URLSession, dataTask t: URLSessionDataTask, didReceive d: Data) { data += d; if data.count > 30 << 20 { big = true; t.cancel() } }
        func urlSession(_ s: URLSession, task: URLSessionTask, didCompleteWithError e: Error?) {
            if unsafe || big { return done(.notCalendar) }
            if let e { log("calendar: \((e as NSError).code)"); return done(.offline) }
            if code != 200 { return done(.http(code)) }
            let t = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .init(charactersIn: "\u{feff} \t\r\n"))
            done(!t.hasPrefix("BEGIN:VCALENDAR") ? .notCalendar : t.suffix(200).contains("END:VCALENDAR") ? .text(t + "\r\n") : .offline)   // 下載到一半斷掉：留著上次的
        }
    }

    // MARK: gcal.js

    private static func sha1(_ s: String) -> String { Insecure.SHA1.hash(data: Data(s.utf8)).map { String(format: "%02x", $0) }.joined() }
    private static func engine() -> JSValue? {
        guard let c = JSContext() else { return nil }
        c.exceptionHandler = { _, _ in log("calendar: script error") }   // 訊息裡可能有行程內容，不記
        let h: @convention(block) (String) -> String = { sha1($0) }
        c.setObject(h, forKeyedSubscript: "sha1" as NSString)
        for n in ["ical", "gcal"] { if let u = Bundle.main.url(forResource: n, withExtension: "js"), let s = try? String(contentsOf: u, encoding: .utf8) { c.evaluateScript(s) } }
        return c.objectForKeyedSubscript("GC")
    }
    /// 更新前的自我檢查：讀得懂每週重複的活動
    static func works() -> Bool {
        let ics = "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTART:20261201T010000Z\r\nRRULE:FREQ=WEEKLY\r\nSUMMARY:A\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        return (engine()?.invokeMethod("parse", withArguments: [ics, "2026-12-14", "", 14, 14, 0])?.toDictionary()?["events"] as? [Any])?.count == 2
    }
    private func call(_ f: String, _ a: Any...) -> Any? {
        guard let v = js?.invokeMethod(f, withArguments: a), !v.isUndefined else { return nil }
        return v.toObject()
    }
    private func urls(_ s: String) -> ([String], Int) { let r = call("readUrls", s) as? [Any]; return (r?.first as? [String] ?? [], r?.last as? Int ?? 0) }
    private func who(_ u: String) -> String { call("who", u) as? String ?? "" }
    private func google(_ u: String) -> Bool { call("isGoogle", u) as? Bool ?? false }
    private func key(_ u: String) -> String { String(Self.sha1(u).prefix(12)) }
}

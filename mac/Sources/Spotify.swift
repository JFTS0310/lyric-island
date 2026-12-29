import AppKit

extension Timer {
    /// 選單開著時也會跑（一般的計時器會停）
    static func common(_ t: TimeInterval, repeats: Bool, _ f: @escaping (Timer) -> Void) -> Timer {
        let x = Timer(timeInterval: t, repeats: repeats, block: f); RunLoop.main.add(x, forMode: .common); return x
    }
}

/// 直接送 Apple Event 給 Spotify（不經過 osascript，省時間）。要「自動化」權限，第一次用時系統會問。
enum AE {
    static let bundleID = "com.spotify.client"

    static func code(_ s: String) -> OSType { s.utf8.reduce(0) { $0 << 8 | OSType($1) } }

    static func property(_ name: String, of parent: NSAppleEventDescriptor? = nil) -> NSAppleEventDescriptor {
        let r = NSAppleEventDescriptor.record()
        r.setDescriptor(.init(typeCode: code("prop")), forKeyword: code("want"))
        r.setDescriptor(.init(enumCode: code("prop")), forKeyword: code("form"))
        r.setDescriptor(.init(typeCode: code(name)), forKeyword: code("seld"))
        r.setDescriptor(parent ?? .null(), forKeyword: code("from"))
        return r.coerce(toDescriptorType: code("obj ")) ?? r
    }

    static func send(_ cls: String, _ id: String, direct: NSAppleEventDescriptor? = nil,
                     data: NSAppleEventDescriptor? = nil) throws -> NSAppleEventDescriptor? {
        // 還沒按「允許」時第一個要求會跳視窗，等久一點；按過了就不該卡住後面的操作
        let wait: TimeInterval = permission() == noErr ? 5 : 60
        let e = NSAppleEventDescriptor(eventClass: code(cls), eventID: code(id),
                                       targetDescriptor: .init(bundleIdentifier: bundleID),
                                       returnID: AEReturnID(kAutoGenerateReturnID), transactionID: AETransactionID(kAnyTransactionID))
        if let direct { e.setParam(direct, forKeyword: code("----")) }
        if let data { e.setParam(data, forKeyword: code("data")) }
        let reply = try e.sendEvent(options: [.waitForReply, .neverInteract], timeout: wait)
        if let n = reply.paramDescriptor(forKeyword: code("errn"))?.int32Value, n != 0 {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(n))
        }
        return reply.paramDescriptor(forKeyword: code("----"))
    }

    /// 能不能控制 Spotify：0＝可以，-1743＝不允許，-1744＝還沒問過。只查，不會跳視窗
    static func permission() -> OSStatus {
        var t = NSAppleEventDescriptor(bundleIdentifier: bundleID).aeDesc!.pointee
        return AEDeterminePermissionToAutomateTarget(&t, typeWildCard, typeWildCard, false)
    }

    static func get(_ p: NSAppleEventDescriptor) throws -> NSAppleEventDescriptor? { try send("core", "getd", direct: p) }
    static func set(_ p: NSAppleEventDescriptor, _ v: NSAppleEventDescriptor) throws { _ = try send("core", "setd", direct: p, data: v) }
}

struct Track: Equatable {
    var id, title, artist, album, artURL: String
    var dur: Double
}

/// 現在播的歌。狀態只在主執行緒動；跟 Spotify 講話都在 queue，不會卡住畫面。
final class Spotify {
    private let queue = DispatchQueue(label: "spotify", qos: .userInitiated)
    private(set) var ver = 0
    /// ok＝讀得到；ask＝在等使用者按「允許」；no＝不允許
    private(set) var access = "ok" { didSet { if access != oldValue { onAccess(); poke() } } }
    var denied: Bool { access != "ok" }
    var onAccess: () -> Void = {}
    var onChange: () -> Void = {}
    private var track: Track?, playing = false, pos = 0.0, at = Date()
    private var art: [String: String] = [:]      // 封面網址 → data URL
    private var artRetry: [String: Date] = [:]    // 抓不到的，什麼時候才再試
    private var busy = false, again = false, timer: Timer?

    static var running: Bool { !NSRunningApplication.runningApplications(withBundleIdentifier: AE.bundleID).isEmpty }

    func start() {
        DistributedNotificationCenter.default().addObserver(forName: .init("com.spotify.client.PlaybackStateChanged"), object: nil,
                                                            queue: .main) { [weak self] _ in self?.refresh() }
        let ws = NSWorkspace.shared.notificationCenter
        for n in [NSWorkspace.didLaunchApplicationNotification, NSWorkspace.didTerminateApplicationNotification] {
            ws.addObserver(forName: n, object: nil, queue: .main) { [weak self] note in
                let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
                if app?.bundleIdentifier == AE.bundleID { self?.refresh() }
            }
        }
        refresh()
    }

    func poke() { ver += 1; onChange() }

    /// 換歌、暫停有通知；拖進度沒有，所以播放中每 2 秒對一次位置。
    private func plan() {
        timer?.invalidate(); timer = nil
        guard Self.running else { return }
        timer = .common(denied ? 10 : playing ? 2 : 10, repeats: false) { [weak self] _ in self?.refresh() }
        timer?.tolerance = 0.2
    }

    func refresh() {
        if busy { again = true; return }
        guard Self.running else { apply(nil, false, 0, Date()); plan(); return }
        busy = true
        queue.async {
            var t: Track?, playing = false, pos = 0.0, when = Date(), failed = false, no = false
            if AE.permission() == -1744 { DispatchQueue.main.async { self.access = "ask" } }
            do {
                let state = try AE.get(AE.property("pPlS"))?.enumCodeValue ?? 0
                playing = state == AE.code("kPSP")
                if state != AE.code("kPSS") {
                    let cur = AE.property("pTrk")
                    func text(_ k: String) throws -> String { try AE.get(AE.property(k, of: cur))?.stringValue ?? "" }
                    let title = try text("pnam"), artist = try text("pArt"), album = try text("pAlb")
                    let ms = try AE.get(AE.property("pDur", of: cur))?.doubleValue ?? 0
                    let url = (try? text("aUrl")) ?? ""
                    let a = Date()
                    pos = try AE.get(AE.property("pPos"))?.doubleValue ?? 0
                    when = a.addingTimeInterval(Date().timeIntervalSince(a) / 2)
                    if !title.isEmpty {   // 代號的寫法跟 Windows 版一樣，每首歌的時間調整才對得起來
                        t = Track(id: "\(title)|\(artist)|\(album)", title: title, artist: artist, album: album, artURL: url, dur: ms / 1000)
                    }
                }
            } catch let e as NSError {
                failed = true; no = e.code == -1743 || AE.permission() == -1743   // 使用者沒有允許「自動化」
                log("spotify: \(e.code)")
            }
            DispatchQueue.main.async {
                self.busy = false
                if no { self.access = "no" } else if !failed || AE.permission() == noErr { self.access = "ok" }
                if !failed || no { self.apply(t, playing, pos, when) }
                if self.again { self.again = false; self.refresh() } else { self.plan() }
            }
        }
    }

    private func apply(_ t: Track?, _ playing: Bool, _ pos: Double, _ when: Date) {
        let drift = abs(position(when) - pos)
        let changed = t != track || playing != self.playing || (t != nil && drift > 0.3)
        track = t; self.playing = playing; self.pos = pos; at = when
        if let t { loadArt(t.artURL) }
        if changed { poke() }
    }

    private func position(_ now: Date) -> Double {
        let p = pos + (playing ? max(0, now.timeIntervalSince(at)) : 0)
        return track.map { $0.dur > 0 ? min(p, $0.dur) : p } ?? 0
    }

    private func loadArt(_ url: String) {
        guard art[url] == nil, artRetry[url].map({ $0 < Date() }) ?? true, let u = URL(string: url), u.scheme == "https" else { return }
        art[url] = ""
        URLSession.shared.dataTask(with: URLRequest(url: u, timeoutInterval: 10)) { data, res, _ in
            DispatchQueue.main.async {
                guard let data, data.count < 3_000_000, let mime = res?.mimeType, mime.hasPrefix("image/") else { self.art[url] = nil; self.artRetry[url] = Date().addingTimeInterval(60); return }
                if self.art.count > 30 { self.art = [:] }
                self.art[url] = "data:\(mime);base64,\(data.base64EncodedString())"
                if self.track?.artURL == url { self.poke() }
            }
        }.resume()
    }

    func snapshot(have: String) -> Any {
        guard let t = track else { return NSNull() }
        let thumb = art[t.artURL] ?? "", cover = thumb.isEmpty ? "" : t.id + "#" + t.artURL, same = !have.isEmpty && have == cover
        var d: [String: Any] = ["id": t.id, "title": t.title, "artist": t.artist, "album": t.album, "dur": t.dur, "pos": position(Date()),
                                "playing": playing, "thumb": same ? "" : thumb, "cover": cover, "app": "spotify"]
        if same { d["same"] = true }
        return d
    }

    private func run(_ done: @escaping (Any) -> Void, _ work: @escaping () throws -> Any) {
        guard Self.running else { done(false); return }
        queue.async {
            let r: Any
            do { r = try work() } catch { log("spotify control: \((error as NSError).code)"); r = false }
            DispatchQueue.main.async { done(r); self.refresh() }
        }
    }

    func control(_ cmd: String, _ done: @escaping (Any) -> Void) {
        guard let id = ["play": "Play", "pause": "Paus", "toggle": "PlPs", "next": "Next", "prev": "Prev"][cmd] else { done(false); return }
        run(done) { _ = try AE.send("spfy", id); return true }
    }

    func seek(_ sec: Double, _ done: @escaping (Any) -> Void) {
        run(done) { try AE.set(AE.property("pPos"), .init(double: max(0, sec))); return true }
    }

    /// Spotify 自己的音量。它沒有靜音，所以靜音是記住原本的、調成 0。
    private var before = 50.0
    func volume(_ vol: Double?, _ mute: Bool?, _ done: @escaping (Any) -> Void) {
        guard Self.running else { done(NSNull()); return }
        queue.async {
            var out: Any = NSNull()
            do {
                let p = AE.property("pVol")
                var now = try AE.get(p)?.doubleValue ?? 0
                func put(_ v: Double) throws { try AE.set(p, .init(int32: Int32(v.rounded()))); now = v }
                if let vol { try put(min(1, max(0, vol)) * 100) }
                if mute == true, now > 0 { self.before = now; try put(0) }
                if mute == false, vol == nil, now == 0 { try put(self.before) }
                out = ["vol": (now / 100 * 1000).rounded() / 1000, "mute": now == 0] as [String: Any]
            } catch { log("volume: \((error as NSError).code)") }
            DispatchQueue.main.async { done(out) }
        }
    }
}

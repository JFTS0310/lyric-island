import AppKit
import ServiceManagement

/// 網頁叫得到的函式（格式見 app/lyric_island.py 的 Api）。都在主執行緒，要等的先記著、之後再回。
final class Api {
    typealias Done = (Any?) -> Void
    /// 網頁靠「有沒有這個函式」判斷功能能不能用，還沒做的不要列。fonts 例外：網頁用它認出是電腦版
    static let names = ["media", "media_wait", "zones", "regions", "hop", "glass", "backdrop", "cursor", "cursor_wait", "panel", "control", "seek",
                        "volume", "set_volume", "hide", "menu", "settings", "open_link", "prefs", "set_pref", "away", "busy", "lang",
                        "version", "latest", "update", "update_state", "gcal", "gcal_paste", "gcal_open", "gcal_clear", "gcal_reload", "gcal_remove", "gcal_watch", "gcal_watching", "fonts", "mac", "allow"]
    /// 捷徑可以開的網址種類，跟 Windows 版一樣；file: 這類不開
    static let schemes: Set<String> = ["http", "https", "mailto", "spotify", "discord", "obsidian", "notion", "vscode", "line", "msteams", "zoommtg", "slack",
                                       "steam", "onenote", "ms-word", "ms-excel", "ms-powerpoint", "ms-outlook", "ms-todo"]

    let spotify = Spotify(), updater = Updater(), gcal = Gcal()
    var area = NSRect.zero                    // 島的視窗蓋住的範圍（螢幕座標）
    var setThrough: (Bool) -> Void = { _ in }
    var setTyping: (Bool) -> Void = { _ in }
    var moveTo: (NSScreen) -> Void = { _ in }
    var showMenu: () -> Void = {}, openSettings: (String) -> Void = { _ in }, allow: () -> Void = {}
    var stateChanged: () -> Void = {}         // 描邊、授權變了，告訴網頁
    var hideFullChanged: () -> Void = {}
    var opened: () -> Void = {}               // 打開了別的程式或網頁
    private(set) var hidden = false
    var full = false { didSet { if full != oldValue { spotify.poke() } } }   // 全螢幕中，而且使用者要藏

    private var active: [NSRect] = [], passive: [NSRect] = [], through = true, near = false
    private var mediaWaits: [(have: String, done: Done)] = [], mediaTimer: Timer?
    private var cursorWaits: [Done] = [], cursorTimer: Timer?
    private var seq = 0, panelWait: Done?

    init() {
        spotify.onChange = { [weak self] in self?.flushMedia() }
        spotify.onAccess = { [weak self] in self?.stateChanged() }
    }

    var hideIdle: Bool {
        get { UserDefaults.standard.bool(forKey: "hideIdle") }
        set { UserDefaults.standard.set(newValue, forKey: "hideIdle"); spotify.poke() }
    }
    var english: Bool { (UserDefaults.standard.string(forKey: "lang") ?? (Locale.preferredLanguages.first?.hasPrefix("zh") == true ? "zh" : "en")) == "en" }
    func tr(_ zh: String, _ en: String) -> String { english ? en : zh }

    func call(_ name: String, _ a: [Any], _ done: @escaping Done) {
        func num(_ i: Int) -> Double? { a.count > i ? (a[i] as? NSNumber)?.doubleValue : nil }
        func str(_ i: Int) -> String { a.count > i ? a[i] as? String ?? "" : "" }
        func on(_ i: Int) -> Bool? { a.count > i ? a[i] as? Bool : nil }
        let null = NSNull()
        switch name {
        case "media": done(media(""))
        case "media_wait":
            if Int(num(0) ?? -1) != spotify.ver { done(media(str(1))) } else {
                mediaWaits.append((str(1), done))
                if mediaTimer == nil { mediaTimer = .common(1, repeats: false) { [weak self] _ in self?.flushMedia() } }
            }
        case "zones": zones(rects(a.first), rects(a.count > 1 ? a[1] : nil)); done(null)
        case "regions": zones(rects(a.first), []); done(null)
        case "glass": done(null)
        case "backdrop": DispatchQueue.main.asyncAfter(deadline: .now() + 1) { done(null) }   // 不能馬上回，網頁會空轉到卡死
        case "hop":
            let p = NSEvent.mouseLocation
            guard !area.contains(p), let s = NSScreen.screens.first(where: { NSMouseInRect(p, $0.frame, false) }), s.visibleFrame != area
            else { done(null); return }
            moveTo(s); done(cursor())
        case "cursor": done(cursor())
        case "cursor_wait":
            cursorWaits.append(done)
            if cursorTimer == nil { cursorTimer = .common(0.5, repeats: false) { [weak self] _ in self?.flushCursor() } }
        case "panel": panel(Int(num(0) ?? 0), a.count > 1 && !(a[1] is NSNull) && on(1) != false, done)
        case "control": spotify.control(str(0), done)
        case "seek": spotify.seek(num(0) ?? 0, done)
        case "volume": spotify.volume(nil, nil, done)
        case "set_volume": spotify.volume(num(0), on(1), done)
        case "hide": hide(on(0) ?? true); done(null)
        case "menu": done(null); RunLoop.main.perform(inModes: [.default]) { self.showMenu() }   // 不能在主佇列裡開，選單開著時歌詞會停
        case "settings": done(null); openSettings(str(0))
        case "open_link": done(openExternal(str(0)))
        case "prefs": done(prefs())
        case "set_pref": setPref(str(0), on(1) ?? false); done(prefs())
        case "away": done(CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: CGEventType(rawValue: ~0)!))
        case "busy": done(false)
        case "lang": if ["zh", "en"].contains(str(0)) { UserDefaults.standard.set(str(0), forKey: "lang") }; done(null)
        case "version": done(Updater.shown)
        case "latest": updater.latest { done($0.map { $0 + Updater.first } ?? null) }
        case "update": updater.start(); done(null)
        case "update_state": done(updater.state)
        case "gcal": done(gcal.get(num(0).map { Int($0) }))
        case "gcal_paste": gcal.add(Gcal.board.string(forType: .string) ?? "") { done($0) }
        case "gcal_open": gcal.openFile(); opened(); done(null)
        case "gcal_clear": gcal.clear { done(null) }
        case "gcal_reload": gcal.reload(); done(null)
        case "gcal_remove": gcal.remove(str(0)) { done($0) }
        case "gcal_watch":
            gcal.watch()
            if on(0) != false { _ = openExternal("https://calendar.google.com/calendar/r/settings") }
            done(null)
        case "gcal_watching": done(gcal.watching(stop: on(0) == true))
        case "mac": done(state)
        case "allow": allow(); done(null)
        case "fonts": done(["ready": [], "failed": true, "count": 0, "mb": 0] as [String: Any])   // 字體存到電腦還沒做，照樣從網路載
        default: done(null)
        }
    }

    // MARK: 歌

    private func media(_ have: String) -> [String: Any] {
        ["cfg": ["hideIdle": hideIdle && !spotify.denied, "glass": false], "track": spotify.snapshot(have: have), "hidden": hidden || full,
         "ver": spotify.ver, "now": Date().timeIntervalSince1970]
    }

    private func flushMedia() {
        mediaTimer?.invalidate(); mediaTimer = nil
        let w = mediaWaits; mediaWaits = []
        w.forEach { $0.done(media($0.have)) }
    }

    func hide(_ on: Bool) { hidden = on; spotify.poke() }

    // MARK: 滑鼠

    private func rects(_ v: Any?) -> [NSRect] {
        (v as? [[Any]] ?? []).compactMap { r in
            let n = r.compactMap { ($0 as? NSNumber)?.doubleValue }
            return n.count == 4 ? NSRect(x: n[0], y: n[1], width: n[2] - n[0], height: n[3] - n[1]) : nil
        }
    }

    private func zones(_ act: [NSRect], _ pas: [NSRect]) { active = act; passive = pas; mouseMoved() }

    /// 游標在視窗裡的位置，左上角是原點（網頁的座標）
    private func point() -> NSPoint { let p = NSEvent.mouseLocation; return .init(x: p.x - area.minX, y: area.maxY - p.y) }
    private func cursor() -> [Double] { let p = point(); return [p.x, p.y] }

    /// 滑鼠在島上才收，其他地方點到後面的視窗。按著時不換，拖東西經過或正在拖島都不會中斷。
    func mouseMoved() {
        let p = point(), want = !active.contains { $0.contains(p) }
        if want != through, NSEvent.pressedMouseButtons == 0 { through = want; setThrough(want) }
        let n = passive.contains { $0.insetBy(dx: -100, dy: -100).contains(p) }
        if n || near { near = n; flushCursor() }
    }

    private func flushCursor() {
        cursorTimer?.invalidate(); cursorTimer = nil
        let w = cursorWaits; cursorWaits = []
        w.forEach { $0(cursor()) }
    }

    // MARK: 面板

    private func panel(_ n: Int, _ on: Bool, _ done: @escaping Done) {
        guard n > seq else { done(NSNull()); return }
        seq = n
        panelWait?(NSNull()); panelWait = nil
        setTyping(on)
        if on { panelWait = done } else { done(NSNull()) }
    }

    /// 島的網頁重新載入了：編號從頭算，舊網頁開著的面板也不在了，鍵盤要還回去
    func pageReset() { seq = 0; panelWait = nil; setTyping(false); zones([], []) }

    /// 使用者去點別的地方了
    func clickedOutside() { panelWait?("outside"); panelWait = nil }

    // MARK: 設定、連結

    var hideFull: Bool { UserDefaults.standard.bool(forKey: "hideFull") }
    var state: [String: Any] { ["outline": UserDefaults.standard.bool(forKey: "outline"), "spotify": spotify.access] }

    var autostart: Bool { SMAppService.mainApp.status == .enabled }

    func setPref(_ key: String, _ on: Bool) {
        if key == "hideIdle" { hideIdle = on }
        if key == "outline" { UserDefaults.standard.set(on, forKey: key); stateChanged() }
        if key == "hideFull" { UserDefaults.standard.set(on, forKey: key); hideFullChanged() }
        if key == "autostart" {
            do { if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() } } catch { log("autostart: \((error as NSError).code)") }
            // 系統要使用者自己核准，或沒設成：打開那一頁，不要按了沒反應
            if on, !autostart { SMAppService.openSystemSettingsLoginItems() }
        }
    }

    private func prefs() -> [String: Any] { ["glass": NSNull(), "hideIdle": hideIdle, "autostart": autostart,
                                             "hideFull": hideFull, "outline": UserDefaults.standard.bool(forKey: "outline")] }

    func openExternal(_ s: String) -> Bool {
        let s = s == Updater.windowsPage ? Updater.page : s   // 網頁寫的是 Windows 的下載頁
        guard let u = URL(string: s), Self.schemes.contains(u.scheme?.lowercased() ?? "") else { log("link refused"); return false }
        let ok = NSWorkspace.shared.open(u); if ok { opened() }
        return ok
    }
}

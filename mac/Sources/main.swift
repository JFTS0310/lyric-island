import AppKit
import WebKit

/// 開發用：設了 LYRIC_DEBUG=資料夾，就能用檔案在網頁裡跑 JS、存畫面（見 mac/README.md）
let debugDir = ProcessInfo.processInfo.environment["LYRIC_DEBUG"]
let logFile = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/LyricIsland.log")
private let logLock = NSLock()

/// 只寫錯誤代號，不寫歌名和網址
func log(_ s: String) {
    logLock.lock(); defer { logLock.unlock() }
    let line = Data("\(ISO8601DateFormatter().string(from: Date())) \(s)\n".utf8)
    if let h = try? FileHandle(forWritingTo: logFile) {
        if h.seekToEndOfFile() > 500_000 { h.truncateFile(atOffset: 0) }
        h.write(line); try? h.close()
    } else { try? line.write(to: logFile) }
}

final class App: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate {
    let api = Api()
    var panel: IslandPanel!, web: WKWebView!, islandBridge: Bridge!
    var settings: NSWindow?, settingsWeb: WKWebView?, settingsBridge: Bridge?
    var status: NSStatusItem!, before: NSRunningApplication?, retry: Timer?, bundled: [WKWebView] = []   // bundled：正在用內附網頁的

    func applicationDidFinishLaunching(_ n: Notification) {
        log("start")
        keepSiteData()
        makeMenus()
        let screen = savedScreen(), frame = screen?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 720)
        panel = IslandPanel(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.isOpaque = false; panel.backgroundColor = .clear; panel.hasShadow = false
        panel.level = .statusBar; panel.hidesOnDeactivate = false; panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        panel.ignoresMouseEvents = true; panel.acceptsMouseMovedEvents = true
        panel.animationBehavior = .none
        islandBridge = Bridge(api)
        web = islandBridge.makeWeb(IslandWeb.self, NSRect(origin: .zero, size: frame.size))
        web.setValue(false, forKey: "drawsBackground"); web.underPageBackgroundColor = .clear
        panel.contentView = web
        api.setThrough = { [weak self] in self?.panel.ignoresMouseEvents = $0 }
        api.setTyping = { [weak self] in self?.typing($0) }
        api.moveTo = { [weak self] in self?.place($0, save: true) }
        api.showMenu = { [weak self] in self?.popUp() }
        api.openSettings = { [weak self] in self?.showSettings($0) }
        api.allow = { [weak self] in self?.allow() }
        api.stateChanged = { [weak self] in self?.tellState() }
        api.hideFullChanged = { [weak self] in self?.checkFull() }
        if let screen { place(screen, save: false) }
        panel.orderFrontRegardless()
        looksKey()
        islandBridge.loaded = { [weak self] in self?.looksKey() }
        islandBridge.failed = { [weak self] _ in if let self { self.offline(self.web) } }
        islandBridge.started = { [weak self] in self?.api.pageReset() }
        api.opened = { [weak self] in self?.before = nil }   // 開了別的程式：關面板時不要又把原本的視窗叫回最前面
        load(web, "app=1")
        watchMouse()
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self else { return }
            if let s = self.savedScreen() { self.place(s, save: false) }   // 螢幕全拔掉時先不動，接回來會再通知
            self.checkFull()
        }
        watchFull()
        updateDone()
        api.spotify.start(); api.gcal.start()
        if debugDir != nil { debugWatch() }
    }

    /// 已經開著時再打開一次：叫回島、打開設定
    func applicationShouldHandleReopen(_ a: NSApplication, hasVisibleWindows f: Bool) -> Bool { api.hide(false); showSettings(""); return false }

    // MARK: 網頁

    /// WebKit 會把 7 天沒互動的網站資料清掉，行程和樣式都存在那裡，所以關掉這個機制
    private func keepSiteData() {
        let store = WKWebsiteDataStore.default(), sel = NSSelectorFromString("_setResourceLoadStatisticsEnabled:")
        guard store.responds(to: sel) else { log("cannot turn off site data expiry"); return }
        typealias F = @convention(c) (AnyObject, Selector, Bool) -> Void
        unsafeBitCast(store.method(for: sel), to: F.self)(store, sel, false)
    }

    private func load(_ w: WKWebView, _ query: String) {
        let url = URL(string: "\(Bridge.site)?\(query)&v=\(Int(Date().timeIntervalSince1970))")!
        if CommandLine.arguments.contains("--local") { loadBundled(w, url) } else if Self.noNet { offline(w) } else { w.load(URLRequest(url: url, timeoutInterval: 10)) }
    }

    /// 用程式裡附的那份網頁，但網址仍然算網站的，存的樣式和行程才是同一份
    private func loadBundled(_ w: WKWebView, _ url: URL) {
        guard let dir = Bundle.main.resourceURL?.appendingPathComponent("web"),
              var html = try? String(contentsOf: dir.appendingPathComponent("index.html"), encoding: .utf8) else { log("no bundled page"); return }
        // 這兩份是網頁用到時才載入的，沒網路時拿不到，所以放進網頁裡
        var libs: [String: String] = [:]
        for js in ["materials.js", "zh-conv.js"] {
            libs[js] = try? String(contentsOf: dir.appendingPathComponent(js), encoding: .utf8)
            html = html.replacingOccurrences(of: "el.src = \"\(js)\"", with: "el.src = URL.createObjectURL(new Blob([window.__libs[\"\(js)\"]], { type: \"text/javascript\" }))")
        }
        if let d = try? JSONSerialization.data(withJSONObject: libs), let t = String(data: d, encoding: .utf8) {
            html = html.replacingOccurrences(of: "<meta charset=\"utf-8\">", with: "<meta charset=\"utf-8\"><script>window.__libs = \(t.replacingOccurrences(of: "<", with: "\\u003c"))</script>")
        }
        w.loadSimulatedRequest(URLRequest(url: url), responseHTML: html)
    }

    /// 開發用：資料夾裡有 offline 這個檔就當成沒網路
    private static var noNet: Bool { debugDir.map { FileManager.default.fileExists(atPath: $0 + "/offline") } ?? false }

    /// 連不到網站：先用內附的網頁，連得到再換回來
    private func offline(_ w: WKWebView) {
        loadBundled(w, URL(string: "\(Bridge.site)?\(w === web ? "app=1" : "appset=1")&v=0")!)
        if !bundled.contains(w) { bundled.append(w) }
        if retry == nil { retry = .common(debugDir == nil ? 60 : 3, repeats: true) { [weak self] _ in self?.tryOnline() } }
    }

    private func tryOnline() {
        bundled.removeAll { $0 !== web && $0 !== settingsWeb }   // 設定視窗關掉了
        guard !bundled.isEmpty else { retry?.invalidate(); retry = nil; return }
        if Self.noNet { return }
        URLSession.shared.dataTask(with: URLRequest(url: URL(string: Bridge.site)!, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10)) { _, r, _ in
            guard (r as? HTTPURLResponse)?.statusCode == 200 else { return }
            DispatchQueue.main.async { self.goOnline() }
        }.resume()
    }

    /// 正在用面板、正在填設定時先不換，下一次再試，打到一半的字才不會不見
    private func goOnline() {
        if bundled.contains(web), !panel.typing { bundled.removeAll { $0 === web }; load(web, "app=1") }
        guard let v = settingsWeb, bundled.contains(v) else { return }
        let js = """
        (() => { const a = document.activeElement, t = a && (a.isContentEditable || a.tagName === "TEXTAREA" || a.tagName === "SELECT" || (a.tagName === "INPUT" && !/^(checkbox|radio|range|button)$/.test(a.type)));
          return t && a.id !== "setFind" ? null : String(typeof setPage === "string" ? setPage : ""); })()
        """
        v.evaluateJavaScript(js) { [weak self, weak v] page, _ in
            guard let self, let v, v === self.settingsWeb, self.bundled.contains(v), let page = page as? String else { return }
            self.bundled.removeAll { $0 === v }
            let b = self.settingsBridge
            b?.loaded = { [weak v, weak b] in   // 回到原本看的那一頁
                b?.loaded = nil
                if page.range(of: "^[a-z]+$", options: .regularExpression) != nil { v?.evaluateJavaScript("showPage('\(page)'); 1") }
            }
            self.load(v, "appset=1")
        }
    }

    // MARK: 視窗

    private func savedScreen() -> NSScreen? {
        let id = UserDefaults.standard.integer(forKey: "screen")
        return NSScreen.screens.first { Self.id($0) == id } ?? NSScreen.screens.first
    }
    private static func id(_ s: NSScreen) -> Int { (s.deviceDescription[.init("NSScreenNumber")] as? NSNumber)?.intValue ?? 0 }

    private func place(_ s: NSScreen, save: Bool) {
        if save { UserDefaults.standard.set(Self.id(s), forKey: "screen") }
        api.area = s.visibleFrame
        panel.setFrame(s.visibleFrame, display: true)
    }

    private func looksKey() { NotificationCenter.default.post(name: NSWindow.didBecomeKeyNotification, object: panel) }

    private func typing(_ on: Bool) {
        guard on != panel.typing else { return }
        if on {
            before = NSWorkspace.shared.frontmostApplication
            panel.typing = true
            panel.makeKeyAndOrderFront(nil); panel.makeFirstResponder(web)
        } else {
            let mine = panel.isKeyWindow
            panel.typing = false
            if mine { panel.resignKey(); before?.activate() }   // 沒有跑去別的視窗的話，鍵盤還給原本那個
            before = nil
            looksKey()
        }
    }

    private func watchMouse() {
        let moves: NSEvent.EventTypeMask = [.mouseMoved, .leftMouseDragged, .leftMouseUp, .rightMouseUp]
        NSEvent.addGlobalMonitorForEvents(matching: moves) { [weak self] _ in self?.api.mouseMoved() }
        NSEvent.addLocalMonitorForEvents(matching: moves) { [weak self] e in self?.api.mouseMoved(); return e }
        NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in self?.api.clickedOutside() }
        NotificationCenter.default.addObserver(forName: NSWindow.didResignKeyNotification, object: panel, queue: .main) { [weak self] _ in
            if self?.panel.typing == true { self?.api.clickedOutside() }
        }
    }

    private func tellState() {
        guard let d = try? JSONSerialization.data(withJSONObject: api.state), let s = String(data: d, encoding: .utf8) else { return }
        for w in [web, settingsWeb] { w?.evaluateJavaScript("window.macState && macState(\(s))") }
    }

    // MARK: 全螢幕時隱藏（預設不開；沒開就不查）

    private func watchFull() {
        let c = NSWorkspace.shared.notificationCenter
        for n in [NSWorkspace.activeSpaceDidChangeNotification, NSWorkspace.didActivateApplicationNotification] {
            c.addObserver(forName: n, object: nil, queue: .main) { [weak self] _ in
                self?.checkFull()
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self?.checkFull() }   // 換場動畫跑完再看一次
            }
        }
        checkFull()
    }

    /// 島在的那個螢幕：有視窗蓋滿、而且選單列不見了。只看位置和大小，不用錄影權限
    private func checkFull() {
        guard api.hideFull, let s = savedScreen(), let top = NSScreen.screens.first?.frame.maxY else { api.full = false; return }
        let f = CGRect(x: s.frame.minX, y: top - s.frame.maxY, width: s.frame.width, height: s.frame.height), notch = s.safeAreaInsets.top
        let me = ProcessInfo.processInfo.processIdentifier
        var cover = false, bar = false
        for w in CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] ?? [] {
            guard let layer = w[kCGWindowLayer as String] as? Int, let d = w[kCGWindowBounds as String] as? NSDictionary, let b = CGRect(dictionaryRepresentation: d),
                  (w[kCGWindowOwnerPID as String] as? Int32) != me, b.minX <= f.minX + 1, b.maxX >= f.maxX - 1, b.intersects(f) else { continue }
            if layer == 24 { bar = true }
            if layer >= 0, layer < 24, b.maxY >= f.maxY - 1, b.minY <= f.minY + notch + 1 { cover = true }
        }
        api.full = cover && !bar
    }

    func showSettings(_ section: String) {
        let sec = section.range(of: "^[A-Za-z]*$", options: .regularExpression) != nil ? section : ""
        let go = "setTimeout(() => window.goSection ? goSection('\(sec)') : document.getElementById('\(sec)')?.scrollIntoView({block:'start'}), 300)"
        before = nil
        if settings == nil {
            let size = NSRect(x: 0, y: 0, width: 840, height: 640)
            let w = NSWindow(contentRect: size, styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
            w.title = api.tr("歌詞靈動島 設定", "Lyric Island Settings")
            w.isReleasedWhenClosed = false; w.delegate = self
            let b = Bridge(api), v = b.makeWeb(WKWebView.self, size)
            if !sec.isEmpty { b.loaded = { [weak v, weak b] in v?.evaluateJavaScript(go); b?.loaded = nil } }
            b.failed = { [weak self, weak v] _ in if let v { self?.offline(v) } }
            w.contentView = v; w.center()
            settings = w; settingsWeb = v; settingsBridge = b
            load(v, "appset=1")
        } else if !sec.isEmpty { settingsWeb?.evaluateJavaScript(go) }
        NSApp.activate(ignoringOtherApps: true)
        settings?.makeKeyAndOrderFront(nil)
    }

    func windowWillClose(_ n: Notification) {
        settingsWeb?.configuration.userContentController.removeAllScriptMessageHandlers()
        settings = nil; settingsWeb = nil; settingsBridge = nil
    }

    // MARK: 選單

    private func makeMenus() {
        status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        status.button?.image = NSImage(systemSymbolName: "music.note", accessibilityDescription: "歌詞靈動島")
        let m = NSMenu(); m.delegate = self; status.menu = m
        // 沒有主選單的話，設定視窗裡複製、貼上、全選的快速鍵都沒有作用
        let main = NSMenu(), item = NSMenuItem(), edit = NSMenu(title: "Edit")
        for (t, s, k) in [("Undo", "undo:", "z"), ("Redo", "redo:", "Z"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")] {
            edit.addItem(withTitle: t, action: Selector((s)), keyEquivalent: k)
        }
        edit.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        item.submenu = edit; main.addItem(NSMenuItem()); main.addItem(item); NSApp.mainMenu = main
    }

    func menuNeedsUpdate(_ m: NSMenu) {
        m.removeAllItems()
        func add(_ zh: String, _ en: String, _ s: Selector, _ on: Bool = false) {
            let i = m.addItem(withTitle: api.tr(zh, en), action: s, keyEquivalent: ""); i.target = self; i.state = on ? .on : .off
        }
        if api.spotify.denied { add("⚠️ 允許讀取 Spotify…", "⚠️ Allow access to Spotify…", #selector(allow)); m.addItem(.separator()) }
        if api.spotify.snapshot(have: "") is [String: Any] {
            add("播放／暫停", "Play / Pause", #selector(toggle)); add("下一首", "Next", #selector(next))
            add("複製歌名和歌手", "Copy song and artist", #selector(copySong)); m.addItem(.separator())
        }
        add("開啟設定", "Settings", #selector(openSettings))
        add("島回到螢幕正上方", "Move island to top center", #selector(center))
        add(api.hidden ? "顯示島" : "先藏起來", api.hidden ? "Show island" : "Hide for now", #selector(toggleHide))
        add("沒在播放時隱藏島", "Hide when nothing is playing", #selector(toggleIdle), api.hideIdle)
        add("全螢幕時隱藏島", "Hide in full screen", #selector(toggleFull), api.hideFull)
        add("登入時自動啟動", "Open at login", #selector(toggleAuto), api.autostart)
        m.addItem(.separator())
        add("重新載入", "Reload", #selector(reload)); add("結束", "Quit", #selector(quit))
    }

    private func popUp() { let m = NSMenu(); menuNeedsUpdate(m); m.popUp(positioning: nil, at: NSEvent.mouseLocation, in: nil) }

    @objc func allow() { NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation")!) }
    @objc func toggle() { api.spotify.control("toggle") { _ in } }
    @objc func next() { api.spotify.control("next") { _ in } }
    @objc func openSettings() { showSettings("") }
    @objc func center() {
        if let s = NSScreen.screens.first { place(s, save: true) }
        web.evaluateJavaScript("movePos({ ...POS_PRESETS.tc }); 1")
    }
    @objc func copySong() {
        guard let t = api.spotify.snapshot(have: "") as? [String: Any] else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString([t["title"], t["artist"]].compactMap { $0 as? String }.filter { !$0.isEmpty }.joined(separator: " "), forType: .string)
    }
    @objc func toggleFull() { api.setPref("hideFull", !api.hideFull) }
    @objc func toggleHide() { api.hide(!api.hidden) }
    @objc func toggleIdle() { api.hideIdle.toggle() }
    @objc func toggleAuto() { api.setPref("autostart", !api.autostart) }
    @objc func reload() { load(web, "app=1") }
    @objc func quit() { NSApp.terminate(nil) }

    // MARK: 更新

    /// 剛換好新版：順利開了幾秒才丟掉舊的（舊的還在的話，換版的程式會把它放回去）
    private func updateDone() { DispatchQueue.main.asyncAfter(deadline: .now() + 5) { Updater.dropOld() } }
    func applicationWillTerminate(_ n: Notification) { Updater.dropOld() }

    // MARK: 開發用

    private func debugWatch() {
        let dir = URL(fileURLWithPath: debugDir!)
        Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { [weak self] _ in
            guard let self else { return }
            for (name, w) in [("eval", self.web), ("seteval", self.settingsWeb)] {
                let f = dir.appendingPathComponent(name)
                guard let w, let js = try? String(contentsOf: f, encoding: .utf8) else { continue }
                try? FileManager.default.removeItem(at: f)
                if js.hasPrefix("!shot") {
                    w.takeSnapshot(with: nil) { img, _ in
                        guard let t = img?.tiffRepresentation, let p = NSBitmapImageRep(data: t)?.representation(using: .png, properties: [:]) else { return }
                        try? p.write(to: dir.appendingPathComponent(name + ".png"))
                    }
                } else if js.hasPrefix("!mouse") {   // !mouse x y：假裝滑鼠移到那裡，不動真的游標
                    let n = js.split(separator: " ").dropFirst().compactMap { Double($0.trimmingCharacters(in: .whitespacesAndNewlines)) }
                    guard n.count == 2, let win = w.window else { continue }
                    let e = NSEvent.mouseEvent(with: .mouseMoved, location: .init(x: n[0], y: w.frame.height - n[1]), modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                                               windowNumber: win.windowNumber, context: nil, eventNumber: 0, clickCount: 0, pressure: 0)!
                    // 滑鼠移動是交給追蹤區的 owner，直接叫 w.mouseMoved 沒有作用
                    let owners = w.trackingAreas.compactMap { $0.owner as? NSObject }
                    log("debug mouse: \(w.trackingAreas.map { "\(type(of: $0.owner!)) \($0.options.rawValue)" })")
                    for o in owners where o.responds(to: #selector(NSResponder.mouseMoved(with:))) { o.perform(#selector(NSResponder.mouseMoved(with:)), with: e) }
                } else {
                    w.callAsyncJavaScript(js, in: nil, in: .page) { r in
                        let s: String
                        switch r { case .success(let v): s = "\(v)"; case .failure(let e): s = "ERR \((e as NSError).userInfo)" }
                        try? s.write(to: dir.appendingPathComponent(name + ".out"), atomically: true, encoding: .utf8)
                    }
                }
            }
        }
    }
}

// 更新前先確認新版打得開（Updater 會叫）
if CommandLine.arguments.contains("--selftest") {
    guard Bundle.main.url(forResource: "mac", withExtension: "js") != nil, Bundle.main.url(forResource: "index", withExtension: "html", subdirectory: "web") != nil, Gcal.works() else { exit(1) }
    print(Updater.build); exit(0)
}
// 只開一個：已經開著就不開第二份
let me = NSRunningApplication.current
if let other = NSRunningApplication.runningApplications(withBundleIdentifier: Bundle.main.bundleIdentifier ?? "-").first(where: { $0 != me }) {
    other.activate(); exit(0)
}
let app = NSApplication.shared, delegate = App()
app.setActivationPolicy(.accessory)
app.delegate = delegate
app.run()

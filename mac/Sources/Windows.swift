import AppKit
import WebKit

/// 蓋滿螢幕的透明視窗，只有島收滑鼠。平常不拿鍵盤，開行程面板時才拿，而且不會把別的程式切到後面。
final class IslandPanel: NSPanel {
    var typing = false
    /// WebKit 只在「使用中的視窗」處理滑鼠滑過；島平常不是，所以跟它說是。真的要打字時改回實話，不然系統不會給鍵盤。
    override var isKeyWindow: Bool { typing ? super.isKeyWindow : true }
    override var canBecomeKey: Bool { typing }
    override var canBecomeMain: Bool { false }
    override func constrainFrameRect(_ r: NSRect, to screen: NSScreen?) -> NSRect { r }
}

final class IslandWeb: WKWebView {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// 網頁裡的 window.pywebview.api。名稱沿用 Windows 版，網頁不用管是哪一種外殼。
final class Bridge: NSObject, WKScriptMessageHandlerWithReply, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    typealias Reply = (Any?, String?) -> Void
    static let site = "https://jfts0310.github.io/lyric-island/"
    let api: Api
    var started: (() -> Void)?, loaded: (() -> Void)?, failed: ((String) -> Void)?
    init(_ api: Api) { self.api = api }

    static func trusted(_ url: URL?) -> Bool { url?.absoluteString.hasPrefix(site) == true }

    func makeWeb(_ type: WKWebView.Type, _ frame: NSRect) -> WKWebView {
        let c = WKWebViewConfiguration()
        c.websiteDataStore = .default()   // 島和設定視窗用同一份，樣式和行程才會同步
        c.preferences.inactiveSchedulingPolicy = .none
        c.mediaTypesRequiringUserActionForPlayback = []
        let names = String(data: try! JSONSerialization.data(withJSONObject: Api.names), encoding: .utf8)!
        let js = """
        (() => {
          if (window.top !== window || !location.href.startsWith("\(Self.site)")) return;
          const api = {};
          for (const name of \(names)) api[name] = (...args) => webkit.messageHandlers.lyric.postMessage(JSON.stringify({ name, args }));
          window.pywebview = { api };
        })()
        """
        c.userContentController.addUserScript(.init(source: js, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        if let u = Bundle.main.url(forResource: "mac", withExtension: "js"), let mac = try? String(contentsOf: u, encoding: .utf8) {
            c.userContentController.addUserScript(.init(source: mac, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        }
        c.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "lyric")
        let w = type.init(frame: frame, configuration: c)
        w.navigationDelegate = self; w.uiDelegate = self
        w.autoresizingMask = [.width, .height]
        if debugDir != nil { w.isInspectable = true }
        return w
    }

    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage, replyHandler: @escaping Reply) {
        guard m.frameInfo.isMainFrame, Self.trusted(m.frameInfo.request.url), let s = m.body as? String,
              let d = try? JSONSerialization.jsonObject(with: Data(s.utf8)) as? [String: Any], let name = d["name"] as? String
        else { replyHandler(nil, "refused"); return }
        api.call(name, d["args"] as? [Any] ?? []) { replyHandler($0, nil) }
    }

    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let u = a.request.url
        // 「存成檔案」：網頁自己做的檔（blob:），只收我們的網頁給的
        if a.shouldPerformDownload, u?.scheme == "blob", Self.trusted(a.sourceFrame.request.url) { decisionHandler(.download); return }
        if a.targetFrame?.isMainFrame == false || Self.trusted(u) || u?.absoluteString == "about:blank" { decisionHandler(.allow); return }
        decisionHandler(.cancel)
        _ = api.openExternal(u?.absoluteString ?? "")
    }

    func webView(_ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        _ = api.openExternal(a.request.url?.absoluteString ?? ""); return nil
    }

    // 網站出錯（404、5xx）時不要把錯誤頁放上來，會蓋住整個桌面
    func webView(_ w: WKWebView, decidePolicyFor r: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if r.isForMainFrame, let c = (r.response as? HTTPURLResponse)?.statusCode, c != 200 {
            decisionHandler(.cancel); log("page status: \(c)"); DispatchQueue.main.async { self.failed?("") }
        } else { decisionHandler(.allow) }
    }

    // MARK: 存檔案

    private weak var saver: WKWebView?
    func webView(_ w: WKWebView, navigationAction a: WKNavigationAction, didBecome d: WKDownload) { d.delegate = self; saver = w }
    func download(_ d: WKDownload, decideDestinationUsing r: URLResponse, suggestedFilename name: String, completionHandler: @escaping (URL?) -> Void) {
        if let debugDir { completionHandler(URL(fileURLWithPath: debugDir).appendingPathComponent("saved.json")); return }   // 測試時沒有人按視窗
        let p = NSSavePanel(); p.nameFieldStringValue = name; p.canCreateDirectories = true
        p.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        let end: (NSApplication.ModalResponse) -> Void = { r in
            guard r == .OK, let u = p.url else { completionHandler(nil); self.saved("還沒存，要的話再按一次", "Not saved. Click again if you want it"); return }
            try? FileManager.default.removeItem(at: u)   // 使用者在視窗裡答應取代了；WebKit 不會蓋過舊檔
            completionHandler(u)
        }
        if let w = saver?.window { p.beginSheetModal(for: w, completionHandler: end) } else { end(p.runModal()) }
    }
    func downloadDidFinish(_ d: WKDownload) { saved("存好了。在另一台電腦的這裡按「從檔案加入」。", "Saved. On the other computer, use “Add from file” here.") }
    func download(_ d: WKDownload, didFailWithError e: Error, resumeData: Data?) {
        let c = (e as NSError).code
        if c != NSURLErrorCancelled { log("save failed: \(c)"); saved("沒有存成，換個位置再試一次", "Couldn't save. Try another folder") }
    }
    private func saved(_ zh: String, _ en: String) { saver?.callAsyncJavaScript("window.bkSay && bkSay(t)", arguments: ["t": api.tr(zh, en)], in: nil, in: .page) }

    func webView(_ w: WKWebView, didCommit n: WKNavigation!) { started?() }
    func webView(_ w: WKWebView, didFinish n: WKNavigation!) { loaded?() }
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) {
        let code = (e as NSError).code
        if code != NSURLErrorCancelled, code != 102 { log("page failed: \(code)"); failed?(w.url?.query ?? "") }
    }
    func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) {   // 載到一半斷線
        let code = (e as NSError).code
        if code != NSURLErrorCancelled { log("page broke: \(code)"); failed?("") }
    }
    func webViewWebContentProcessDidTerminate(_ w: WKWebView) { log("web process died"); w.reload() }

    // 設定頁用到的 confirm、alert、選檔案
    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert(); a.messageText = m; a.runModal(); completionHandler()
    }
    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert(); a.messageText = m
        a.addButton(withTitle: api.tr("好", "OK")); a.addButton(withTitle: api.tr("取消", "Cancel"))
        completionHandler(a.runModal() == .alertFirstButtonReturn)
    }
    func webView(_ w: WKWebView, runOpenPanelWith p: WKOpenPanelParameters, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let o = NSOpenPanel(); o.allowsMultipleSelection = p.allowsMultipleSelection
        completionHandler(o.runModal() == .OK ? o.urls : nil)
    }
}

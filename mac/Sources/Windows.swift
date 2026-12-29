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
final class Bridge: NSObject, WKScriptMessageHandlerWithReply, WKNavigationDelegate, WKUIDelegate {
    typealias Reply = (Any?, String?) -> Void
    static let site = "https://jfts0310.github.io/lyric-island/"
    let api: Api
    var loaded: (() -> Void)?, failed: ((String) -> Void)?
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
        if a.targetFrame?.isMainFrame == false || Self.trusted(u) || u?.absoluteString == "about:blank" { decisionHandler(.allow); return }
        decisionHandler(.cancel)
        _ = api.openExternal(u?.absoluteString ?? "")
    }

    func webView(_ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        _ = api.openExternal(a.request.url?.absoluteString ?? ""); return nil
    }

    func webView(_ w: WKWebView, didFinish n: WKNavigation!) { loaded?() }
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) {
        let code = (e as NSError).code
        if code != NSURLErrorCancelled { log("page failed: \(code)"); failed?(w.url?.query ?? "") }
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

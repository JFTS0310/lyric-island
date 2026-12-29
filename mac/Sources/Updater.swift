import AppKit
import CryptoKit

/// 自動更新：只從這個專案的 mac-latest Release 抓，網址寫死，網頁不能指定。
/// LyricIsland-mac.json 寫版本、大小、sha256；都對、新版打得開，才換掉舊的。換好打不開會放回舊的。
final class Updater {
    static let first = 1000   // 給網頁看的版本號＝1000＋第幾版，跟 Windows 的分得開
    static let build = Int(Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? "") ?? 0
    static let shown = first + build
    static let windowsPage = "https://github.com/jfts0310/lyric-island/releases/tag/latest"
    static let page = "https://github.com/jfts0310/lyric-island/releases/tag/mac-latest"
    /// 開發模式才能換來源，用來在本機試更新
    static let base = (debugDir != nil ? ProcessInfo.processInfo.environment["LYRIC_UPDATE_BASE"] : nil)
        ?? "https://github.com/jfts0310/lyric-island/releases/download/mac-latest/"

    private struct Info: Decodable { let version: Int, size: Int, sha256: String }
    private struct Fail: Error { let kind: String; init(_ k: String) { kind = k } }   // net＝沒下載完整，folder＝不能寫入，bad＝新版打不開
    private var st = "", pct = 0, err = "", busy = false, watch: NSKeyValueObservation?
    var state: [String: Any] { ["st": st, "pct": pct, "err": err] }

    static var old: URL { Bundle.main.bundleURL.deletingLastPathComponent().appendingPathComponent(".LyricIsland-old.app") }
    static func dropOld() { try? FileManager.default.removeItem(at: old) }

    func latest(_ done: @escaping (Int?) -> Void) {
        Task { let v = try? await self.info().version; await MainActor.run { done(v) } }
    }

    private func info() async throws -> Info {
        let r = URLRequest(url: URL(string: Self.base + "LyricIsland-mac.json")!, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 8)
        let (d, res) = try await URLSession.shared.data(for: r)
        guard (res as? HTTPURLResponse)?.statusCode == 200, let i = try? JSONDecoder().decode(Info.self, from: d), i.size > 0, i.size < 200_000_000 else { throw Fail("net") }
        return i
    }

    @MainActor private func say(_ s: String, _ p: Int = 0, _ e: String = "") { st = s; pct = p; err = e }

    func start() {
        guard !busy else { return }
        busy = true; st = "get"; pct = 0; err = ""
        Task {
            do { if try await self.go() { return } } catch {
                let k = (error as? Fail)?.kind ?? "net"
                log("update failed: \(k)"); await self.say("err", 0, k)
            }
            await MainActor.run { self.busy = false }
        }
    }

    /// 回傳 true＝換好了，正在重開
    private func go() async throws -> Bool {
        let fm = FileManager.default, app = Bundle.main.bundleURL, dir = app.deletingLastPathComponent()
        // 從下載的地方直接開時，系統會放在唯讀的位置跑
        guard fm.isWritableFile(atPath: dir.path), !app.path.contains("/AppTranslocation/") else { throw Fail("folder") }
        let i = try await info()
        guard i.version > Self.build else { await say("same"); return false }
        guard let tmp = try? fm.url(for: .itemReplacementDirectory, in: .userDomainMask, appropriateFor: app, create: true) else { throw Fail("folder") }
        defer { try? fm.removeItem(at: tmp) }
        let zip = tmp.appendingPathComponent("new.zip")
        try await download(zip)
        guard let d = try? Data(contentsOf: zip, options: .mappedIfSafe), d.count == i.size,
              SHA256.hash(data: d).map({ String(format: "%02x", $0) }).joined() == i.sha256.lowercased() else { throw Fail("net") }

        await say("check", 100)
        let new = tmp.appendingPathComponent("x/LyricIsland.app")
        guard run("/usr/bin/ditto", ["-x", "-k", zip.path, tmp.appendingPathComponent("x").path]) != nil,
              run("/usr/bin/codesign", ["--verify", "--strict", new.path]) != nil,
              let b = Bundle(url: new), b.bundleIdentifier == Bundle.main.bundleIdentifier, let exe = b.executablePath,
              run(exe, ["--selftest"])?.trimmingCharacters(in: .whitespacesAndNewlines) == String(i.version) else { throw Fail("bad") }

        try? fm.removeItem(at: Self.old)
        do { try fm.moveItem(at: app, to: Self.old) } catch { throw Fail("folder") }
        do { try fm.moveItem(at: new, to: app) } catch { try? fm.moveItem(at: Self.old, to: app); throw Fail("folder") }

        // 等現在這個關掉再開新的；15 秒後舊的還在＝新版沒開成，放回去
        let p = Process(); p.executableURL = URL(fileURLWithPath: "/bin/sh")
        p.arguments = ["-c", """
        i=0; while kill -0 "$1" 2>/dev/null && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
        open "$2"; sleep 15
        if [ -d "$3" ]; then rm -rf "$2"; mv "$3" "$2"; open "$2"; fi
        """, "sh", String(ProcessInfo.processInfo.processIdentifier), app.path, Self.old.path]
        do { try p.run() } catch { try? fm.removeItem(at: app); try? fm.moveItem(at: Self.old, to: app); throw Fail("folder") }
        log("updated to \(i.version)")
        await say("go", 100)
        try? await Task.sleep(nanoseconds: 800_000_000)   // 讓網頁來得及說「正在重開」
        exit(0)   // 不走 terminate：那會把舊的刪掉，就沒得放回去了
    }

    private func download(_ to: URL) async throws {
        try await withCheckedThrowingContinuation { (c: CheckedContinuation<Void, Error>) in
            let r = URLRequest(url: URL(string: Self.base + "LyricIsland-mac.zip")!, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 30)
            let t = URLSession.shared.downloadTask(with: r) { f, res, _ in
                guard let f, (res as? HTTPURLResponse)?.statusCode == 200, (try? FileManager.default.moveItem(at: f, to: to)) != nil else { c.resume(throwing: Fail("net")); return }
                c.resume()
            }
            watch = t.progress.observe(\.fractionCompleted) { [weak self] p, _ in
                let n = Int(p.fractionCompleted * 100)
                DispatchQueue.main.async { if self?.st == "get" { self?.pct = n } }
            }
            t.resume()
        }
        watch = nil
    }

    /// 跑一個程式，成功才回傳輸出；15 秒沒結束就當失敗
    private func run(_ path: String, _ args: [String]) -> String? {
        let p = Process(), out = Pipe(); p.executableURL = URL(fileURLWithPath: path); p.arguments = args
        p.standardOutput = out; p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return nil }
        let stop = DispatchWorkItem { p.terminate() }
        DispatchQueue.global().asyncAfter(deadline: .now() + 15, execute: stop)
        let d = out.fileHandleForReading.readDataToEndOfFile(); p.waitUntilExit(); stop.cancel()
        return p.terminationStatus == 0 ? String(data: d, encoding: .utf8) : nil
    }
}

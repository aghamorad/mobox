import Foundation
import SwiftUI
import AppKit
import CryptoKit

struct FirmwareInfo: Codable, Equatable {
    var model: String = "Mi Box"
    var product: String = ""
    var android_release: String = "?"
    var sdk: String = "?"
    var build_id: String = ""
    var security_patch: String = ""
    var kernel: String = ""
    var arch_label: String = "unknown"
    var abis: [String] = []
    var free_storage_mb: Int?
    var free_ram_mb: Int?
    var hdmi_cec_enabled: Bool = false
    var hdmi_auto_device_off: Bool?
    var hdmi_auto_tv_off: Bool?
    var hdmi_one_touch_play: Bool?
    var wake_guard_running: Bool = false
    var sleep_timeout_ms: Int?
    var tv_wake_ready: Bool = false
    var media_volume: Int?
    var media_volume_max: Int = 15
    var audio_full_volume: Bool = false
    var hid_drivers: [String] = []
    var bonded_bluetooth: [String] = []
    var has_magicmouse_driver: Bool = false
    var matvt_active: Bool = false
    var aerialviews_active: Bool = false
    var plain_summary: String = ""
}

struct CatalogAppInfo: Codable, Identifiable, Equatable {
    var key: String
    var title: String
    var package: String
    var detail: String
    var version: String?
    var asset: String
    var download_url: String
    var installed: Bool
    var simple_default: Bool
    var can_launch: Bool
    var id: String { key }
}

struct BloatPackageInfo: Codable, Identifiable, Equatable {
    var package: String
    var title: String
    var category: String
    var detail: String
    var `default`: Bool
    var danger: Bool
    var disabled: Bool
    var id: String { package }
}

struct ProgressInfo: Codable, Equatable {
    var step: Int = 0
    var total: Int = 5
    var label: String = "Ready"
}

struct EngineStatus: Codable, Equatable {
    var version: String = "2.1.0"
    var commit: String = "local"
    var lan_ip: String = "127.0.0.1"
    var connected: Bool = false
    var serial: String?
    var busy: Bool = false
    var progress: ProgressInfo = ProgressInfo()
    var logs: [String] = []
    var firmware: FirmwareInfo?
    var apps: [CatalogAppInfo] = []
    var bloat: [BloatPackageInfo] = []
}

enum UpdateState: Equatable {
    case idle
    case checking
    case upToDate
    case available(version: String, summary: String, downloadURL: URL, assetName: String, checksumsURL: URL?)
    case updating
    case failed(String)
}

@MainActor
final class AppModel: ObservableObject {
    static let shared = AppModel()

    @Published var status = EngineStatus()
    @Published var uiMode: String = "simple" // "simple" (75) or "advanced" (35)
    @Published var notice: String?
    @Published var manualIP: String = "192.168.0.117"
    @Published var update: UpdateState = .idle
    @Published var serverPort: Int = 8765

    private var serverProcess: Process?
    private var pollTask: Task<Void, Never>?

    var appVersion: String {
        Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "2.3.0"
    }

    var buildCommit: String {
        let raw = Bundle.main.infoDictionary?["MoBoxBuildCommit"] as? String ?? "local"
        return String(raw.prefix(7))
    }

    var phoneWebURL: String {
        "http://\(status.lan_ip):\(serverPort)"
    }

    private var apiBase: String {
        "http://127.0.0.1:\(serverPort)"
    }

    private static func isPortOpen(_ port: UInt16) -> Bool {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }
        defer { close(fd) }
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = port.bigEndian
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        let res = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        return res == 0
    }

    func startBackendIfNeeded() {
        if serverProcess?.isRunning == true || Self.isPortOpen(UInt16(serverPort)) { return }
        let resURL = Bundle.main.resourceURL
        let bundledRoot = resURL?.appendingPathComponent("engine")
        let devRoot = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("C3PO/Tools/mibox-fixer")
        let engineRoot: URL
        if let bundledRoot, FileManager.default.fileExists(atPath: bundledRoot.appendingPathComponent("fixer/web.py").path) {
            engineRoot = bundledRoot
        } else {
            engineRoot = devRoot
        }

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        proc.currentDirectoryURL = engineRoot
        proc.arguments = ["-m", "fixer.web", "--port", "\(serverPort)"]
        var env = ProcessInfo.processInfo.environment
        let extraPath = "/opt/homebrew/bin:/usr/local/bin:/usr/sbin:/sbin:" + (env["PATH"] ?? "/usr/bin:/bin")
        env["PATH"] = extraPath
        env["MOBOX_BUILD_COMMIT"] = Bundle.main.infoDictionary?["MoBoxBuildCommit"] as? String ?? "local"
        proc.environment = env
        proc.standardOutput = Pipe()
        proc.standardError = Pipe()
        do {
            try proc.run()
            self.serverProcess = proc
        } catch {
            self.notice = "Could not start local MoBox engine: \(error.localizedDescription)"
        }
    }

    func stopBackend() {
        pollTask?.cancel()
        if let proc = serverProcess, proc.isRunning {
            proc.terminate()
        }
        serverProcess = nil
    }

    func refresh(forceScan: Bool = false) async {
        startBackendIfNeeded()
        let urlStr = "\(apiBase)/api/status" + (forceScan ? "?scan=1" : "")
        guard let url = URL(string: urlStr) else { return }
        for attempt in 0..<4 {
            do {
                let (data, _) = try await URLSession.shared.data(from: url)
                let decoded = try JSONDecoder().decode(EngineStatus.self, from: data)
                self.status = decoded
                if let s = decoded.serial, let ip = s.split(separator: ":").first {
                    self.manualIP = String(ip)
                }
                return
            } catch {
                if attempt < 3 {
                    try? await Task.sleep(nanoseconds: 450_000_000)
                }
            }
        }
    }

    func connectManual() async {
        let host = manualIP.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !host.isEmpty, let url = URL(string: "\(apiBase)/api/connect") else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["host": host])
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            if let json = try JSONSerialization.jsonObject(with: data) as? [String: Any] {
                if (json["ok"] as? Bool) == true {
                    self.notice = "Connected to \(host)"
                    await refresh(forceScan: false)
                } else {
                    self.notice = (json["error"] as? String) ?? "Could not connect to \(host)"
                }
            }
        } catch {
            self.notice = "Connection failed: \(error.localizedDescription)"
        }
    }

    func runSimpleSetup() async {
        guard let url = URL(string: "\(apiBase)/api/simple-setup") else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        _ = try? await URLSession.shared.data(for: req)
        self.notice = "Running MoBox All-in-One Setup…"
        startProgressPolling()
    }

    func sendPointerUDP(_ cmd: String) {
        let host = (status.serial?.split(separator: ":").first.map(String.init)) ?? manualIP
        guard !host.isEmpty else { return }
        DispatchQueue.global(qos: .userInteractive).async {
            let fd = socket(AF_INET, SOCK_DGRAM, 0)
            guard fd >= 0 else { return }
            defer { close(fd) }
            var addr = sockaddr_in()
            addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
            addr.sin_family = sa_family_t(AF_INET)
            addr.sin_port = UInt16(8766).bigEndian
            addr.sin_addr.s_addr = inet_addr(host)
            let bytes = Array(cmd.utf8)
            _ = bytes.withUnsafeBytes { rawBuf in
                withUnsafePointer(to: &addr) {
                    $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                        sendto(fd, rawBuf.baseAddress, bytes.count, 0, sa, socklen_t(MemoryLayout<sockaddr_in>.size))
                    }
                }
            }
        }
    }

    func performAction(_ kind: String, extra: [String: Any] = [:]) async {
        guard let url = URL(string: "\(apiBase)/api/action") else { return }
        var body: [String: Any] = ["kind": kind]
        for (k, v) in extra { body[k] = v }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            if let json = try JSONSerialization.jsonObject(with: data) as? [String: Any] {
                if let msg = json["message"] as? String {
                    self.notice = msg
                } else if let err = json["error"] as? String {
                    self.notice = err
                }
            }
            if kind == "install_app" || kind == "debloat_safe" {
                startProgressPolling()
            } else {
                await refresh(forceScan: false)
            }
        } catch {
            self.notice = "Action failed: \(error.localizedDescription)"
        }
    }

    private func startProgressPolling() {
        pollTask?.cancel()
        pollTask = Task {
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 1_000_000_000)
                guard let url = URL(string: "\(apiBase)/api/progress"),
                      let (data, _) = try? await URLSession.shared.data(from: url),
                      let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                    break
                }
                let busy = (json["busy"] as? Bool) ?? false
                let step = (json["step"] as? Int) ?? 0
                let total = (json["total"] as? Int) ?? 5
                let label = (json["label"] as? String) ?? ""
                let logs = (json["logs"] as? [String]) ?? []
                self.status.busy = busy
                self.status.progress = ProgressInfo(step: step, total: total, label: label)
                self.status.logs = logs
                if !busy {
                    await refresh(forceScan: false)
                    break
                }
            }
        }
    }

    private static func isNewerVersion(_ remote: String, than local: String) -> Bool {
        func parts(_ s: String) -> [Int] {
            s.trimmingCharacters(in: .whitespacesAndNewlines)
                .trimmingCharacters(in: CharacterSet(charactersIn: "vV"))
                .split(separator: ".")
                .map { Int($0.prefix(while: \.isNumber)) ?? 0 }
        }
        let a = parts(remote)
        let b = parts(local)
        for i in 0..<max(a.count, b.count) {
            let av = i < a.count ? a[i] : 0
            let bv = i < b.count ? b[i] : 0
            if av != bv { return av > bv }
        }
        return false
    }

    private static func parseExpectedSha256(_ text: String, assetName: String) -> String? {
        for raw in text.replacingOccurrences(of: "\r\n", with: "\n").split(separator: "\n") {
            let parts = raw.split(whereSeparator: { $0 == " " || $0 == "\t" })
            guard parts.count >= 2 else { continue }
            let hash = String(parts[0]).lowercased()
            let file = String(parts.last!).trimmingCharacters(in: CharacterSet(charactersIn: "*"))
            let base = URL(fileURLWithPath: file).lastPathComponent
            if (file.caseInsensitiveCompare(assetName) == .orderedSame || base.caseInsensitiveCompare(assetName) == .orderedSame),
               hash.count == 64 {
                return hash
            }
        }
        return nil
    }

    private static func sha256Hex(of url: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hasher = SHA256()
        while autoreleasepool(invoking: {
            let chunk = handle.readData(ofLength: 1024 * 1024)
            if chunk.isEmpty { return false }
            hasher.update(data: chunk)
            return true
        }) {}
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    private static func shellQuote(_ path: String) -> String {
        "'" + path.replacingOccurrences(of: "'", with: "'\\''") + "'"
    }

    func checkForUpdate() async {
        if case .checking = update { return }
        if case .updating = update { return }
        update = .checking
        guard let url = URL(string: "https://api.github.com/repos/aghamorad/mobox/releases/latest") else {
            update = .failed("Bad URL")
            return
        }
        var req = URLRequest(url: url, timeoutInterval: 10)
        req.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        req.setValue("MoBox-Mac/\(appVersion)", forHTTPHeaderField: "User-Agent")
        req.cachePolicy = .reloadIgnoringLocalCacheData
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            if let http = resp as? HTTPURLResponse, http.statusCode == 200,
               let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
               let rawTag = json["tag_name"] as? String {
                let latest = rawTag.trimmingCharacters(in: .whitespacesAndNewlines)
                    .trimmingCharacters(in: CharacterSet(charactersIn: "vV"))
                let name = (json["name"] as? String) ?? "MoBox v\(latest)"
                var macAsset: (String, URL)?
                var checksumsURL: URL?
                if let assets = json["assets"] as? [[String: Any]] {
                    for a in assets {
                        let fname = (a["name"] as? String) ?? ""
                        guard let dl = (a["browser_download_url"] as? String).flatMap(URL.init(string:)) else { continue }
                        if fname.caseInsensitiveCompare("SHA256SUMS.txt") == .orderedSame {
                            checksumsURL = dl
                        } else if fname.lowercased().hasSuffix(".zip") && fname.lowercased().contains("mac") {
                            macAsset = (fname, dl)
                        }
                    }
                }
                if !latest.isEmpty && Self.isNewerVersion(latest, than: appVersion), let macAsset {
                    update = .available(
                        version: latest,
                        summary: name,
                        downloadURL: macAsset.1,
                        assetName: macAsset.0,
                        checksumsURL: checksumsURL
                    )
                    return
                }
                update = .upToDate
                return
            }
            if let fallback = await checkUpdateViaRedirect() {
                update = fallback
                return
            }
            update = .upToDate
        } catch {
            if let fallback = await checkUpdateViaRedirect() {
                update = fallback
                return
            }
            update = .failed("Offline")
        }
    }

    private func checkUpdateViaRedirect() async -> UpdateState? {
        guard let latestPage = URL(string: "https://github.com/aghamorad/mobox/releases/latest") else { return nil }
        var headReq = URLRequest(url: latestPage, timeoutInterval: 10)
        headReq.httpMethod = "HEAD"
        headReq.setValue("MoBox-Mac/\(appVersion)", forHTTPHeaderField: "User-Agent")
        guard let (_, resp) = try? await URLSession.shared.data(for: headReq),
              let http = resp as? HTTPURLResponse, (200...399).contains(http.statusCode),
              let finalURL = http.url else { return nil }
        let comps = finalURL.pathComponents
        guard let idx = comps.firstIndex(of: "tag"), idx + 1 < comps.count else { return nil }
        let rawTag = comps[idx + 1]
        let latest = rawTag.trimmingCharacters(in: CharacterSet(charactersIn: "vV"))
        guard !latest.isEmpty else { return nil }
        guard Self.isNewerVersion(latest, than: appVersion) else { return .upToDate }
        guard let sumsURL = URL(string: "https://github.com/aghamorad/mobox/releases/download/\(rawTag)/SHA256SUMS.txt"),
              let (sumsData, sumsResp) = try? await URLSession.shared.data(from: sumsURL),
              let sHttp = sumsResp as? HTTPURLResponse, (200..<300).contains(sHttp.statusCode),
              let sumsText = String(data: sumsData, encoding: .utf8) else { return nil }
        for raw in sumsText.replacingOccurrences(of: "\r\n", with: "\n").split(separator: "\n") {
            let parts = raw.split(whereSeparator: { $0 == " " || $0 == "\t" })
            guard parts.count >= 2 else { continue }
            let fname = String(parts.last!).trimmingCharacters(in: CharacterSet(charactersIn: "*"))
            let low = fname.lowercased()
            if low.hasSuffix(".zip") && low.contains("mac"),
               let dl = URL(string: "https://github.com/aghamorad/mobox/releases/download/\(rawTag)/\(fname)") {
                return .available(version: latest, summary: "MoBox v\(latest)", downloadURL: dl, assetName: fname, checksumsURL: sumsURL)
            }
        }
        return nil
    }

    func installUpdate() async {
        guard case .available(let version, _, let downloadURL, let assetName, let checksumsURL) = update else { return }
        let targetApp = Bundle.main.bundleURL.path.hasSuffix(".app")
            ? Bundle.main.bundleURL.standardizedFileURL
            : URL(fileURLWithPath: "/Applications/MoBox.app")
        let parentDir = targetApp.deletingLastPathComponent()
        guard FileManager.default.isWritableFile(atPath: parentDir.path) else {
            update = .failed("Move MoBox.app into Applications first to update automatically.")
            return
        }

        update = .updating
        notice = "Downloading MoBox v\(version)…"
        let stageDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("MoBox-Update-\(UUID().uuidString)", isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: stageDir, withIntermediateDirectories: true)
            let zipURL = stageDir.appendingPathComponent(assetName)
            let extractDir = stageDir.appendingPathComponent("extracted", isDirectory: true)
            try FileManager.default.createDirectory(at: extractDir, withIntermediateDirectories: true)

            var dlReq = URLRequest(url: downloadURL, timeoutInterval: 180)
            dlReq.setValue("MoBox-Mac/\(appVersion)", forHTTPHeaderField: "User-Agent")
            let (tmpZip, dlResp) = try await URLSession.shared.download(for: dlReq)
            guard let http = dlResp as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
                update = .failed("Could not download the update right now.")
                return
            }
            try FileManager.default.moveItem(at: tmpZip, to: zipURL)

            if let checksumsURL {
                notice = "Verifying download integrity (SHA-256)…"
                guard let (sumData, sumResp) = try? await URLSession.shared.data(from: checksumsURL),
                      let sumHTTP = sumResp as? HTTPURLResponse, (200..<300).contains(sumHTTP.statusCode),
                      let sumText = String(data: sumData, encoding: .utf8),
                      let expected = Self.parseExpectedSha256(sumText, assetName: assetName) else {
                    try? FileManager.default.removeItem(at: stageDir)
                    update = .failed("Could not verify SHA-256 checksum; update aborted safely.")
                    return
                }
                let actual = try Self.sha256Hex(of: zipURL)
                guard actual.lowercased() == expected.lowercased() else {
                    try? FileManager.default.removeItem(at: stageDir)
                    update = .failed("Update failed SHA-256 verification and was discarded.")
                    return
                }
            }

            notice = "Unpacking MoBox v\(version)…"
            let unzip = Process()
            unzip.executableURL = URL(fileURLWithPath: "/usr/bin/ditto")
            unzip.arguments = ["-x", "-k", zipURL.path, extractDir.path]
            try unzip.run()
            unzip.waitUntilExit()

            let extracted = (try? FileManager.default.contentsOfDirectory(at: extractDir, includingPropertiesForKeys: nil)) ?? []
            guard unzip.terminationStatus == 0,
                  let newApp = extracted.first(where: { $0.pathExtension == "app" }),
                  FileManager.default.isExecutableFile(atPath: newApp.appendingPathComponent("Contents/MacOS/MoBox").path) else {
                update = .failed("Downloaded archive did not contain a valid MoBox.app.")
                return
            }

            let xattr = Process()
            xattr.executableURL = URL(fileURLWithPath: "/usr/bin/xattr")
            xattr.arguments = ["-dr", "com.apple.quarantine", newApp.path]
            try? xattr.run()
            xattr.waitUntilExit()

            let pid = ProcessInfo.processInfo.processIdentifier
            let backupApp = parentDir.appendingPathComponent(".MoBox-backup-\(UUID().uuidString).app")
            let scriptURL = stageDir.appendingPathComponent("apply-update.sh")
            let script = """
            #!/bin/sh
            PID=\(pid)
            TARGET=\(Self.shellQuote(targetApp.path))
            BACKUP=\(Self.shellQuote(backupApp.path))
            NEWAPP=\(Self.shellQuote(newApp.path))
            STAGE=\(Self.shellQuote(stageDir.path))
            i=0
            while kill -0 "$PID" 2>/dev/null && [ $i -lt 30 ]; do
              sleep 0.3
              i=$((i+1))
            done
            if [ -e "$TARGET" ]; then
              mv "$TARGET" "$BACKUP" || exit 1
            fi
            if mv "$NEWAPP" "$TARGET"; then
              if [ -e "$BACKUP" ]; then
                mv "$BACKUP" "$HOME/.Trash/MoBox-replaced-$(date +%s).app" 2>/dev/null || true
              fi
              open "$TARGET"
            else
              if [ -e "$BACKUP" ]; then mv "$BACKUP" "$TARGET"; fi
            fi
            rm -rf "$STAGE"
            """
            try script.write(to: scriptURL, atomically: true, encoding: .utf8)
            try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: scriptURL.path)

            notice = "Installing MoBox v\(version) and reopening…"
            stopBackend()
            let launcher = Process()
            launcher.executableURL = URL(fileURLWithPath: "/bin/sh")
            launcher.arguments = [scriptURL.path]
            launcher.standardInput = FileHandle.nullDevice
            launcher.standardOutput = FileHandle.nullDevice
            launcher.standardError = FileHandle.nullDevice
            try launcher.run()

            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
                NSApp.terminate(nil)
            }
        } catch {
            try? FileManager.default.removeItem(at: stageDir)
            update = .failed("Update failed: \(error.localizedDescription)")
        }
    }
}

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
    @Published var manualIP: String = ""
    @Published var update: UpdateState = .idle
    @Published private(set) var phoneWebURL: String? = nil
    @Published private(set) var switchingSharing = false
    private var engine: OwnedEngine?
    private var starting: Task<OwnedEngine, Error>?
    private var generation = 0
    private var pollTask: Task<Void, Never>?
    private var statusFlight: (id: UUID, scan: Bool, task: Task<EngineStatus, Error>)?
    private var progressVisible = true
    private var changing = false
    private var actionsInFlight = 0
    private let releaseSession: URLSession
    private let localSession: URLSession
    private let testing: Bool
    init(testSession: URLSession? = nil) {
        testing = testSession != nil
        releaseSession = testSession ?? .shared
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil; config.httpCookieStorage = nil; config.urlCredentialStorage = nil
        config.timeoutIntervalForRequest = 20; config.timeoutIntervalForResource = 60
        config.connectionProxyDictionary = [:]
        localSession = testSession ?? URLSession(configuration: config, delegate: NoLocalRedirect(), delegateQueue: nil)
    }

    let appVersion = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "2.3.2"

    var buildCommit: String {
        let raw = Bundle.main.infoDictionary?["MoBoxBuildCommit"] as? String ?? "local"
        return String(raw.prefix(7))
    }

    private func ready(share: Bool = false) async throws -> OwnedEngine {
        if let engine, engine.process.isRunning { return engine }
        let epoch = generation
        let task: Task<OwnedEngine, Error>
        if let starting { task = starting }
        else {
            guard let root = Bundle.main.resourceURL?.appendingPathComponent("engine", isDirectory: true) else {
                throw EngineFailure("The app is missing its bundled engine.")
            }
            task = Task.detached { try OwnedEngine.launch(root:root, share:share) }
            starting = task
        }
        do {
            let child = try await task.value
            guard epoch == generation else { child.stop(); throw CancellationError() }
            starting = nil; engine = child
            guard child.process.isRunning else { throw EngineFailure("The MoBox engine stopped.") }
            return child
        } catch { if epoch == generation { starting = nil }; throw error }
    }

    private func engineData(_ path: String, post: [String:Any]? = nil) async throws -> Data {
        let epoch = generation
        let port: Int, token: String
        if testing { port = 1; token = "fixture" } else {
            let child = try await ready(); port = child.port; token = child.token
        }
        try Task.checkCancellation()
        var req = URLRequest(url:URL(string:"http://127.0.0.1:\(port)/api/\(path)")!)
        req.setValue("Bearer " + token, forHTTPHeaderField:"Authorization")
        if let post {
            req.httpMethod = "POST"
            req.setValue("application/json",forHTTPHeaderField:"Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject:post)
        }
        let (data, response) = try await localSession.data(for:req)
        try Task.checkCancellation()
        guard epoch == generation else { throw CancellationError() }
        try checkEngineHTTP(response)
        return data
    }

    func setSharing(_ on: Bool) async {
        guard !status.busy, !switchingSharing, !changing, actionsInFlight == 0 else {
            notice = "Wait for the current operation before changing phone sharing."; return
        }
        switchingSharing = true
        defer { switchingSharing = false }
        let oldSerial = status.serial
        do {
            try await quiesceBeforeRestart()
            stopBackend()
            if !on { notice = "Phone sharing stopped. Previous links no longer work." }
            let child = try await ready(share: on)
            await refresh()
            if on {
                var ip = in_addr()
                guard child.shared, inet_pton(AF_INET,status.lan_ip,&ip) == 1, !status.lan_ip.hasPrefix("127."), status.lan_ip != "0.0.0.0" else {
                    stopBackend(); throw EngineFailure("No reachable Wi-Fi address. Phone sharing stayed off.")
                }
                phoneWebURL = "http://\(status.lan_ip):\(child.port)/#token=\(child.token)"
            }
            if oldSerial != nil && status.serial == nil { notice = "Engine restarted. Reconnect to your TV when ready." }
        } catch { notice = error.localizedDescription }
    }

    var hasEngine: Bool { engine?.process.isRunning == true || starting != nil }

    func quiesceBeforeRestart() async throws {
        // A displayed idle snapshot does not prove a separate paired client is idle.
        guard testing || hasEngine else { return }
        do { try Self.accept(await engineData("quiesce",post:[:])) }
        catch { throw EngineFailure("MoBox could not pause all TV operations. Wait for any phone or Mac task to finish and try again.") }
    }

    func stopBackend() {
        generation += 1
        statusFlight?.task.cancel(); statusFlight = nil
        pollTask?.cancel(); pollTask = nil
        engine?.stop(); engine = nil; starting = nil; phoneWebURL = nil
        if status != EngineStatus() { status = EngineStatus() }
    }

    func setProgressVisible(_ visible: Bool) {
        progressVisible = visible
        if !visible { pollTask?.cancel(); pollTask = nil }
        else { Task { await refresh(); if status.busy { startProgressPolling() } } }
    }

    func refresh(forceScan: Bool = false) async {
        if let flight = statusFlight {
            _ = try? await flight.task.value
            // A user scan must not be swallowed by a passive refresh.
            if forceScan && !flight.scan && !Task.isCancelled {
                if statusFlight?.id == flight.id { statusFlight = nil }
                await refresh(forceScan:true)
            }
            return
        }
        let id = UUID(), epoch = generation
        let task = Task { () throws -> EngineStatus in
            let data = try await engineData(forceScan ? "scan" : "status", post: forceScan ? [:] : nil)
            if forceScan { try Self.accept(data) }
            return try await Task.detached { try JSONDecoder().decode(EngineStatus.self,from:data) }.value
        }
        statusFlight = (id,forceScan,task)
        defer { if statusFlight?.id == id { statusFlight = nil } }
        do {
            let next = try await task.value
            guard epoch == generation, statusFlight?.id == id else { return }
            let targetChanged = next.serial != status.serial
            if next != status { status = next }
            if targetChanged, let serial = next.serial, let ip = serial.split(separator:":").first, manualIP != String(ip) { manualIP = String(ip) }
        } catch {
            if epoch == generation && statusFlight?.id == id && !(error is CancellationError) {
                // A stale connected state must not leave the old target enabled.
                if status != EngineStatus() { status = EngineStatus() }
                notice = "Status unavailable: " + error.localizedDescription
            }
        }
    }

    private func refreshAfterChange() async {
        // A passive read started before the mutation cannot confirm its outcome.
        statusFlight?.task.cancel(); statusFlight = nil
        await refresh()
    }

    @discardableResult private static func accept(_ data: Data) throws -> ActionReply {
        let reply = try JSONDecoder().decode(ActionReply.self,from:data)
        guard reply.ok else { throw EngineFailure(reply.error ?? "The TV did not confirm the action.") }
        return reply
    }

    func connectManual() async {
        let host = manualIP.trimmingCharacters(in:.whitespacesAndNewlines)
        guard !host.isEmpty else { notice = "Enter the TV’s Wi-Fi address first."; return }
        guard !changing, !switchingSharing else { return }
        changing = true; defer { changing = false }
        do {
            try Self.accept(await engineData("connect",post:["host":host]))
            await refreshAfterChange()
            if status.connected { notice = "Connected to \(host)" }
        } catch { notice = error.localizedDescription }
    }

    func runSimpleSetup() async {
        guard !changing, !switchingSharing else { return }
        guard let serial = status.serial, status.connected else { notice = "Connect to your TV first."; return }
        changing = true; defer { changing = false }
        do {
            try Self.accept(await engineData("simple-setup",post:["serial":serial]))
            notice = "Running MoBox All-in-One Setup…"
            await refreshAfterChange()
            if status.busy { startProgressPolling() }
        } catch { notice = error.localizedDescription }
    }

    func sendPointerUDP(_ cmd: String) {
        guard status.connected, let host = status.serial?.split(separator: ":").first.map(String.init) else { return }
        var ip = in_addr(); guard inet_pton(AF_INET,host,&ip) == 1 else { return }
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
        guard let serial = status.serial, status.connected else { notice = "Connect to your TV first."; return }
        guard !switchingSharing else { return }
        actionsInFlight += 1; defer { actionsInFlight -= 1 }
        var body = extra
        body["kind"] = kind; body["serial"] = serial
        do {
            let r = try Self.accept(await engineData("action",post:body))
            guard status.serial == serial else { return }
            if let msg = r.message { notice = msg }
            if kind == "install_app" || kind == "debloat_safe" { await refreshAfterChange(); if status.busy { startProgressPolling() } }
            else if kind != "key" && kind != "text" { await refreshAfterChange() }
        } catch { if !(error is CancellationError) { notice = error.localizedDescription } }
    }

    private func startProgressPolling() {
        guard progressVisible, pollTask == nil else { return }
        let epoch = generation
        pollTask = Task {
            defer { if epoch == generation && !Task.isCancelled { pollTask = nil } }
            do {
                while true {
                    try await Task.sleep(nanoseconds:1_000_000_000)
                    let data = try await engineData("progress")
                    let v = try JSONDecoder().decode(ProgressReply.self,from:data)
                    var next = status; next.busy = v.busy; next.progress = ProgressInfo(step:v.step,total:v.total,label:v.label); next.logs = v.logs
                    if status != next { status = next }
                    if !v.busy { await refresh(); break }
                }
            } catch { if !Task.isCancelled && epoch == generation { notice = "Progress unavailable: " + error.localizedDescription } }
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

    nonisolated static func parseExpectedSha256(_ text:String, assetName:String) -> String? {
        var result: String?
        for line in text.split(whereSeparator:\.isNewline) {
            let fields = line.split(whereSeparator:\.isWhitespace)
            guard fields.count == 2 else { continue }
            let name = fields[1].first == "*" ? fields[1].dropFirst() : fields[1][...]
            guard name == assetName else { continue }
            let bytes = fields[0].lowercased()
            guard result == nil, bytes.utf8.count == 64,
                  bytes.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { return nil }
            result = bytes
        }
        return result
    }

    nonisolated static func releaseURLs(_ tag:String) -> (String, URL, URL)? {
        let version = tag.hasPrefix("v") ? String(tag.dropFirst()) : tag
        let parts = version.split(separator:".",omittingEmptySubsequences:false)
        guard (2...4).contains(parts.count),
              parts.allSatisfy({ !$0.isEmpty && $0.utf8.count <= 8 && $0.utf8.allSatisfy({ (48...57).contains($0) }) }) else { return nil }
        let base = URL(string:"https://github.com/aghamorad/mobox/releases/download/\(tag)/")!
        return (version,base.appendingPathComponent("MoBox-Mac-universal.zip"),base.appendingPathComponent("SHA256SUMS.txt"))
    }

    nonisolated private static func sha256Hex(of url: URL) throws -> String {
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
            let (data, resp) = try await releaseSession.data(for: req)
            if let http = resp as? HTTPURLResponse, http.statusCode == 200,
               let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
               let rawTag = json["tag_name"] as? String {
                guard let (version,zip,sums) = Self.releaseURLs(rawTag), json["draft"] as? Bool != true,
                      json["prerelease"] as? Bool != true else { update = .failed("Could not verify a stable release."); return }
                guard Self.isNewerVersion(version,than:appVersion) else { update = .upToDate; return }
                let assets = json["assets"] as? [[String:Any]] ?? []
                for item in [zip,sums] {
                    guard assets.filter({ $0["name"] as? String == item.lastPathComponent && $0["browser_download_url"] as? String == item.absoluteString }).count == 1 else {
                        update = .failed("Release is missing the exact Mac archive or checksum."); return
                    }
                }
                update = .available(version:version,summary:json["name"] as? String ?? "MoBox v\(version)",downloadURL:zip,
                                    assetName:zip.lastPathComponent,checksumsURL:sums)
                return
            }
            if let fallback = await checkUpdateViaRedirect() {
                update = fallback
                return
            }
            update = .failed("Could not verify the latest release.")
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
        guard let (_, resp) = try? await releaseSession.data(for: headReq),
              let http = resp as? HTTPURLResponse, (200...399).contains(http.statusCode),
              let finalURL = http.url else { return nil }
        let tag = finalURL.lastPathComponent
        guard let (version,zip,sums) = Self.releaseURLs(tag),
              finalURL.absoluteString == "https://github.com/aghamorad/mobox/releases/tag/\(tag)" else { return nil }
        guard Self.isNewerVersion(version,than:appVersion) else { return .upToDate }
        guard let (bytes,response) = try? await releaseSession.data(from:sums),
              let http = response as? HTTPURLResponse, http.statusCode == 200,
              let text = String(data:bytes,encoding:.utf8), Self.parseExpectedSha256(text,assetName:zip.lastPathComponent) != nil else { return nil }
        return .available(version:version,summary:"MoBox v\(version)",downloadURL:zip,assetName:zip.lastPathComponent,checksumsURL:sums)
    }

    func installUpdate() async {
        guard case .available(let version, _, let downloadURL, let assetName, let checksumsURL) = update else { return }
        guard let sums = checksumsURL, assetName == "MoBox-Mac-universal.zip",
              let helper = Bundle.main.url(forResource:"update_helper",withExtension:"py"),
              Bundle.main.bundleURL.lastPathComponent == "MoBox.app" else {
            update = .failed("Missing verification data or original application bundle."); return
        }
        let target = Bundle.main.bundleURL.resolvingSymlinksInPath()
        let stage = target.deletingLastPathComponent().appendingPathComponent(".MoBox-update-" + UUID().uuidString)
        update = .updating; notice = "Downloading and verifying MoBox v\(version)…"
        var prepared = false
        do {
            let (manifest,r) = try await releaseSession.data(from:sums)
            guard (r as? HTTPURLResponse)?.statusCode == 200, let text = String(data:manifest,encoding:.utf8),
                  let expected = Self.parseExpectedSha256(text,assetName:assetName) else { throw EngineFailure("Missing or ambiguous checksum.") }
            let (zip,response) = try await releaseSession.download(from:downloadURL)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw EngineFailure("Download failed.") }
            defer { try? FileManager.default.removeItem(at:zip) }
            try await Task.detached {
                guard try Self.sha256Hex(of:zip) == expected else { throw EngineFailure("Checksum mismatch.") }
                // Place the private candidate alongside the app for an atomic, same-volume swap.
                try FileManager.default.createDirectory(at:stage,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
                do {
                    let p = Process()
                    p.executableURL = URL(fileURLWithPath:"/usr/bin/python3")
                    p.arguments = ["-I",helper.path,"prepare",zip.path,target.path,stage.path,version]
                    p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
                    try p.run(); p.waitUntilExit()
                    guard p.terminationStatus == 0 else { throw EngineFailure("Update did not pass archive, app identity or signature checks.") }
                } catch { try? FileManager.default.removeItem(at:stage); throw error }
            }.value
            prepared = true
            try await quiesceBeforeRestart()
            stopBackend()
            let handoff = Process()
            handoff.executableURL = URL(fileURLWithPath:"/usr/bin/python3")
            handoff.arguments = ["-I",helper.path,"apply",target.path,stage.path,String(ProcessInfo.processInfo.processIdentifier)]
            handoff.standardOutput = FileHandle.nullDevice; handoff.standardError = FileHandle.nullDevice
            try handoff.run()
            NSApp.terminate(nil)
        } catch {
            if prepared { try? FileManager.default.removeItem(at:stage) }
            update = .failed(error.localizedDescription)
        }
    }
}

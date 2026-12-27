import Foundation
import Darwin

struct EngineFailure: LocalizedError {
    var errorDescription: String?
    init(_ reason: String) { errorDescription = reason }
}

final class NoLocalRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

// Read only our child's first stdout line. Never adopt an existing local listener.
final class OwnedEngine {
    let process: Process
    let token: String
    let port: Int
    let shared: Bool
    private let output: Pipe
    private init(_ process: Process, _ output: Pipe, _ token: String, _ port: Int, _ shared: Bool) {
        self.process = process; self.output = output; self.token = token; self.port = port; self.shared = shared
    }
    static func launch(root: URL, share: Bool, command: URL = URL(fileURLWithPath:"/usr/bin/python3"),
                       arguments: [String]? = nil, timeout: Double = 8) throws -> OwnedEngine {
        let p = Process(), pipe = Pipe(), token = UUID().uuidString + UUID().uuidString
        p.executableURL = command
        p.arguments = arguments ?? (["-B", "-m", "fixer.web", "--port", "0"] + (share ? ["--share"] : []))
        p.currentDirectoryURL = root
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/sbin:/sbin:" + (env["PATH"] ?? "/usr/bin:/bin")
        env["MOBOX_BUILD_COMMIT"] = Bundle.main.infoDictionary?["MoBoxBuildCommit"] as? String ?? "local"
        env["MOBOX_SESSION_TOKEN"] = token
        // Don't load an unreviewed alternate engine through a caller's Python search path.
        env.removeValue(forKey: "PYTHONPATH"); env.removeValue(forKey: "PYTHONHOME"); env["PYTHONNOUSERSITE"] = "1"
        p.environment = env; p.standardInput = FileHandle.nullDevice; p.standardOutput = pipe; p.standardError = FileHandle.nullDevice
        try p.run()
        let deadline = ProcessInfo.processInfo.systemUptime + timeout
        var line = [UInt8]()
        while line.count < 64 {
            let left = deadline - ProcessInfo.processInfo.systemUptime
            guard left > 0 else { break }
            var event = pollfd(fd: pipe.fileHandleForReading.fileDescriptor, events: Int16(POLLIN), revents: 0)
            let n = poll(&event, 1, Int32(ceil(left * 1000)))
            if n < 0 && errno == EINTR { continue }
            guard n > 0 else { break }
            var c: UInt8 = 0
            guard read(event.fd, &c, 1) == 1 else { break }
            if c == 10 {
                let prefix = "MOBOX_READY "
                let ready = String(decoding: line, as: UTF8.self)
                if ready.hasPrefix(prefix), let port = UInt16(ready.dropFirst(prefix.count)), port > 0, p.isRunning {
                    pipe.fileHandleForReading.readabilityHandler = { fh in
                        if fh.availableData.isEmpty { fh.readabilityHandler = nil }
                    }
                    return OwnedEngine(p, pipe, token, Int(port), share)
                }
                break
            }
            line.append(c)
        }
        if p.isRunning { p.terminate() }
        throw EngineFailure("The bundled MoBox engine did not report a ready port. No device was contacted.")
    }
    func stop() { if process.isRunning { process.terminate() } }
}

struct ActionReply: Decodable { let ok: Bool; let error: String?; let message: String? }
struct ProgressReply: Decodable { let busy: Bool; let step: Int; let total: Int; let label: String; let logs: [String] }

func checkEngineHTTP(_ response: URLResponse) throws {
    guard let r = response as? HTTPURLResponse, (200..<300).contains(r.statusCode) else {
        throw EngineFailure("The MoBox engine rejected the request.")
    }
}

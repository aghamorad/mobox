import AppKit
import Combine

// Ephemeral in-process HTTP fixture. Never opens a socket or starts the engine.
final class Stub: URLProtocol {
    static var reply: (String) -> (Int, Data) = { _ in (500, Data()) }
    static let lock = NSLock()
    static var counts = [String:Int]()
    static func count(_ path: String) -> Int { lock.lock(); defer {lock.unlock()}; return counts[path] ?? 0 }
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let path = request.url!.path
        Self.lock.lock(); Self.counts[path, default: 0] += 1; Self.lock.unlock()
        let (code, data) = Self.reply(path)
        client!.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: nil)!, cacheStoragePolicy: .notAllowed)
        client!.urlProtocol(self, didLoad: data)
        client!.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}
func mock(_ code: Int, _ json: String) -> (Int, Data) { (code, Data(json.utf8)) }

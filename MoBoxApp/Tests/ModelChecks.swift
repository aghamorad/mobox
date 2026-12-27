import Foundation
import Combine
@main enum ModelChecks {
    @MainActor static func main() async throws {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [Stub.self]
        let model = AppModel(testSession: URLSession(configuration: config))
        var fail = 0, pass = 0
        func check(_ ok: Bool, _ why: String) { print(ok ? "PASS" : "FAIL",why); if !ok { fail += 1 } else { pass += 1 } }
        var connected = EngineStatus(); connected.serial = "192.0.2.1:5555"; connected.connected = true
        let status = try JSONEncoder().encode(connected); model.status = connected; model.manualIP = "192.0.2.1"
        let negative = "{\"ok\":false,\"error\":\"No TV\"}"
        Stub.reply = { $0 == "/api/status" ? (200, status) : mock(200, negative) }
        await model.runSimpleSetup()
        check(model.notice == "No TV", "setup rejection shown, not running")
        try await Task.sleep(nanoseconds:1_100_000_000)
        check(Stub.count("/api/progress") == 0, "no polling rejected setup")
        let initialStatus = Stub.count("/api/status")
        Stub.reply = { $0 == "/api/status" ? (200, status) : mock(200, "{\"ok\":false,\"message\":\"Opened!\"}") }
        await model.performAction("bluetooth")
        check(model.notice != "Opened!", "negative acknowledgment cannot present success message")
        check(Stub.count("/api/status") == initialStatus, "no status lookup on unsuccessful operation")
        Stub.reply = { _ in mock(503,"{\"ok\":true,\"message\":\"Done!\"}") }
        await model.runSimpleSetup()
        check(!(model.notice ?? "").contains("Running"), "HTTP failure rejects misleading success JSON")
        model.stopBackend(); model.status = connected
        Stub.reply = { $0 == "/api/status" ? (200, status) : mock(200,"{\"ok\":true}") }
        var events = 0
        let observation = model.$status.dropFirst().sink { _ in events += 1 }
        let before = Stub.count("/api/status"), keyBefore = Stub.count("/api/action")
        let clock = ContinuousClock(), start = clock.now
        for _ in 0..<120 { await model.performAction("key", extra:["key":"UP"]) }
        print("METRIC 120 key acknowledgments",start.duration(to:clock.now),"full status requests",Stub.count("/api/status") - before,"status publishes",events)
        check(Stub.count("/api/action") - keyBefore == 120,"all 120 inputs acknowledged")
        check(Stub.count("/api/status") == before,"no full refresh for navigation keys")
        events = 0
        for _ in 0..<10 { await model.refresh() }
        check(events == 0,"identical snapshots do not invalidate view")
        withExtendedLifetime(observation) {}
        Stub.reply = { _ in mock(200,"{}") }
        await model.connectManual()
        check(model.notice != nil && !(model.notice ?? "").contains("Running"), "malformed connection response cannot claim success")
        print("Checks:",pass,"pass,",fail,"fail"); exit(fail == 0 ? 0 : 1)
    }
}

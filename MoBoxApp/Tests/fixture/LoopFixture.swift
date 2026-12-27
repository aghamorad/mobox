import Foundation
@main enum Verify {
    @MainActor static func main() async throws {
        let model=AppModel()
        defer { model.stopBackend() }
        precondition(Bundle.main.resourceURL!.path.contains("LoopFixture.app/Contents/Resources"))
        await model.refresh()
        precondition(model.status.connected && model.status.commit=="fixture" && model.phoneWebURL==nil)
        print("PASS owned child returned new passive status (real socket; fake TV only)")
        await model.performAction("key",extra:["key":"OK"])
        precondition(model.notice=="Fake TV confirmed")
        print("PASS serial-bound JSON action was accepted by owned authenticated fixture")
        try await model.quiesceBeforeRestart()
        print("PASS owned child accepted explicit quiesce")
        model.stopBackend()
        let root=Bundle.main.resourceURL!.appendingPathComponent("engine/requests-fixture-owner.pid")
        let pid=Int32(try String(contentsOf:root))!
        for _ in 0..<20 {
            if kill(pid,0) != 0 && errno == ESRCH { print("PASS fixture child stopped on close"); return }
            try await Task.sleep(nanoseconds:50_000_000)
        }
        throw EngineFailure("fixture child still running")
    }
}

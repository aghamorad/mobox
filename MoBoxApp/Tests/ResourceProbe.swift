import AppKit
@main enum ResourceProbe {
    @MainActor static func main() async throws {
        let start = ProcessInfo.processInfo.systemUptime, boot = footprint()
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [Stub.self]
        var status = EngineStatus()
        status.connected = true; status.serial = "192.0.2.1:5555"
        status.apps = (0..<120).map { i in CatalogAppInfo(key:"fixture-\(i)",title:"Fixture \(i)",package:"com.example.\(i)",detail:"Synthetic status row",asset:"fixture",download_url:"",installed:true,simple_default:false,can_launch:true) }
        let bytes = try JSONEncoder().encode(status)
        Stub.reply = { $0 == "/api/status" ? (200,bytes) : mock(200,"{\"ok\":true}") }
        let model = AppModel(testSession:URLSession(configuration:config))
        model.status = status
        for cycle in 1...4 {
            let at = ProcessInfo.processInfo.systemUptime
            for _ in 0..<120 { await model.performAction("key",extra:["key":"UP"]) }
            print("cycle",cycle,"120-keys-ms",Int((ProcessInfo.processInfo.systemUptime-at)*1000),"footprint/peak-MiB",footprint())
        }
        let wall=ProcessInfo.processInfo.systemUptime, cpu0=cpu()
        try await Task.sleep(nanoseconds:5_000_000_000)
        let dt=ProcessInfo.processInfo.systemUptime-wall
        print("initFootprint/peak-MiB",boot,"elapsed",ProcessInfo.processInfo.systemUptime-start,"idleSampleS",dt,"idleProcessCPU-percent",(cpu()-cpu0)/dt*100,"settled/peak-MiB",footprint(),"actions",Stub.count("/api/action"),"statusReads",Stub.count("/api/status"),"bytesPerStatus",bytes.count)
    }
}

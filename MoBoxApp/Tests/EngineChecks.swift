import AppKit
@main enum EngineChecks {
    @MainActor static func main() async throws {
        var passed=0, failed=0
        func check(_ ok:Bool,_ name:String) { if ok { passed += 1 } else { failed += 1 }; print(ok ? "PASS" : "FAIL",name) }
        let root = URL(fileURLWithPath:NSTemporaryDirectory())
        // A non-networking, short-lived test child, never the real engine.
        func child(_ script:String, timeout:Double=1) throws -> OwnedEngine {
            try OwnedEngine.launch(root:root,share:false,command:URL(fileURLWithPath:"/bin/sh"),arguments:["-c",script],timeout:timeout)
        }
        let good = try child(#"test ${#MOBOX_SESSION_TOKEN} -ge 32 || exit 1; printf 'MOBOX_READY 34567\n'; exec /bin/sleep 5"#)
        check(good.port == 34567 && good.token.count >= 32 && !good.shared,"own child sent expected port and private token")
        good.stop()
        for bad in ["printf 'wrong signature\n'", "printf 'MOBOX_READY 0\n'", "printf 'MOBOX_READY 65536\n'", "printf 'MOBOX_READY 8765garbage\n'", "exit 1"] {
            check((try? child(bad)) == nil,"refuses invalid readiness")
        }
        let t=ProcessInfo.processInfo.systemUptime
        check((try? child("exec /bin/sleep 2",timeout:.init(0.10))) == nil && ProcessInfo.processInfo.systemUptime-t < 1,"startup timeout bounded")
        let config=URLSessionConfiguration.ephemeral; config.protocolClasses=[Stub.self]
        let m=AppModel(testSession:URLSession(configuration:config))
        var state=EngineStatus();state.connected=true;state.serial="192.0.2.1:5555"
        let d=try JSONEncoder().encode(state); Stub.reply={_ in (200,d)}
        await withTaskGroup(of:Void.self) { g in for _ in 0..<90 {g.addTask {await m.refresh()}} }
        check(Stub.count("/api/status")==1,"90 simultaneous passive refreshes share one request")
        check(m.status==state,"single-flight response delivered")
        m.manualIP = "192.0.2.2"; await m.refresh()
        check(m.manualIP == "192.0.2.2","passive reads preserve an address being edited")
        // Validate that obsolete shape (no explicit acknowledgment) is not accepted as a scan response.
        await m.refresh(forceScan:true)
        check(Stub.count("/api/scan")==1 && !m.status.connected,"scan POST uses new contract; invalid response clears stale connection")
        let keyBefore=Stub.count("/api/action"); await m.performAction("key",extra:["key":"OK"])
        check(Stub.count("/api/action")==keyBefore,"disconnected action makes no request")
        Stub.reply = { _ in mock(409,"{\"ok\":false}") }
        var paused = false
        do { try await m.quiesceBeforeRestart(); paused = true } catch {}
        check(!paused && Stub.count("/api/quiesce") == 1,"other-client work blocks restart")
        Stub.reply = { _ in mock(200,"{\"ok\":true}") }
        do { try await m.quiesceBeforeRestart(); paused = true } catch {}
        check(paused && Stub.count("/api/quiesce") == 2,"acknowledged atomic quiesce allows restart")
        let name="MoBox-Mac-universal.zip", h=String(repeating:"0",count:64)
        check(AppModel.parseExpectedSha256(h+"  "+name,assetName:name)==h,"exact manifest")
        for text in [h+"  sub/"+name, h+" "+name+"\n"+h+" "+name, String(repeating:"x",count:64)+"  "+name, h+"  other.zip"] {
            check(AppModel.parseExpectedSha256(text,assetName:name)==nil,"invalid or ambiguous checksum rejected")
        }
        let zip="https://github.com/aghamorad/mobox/releases/download/v9.0.0/"+name
        let sums="https://github.com/aghamorad/mobox/releases/download/v9.0.0/SHA256SUMS.txt"
        func release(_ entries:[(String,String)], tag:String="v9.0.0") async throws -> UpdateState {
            let d=try JSONSerialization.data(withJSONObject:["tag_name":tag,"assets":entries.map{["name":$0.0,"browser_download_url":$0.1]}])
            Stub.reply={_ in (200,d)};await m.checkForUpdate();return m.update
        }
        for inputs in [[(name,zip)],[(name,zip),("SHA256SUMS.txt","https://example.invalid/sums")],[(name,zip),("SHA256SUMS.txt",sums),(name,zip)]] {
            let x=try await release(inputs)
            if case .failed = x {check(true,"invalid release cannot be offered")} else {check(false,"offered incomplete release")}
        }
        let x=try await release([(name,zip),("SHA256SUMS.txt",sums)])
        if case .available(let v,_,_,_,let manifest)=x {check(v=="9.0.0" && manifest?.absoluteString==sums,"matching release + checksum offered")} else {check(false,"valid update")}
        for t in ["v2.9.9-beta","v9.2/our.zip","vv2.3.4","2..3","02.p.q"] {check(AppModel.releaseURLs(t)==nil,"nonrelease tag rejected") }
        print("Checks:",passed,"pass,",failed,"fail"); exit(failed==0 ? 0:1)
    }
}

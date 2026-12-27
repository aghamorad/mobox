import AppKit
import SwiftUI
import Darwin

// Off-screen hosted renderer only. Do not start the production delegate, engine, update network, or foreground UI.
@main enum WindowProbe {
    @MainActor static func main() async throws {
        NSApplication.shared.setActivationPolicy(.prohibited)
        let config=URLSessionConfiguration.ephemeral; config.protocolClasses=[Stub.self]
        let model=AppModel(testSession:URLSession(configuration:config))
        Stub.reply = { _ in mock(200,"{\"tag_name\":\"v1.0.0\",\"assets\":[]}") }
        let initial=footprint()
        for i in 1...4 {
            autoreleasepool {
                let w=NSWindow(contentRect:NSRect(x:0,y:0,width:980,height:680),styleMask:[.titled,.closable,.resizable],backing:.buffered,defer:true)
                w.isReleasedWhenClosed=false
                let h=NSHostingController(rootView:RootView().environmentObject(model).frame(width:980,height:680))
                w.contentViewController=h
                let view=h.view
                w.setContentSize(NSSize(width:980,height:680))
                view.setFrameSize(NSSize(width:980,height:680))
                view.layoutSubtreeIfNeeded()
                if let bitmap=view.bitmapImageRepForCachingDisplay(in:view.bounds) {
                    precondition(bitmap.pixelsWide >= 980 && bitmap.pixelsHigh >= 680)
                    view.cacheDisplay(in:view.bounds,to:bitmap)
                    print("hostCycle",i,"canvas",bitmap.pixelsWide,bitmap.pixelsHigh,"openCurrent/peak-MiB",footprint())
                } else { print("FAIL render"); exit(1) }
                w.contentViewController=nil; w.close()
            }
            try await Task.sleep(nanoseconds:100_000_000)
        }
        let at=ProcessInfo.processInfo.systemUptime, cpu0=cpu()
        try await Task.sleep(nanoseconds:5_000_000_000)
        let dt=ProcessInfo.processInfo.systemUptime-at
        print("orderedOutHostedOnly init-MiB",initial,"settled/peak-MiB",footprint(),"closedIdleS",dt,"CPU-percent",(cpu()-cpu0)/dt*100,"statusCalls",Stub.count("/api/status"))
    }
}

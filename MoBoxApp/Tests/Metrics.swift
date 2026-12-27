import AppKit
import Darwin

// Benchmarks the native model with both baseline and candidate using the same offline session.
// These are hosted/model numbers, not metrics for the packaged app, window or TV.
func footprint() -> (Double,Double) {
    var info = task_vm_info_data_t(), n = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
    let result = withUnsafeMutablePointer(to:&info) { ptr in ptr.withMemoryRebound(to:integer_t.self,capacity:Int(n)) {
        task_info(mach_task_self_,task_flavor_t(TASK_VM_INFO),$0,&n)
    }}
    precondition(result == KERN_SUCCESS)
    return (Double(info.phys_footprint)/1048576,Double(info.ledger_phys_footprint_peak)/1048576)
}
func cpu() -> Double {
    var usage = rusage()
    getrusage(RUSAGE_SELF,&usage)
    return [usage.ru_utime,usage.ru_stime].reduce(0.0){ $0 + Double($1.tv_sec) + Double($1.tv_usec)/1e6 }
}

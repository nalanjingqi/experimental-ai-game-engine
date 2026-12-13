import Foundation
import Metal
import QuartzCore
import simd

// Opt-in telemetry keeps CPU-submit, GPU and actual presentation times separate.
// Metal callbacks can arrive in either order. Missing presentation is never synthesized.
final class VenusFrameTelemetry {
    static let env = ProcessInfo.processInfo.environment
    let seconds = Double(env["VENUS_BENCH_SECONDS"] ?? "") ?? 0
    let fixed1080 = env["VENUS_1080P"] == "1"
    let requestedFPS = max(15,min(240,Int(env["VENUS_FPS"] ?? "") ?? 60))
    let started = CACurrentMediaTime()
    private var keyframes: [(at: Double, cam: CameraSpec)] = []
    private var events: [(at: Double, key: UInt16, down: Bool)] = []
    private var eventIndex = 0
    func injectKeys(elapsed: Double, into timeline: inout VenusTimedKeys) {
        guard let start = first else { return }
        while eventIndex < events.count && events[eventIndex].at <= elapsed {
            let e = events[eventIndex]
            timeline.push(e.key,down:e.down,at:start+e.at)
            eventIndex += 1
        }
    }
    private let io = DispatchQueue(label:"venus.frames.log",qos:.utility)
    private var file: FileHandle?
    private var pending: [Int:[String:Any]] = [:]
    var enabled: Bool { file != nil }
    var scripted: Bool { !keyframes.isEmpty }
    var automated: Bool { scripted || !events.isEmpty || seconds > 0 }
    private var first: Double?
    func elapsed(_ now: Double) -> Double {
        if first == nil { first = now }
        return now - (first ?? now)
    }

    init() {
        if let path = Self.env["VENUS_BENCH_ROUTE"],
           let route = readJSONDict(path) {
            let keys: [String:UInt16] = ["north":13,"south":1,"west":0,"east":2,"jump":49,"glide":3,
                                         "interact":14,"climb":5,"sprint":56]
            for row in route["input_events"] as? [[String:Any]] ?? [] {
                guard let key = keys[jsonStr(row["action"])] else { continue }
                events.append((Double(jsonFloat(row["time_s"],0)),key,jsonBool(row["down"],true)))
            }
            events.sort { $0.at < $1.at }
            let rows = route["keyframes"] as? [[String:Any]] ?? []
            for (i,row) in rows.enumerated() {
                let position = jsonVec3(row["position"]), target = jsonVec3(row["target"])
                guard simd_distance_squared(position,target) > 1e-6 else { continue }
                let name = jsonStr(row["name"],"route.\(i)")
                let cam = CameraSpec(id:name,name:name,position:position,target:target,fov:clampf(jsonFloat(row["fov"],60),10,140))
                keyframes.append((Double(jsonFloat(row["time_s"],0)),cam))
            }
            keyframes.sort { $0.at < $1.at }
        }
        if let path = Self.env["VENUS_FRAME_LOG"], path.hasPrefix("/") {
            let url = URL(fileURLWithPath:path)
            do {
                try FileManager.default.createDirectory(at:url.deletingLastPathComponent(),withIntermediateDirectories:true)
                if !FileManager.default.fileExists(atPath:path) { try Data().write(to:url,options:.withoutOverwriting) }
                file = try FileHandle(forWritingTo:url)
                file?.seekToEndOfFile()
            } catch { fputs(V("Venus could not write frame log {0}\n", error),stderr) }
        }
    }

    func camera(at t: Double) -> CameraSpec? {
        guard let first = keyframes.first else { return nil }
        if t <= first.at { return first.cam }
        for i in 1..<keyframes.count where t < keyframes[i].at {
            let a = keyframes[i-1], b = keyframes[i]
            let blend = Float((t-a.at) / max(1e-6,b.at-a.at))
            var c = a.cam
            c.position += (b.cam.position-a.cam.position) * blend
            c.target += (b.cam.target-a.cam.target) * blend
            c.fov += (b.cam.fov-a.cam.fov) * blend
            if simd_distance_squared(c.position,c.target) < 1e-6 { c.target = c.position + (a.cam.target - a.cam.position) }
            return c
        }
        return keyframes.last?.cam
    }

    private func write(_ n: Int, flush: Bool = false) {
        guard var row = pending[n] else { return }
        if !flush && (row["gpu_status"] == nil || row["presented_s"] == nil) { return }
        pending[n] = nil
        if row["presented_s"] == nil { row["presented_s"] = NSNull() }
        if row["gpu_ms"] == nil { row["gpu_ms"] = NSNull() }
        if var data = try? JSONSerialization.data(withJSONObject:row) {
            data.append(10)
            do { try file?.write(contentsOf:data) }
            catch { fputs(V("Venus frame log write failed {0}\n", error),stderr) }
        }
    }
    func drain() {
        io.sync {
            for key in pending.keys.sorted() { write(key,flush:true) }
            try? file?.synchronize()
        }
    }
    private static func residentBytes() -> UInt64 {
        var info = mach_task_basic_info()
        var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size / MemoryLayout<integer_t>.size)
        let capacity = Int(count)
        let status = withUnsafeMutablePointer(to:&info) { p in
            p.withMemoryRebound(to:integer_t.self,capacity:capacity) {
                task_info(mach_task_self_, task_flavor_t(MACH_TASK_BASIC_INFO),$0,&count)
            }
        }
        return status == KERN_SUCCESS ? info.resident_size : 0
    }

    func register(_ n: Int, data: [String:Any], cb: MTLCommandBuffer, drawable: CAMetalDrawable, input: [Double]) {
        guard enabled else { return }
        let submit = CACurrentMediaTime(), metalSize = cb.device.currentAllocatedSize
        io.async {
            self.pending[n] = data
            self.pending[n]?["frame"] = n
            self.pending[n]?["register_s"] = submit
            self.pending[n]?["session_start_s"] = self.started
            self.pending[n]?["metal_allocated_bytes"] = metalSize
            self.pending[n]?["process_resident_bytes"] = Self.residentBytes()
            self.pending[n]?["pid"] = ProcessInfo.processInfo.processIdentifier
            if n.isMultiple(of:120) {
                for key in self.pending.keys.filter({ $0 < n - 240 }) { self.write(key,flush:true) }
            }
        }
        drawable.addPresentedHandler { [self] display in
            let p = display.presentedTime
            io.async {
                if p > 0 {
                    self.pending[n]?["presented_s"] = p
                    self.pending[n]?["input_to_present_ms"] = input.map { (p-$0)*1000 }
                } else { self.pending[n]?["presented_s"] = NSNull() }
                self.write(n)
            }
        }
        cb.addCompletedHandler { [self] command in
            let begin = command.gpuStartTime, end = command.gpuEndTime
            let status = command.status.rawValue, complete = CACurrentMediaTime()
            io.async {
                self.pending[n]?["completed_s"] = complete
                self.pending[n]?["gpu_status"] = status
                if begin > 0 && end >= begin {
                    self.pending[n]?["gpu_start_s"] = begin
                    self.pending[n]?["gpu_end_s"] = end
                    self.pending[n]?["gpu_ms"] = (end - begin) * 1000
                }
                self.write(n)
            }
        }
    }
}

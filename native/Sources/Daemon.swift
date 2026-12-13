import Foundation
import Darwin
import JavaScriptCore

// ============================================================================
// Persistent Local TCP JSON-Lines Worker Daemon (Zero Window, Zero Godot!)
// ============================================================================

final class NativeWorkerDaemon {
    let infoPath: String
    let token: String
    let idleTimeoutS: Double
    let gpuEnabled: Bool

    var world: VenusWorld? = nil
    var loadedSha: String = ""
    var renderer: MetalRenderer? = nil

    init(infoPath: String, token: String, idleTimeoutS: Double, gpuEnabled: Bool) {
        self.infoPath = infoPath
        self.token = token
        self.idleTimeoutS = max(5.0, idleTimeoutS)
        self.gpuEnabled = gpuEnabled
    }

    private func ensureWorld(snapshot: String, sha: String, timings: inout [String:Any]) -> VenusWorld? {
        let start = DispatchTime.now().uptimeNanoseconds
        if let w = world, !sha.isEmpty, loadedSha == sha, w.modelsCurrent {
            timings["world_cached"] = true
            timings["native_snapshot_read_ms"] = 0.0
            timings["native_build_ms"] = 0.0
            return w
        }
        guard let doc = readJSONDict(snapshot) else { return nil }
        let loaded = DispatchTime.now().uptimeNanoseconds
        timings["world_cached"] = false
        timings["native_snapshot_read_ms"] = Double(loaded - start) / 1e6
        renderer?.resetWorldCaches()
        let w = VenusWorld()
        w.build(doc: doc)
        timings["native_build_ms"] = Double(DispatchTime.now().uptimeNanoseconds - loaded) / 1e6
        world = w
        loadedSha = sha
        return w
    }

    private func handleRequest(_ req: [String: Any]) -> (response: [String: Any], shouldExit: Bool) {
        if jsonStr(req["token"]) != token {
            return (["ok": false, "error": "unauthorized"], false)
        }
        let cmd = jsonStr(req["cmd"])
        if cmd == "ping" {
            return ([
                "ok": true,
                "result": [
                    "pid": Int(getpid()),
                    "mode": gpuEnabled ? "gpu" : "headless",
                    "driver": gpuEnabled ? "metal" : "headless",
                    "loaded_sha": loadedSha,
                ],
            ], false)
        }
        if cmd == "shutdown" {
            return (["ok": true, "shutdown": true], true)
        }
        let start = DispatchTime.now().uptimeNanoseconds
        let snapPath = jsonStr(req["snapshot"])
        let sha = jsonStr(req["content_sha256"])
        var timings: [String:Any] = [:]
        guard !snapPath.isEmpty, FileManager.default.isReadableFile(atPath: snapPath),
              let w = ensureWorld(snapshot: snapPath, sha: sha, timings: &timings) else {
            return (["ok": false, "error": "snapshot_missing"], false)
        }
        let params = req["params"] as? [String: Any] ?? [:]
        let outDir = jsonStr(req["output"])
        if !w.modelLoadErrors.isEmpty {
            return (["ok": false, "error": "model_load_failed", "detail": ["entities": w.modelLoadErrors]], false)
        }

        switch cmd {
        case "capture":
            guard gpuEnabled, let ren = renderer else { return (["ok": false, "error": "gpu_required"], false) }
            let width = jsonInt(params["width"], 960)
            let height = jsonInt(params["height"], 600)
            let target = UInt32(clamping: jsonInt(params["target"], 0))
            let timeS = jsonFloat(params["time_s"], 0)
            let camId = jsonStr(params["camera"])
            let vspec = params["view"] as? [String: Any] ?? [:]
            let (optCam, err) = w.resolveCameraSpec(cameraId: camId, viewSpec: vspec)
            guard let cam = optCam else {
                return (["ok": false, "error": "camera_missing", "detail": err ?? [:]], false)
            }
            let res = ren.captureDiagnostic(world: w, outDir: outDir, camera: cam, width: width, height: height, targetCode: target, timeS: timeS)
            if let e = res["error"] as? String { return (["ok": false, "error": e], false) }
            return (["ok": true, "result": res], false)

        case "capture_grid":
            guard gpuEnabled, let ren = renderer else { return (["ok": false, "error": "gpu_required"], false) }
            let tw = jsonInt(params["tile_width"], 480)
            let th = jsonInt(params["tile_height"], 300)
            let timeS = jsonFloat(params["time_s"], 0)
            let views = params["views"] as? [[String: Any]] ?? []
            let res = ren.captureViews(world: w, outDir: outDir, viewSpecs: views, tileW: tw, tileH: th, timeS: timeS)
            if let e = res["error"] as? String { return (["ok": false, "error": e, "detail": res], false) }
            return (["ok": true, "result": res], false)

        case "physics_probe":
            let res = PhysicsEngine.runPhysicsProbe(world: w, options: params)
            return (["ok": true, "result": res], false)

        case "spatial":
            let timeS = jsonFloat(params["time_s"], 0)
            w.sampleTime(timeS)
            timings["native_prepare_ms"] = Double(DispatchTime.now().uptimeNanoseconds - start) / 1e6
            var res = PhysicsEngine.runSpatial(world: w, params: params)
            timings.merge(res["stats"] as? [String:Any] ?? [:]) { _, new in new }
            res["stats"] = timings
            if let e = res["error"] as? String { return (["ok": false, "error": e, "detail": res], false) }
            return (["ok": true, "result": res], false)

        default:
            return (["ok": false, "error": "unknown_command", "cmd": cmd], false)
        }
    }

    func run() -> Int32 {
        signal(SIGPIPE, SIG_IGN)
        if gpuEnabled {
            renderer = MetalRenderer()
            if renderer == nil {
                fputs("VENUS_WORKER_ERROR Metal device unavailable\n", stderr)
                return 3
            }
        }
        let sock = socket(AF_INET, SOCK_STREAM, 0)
        guard sock >= 0 else { return 3 }
        var yes: Int32 = 1
        setsockopt(sock, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = 0
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")

        let bindRes = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(sock, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bindRes == 0, listen(sock, 16) == 0 else {
            close(sock)
            return 3
        }
        var bound = sockaddr_in()
        var boundLen = socklen_t(MemoryLayout<sockaddr_in>.size)
        _ = withUnsafeMutablePointer(to: &bound) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                getsockname(sock, $0, &boundLen)
            }
        }
        let port = Int(UInt16(bigEndian: bound.sin_port))
        let info: [String: Any] = [
            "port": port,
            "pid": Int(getpid()),
            "mode": gpuEnabled ? "gpu" : "headless",
            "driver": gpuEnabled ? "metal" : "headless",
            "gpu": renderer?.device.name ?? "headless",
            "version": "VenusNative 1.0 (Swift 6 + Metal)",
        ]
        let tmpPath = infoPath + ".tmp"
        if let data = try? JSONSerialization.data(withJSONObject: info) {
            try? data.write(to: URL(fileURLWithPath: tmpPath))
            _ = rename(tmpPath, infoPath)
        }
        print("VENUS_WORKER_READY " + stringifyJSON(info))
        fflush(stdout)

        var lastActive = Date().timeIntervalSinceReferenceDate
        while true {
            var pfd = pollfd(fd: sock, events: Int16(POLLIN), revents: 0)
            let pr = poll(&pfd, 1, 200)
            if pr > 0 && (pfd.revents & Int16(POLLIN)) != 0 {
                let client = accept(sock, nil, nil)
                if client >= 0 {
                    var noDelay: Int32 = 1
                    setsockopt(client, IPPROTO_TCP, TCP_NODELAY, &noDelay, socklen_t(MemoryLayout<Int32>.size))
                    lastActive = Date().timeIntervalSinceReferenceDate
                    let line = readLineFromFD(client)
                    var response: [String: Any] = ["ok": false, "error": "invalid_json"]
                    var shouldExit = false
                    if let data = line.data(using: .utf8),
                       let parsed = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                        let (r, ex) = handleRequest(parsed)
                        response = r
                        shouldExit = ex
                    }
                    writeLineToFD(client, stringifyJSON(response) + "\n")
                    close(client)
                    lastActive = Date().timeIntervalSinceReferenceDate
                    if shouldExit { break }
                }
            } else {
                if Date().timeIntervalSinceReferenceDate - lastActive >= idleTimeoutS {
                    break
                }
            }
        }
        close(sock)
        return 0
    }
}

func readLineFromFD(_ fd: Int32, timeoutMs: Int32 = 15000) -> String {
    var data = Data()
    var buf = [UInt8](repeating: 0, count: 16384)
    let deadline = Date().timeIntervalSinceReferenceDate + Double(timeoutMs) / 1000.0
    while Date().timeIntervalSinceReferenceDate < deadline {
        var pfd = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
        let pr = poll(&pfd, 1, 50)
        if pr > 0 {
            let n = recv(fd, &buf, buf.count, 0)
            if n <= 0 { break }
            if data.count + n > (8 << 20) { return "" }
            data.append(buf, count: n)
            if buf.prefix(n).contains(10) { break }
        }
    }
    if let nl = data.firstIndex(of: 10) {
        return String(data: data[..<nl], encoding: .utf8) ?? ""
    }
    return String(data: data, encoding: .utf8) ?? ""
}

func writeLineToFD(_ fd: Int32, _ text: String) {
    let bytes = Array(text.utf8)
    var sent = 0
    while sent < bytes.count {
        let n = bytes.withUnsafeBufferPointer { ptr in
            send(fd, ptr.baseAddress!.advanced(by: sent), bytes.count - sent, 0)
        }
        if n <= 0 { break }
        sent += n
    }
}

// ============================================================================
// JavaScriptCore Static Syntax & Sandbox Checker (--check-js)
// ============================================================================

func checkJavaScriptFile(_ path: String) -> Int32 {
    guard let code = try? String(contentsOfFile: path, encoding: .utf8) else {
        print(stringifyJSON(["ok": false, "error": "file_unreadable"]))
        return 1
    }
    guard let ctx = JSContext() else {
        print(stringifyJSON(["ok": false, "error": "jsc_unavailable"]))
        return 1
    }
    var compileErr: String? = nil
    ctx.exceptionHandler = { _, exc in
        compileErr = exc?.toString() ?? "SyntaxError"
    }
    // Parse-only check by wrapping in new Function(...) without executing user body
    let escaped = stringifyJSON(["code": code])
    let checkSrc = "(function(){ var s = \(escaped).code; new Function('world', 'gameplay', 'entity', s); return true; })()"
    _ = ctx.evaluateScript(checkSrc)
    if let err = compileErr {
        print(stringifyJSON(["ok": false, "error": err]))
        return 1
    }
    print(stringifyJSON(["ok": true]))
    return 0
}

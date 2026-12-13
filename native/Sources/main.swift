import Foundation

@main
struct VenusMain {
    static let version = "VenusNative 3.0.0"
    static func main() {
        let args = Array(CommandLine.arguments.dropFirst())
        guard let mode = args.first else {
            fputs("VenusEngine Native Runtime (Swift 6 + Metal + JavaScriptCore)\n", stderr)
            fputs("Usage: VenusEngine --daemon <info> <token> <idle_s> [--headless] | --capture ... | --capture-grid ... | --spatial ... | --physics-probe ... | --check-js <file>\n", stderr)
            exit(2)
        }

        switch mode {
        case "--version":
            print(version + " (Swift + Metal)")
            exit(0)

        case "--check-js":
            guard args.count >= 2 else { exit(2) }
            exit(checkJavaScriptFile(args[1]))

        case "--daemon":
            guard args.count >= 4 else { exit(2) }
            let headless = args.contains("--headless")
            let daemon = NativeWorkerDaemon(
                infoPath: args[1],
                token: args[2],
                idleTimeoutS: Double(args[3]) ?? 120.0,
                gpuEnabled: !headless
            )
            exit(daemon.run())

        case "--capture":
            // --capture <snapshot> <output_dir> <camera_id> <width> <height> <target_code> <time_s> [view_json]
            guard args.count >= 8, let doc = readJSONDict(args[1]), let ren = MetalRenderer() else { exit(2) }
            let outDir = args[2]
            let camId = args[3]
            let w = Int(args[4]) ?? 960
            let h = Int(args[5]) ?? 600
            let target = UInt32(clamping: Int(args[6]) ?? 0)
            guard (1...1920).contains(w), (1...1200).contains(h) else { exit(2) }
            let timeS = Float(args[7]) ?? 0
            var viewSpec: [String: Any] = [:]
            if args.count >= 9, let d = args[8].data(using: .utf8),
               let parsed = try? JSONSerialization.jsonObject(with: d) as? [String: Any] {
                viewSpec = parsed
            }
            let world = VenusWorld()
            world.build(doc: doc)
            if !world.modelLoadErrors.isEmpty {
                fputs("VENUS_MODEL_ERROR " + stringifyJSON(["entities": world.modelLoadErrors]) + "\n", stderr)
                exit(3)
            }
            let (optCam, err) = world.resolveCameraSpec(cameraId: camId, viewSpec: viewSpec)
            guard let cam = optCam else {
                fputs("Camera error: \(stringifyJSON(err ?? [:]))\n", stderr)
                exit(3)
            }
            let res = ren.captureDiagnostic(world: world, outDir: outDir, camera: cam, width: w, height: h, targetCode: target, timeS: timeS)
            if res["error"] != nil {
                fputs("Capture error: \(stringifyJSON(res))\n", stderr)
                exit(3)
            }
            print("VENUS_GPU " + stringifyJSON(res))
            exit(0)

        case "--capture-grid":
            // --capture-grid <snapshot> <output_dir> <params_json>
            guard args.count >= 4, let doc = readJSONDict(args[1]), let ren = MetalRenderer(),
                  let pdata = args[3].data(using: .utf8),
                  let params = try? JSONSerialization.jsonObject(with: pdata) as? [String: Any] else { exit(2) }
            let world = VenusWorld()
            world.build(doc: doc)
            if !world.modelLoadErrors.isEmpty {
                fputs("VENUS_MODEL_ERROR " + stringifyJSON(["entities": world.modelLoadErrors]) + "\n", stderr)
                exit(3)
            }
            let tw = jsonInt(params["tile_width"], 480)
            let th = jsonInt(params["tile_height"], 300)
            let timeS = jsonFloat(params["time_s"], 0)
            let views = params["views"] as? [[String: Any]] ?? []
            let res = ren.captureViews(world: world, outDir: args[2], viewSpecs: views, tileW: tw, tileH: th, timeS: timeS)
            if res["error"] != nil {
                fputs("Grid error: \(stringifyJSON(res))\n", stderr)
                exit(3)
            }
            print("VENUS_GRID " + stringifyJSON(res))
            exit(0)

        case "--spatial":
            // --spatial <snapshot> <output_dir> <params_json>
            guard args.count >= 4, let doc = readJSONDict(args[1]),
                  let pdata = args[3].data(using: .utf8),
                  let params = try? JSONSerialization.jsonObject(with: pdata) as? [String: Any] else { exit(2) }
            let world = VenusWorld()
            world.build(doc: doc)
            if !world.modelLoadErrors.isEmpty {
                fputs("VENUS_MODEL_ERROR " + stringifyJSON(["entities": world.modelLoadErrors]) + "\n", stderr)
                exit(3)
            }
            world.sampleTime(jsonFloat(params["time_s"], 0))
            let res = PhysicsEngine.runSpatial(world: world, params: params)
            print("VENUS_SPATIAL " + stringifyJSON(res))
            exit(0)

        case "--physics-probe":
            // --physics-probe <snapshot> <output_dir> <params_json>
            guard args.count >= 4, let doc = readJSONDict(args[1]),
                  let pdata = args[3].data(using: .utf8),
                  let params = try? JSONSerialization.jsonObject(with: pdata) as? [String: Any] else { exit(2) }
            let world = VenusWorld()
            world.build(doc: doc)
            if !world.modelLoadErrors.isEmpty {
                fputs("VENUS_MODEL_ERROR " + stringifyJSON(["entities": world.modelLoadErrors]) + "\n", stderr)
                exit(3)
            }
            let res = PhysicsEngine.runPhysicsProbe(world: world, options: params)
            print("VENUS_PHYSICS " + stringifyJSON(res))
            exit(0)

        case "--playtest-custom":
            // --playtest-custom <snapshot> <output_dir> <options_json> [--headless]
            guard args.count >= 4 else { exit(2) }
            let headless = args.contains("--headless")
            exit(runCustomPlaytest(snapPath: args[1], outDir: args[2], optionsJSON: args[3], headless: headless))

        case "--playtest-station":
            // --playtest-station <snapshot> <output_dir> <route> <options_json>
            guard args.count >= 5 else { exit(2) }
            exit(runStationPlaytest(snapPath: args[1], outDir: args[2], route: args[3], optionsJSON: args[4]))

        case "--playtest-session":
            // --playtest-session <info_path> <token> <snapshot_path> <idle_s> <width> <height> [--headless]
            guard args.count >= 7 else { exit(2) }
            let headless = args.contains("--headless")
            let sess = NativePlaytestSessionDaemon(
                infoPath: args[1],
                token: args[2],
                snapPath: args[3],
                idleTimeoutS: Double(args[4]) ?? 180.0,
                width: Int(args[5]) ?? 960,
                height: Int(args[6]) ?? 600,
                headless: headless
            )
            exit(sess.run())

        case "--game":
            // --game <scene.json> [--quit-after N]
            guard args.count >= 2 else { exit(2) }
            var quitAfter = 0
            if let qi = args.firstIndex(of: "--quit-after"), qi + 1 < args.count {
                quitAfter = Int(args[qi + 1]) ?? 0
            }
            exit(runNativeGameApp(scenePath: args[1], quitAfter: quitAfter))

        case "--studio":
            // --studio <Venus.venus|scene.json> [--smoke-out <dir>]
            guard args.count >= 2 else { exit(2) }
            var smokeOut: String? = nil
            if let si = args.firstIndex(of: "--smoke-out"), si + 1 < args.count {
                smokeOut = args[si + 1]
            }
            exit(runNativeStudioApp(projectOrScene: args[1], smokeOut: smokeOut))

        default:
            fputs("Unknown mode: \(mode)\n", stderr)
            exit(2)
        }
    }
}

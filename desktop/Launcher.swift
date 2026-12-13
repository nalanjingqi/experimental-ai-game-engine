import Foundation
import Darwin

// macOS enters here for Finder, open(1), and the bundle's portable CLI.
let fm = FileManager.default
let bundle = Bundle.main
guard let resources = bundle.resourceURL, let binaries = bundle.executableURL?.deletingLastPathComponent() else { exit(2) }
let payload = resources.appendingPathComponent("Engine", isDirectory: true)
let config = NSDictionary(contentsOf: resources.appendingPathComponent("VenusLaunch.plist")) ?? [:]
let studio = (config["mode"] as? String) == "studio"
func exists(_ path: URL) -> Bool { fm.fileExists(atPath: path.path) }
func env(_ k: String, _ value: String) { setenv(k, value, 1) }
func parameter(_ key: String) -> String? { ProcessInfo.processInfo.environment[key] }
func run(_ exe: URL, _ args: [String]) -> Never {
    let cargs = ([exe.path] + args).map { strdup($0) } + [nil]
    cargs.withUnsafeBufferPointer { buf in _ = execv(exe.path, buf.baseAddress!) }
    FileHandle.standardError.write(Data(("Venus: cannot launch " + exe.path + "\n").utf8))
    exit(2)
}
func manifest(_ path: URL) throws -> [String:Any] {
    guard let dictionary = try JSONSerialization.jsonObject(with: Data(contentsOf:path)) as? [String:Any],
          dictionary["format"] as? String == "venus.workspace/1" else { throw CocoaError(.fileReadCorruptFile) }
    return dictionary
}
do {
    let engine = payload
    var argv = Array(CommandLine.arguments.dropFirst())
    let useCLI = studio && argv.first == "--cli"
    if useCLI { argv.removeFirst() }
    let settings = try parameter("VENUS_SETTINGS_DIR").map { URL(fileURLWithPath:$0,isDirectory:true) }
        ?? fm.url(for:.applicationSupportDirectory,in:.userDomainMask,appropriateFor:nil,create:true).appendingPathComponent("Venus Engine",isDirectory:true)
    let provided = argv.first == "--project" && argv.count >= 2 ? argv[1] : parameter("VENUS_PROJECT")
    if argv.first == "--project" && argv.count >= 2 { argv.removeFirst(2) }
    var project: URL
    if !studio {
        project = payload.appendingPathComponent("Venus.venus")
    } else if let value = provided, !value.isEmpty {
        let url = URL(fileURLWithPath:value)
        project = url.hasDirectoryPath ? url.appendingPathComponent("Venus.venus") : url
    } else {
        let support = settings
        let saved = support.appendingPathComponent("LastProject.txt")
        if let last = try? String(contentsOf:saved, encoding:.utf8), exists(URL(fileURLWithPath:last)) {
            project = URL(fileURLWithPath:last)
        } else {
            let dest = support.appendingPathComponent("Workspaces/Station",isDirectory:true)
            project = dest.appendingPathComponent("Venus.venus")
            if !exists(project) {
                try fm.createDirectory(at:dest,withIntermediateDirectories:true)
                let scene = dest.appendingPathComponent("station.json")
                if !exists(scene) { try fm.copyItem(at:payload.appendingPathComponent("Station/station.json"),to:scene) }
                let spec:[String:String] = ["format":"venus.workspace/1","scene":"station.json","name":"Station"]
                try JSONSerialization.data(withJSONObject:spec,options:[.prettyPrinted]).write(to:project,options:.atomic)
            }
        }
    }
    let spec = try manifest(project)
    let workspace=project.deletingLastPathComponent()
    guard let file=spec["scene"] as? String else { throw CocoaError(.fileReadCorruptFile) }
    let lib=workspace.appendingPathComponent((spec["library"] as? String) ?? "ArtLibrary")
    let scene = workspace.appendingPathComponent(file).standardizedFileURL
    guard scene.path.hasPrefix(workspace.standardizedFileURL.path+"/"), exists(scene) else {throw CocoaError(.fileReadNoSuchFile)}
    let nativeEngine = binaries.appendingPathComponent("VenusEngine")
    let python = resources.appendingPathComponent("Python/bin/python3.12")
    let cli = engine.appendingPathComponent("venus")
    env("VENUS_ENGINE_HOME", engine.path)
    env("VENUS_PROJECT", project.path)
    env("VENUS_SCENE", scene.path)
    env("VENUS_LIBRARY", exists(lib) ? lib.path : engine.appendingPathComponent("ArtLibrary").path)
    env("VENUS_NATIVE_BIN", nativeEngine.path)
    if studio {
        env("VENUS_SETTINGS_DIR", settings.path)
        env("VENUS_APP_PATH", bundle.bundleURL.path)
        env("VENUS_PYTHON", python.path)
        env("VENUS_CLI", cli.path)
        let ffmpeg = binaries.appendingPathComponent("venus-ffmpeg")
        if exists(ffmpeg) { env("VENUS_FFMPEG", ffmpeg.path) }
        env("PYTHONDONTWRITEBYTECODE", "1")
        env("PYTHONNOUSERSITE", "1")
        if useCLI { run(python, [cli.path, "--project", project.path] + argv) }
    }
    let cleanArgs = argv.filter { !$0.hasPrefix("-psn_") }
    if studio {
        run(nativeEngine, ["--studio", project.path] + cleanArgs)
    } else {
        run(nativeEngine, ["--game", scene.path] + cleanArgs)
    }
} catch {
    FileHandle.standardError.write(Data(("Could not start Venus Engine. " + error.localizedDescription + "\n").utf8))
    exit(2)
}

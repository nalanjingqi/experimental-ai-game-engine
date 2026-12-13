import AppKit
import Foundation

enum Language {
    static let settings = (ProcessInfo.processInfo.environment["VENUS_SETTINGS_DIR"]
        .map { URL(fileURLWithPath: $0, isDirectory: true) }
        ?? FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Venus Engine", isDirectory: true))
        .appendingPathComponent("Language.txt")
    static let chinese: Bool = {
        let saved = try? String(contentsOf: settings, encoding: .utf8)
        let code = ProcessInfo.processInfo.environment["VENUS_LANG"] ?? saved ?? "en"
        return code.lowercased().hasPrefix("zh")
    }()
    static let catalog: [String: String] = {
        guard chinese else { return [:] }
        let url = URL(fileURLWithPath: ResourcePaths.engineRoot).appendingPathComponent("locales/zh-Hans.json")
        guard let data = try? Data(contentsOf: url),
              let rows = try? JSONDecoder().decode([String: String].self, from: data) else { return [:] }
        return rows
    }()
    static let slots = try! NSRegularExpression(pattern: #"\{([0-9]+)\}"#)
}

// Only scan placeholders in the template. User-supplied text is always literal.
func V(_ english: String, _ values: Any...) -> String {
    let template = Language.catalog[english] ?? english
    guard !values.isEmpty else { return template }
    let source = template as NSString
    let result = NSMutableString(string: template)
    for match in Language.slots.matches(in: template, range: NSRange(location: 0, length: source.length)).reversed() {
        if let index = Int(source.substring(with: match.range(at: 1))), values.indices.contains(index) {
            result.replaceCharacters(in: match.range, with: String(describing: values[index]))
        }
    }
    return result as String
}

// Translate matching built-in strings at draw time. Scene files and saves keep
// their original, language-independent text and stable content hashes.
func adventureLabel(_ text: String) -> String {
    guard Language.chinese else { return text }
    if let value = Language.catalog[text] { return value }
    for n in 1...4 where text == "Follow the pale path. Awaken any \(n) seals with E" {
        return V("Follow the pale path. Awaken any {0} seals with E", n)
    }
    for prefix in ["Travel to ", "Touch ", "Ignite "] where text.hasPrefix(prefix) {
        let name = String(text.dropFirst(prefix.count))
        if let translated = Language.catalog[name] {
            return V(prefix.trimmingCharacters(in: .whitespaces)) + translated
        }
    }
    return text
}

extension NativeStudioDelegate {
    func installLanguages(_ menu: NSMenu) {
        for (title, code) in [("English", "en"), (V("Simplified Chinese"), "zh-Hans")] {
            let item = menu.addItem(withTitle: title, action: #selector(changeLanguage(_:)), keyEquivalent: "")
            item.representedObject = code
            item.target = self
            item.state = Language.chinese == (code == "zh-Hans") ? .on : .off
        }
    }

    @objc private func changeLanguage(_ item: NSMenuItem) {
        guard let code = item.representedObject as? String, item.state != .on else { return }
        guard !isProcessing, !inspectorDirty, viewport?.playMode == false else {
            showError(V("Finish the current task and save your edits first."))
            return
        }
        let dialog = NSAlert()
        dialog.messageText = V("Restart Studio?")
        dialog.informativeText = V("Save your work before switching languages. Unsaved drafts and view settings will close.")
        dialog.addButton(withTitle: V("Restart"))
        dialog.addButton(withTitle: V("Cancel"))
        guard dialog.runModal() == .alertFirstButtonReturn else { return }
        do {
            let path = Language.settings
            try FileManager.default.createDirectory(at: path.deletingLastPathComponent(), withIntermediateDirectories: true)
            try code.write(to: path, atomically: true, encoding: .utf8)
            let app = Process()
            app.executableURL = URL(fileURLWithPath: CommandLine.arguments[0]).standardizedFileURL
            app.arguments = ["--studio", projectPath]
            var env = ProcessInfo.processInfo.environment
            env["VENUS_LANG"] = code
            if env["VENUS_PROJECT"] != projectPath { env.removeValue(forKey: "VENUS_LIBRARY") }
            env["VENUS_PROJECT"] = projectPath
            env["VENUS_SCENE"] = scenePath
            app.environment = env
            try app.run()
            NSApp.terminate(nil)
        } catch {
            showError(V("Language change failed") + " · " + error.localizedDescription)
        }
    }
}

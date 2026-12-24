import Foundation

let loginShellSeconds = 10.0

struct CommandResult {
    let status: Int32
    let output: String
    let error: String

    var succeeded: Bool { status == 0 }
    var combinedOutput: String {
        [error, output].map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }.joined(separator: "\n")
    }
}

final class PipeReader {
    let pipe = Pipe()
    private var data = Data()
    private let done = DispatchGroup()

    func start() {
        done.enter()
        DispatchQueue.global().async {
            self.data = self.pipe.fileHandleForReading.readDataToEndOfFile()
            self.done.leave()
        }
    }

    func text() -> String {
        guard done.wait(timeout: .now() + 2) == .success else { return "" }
        return String(decoding: data, as: UTF8.self)
    }
}

enum Command {
    static func run(_ executable: String, _ arguments: [String], environment: [String: String], timeout: TimeInterval, stopSignal: Int32 = SIGTERM) -> CommandResult? {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = arguments
        process.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory())
        process.environment = environment
        process.standardInput = FileHandle.nullDevice
        let output = PipeReader()
        let errors = PipeReader()
        process.standardOutput = output.pipe
        process.standardError = errors.pipe
        let finished = DispatchSemaphore(value: 0)
        process.terminationHandler = { _ in finished.signal() }
        do {
            try process.run()
        } catch {
            return CommandResult(status: -1, output: "", error: "\(executable): \(error.localizedDescription)")
        }
        output.start()
        errors.start()
        guard finished.wait(timeout: .now() + timeout) == .success else {
            kill(process.processIdentifier, stopSignal)
            return nil
        }
        return CommandResult(status: process.terminationStatus, output: output.text(), error: errors.text())
    }
}

enum LoginEnvironment {
    static let values: [String: String] = withUTF8(withTools(load()))
    static let dropped: Set<String> = ["_", "SHLVL", "PWD", "OLDPWD"]

    static func load(timeout: TimeInterval = loginShellSeconds) -> [String: String] {
        let current = ProcessInfo.processInfo.environment
        let shell = current["SHELL"].flatMap { $0.isEmpty ? nil : $0 } ?? "/bin/zsh"
        for flags in [["-l", "-i"], ["-l"]] {
            if let values = shellEnvironment(shell, flags, environment: current, timeout: timeout) { return values }
        }
        return current
    }

    static func shellEnvironment(_ shell: String, _ flags: [String], environment: [String: String], timeout: TimeInterval = loginShellSeconds) -> [String: String]? {
        let marker = "CAPTN_ENV_" + UUID().uuidString
        let script = "printf '%s\\0' \(marker); env -0; printf '%s\\0' \(marker)"
        guard let output = Command.run(shell, flags + ["-c", script], environment: environment, timeout: timeout, stopSignal: SIGKILL)?.output else { return nil }
        let parts = output.components(separatedBy: marker + "\0")
        guard parts.count >= 3 else { return nil }
        let parsed = parse(parts[1])
        return parsed["PATH"] == nil ? nil : parsed
    }

    static func parse(_ text: String) -> [String: String] {
        var values: [String: String] = [:]
        for line in text.split(separator: "\0") {
            guard let equals = line.firstIndex(of: "=") else { continue }
            let key = String(line[..<equals])
            guard isName(key), !dropped.contains(key) else { continue }
            values[key] = String(line[line.index(after: equals)...])
        }
        return values
    }

    static func isName(_ key: String) -> Bool {
        guard let first = key.unicodeScalars.first, !CharacterSet.decimalDigits.contains(first) else { return false }
        return key.unicodeScalars.allSatisfy { $0 == "_" || ($0.isASCII && CharacterSet.alphanumerics.contains($0)) }
    }

    static func withTools(_ environment: [String: String]) -> [String: String] {
        var path = (environment["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin").split(separator: ":").map(String.init)
        for dir in ["/opt/homebrew/bin", "/usr/local/bin", NSHomeDirectory() + "/.local/bin"] where !path.contains(dir) {
            path.append(dir)
        }
        var values = environment
        values["PATH"] = path.joined(separator: ":")
        return values
    }

    static func withUTF8(_ environment: [String: String]) -> [String: String] {
        let locale = ["LC_ALL", "LC_CTYPE", "LANG"].contains { !(environment[$0] ?? "").isEmpty }
        guard !locale else { return environment }
        var values = environment
        values["LANG"] = "en_US.UTF-8"
        return values
    }
}

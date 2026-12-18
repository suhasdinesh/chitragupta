import Foundation

/// Reads the small TOML subset the engine writes (tomli_w): tables, dotted table headers,
/// strings, numbers, booleans and (multi-line) arrays of scalars. Values come back as
/// String, Double, Bool, [Any] or nested [String: Any].
enum TOMLLite {
    static func parse(_ text: String) -> [String: Any] {
        var root: [String: Any] = [:]
        var tablePath: [String] = []
        var pending = ""

        for rawLine in text.components(separatedBy: "\n") {
            let line = stripComment(rawLine).trimmingCharacters(in: .whitespaces)
            if !pending.isEmpty {
                pending += " " + line
                if bracketBalance(pending) > 0 { continue }
                assign(pending, into: &root, at: tablePath)
                pending = ""
                continue
            }
            if line.isEmpty { continue }
            if line.hasPrefix("[") && !line.hasPrefix("[[") && line.hasSuffix("]") && !line.contains("=") {
                tablePath = line.dropFirst().dropLast().split(separator: ".").map { $0.trimmingCharacters(in: .whitespaces) }
                continue
            }
            if bracketBalance(line) > 0 {
                pending = line
                continue
            }
            assign(line, into: &root, at: tablePath)
        }
        return root
    }

    private static func assign(_ line: String, into root: inout [String: Any], at path: [String]) {
        guard let eq = firstUnquotedEquals(line) else { return }
        let key = String(line[..<eq]).trimmingCharacters(in: .whitespaces).trimmingCharacters(in: CharacterSet(charactersIn: "\""))
        let raw = String(line[line.index(after: eq)...]).trimmingCharacters(in: .whitespaces)
        set(value(raw), for: path + [key], in: &root)
    }

    private static func set(_ value: Any, for path: [String], in dict: inout [String: Any]) {
        guard let head = path.first else { return }
        if path.count == 1 {
            dict[head] = value
            return
        }
        var child = dict[head] as? [String: Any] ?? [:]
        set(value, for: Array(path.dropFirst()), in: &child)
        dict[head] = child
    }

    private static func value(_ raw: String) -> Any {
        if raw.hasPrefix("\"") { return unquote(raw) }
        if raw.hasPrefix("'") { return String(raw.dropFirst().dropLast()) }
        if raw == "true" { return true }
        if raw == "false" { return false }
        if raw.hasPrefix("[") {
            let inner = raw.dropFirst().dropLast()
            return splitTopLevel(String(inner)).map { value($0.trimmingCharacters(in: .whitespaces)) }
        }
        return Double(raw.replacingOccurrences(of: "_", with: "")) ?? raw
    }

    private static func unquote(_ raw: String) -> String {
        var out = ""
        var escaped = false
        for ch in raw.dropFirst() {
            if escaped {
                switch ch {
                case "n": out.append("\n")
                case "t": out.append("\t")
                case "r": out.append("\r")
                default: out.append(ch)
                }
                escaped = false
            } else if ch == "\\" {
                escaped = true
            } else if ch == "\"" {
                break
            } else {
                out.append(ch)
            }
        }
        return out
    }

    private static func splitTopLevel(_ text: String) -> [String] {
        var parts: [String] = []
        var current = ""
        var inString = false
        var escaped = false
        for ch in text {
            if inString {
                current.append(ch)
                if escaped { escaped = false } else if ch == "\\" { escaped = true } else if ch == "\"" { inString = false }
            } else if ch == "\"" {
                inString = true
                current.append(ch)
            } else if ch == "," {
                parts.append(current)
                current = ""
            } else {
                current.append(ch)
            }
        }
        parts.append(current)
        return parts.map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }

    private static func stripComment(_ line: String) -> String {
        var inString = false
        var escaped = false
        for (offset, ch) in line.enumerated() {
            if inString {
                if escaped { escaped = false } else if ch == "\\" { escaped = true } else if ch == "\"" { inString = false }
            } else if ch == "\"" {
                inString = true
            } else if ch == "#" {
                return String(line.prefix(offset))
            }
        }
        return line
    }

    private static func bracketBalance(_ text: String) -> Int {
        var balance = 0
        var inString = false
        var escaped = false
        for ch in text {
            if inString {
                if escaped { escaped = false } else if ch == "\\" { escaped = true } else if ch == "\"" { inString = false }
            } else if ch == "\"" {
                inString = true
            } else if ch == "[" {
                balance += 1
            } else if ch == "]" {
                balance -= 1
            }
        }
        return balance
    }

    private static func firstUnquotedEquals(_ line: String) -> String.Index? {
        var inString = false
        for index in line.indices {
            let ch = line[index]
            if ch == "\"" { inString.toggle() }
            if ch == "=", !inString { return index }
        }
        return nil
    }
}

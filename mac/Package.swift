// swift-tools-version:5.10
import PackageDescription

let package = Package(
    name: "Chitragupta",
    platforms: [.macOS("26.0")],
    dependencies: [
        // Full GitHub-flavoured markdown rendering for copilot answers (headings, nested lists, quotes, tables).
        .package(url: "https://github.com/gonzalezreal/swift-markdown-ui", from: "2.4.0"),
    ],
    targets: [
        .executableTarget(
            name: "Chitragupta",
            dependencies: [.product(name: "MarkdownUI", package: "swift-markdown-ui")],
            path: "Sources/Chitragupta"
        )
    ]
)

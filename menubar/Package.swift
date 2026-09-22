// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "ModelUsageBar",
    platforms: [
        .macOS(.v14)
    ],
    products: [
        .executable(name: "ModelUsageBar", targets: ["ModelUsageBar"]),
    ],
    targets: [
        .target(
            name: "ModelUsageCore",
            path: "Sources/ModelUsageCore"
        ),
        .executableTarget(
            name: "ModelUsageBar",
            dependencies: ["ModelUsageCore"],
            path: "Sources/ModelUsageBar"
        ),
        .testTarget(
            name: "ModelUsageBarTests",
            dependencies: ["ModelUsageCore"],
            path: "Tests/ModelUsageBarTests",
            resources: [
                .copy("Fixtures")
            ]
        ),
    ]
)

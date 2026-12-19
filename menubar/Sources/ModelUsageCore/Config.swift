import Foundation

// MARK: - Configuration Models

public struct ColumnConfig: Codable, Sendable, Equatable {
    public var label: String
    public var provider: String
    public var window: String
    public var metric: String // "remainingPercent" or "usd"
    public var field: String? // e.g. "remaining"
    public var title: String?
    public var enabled: Bool?
    public var order: Int?
    public var fiveHourWindow: String?
    /// Extra dropdown sub-rows under this column, in order. Missing windows are skipped.
    public var details: [DetailRowConfig]?

    public init(
        label: String,
        provider: String,
        window: String,
        metric: String = "remainingPercent",
        field: String? = "remaining",
        title: String? = nil,
        enabled: Bool? = true,
        order: Int? = nil,
        fiveHourWindow: String? = nil,
        details: [DetailRowConfig]? = nil
    ) {
        self.label = label
        self.provider = provider
        self.window = window
        self.metric = metric
        self.field = field
        self.title = title
        self.enabled = enabled
        self.order = order
        self.fiveHourWindow = fiveHourWindow
        self.details = details
    }
}

public struct DetailRowConfig: Codable, Sendable, Equatable {
    /// Window id; a trailing `*` matches every window id with that prefix.
    public var window: String
    /// Row title; defaults to the window's own label.
    public var title: String?

    public init(window: String, title: String? = nil) {
        self.window = window
        self.title = title
    }
}

public struct ExtraWindowConfig: Codable, Sendable, Equatable {
    public var provider: String
    public var window: String
    public var label: String?
    public var title: String?

    public init(provider: String, window: String, label: String? = nil, title: String? = nil) {
        self.provider = provider
        self.window = window
        self.label = label
        self.title = title
    }
}

public struct ThresholdsConfig: Codable, Sendable, Equatable {
    public var green: Double = 30.0
    public var orange: Double = 10.0

    public init(green: Double = 30.0, orange: Double = 10.0) {
        self.green = green
        self.orange = orange
    }

    public static let `default` = ThresholdsConfig()
}

public struct NotificationsConfig: Codable, Sendable, Equatable {
    public var enabled: Bool = true
    public var belowPercent: Double = 10.0

    public init(enabled: Bool = true, belowPercent: Double = 10.0) {
        self.enabled = enabled
        self.belowPercent = belowPercent
    }

    public static let `default` = NotificationsConfig()
}

public struct LayoutConfig: Codable, Sendable, Equatable {
    public var gap: Double = 10.0
    public var paddingX: Double = 3.0
    public var slotGap: Double = 3.0
    public var internalPadding: Double = 1.0
    public var labelFontSize: Double = 8.5
    public var valueFontSize: Double = 9.0
    public var countdownFontSize: Double = 8.0
    /// "text" (two text rows) or "bars" (5-hour text plus 5-hour and weekly bars).
    public var style: String?

    public var usesBars: Bool { style?.lowercased() == "bars" }

    public init(
        gap: Double = 10.0,
        paddingX: Double = 3.0,
        slotGap: Double = 3.0,
        internalPadding: Double = 1.0,
        labelFontSize: Double = 8.5,
        valueFontSize: Double = 9.0,
        countdownFontSize: Double = 8.0,
        style: String? = nil
    ) {
        self.gap = gap
        self.paddingX = paddingX
        self.slotGap = slotGap
        self.internalPadding = internalPadding
        self.labelFontSize = labelFontSize
        self.valueFontSize = valueFontSize
        self.countdownFontSize = countdownFontSize
        self.style = style
    }

    public static let `default` = LayoutConfig()
}

public struct MenubarConfig: Codable, Sendable, Equatable {
    public var endpoint: String = "http://127.0.0.1:17321"
    public var pollSeconds: Double = 60.0
    public var timeZone: String = "system"
    public var thresholds: ThresholdsConfig = ThresholdsConfig()
    public var notifications: NotificationsConfig = NotificationsConfig()
    public var columns: [ColumnConfig] = MenubarConfig.defaultColumns
    public var menuExtraWindows: [ExtraWindowConfig] = []
    public var layout: LayoutConfig = LayoutConfig()
    /// Column labels to hide without restating the whole `columns` array.
    public var hiddenColumns: [String]?

    public static let `default` = MenubarConfig()

    public static let defaultColumns: [ColumnConfig] = [
        ColumnConfig(label: "OAI", provider: "codex", window: "codex-primary", metric: "remainingPercent", field: "remaining", title: "OpenAI Codex"),
        ColumnConfig(label: "CC", provider: "claude", window: "claude-weekly", metric: "remainingPercent", field: "remaining", title: "Claude Code", fiveHourWindow: "claude-five-hour", details: [
            DetailRowConfig(window: "claude-weekly-scoped-*"),
            DetailRowConfig(window: "claude-weekly-opus", title: "Opus weekly"),
            DetailRowConfig(window: "claude-weekly-sonnet", title: "Sonnet weekly"),
            DetailRowConfig(window: "claude-extra-usage", title: "Extra usage"),
            DetailRowConfig(window: "claude-extra-balance", title: "Extra balance")
        ]),
        ColumnConfig(label: "GRK", provider: "grok", window: "grok-included-allowance", metric: "remainingPercent", field: "remaining", title: "Grok", details: [
            DetailRowConfig(window: "grok-prepaid", title: "Prepaid credits"),
            DetailRowConfig(window: "grok-on-demand", title: "On-demand"),
            DetailRowConfig(window: "grok-local-tokens"),
            DetailRowConfig(window: "grok-local-model-*")
        ]),
        ColumnConfig(label: "GEM", provider: "gemini", window: "agy-gemini-weekly", metric: "remainingPercent", field: "remaining", title: "Google Gemini", fiveHourWindow: "agy-gemini-5h", details: [
            DetailRowConfig(window: "agy-claudegpt-weekly", title: "Claude/GPT weekly"),
            DetailRowConfig(window: "agy-claudegpt-5h", title: "Claude/GPT 5-hour")
        ]),
        ColumnConfig(label: "OR", provider: "openrouter", window: "openrouter-account-credits", metric: "usd", field: "remaining", title: "OpenRouter")
    ]

    public static let defaultExtraWindows: [ExtraWindowConfig] = []

    public init(
        endpoint: String = "http://127.0.0.1:17321",
        pollSeconds: Double = 60.0,
        timeZone: String = "system",
        thresholds: ThresholdsConfig = ThresholdsConfig(),
        notifications: NotificationsConfig = NotificationsConfig(),
        columns: [ColumnConfig] = MenubarConfig.defaultColumns,
        menuExtraWindows: [ExtraWindowConfig] = MenubarConfig.defaultExtraWindows,
        layout: LayoutConfig = LayoutConfig(),
        hiddenColumns: [String]? = nil
    ) {
        self.endpoint = endpoint
        self.pollSeconds = pollSeconds
        self.timeZone = timeZone
        self.thresholds = thresholds
        self.notifications = notifications
        self.columns = columns
        self.menuExtraWindows = menuExtraWindows
        self.layout = layout
        self.hiddenColumns = hiddenColumns
    }

    public var resolvedTimeZone: TimeZone {
        if timeZone.lowercased() == "system" || timeZone.isEmpty {
            return .current
        }
        return TimeZone(identifier: timeZone) ?? .current
    }

    public var activeColumns: [ColumnConfig] {
        let hidden = Set(hiddenColumns ?? [])
        let active = columns.filter { ($0.enabled ?? true) && !hidden.contains($0.label) }
        if active.contains(where: { $0.order != nil }) {
            return active.sorted { ($0.order ?? 0) < ($1.order ?? 0) }
        }
        return active
    }
}

// MARK: - Config Loader

public struct ConfigLoadResult: Sendable {
    public let config: MenubarConfig
    public let error: String?
    public let userConfigPath: String?

    public init(config: MenubarConfig, error: String? = nil, userConfigPath: String? = nil) {
        self.config = config
        self.error = error
        self.userConfigPath = userConfigPath
    }
}

public enum ConfigLoader {
    private struct ValidationError: LocalizedError {
        let message: String
        var errorDescription: String? { message }
    }

    private static func validate(_ config: MenubarConfig) throws {
        guard let endpoint = URLComponents(string: config.endpoint),
              ["http", "https"].contains(endpoint.scheme?.lowercased() ?? ""),
              endpoint.host != nil else {
            throw ValidationError(message: "menubar.endpoint must be an http or https URL")
        }
        guard config.pollSeconds.isFinite, config.pollSeconds > 0 else {
            throw ValidationError(message: "menubar.pollSeconds must be greater than zero")
        }
        guard config.timeZone.lowercased() == "system" || TimeZone(identifier: config.timeZone) != nil else {
            throw ValidationError(message: "menubar.timeZone must be system or a valid time zone identifier")
        }
        guard config.thresholds.green.isFinite, config.thresholds.orange.isFinite,
              (0...100).contains(config.thresholds.orange),
              (0...100).contains(config.thresholds.green),
              config.thresholds.orange <= config.thresholds.green else {
            throw ValidationError(message: "menubar.thresholds must satisfy 0 <= orange <= green <= 100")
        }
        guard config.notifications.belowPercent.isFinite,
              (0...100).contains(config.notifications.belowPercent) else {
            throw ValidationError(message: "menubar.notifications.belowPercent must be between 0 and 100")
        }
        guard !config.columns.isEmpty else {
            throw ValidationError(message: "menubar.columns must not be empty")
        }
        for column in config.columns {
            guard !column.label.isEmpty, !column.provider.isEmpty, !column.window.isEmpty,
                  ["remainingpercent", "usd"].contains(column.metric.lowercased()) else {
                throw ValidationError(message: "each menubar column needs label, provider, window, and a supported metric")
            }
        }
        for column in config.columns {
            for detail in column.details ?? [] where detail.window.isEmpty || detail.window == "*" {
                throw ValidationError(message: "each menubar column detail needs a window id or prefix*")
            }
        }
        if let style = config.layout.style, !["text", "bars"].contains(style.lowercased()) {
            throw ValidationError(message: "menubar.layout.style must be text or bars")
        }
        guard !config.activeColumns.isEmpty else {
            throw ValidationError(message: "menubar.hiddenColumns must leave at least one column")
        }
        for extra in config.menuExtraWindows where extra.provider.isEmpty || extra.window.isEmpty {
            throw ValidationError(message: "each menubar extra window needs provider and window")
        }
        let layoutValues = [
            config.layout.gap, config.layout.paddingX, config.layout.slotGap,
            config.layout.internalPadding, config.layout.labelFontSize,
            config.layout.valueFontSize, config.layout.countdownFontSize
        ]
        guard layoutValues.allSatisfy({ $0.isFinite && $0 >= 0 }),
              config.layout.labelFontSize > 0,
              config.layout.valueFontSize > 0,
              config.layout.countdownFontSize > 0 else {
            throw ValidationError(message: "menubar layout values must be finite and font sizes must be positive")
        }
    }

    /// Recursively deep merges two dictionary structures.
    /// Dictionaries are merged key by key.
    /// Arrays and primitives in override replace base values wholesale.
    public static func deepMerge(base: [String: Any], override: [String: Any]) -> [String: Any] {
        var result = base
        for (key, overrideValue) in override {
            if let overrideDict = overrideValue as? [String: Any],
               let baseDict = result[key] as? [String: Any] {
                result[key] = deepMerge(base: baseDict, override: overrideDict)
            } else {
                result[key] = overrideValue
            }
        }
        return result
    }

    /// Extracts the "menubar" dictionary section from root JSON if present,
    /// otherwise returns the dictionary itself.
    public static func extractMenubarSection(from dict: [String: Any]) -> [String: Any] {
        if let menubar = dict["menubar"] as? [String: Any] {
            return menubar
        }
        return dict
    }

    /// Resolves the user config path from:
    /// 1. Explicit override argument
    /// 2. MODELUSAGE_CONFIG environment variable
    /// 3. --config <path> command line argument
    /// 4. ~/Library/Application Support/ModelUsage/config.json
    public static func resolveUserConfigPath(
        overridePath: String? = nil,
        arguments: [String] = CommandLine.arguments,
        environment: [String: String] = ProcessInfo.processInfo.environment
    ) -> String {
        if let overridePath, !overridePath.isEmpty {
            return overridePath
        }
        if let envPath = environment["MODELUSAGE_CONFIG"], !envPath.isEmpty {
            return envPath
        }
        if let idx = arguments.firstIndex(of: "--config"), idx + 1 < arguments.count {
            return arguments[idx + 1]
        }
        let appSupport = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/ModelUsage/config.json")
        return appSupport.path
    }

    /// Encodes MenubarConfig into a dictionary representation.
    public static func configToDictionary(_ config: MenubarConfig) -> [String: Any] {
        guard let data = try? JSONEncoder().encode(config),
              let dict = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return [:]
        }
        return dict
    }

    /// Decodes a dictionary into a MenubarConfig.
    public static func dictionaryToConfig(_ dict: [String: Any]) throws -> MenubarConfig {
        let data = try JSONSerialization.data(withJSONObject: dict, options: [])
        let decoder = JSONDecoder()
        let config = try decoder.decode(MenubarConfig.self, from: data)
        try validate(config)
        return config
    }

    /// Loads the MenubarConfig following the layered precedence:
    /// (d) compiled-in defaults
    /// (c) defaults.json bundled into app resources (or passed via bundledDefaultsURL)
    /// (b)/(a) user config at userConfigPath deep-merged over (c)/(d)
    ///
    /// If an invalid config is encountered, falls back to defaults and returns an error message.
    public static func load(
        userConfigPath: String? = nil,
        bundledDefaultsURL: URL? = nil,
        arguments: [String] = CommandLine.arguments,
        environment: [String: String] = ProcessInfo.processInfo.environment
    ) -> ConfigLoadResult {
        // (d) Compiled-in defaults dictionary
        var baseDict = configToDictionary(MenubarConfig.default)
        var bundledError: String?

        // (c) Bundled defaults.json if available
        let bundleURL = bundledDefaultsURL
            ?? Bundle.main.url(forResource: "defaults", withExtension: "json")
        if let bundleURL {
            do {
                let bundleData = try Data(contentsOf: bundleURL)
                guard let bundleObj = try JSONSerialization.jsonObject(with: bundleData) as? [String: Any] else {
                    throw ValidationError(message: "bundled defaults root JSON is not an object")
                }
                let bundledMenubar = extractMenubarSection(from: bundleObj)
                baseDict = deepMerge(base: baseDict, override: bundledMenubar)
            } catch {
                bundledError = "Invalid bundled defaults: \(error.localizedDescription)"
            }
        }

        let resolvedPath = resolveUserConfigPath(
            overridePath: userConfigPath,
            arguments: arguments,
            environment: environment
        )

        // Check if user config file exists
        let fileManager = FileManager.default
        guard fileManager.fileExists(atPath: resolvedPath) else {
            // No user override file; decode baseDict
            do {
                let config = try dictionaryToConfig(baseDict)
                return ConfigLoadResult(config: config, error: bundledError, userConfigPath: resolvedPath)
            } catch {
                return ConfigLoadResult(
                    config: .default,
                    error: "Invalid bundled config schema: \(error.localizedDescription)",
                    userConfigPath: resolvedPath
                )
            }
        }

        // Try reading user config file
        let userData: Data
        do {
            userData = try Data(contentsOf: URL(fileURLWithPath: resolvedPath))
        } catch {
            let fallback = (try? dictionaryToConfig(baseDict)) ?? .default
            return ConfigLoadResult(
                config: fallback,
                error: "Could not read config file: \(error.localizedDescription)",
                userConfigPath: resolvedPath
            )
        }

        // Try parsing user JSON
        let userObj: Any
        do {
            userObj = try JSONSerialization.jsonObject(with: userData, options: [])
        } catch {
            let fallback = (try? dictionaryToConfig(baseDict)) ?? .default
            return ConfigLoadResult(
                config: fallback,
                error: "Invalid JSON in config: \(error.localizedDescription)",
                userConfigPath: resolvedPath
            )
        }

        guard let userDict = userObj as? [String: Any] else {
            let fallback = (try? dictionaryToConfig(baseDict)) ?? .default
            return ConfigLoadResult(
                config: fallback,
                error: "Root JSON is not an object",
                userConfigPath: resolvedPath
            )
        }

        let userMenubar = extractMenubarSection(from: userDict)
        let mergedDict = deepMerge(base: baseDict, override: userMenubar)

        do {
            let config = try dictionaryToConfig(mergedDict)
            return ConfigLoadResult(config: config, error: bundledError, userConfigPath: resolvedPath)
        } catch {
            let fallback = (try? dictionaryToConfig(baseDict)) ?? .default
            return ConfigLoadResult(
                config: fallback,
                error: "Invalid config schema: \(error.localizedDescription)",
                userConfigPath: resolvedPath
            )
        }
    }

    /// Merges raw JSON data directly over base defaults (useful for testing or in-memory configs).
    public static func load(
        jsonData: Data,
        baseConfig: MenubarConfig = .default
    ) -> ConfigLoadResult {
        let baseDict = configToDictionary(baseConfig)
        do {
            let userObj = try JSONSerialization.jsonObject(with: jsonData, options: [])
            guard let userDict = userObj as? [String: Any] else {
                return ConfigLoadResult(
                    config: baseConfig,
                    error: "Root JSON is not an object",
                    userConfigPath: nil
                )
            }
            let userMenubar = extractMenubarSection(from: userDict)
            let mergedDict = deepMerge(base: baseDict, override: userMenubar)
            let config = try dictionaryToConfig(mergedDict)
            return ConfigLoadResult(config: config, error: nil, userConfigPath: nil)
        } catch {
            return ConfigLoadResult(
                config: baseConfig,
                error: "Invalid JSON in config: \(error.localizedDescription)",
                userConfigPath: nil
            )
        }
    }
}

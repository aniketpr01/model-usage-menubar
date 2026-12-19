import AppKit
import Foundation

// MARK: - API Decodable Types

public struct UsageResponse: Decodable, Sendable {
    public let generatedAt: String?
    public let stale: Bool?
    public let loading: Bool?
    public let providers: [UsageProvider]

    public init(
        generatedAt: String? = nil,
        stale: Bool? = nil,
        loading: Bool? = nil,
        providers: [UsageProvider] = []
    ) {
        self.generatedAt = generatedAt
        self.stale = stale
        self.loading = loading
        self.providers = providers
    }

    // Lenient: a missing/null `providers` must not fail the whole snapshot.
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        generatedAt = try? c.decodeIfPresent(String.self, forKey: .generatedAt)
        stale = try? c.decodeIfPresent(Bool.self, forKey: .stale)
        loading = try? c.decodeIfPresent(Bool.self, forKey: .loading)
        providers = (try? c.decodeIfPresent([UsageProvider].self, forKey: .providers)) ?? []
    }

    private enum CodingKeys: String, CodingKey {
        case generatedAt, stale, loading, providers
    }
}

public struct UsageProvider: Decodable, Sendable {
    public let id: String
    public let title: String
    public let status: String
    public let stale: Bool?
    public let error: String?
    public let windows: [UsageWindow]

    public init(
        id: String,
        title: String,
        status: String,
        stale: Bool? = nil,
        error: String? = nil,
        windows: [UsageWindow] = []
    ) {
        self.id = id
        self.title = title
        self.status = status
        self.stale = stale
        self.error = error
        self.windows = windows
    }

    // Lenient: a null title/status/windows on any provider (including ones we
    // don't display) must not make the whole response undecodable.
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        title = (try? c.decodeIfPresent(String.self, forKey: .title)) ?? ""
        status = (try? c.decodeIfPresent(String.self, forKey: .status)) ?? "unknown"
        stale = try? c.decodeIfPresent(Bool.self, forKey: .stale)
        error = try? c.decodeIfPresent(String.self, forKey: .error)
        windows = (try? c.decodeIfPresent([UsageWindow].self, forKey: .windows)) ?? []
    }

    private enum CodingKeys: String, CodingKey {
        case id, title, status, stale, error, windows
    }
}

public struct UsageWindow: Decodable, Sendable {
    public let id: String
    public let label: String
    public let usedPercent: Double?
    public let remainingPercent: Double?
    public let resetsAt: String?
    public let used: Double?
    public let total: Double?
    public let remaining: Double?
    public let unit: String?
    public let estimatedCostUsd: Double?

    public init(
        id: String,
        label: String,
        usedPercent: Double?,
        remainingPercent: Double? = nil,
        resetsAt: String? = nil,
        used: Double? = nil,
        total: Double? = nil,
        remaining: Double? = nil,
        unit: String? = nil,
        estimatedCostUsd: Double? = nil
    ) {
        self.id = id
        self.label = label
        self.usedPercent = usedPercent
        self.remainingPercent = remainingPercent
        self.resetsAt = resetsAt
        self.used = used
        self.total = total
        self.remaining = remaining
        self.unit = unit
        self.estimatedCostUsd = estimatedCostUsd
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decodeIfPresent(String.self, forKey: .id)) ?? ""
        label = (try? c.decodeIfPresent(String.self, forKey: .label)) ?? ""
        usedPercent = try? c.decodeIfPresent(Double.self, forKey: .usedPercent)
        remainingPercent = try? c.decodeIfPresent(Double.self, forKey: .remainingPercent)
        resetsAt = try? c.decodeIfPresent(String.self, forKey: .resetsAt)
        used = try? c.decodeIfPresent(Double.self, forKey: .used)
        total = try? c.decodeIfPresent(Double.self, forKey: .total)
        remaining = try? c.decodeIfPresent(Double.self, forKey: .remaining)
        unit = try? c.decodeIfPresent(String.self, forKey: .unit)
        estimatedCostUsd = try? c.decodeIfPresent(Double.self, forKey: .estimatedCostUsd)
    }

    private enum CodingKeys: String, CodingKey {
        case id, label, usedPercent, remainingPercent, resetsAt, used, total, remaining, unit, estimatedCostUsd
    }
}

// MARK: - Domain Models

public struct ProviderSlot: Sendable, Equatable {
    public let label: String
    public let providerId: String
    public let windowId: String
    public let defaultTitle: String
    public let isCredits: Bool

    public init(
        label: String,
        providerId: String,
        windowId: String,
        defaultTitle: String,
        isCredits: Bool = false
    ) {
        self.label = label
        self.providerId = providerId
        self.windowId = windowId
        self.defaultTitle = defaultTitle
        self.isCredits = isCredits
    }

    public init(column: ColumnConfig) {
        self.label = column.label
        self.providerId = column.provider
        self.windowId = column.window
        self.defaultTitle = column.title ?? column.label
        self.isCredits = (column.metric.lowercased() == "usd")
    }

    public static let allSlots: [ProviderSlot] = [
        ProviderSlot(label: "OAI", providerId: "codex", windowId: "codex-primary", defaultTitle: "OpenAI Codex"),
        ProviderSlot(label: "CC", providerId: "claude", windowId: "claude-weekly", defaultTitle: "Claude Code"),
        ProviderSlot(label: "GRK", providerId: "grok", windowId: "grok-included-allowance", defaultTitle: "Grok"),
        ProviderSlot(label: "GEM", providerId: "gemini", windowId: "agy-gemini-weekly", defaultTitle: "Google Gemini"),
        ProviderSlot(label: "OR", providerId: "openrouter", windowId: "openrouter-account-credits", defaultTitle: "OpenRouter", isCredits: true)
    ]
}

public enum RemainingColor: Sendable, Equatable {
    case green
    case orange
    case red
    case neutral

    public static func color(for remainingInt: Int?, thresholds: ThresholdsConfig = .default) -> RemainingColor {
        guard let rem = remainingInt else { return .neutral }
        if Double(rem) >= thresholds.green {
            return .green
        } else if Double(rem) >= thresholds.orange {
            return .orange
        } else {
            return .red
        }
    }

    @MainActor
    public func nsColor(for appearance: NSAppearance? = nil) -> NSColor {
        let effective = appearance ?? NSAppearance.currentDrawing()
        var result: NSColor = .labelColor
        effective.performAsCurrentDrawingAppearance {
            switch self {
            case .green:
                result = NSColor.systemGreen
            case .orange:
                result = NSColor.systemOrange
            case .red:
                result = NSColor.systemRed
            case .neutral:
                result = NSColor.labelColor
            }
        }
        return result
    }
}

public struct ProviderUsageItem: Sendable, Equatable {
    public let slot: ProviderSlot
    public let rawPercent: Double?
    public let percentInt: Int? // Remaining percent integer (0...100)
    public let displayValue: String
    public let countdown: String?
    public let remainingColor: RemainingColor
    public let resetsAtDate: Date?
    public let resetFormattedIST: String?
    public let displayTitle: String
    public let status: String
    public let isStale: Bool
    public let error: String?
    public let remainingCredits: Double?
    public let usedCredits: Double?
    public let totalCredits: Double?

    // Backwards compatibility property for tests expecting displayPercent
    public var displayPercent: String {
        return displayValue
    }

    public var isHighUsage: Bool {
        return remainingColor == .red
    }

    public init(
        slot: ProviderSlot,
        rawPercent: Double?,
        percentInt: Int?,
        displayValue: String,
        countdown: String? = nil,
        remainingColor: RemainingColor = .neutral,
        resetsAtDate: Date?,
        resetFormattedIST: String?,
        displayTitle: String,
        status: String,
        isStale: Bool = false,
        error: String? = nil,
        remainingCredits: Double? = nil,
        usedCredits: Double? = nil,
        totalCredits: Double? = nil
    ) {
        self.slot = slot
        self.rawPercent = rawPercent
        self.percentInt = percentInt
        self.displayValue = displayValue
        self.countdown = countdown
        self.remainingColor = remainingColor
        self.resetsAtDate = resetsAtDate
        self.resetFormattedIST = resetFormattedIST
        self.displayTitle = displayTitle
        self.status = status
        self.isStale = isStale
        self.error = error
        self.remainingCredits = remainingCredits
        self.usedCredits = usedCredits
        self.totalCredits = totalCredits
    }
}

public struct ExtraWindowUsageItem: Sendable, Equatable {
    public let providerId: String
    public let windowId: String
    public let displayTitle: String
    public let percentInt: Int?
    public let displayValue: String
    public let countdown: String?
    public let resetFormatted: String?
    public let status: String
    public let remainingColor: RemainingColor
    /// Ready-made value for non-percent rows (USD, tokens), e.g. "$1.25 used".
    public let valueText: String?

    public init(
        providerId: String,
        windowId: String,
        displayTitle: String,
        percentInt: Int?,
        displayValue: String,
        countdown: String?,
        resetFormatted: String?,
        status: String = "ok",
        remainingColor: RemainingColor = .neutral,
        valueText: String? = nil
    ) {
        self.providerId = providerId
        self.windowId = windowId
        self.displayTitle = displayTitle
        self.percentInt = percentInt
        self.displayValue = displayValue
        self.countdown = countdown
        self.resetFormatted = resetFormatted
        self.status = status
        self.remainingColor = remainingColor
        self.valueText = valueText
    }
}

public struct UsageData: Sendable, Equatable {
    public let generatedAt: Date?
    public let isStale: Bool
    public let isLoading: Bool
    public let isUnreachable: Bool
    public let items: [ProviderUsageItem]
    public let extraItems: [ExtraWindowUsageItem]
    /// One optional, config-driven 5-hour sub-row per main item, in matching order.
    public let fiveHourItems: [ExtraWindowUsageItem?]
    /// Config-driven dropdown sub-rows per main item, in matching order.
    public let detailItems: [[ExtraWindowUsageItem]]
    public let configError: String?

    public init(
        generatedAt: Date?,
        isStale: Bool,
        isLoading: Bool,
        isUnreachable: Bool = false,
        items: [ProviderUsageItem],
        extraItems: [ExtraWindowUsageItem] = [],
        fiveHourItems: [ExtraWindowUsageItem?] = [],
        detailItems: [[ExtraWindowUsageItem]] = [],
        configError: String? = nil
    ) {
        self.generatedAt = generatedAt
        self.isStale = isStale
        self.isLoading = isLoading
        self.isUnreachable = isUnreachable
        self.items = items
        self.extraItems = extraItems
        self.fiveHourItems = fiveHourItems
        self.detailItems = detailItems
        self.configError = configError
    }

    public static func initialPlaceholder(config: MenubarConfig = .default) -> UsageData {
        let activeCols = config.activeColumns
        let slots = activeCols.isEmpty ? ProviderSlot.allSlots : activeCols.map { ProviderSlot(column: $0) }
        let items = slots.map { slot in
            ProviderUsageItem(
                slot: slot,
                rawPercent: nil,
                percentInt: nil,
                displayValue: "\u{2013}",
                countdown: nil,
                remainingColor: .neutral,
                resetsAtDate: nil,
                resetFormattedIST: nil,
                displayTitle: slot.defaultTitle,
                status: "loading",
                isStale: false
            )
        }
        let extraItems = config.menuExtraWindows.map { extra in
            ExtraWindowUsageItem(
                providerId: extra.provider,
                windowId: extra.window,
                displayTitle: extra.title ?? extra.label ?? "\(extra.provider) \(extra.window)",
                percentInt: nil,
                displayValue: "\u{2013}",
                countdown: nil,
                resetFormatted: nil,
                status: "loading"
            )
        }
        return UsageData(
            generatedAt: nil,
            isStale: false,
            isLoading: true,
            isUnreachable: false,
            items: items,
            extraItems: extraItems,
            fiveHourItems: Array(repeating: nil, count: items.count),
            configError: nil
        )
    }

    public static func unreachable(lastKnown: UsageData? = nil, config: MenubarConfig = .default) -> UsageData {
        if let last = lastKnown {
            return UsageData(
                generatedAt: last.generatedAt,
                isStale: true,
                isLoading: false,
                isUnreachable: true,
                items: last.items,
                extraItems: last.extraItems,
                fiveHourItems: last.fiveHourItems,
                detailItems: last.detailItems,
                configError: last.configError
            )
        }
        let activeCols = config.activeColumns
        let slots = activeCols.isEmpty ? ProviderSlot.allSlots : activeCols.map { ProviderSlot(column: $0) }
        let items = slots.map { slot in
            ProviderUsageItem(
                slot: slot,
                rawPercent: nil,
                percentInt: nil,
                displayValue: "\u{2013}",
                countdown: nil,
                remainingColor: .neutral,
                resetsAtDate: nil,
                resetFormattedIST: nil,
                displayTitle: slot.defaultTitle,
                status: "unreachable",
                isStale: true
            )
        }
        let extraItems = config.menuExtraWindows.map { extra in
            ExtraWindowUsageItem(
                providerId: extra.provider,
                windowId: extra.window,
                displayTitle: extra.title ?? extra.label ?? "\(extra.provider) \(extra.window)",
                percentInt: nil,
                displayValue: "\u{2013}",
                countdown: nil,
                resetFormatted: nil,
                status: "unreachable"
            )
        }
        return UsageData(
            generatedAt: nil,
            isStale: true,
            isLoading: false,
            isUnreachable: true,
            items: items,
            extraItems: extraItems,
            fiveHourItems: Array(repeating: nil, count: items.count),
            configError: nil
        )
    }
}

// MARK: - Mapper & Formatters

public enum UsageMapper {
    public static func parse(jsonData: Data) throws -> UsageResponse {
        let decoder = JSONDecoder()
        return try decoder.decode(UsageResponse.self, from: jsonData)
    }

    public static func map(
        response: UsageResponse,
        lastKnown: UsageData? = nil,
        now: Date = Date(),
        config: MenubarConfig = .default
    ) -> UsageData {
        let generatedAt = response.generatedAt.flatMap { parseISO8601($0) }
        let isStale = response.stale ?? false
        let isLoading = response.loading ?? false

        let activeCols = config.activeColumns
        let slots = activeCols.isEmpty ? ProviderSlot.allSlots : activeCols.map { ProviderSlot(column: $0) }

        var items: [ProviderUsageItem] = []
        for slot in slots {
            let provider = response.providers.first { $0.id == slot.providerId }
            let status = provider?.status.lowercased() ?? "unknown"
            let isProviderStale = (status == "stale") || (status == "loading") || (provider?.stale == true)
            let isUsable = (status == "ok") || (status == "stale") || (status == "loading")
            let window = provider?.windows.first { $0.id == slot.windowId }

            let title = providerTitle(for: slot, provider: provider)
            let prevItem = lastKnown?.items.first(where: { $0.slot.providerId == slot.providerId && $0.slot.windowId == slot.windowId })

            if slot.isCredits {
                // OpenRouter USD remaining credits
                let remaining: Double?
                if isUsable, let rem = window?.remaining {
                    remaining = rem
                } else if status == "loading", let prevRem = prevItem?.remainingCredits {
                    remaining = prevRem
                } else {
                    remaining = nil
                }

                let displayVal = formatUSD(remaining)
                items.append(ProviderUsageItem(
                    slot: slot,
                    rawPercent: nil,
                    percentInt: nil,
                    displayValue: displayVal,
                    countdown: nil,
                    remainingColor: .neutral,
                    resetsAtDate: nil,
                    resetFormattedIST: nil,
                    displayTitle: title,
                    status: provider?.status ?? "unknown",
                    isStale: isProviderStale,
                    error: provider?.error,
                    remainingCredits: remaining,
                    usedCredits: isUsable && window != nil ? window?.used
                        : (status == "loading" ? prevItem?.usedCredits : nil),
                    totalCredits: isUsable && window != nil ? window?.total
                        : (status == "loading" ? prevItem?.totalCredits : nil)
                ))
            } else {
                // Percent columns: OAI, CC, GRK, GEM, etc. (show REMAINING %)
                let rawRemaining: Double?
                if isUsable, let w = window {
                    if let rem = w.remainingPercent {
                        rawRemaining = rem
                    } else if let used = w.usedPercent {
                        rawRemaining = 100.0 - used
                    } else {
                        rawRemaining = nil
                    }
                } else {
                    rawRemaining = nil
                }

                let remainingInt: Int?
                let displayVal: String
                let remColor: RemainingColor

                if let rawRem = rawRemaining {
                    let clamped = max(0.0, min(100.0, rawRem))
                    let rInt = Int(clamped.rounded())
                    remainingInt = rInt
                    displayVal = "\(rInt)%"
                    remColor = RemainingColor.color(for: rInt, thresholds: config.thresholds)
                } else if status == "loading", let prev = prevItem, let prevInt = prev.percentInt {
                    // Treat loading status like stale: show last known value from previous snapshot
                    remainingInt = prevInt
                    displayVal = "\(prevInt)%"
                    remColor = RemainingColor.color(for: prevInt, thresholds: config.thresholds)
                } else {
                    remainingInt = nil
                    displayVal = "\u{2013}"
                    remColor = .neutral
                }

                // Only a loading provider inherits the previous reset time; an error/unavailable
                // provider must not keep a countdown next to its en dash.
                let resetsAtDate = window?.resetsAt.flatMap { parseISO8601($0) }
                    ?? (status == "loading" ? prevItem?.resetsAtDate : nil)
                let countdown = formatCountdown(from: resetsAtDate, relativeTo: now)
                let resetFormatted = resetsAtDate.map { formatResetDate($0, timeZone: config.resolvedTimeZone) }

                items.append(ProviderUsageItem(
                    slot: slot,
                    rawPercent: rawRemaining,
                    percentInt: remainingInt,
                    displayValue: displayVal,
                    countdown: countdown,
                    remainingColor: remColor,
                    resetsAtDate: resetsAtDate,
                    resetFormattedIST: resetFormatted,
                    displayTitle: title,
                    status: provider?.status ?? "unknown",
                    isStale: isProviderStale,
                    error: provider?.error
                ))
            }
        }

        // Map one optional 5-hour sub-row for every main column. Explicit config wins;
        // auto-detection is only a fallback for columns without fiveHourWindow.
        let columnsByIndex = activeCols.isEmpty ? MenubarConfig.defaultColumns : activeCols
        var fiveHourItems: [ExtraWindowUsageItem?] = []
        for (index, slot) in slots.enumerated() {
            let provider = response.providers.first { $0.id == slot.providerId }
            let configured = index < columnsByIndex.count ? columnsByIndex[index].fiveHourWindow : nil
            let window: UsageWindow?
            if let configured, !configured.isEmpty {
                window = provider?.windows.first { $0.id == configured }
            } else {
                // Never pick the column's own window or one already shown as a menuExtraWindows row.
                let excluded = Set([slot.windowId] + config.menuExtraWindows
                    .filter { $0.provider == slot.providerId }.map(\.window))
                window = autoDetectedFiveHourWindow(
                    for: slot,
                    windows: (provider?.windows ?? []).filter { !excluded.contains($0.id) }
                )
            }
            fiveHourItems.append(window.flatMap {
                mapExtraWindow(provider: provider, window: $0, title: "5-hour", now: now, config: config)
            })
        }

        var detailItems: [[ExtraWindowUsageItem]] = []
        for (index, slot) in slots.enumerated() {
            let provider = response.providers.first { $0.id == slot.providerId }
            let status = provider?.status.lowercased() ?? "unknown"
            let details = index < columnsByIndex.count ? (columnsByIndex[index].details ?? []) : []
            guard let provider, ["ok", "stale", "loading"].contains(status) else {
                detailItems.append([])
                continue
            }
            var rows: [ExtraWindowUsageItem] = []
            var seen = Set<String>()
            for detail in details {
                let matches: [UsageWindow]
                if detail.window.hasSuffix("*") {
                    let prefix = String(detail.window.dropLast())
                    matches = provider.windows.filter { $0.id.hasPrefix(prefix) }
                } else {
                    matches = provider.windows.filter { $0.id == detail.window }
                }
                for window in matches where !seen.contains(window.id) {
                    seen.insert(window.id)
                    let title = nonEmpty(detail.title) ?? nonEmpty(window.label) ?? window.id
                    if let row = mapDetailWindow(provider: provider, window: window, title: title, now: now, config: config) {
                        rows.append(row)
                    }
                }
            }
            detailItems.append(rows)
        }

        // Arbitrary, standalone dropdown rows remain supported.
        var extraItems: [ExtraWindowUsageItem] = []
        for extra in config.menuExtraWindows {
            let provider = response.providers.first { $0.id == extra.provider }
            let status = provider?.status.lowercased() ?? "unknown"
            let isUsable = (status == "ok") || (status == "stale") || (status == "loading")
            let window = provider?.windows.first { $0.id == extra.window }

            let rawRem: Double?
            if isUsable, let w = window {
                if let rem = w.remainingPercent {
                    rawRem = rem
                } else if let used = w.usedPercent {
                    rawRem = 100.0 - used
                } else {
                    rawRem = nil
                }
            } else {
                rawRem = nil
            }

            let rInt = rawRem.map { Int(max(0.0, min(100.0, $0)).rounded()) }
            let displayVal = rInt.map { "\($0)%" } ?? "\u{2013}"
            let resetsAtDate = isUsable ? window?.resetsAt.flatMap({ parseISO8601($0) }) : nil
            let countdown = formatCountdown(from: resetsAtDate, relativeTo: now)
            let resetFormatted = resetsAtDate.map { formatResetDate($0, timeZone: config.resolvedTimeZone) }

            let title: String
            if let customTitle = extra.title, !customTitle.isEmpty {
                title = customTitle
            } else if let label = extra.label, !label.isEmpty {
                // config/defaults.json gives the full row name as `label` (e.g. "Claude 5-hour").
                title = label
            } else if let pTitle = provider?.title, !pTitle.isEmpty {
                title = "\(pTitle) \(extra.window)"
            } else {
                title = "\(extra.provider) \(extra.window)"
            }

            extraItems.append(ExtraWindowUsageItem(
                providerId: extra.provider,
                windowId: extra.window,
                displayTitle: title,
                percentInt: rInt,
                displayValue: displayVal,
                countdown: countdown,
                resetFormatted: resetFormatted,
                status: status,
                remainingColor: RemainingColor.color(for: rInt, thresholds: config.thresholds)
            ))
        }

        return UsageData(
            generatedAt: generatedAt,
            isStale: isStale,
            isLoading: isLoading,
            isUnreachable: false,
            items: items,
            extraItems: extraItems,
            fiveHourItems: fiveHourItems,
            detailItems: detailItems,
            configError: lastKnown?.configError
        )
    }

    /// Percent windows reuse the 5-hour row format; USD and token windows get a value text.
    private static func mapDetailWindow(
        provider: UsageProvider,
        window: UsageWindow,
        title: String,
        now: Date,
        config: MenubarConfig
    ) -> ExtraWindowUsageItem? {
        let unit = window.unit?.lowercased() ?? "percent"
        let text: String?
        switch unit {
        case "percent":
            return mapExtraWindow(provider: provider, window: window, title: title, now: now, config: config)
        case "usd":
            if let used = window.used, let total = window.total, total > 0 {
                text = "\(formatUSD(used)) of \(formatUSD(total)) used"
            } else if let remaining = window.remaining, window.used == nil {
                text = "\(formatUSD(remaining)) left"
            } else if let used = window.used {
                text = "\(formatUSD(used)) used"
            } else {
                text = nil
            }
        case "tokens":
            text = window.used.map { tokens in
                let cost = window.estimatedCostUsd.map { "   ·   ~\(formatUSD($0))" } ?? ""
                return "\(formatTokens(tokens)) tokens\(cost)"
            }
        default:
            text = nil
        }
        guard let text else { return nil }
        return ExtraWindowUsageItem(
            providerId: provider.id,
            windowId: window.id,
            displayTitle: title,
            percentInt: nil,
            displayValue: text,
            countdown: nil,
            resetFormatted: nil,
            status: provider.status.lowercased(),
            valueText: text
        )
    }

    /// 950 -> "950", 272066 -> "272.1k", 1_239_656_365 -> "1.24B".
    public static func formatTokens(_ tokens: Double) -> String {
        switch tokens {
        case 1_000_000_000...: return String(format: "%.2fB", tokens / 1_000_000_000)
        case 1_000_000...: return String(format: "%.1fM", tokens / 1_000_000)
        case 1_000...: return String(format: "%.1fk", tokens / 1_000)
        default: return "\(Int(tokens.rounded()))"
        }
    }

    private static func isFiveHourWindow(_ window: UsageWindow) -> Bool {
        let id = window.id.lowercased()
        let label = window.label.lowercased()
        return id.contains("5h") || id.contains("five-hour")
            || label.contains("5-hour") || label.contains("five hour")
    }

    private static func autoDetectedFiveHourWindow(for slot: ProviderSlot, windows: [UsageWindow]) -> UsageWindow? {
        let candidates = windows.filter(isFiveHourWindow)
        guard candidates.count > 1 else { return candidates.first }
        let primaryStem = slot.windowId.lowercased()
            .replacingOccurrences(of: "weekly", with: "")
            .replacingOccurrences(of: "week", with: "")
        return candidates.first { candidate in
            let candidateStem = candidate.id.lowercased()
                .replacingOccurrences(of: "five-hour", with: "")
                .replacingOccurrences(of: "5h", with: "")
            return !primaryStem.isEmpty && (candidateStem.hasPrefix(primaryStem) || primaryStem.hasPrefix(candidateStem))
        } ?? candidates.first
    }

    private static func mapExtraWindow(
        provider: UsageProvider?,
        window: UsageWindow,
        title: String,
        now: Date,
        config: MenubarConfig
    ) -> ExtraWindowUsageItem? {
        let status = provider?.status.lowercased() ?? "unknown"
        guard ["ok", "stale", "loading"].contains(status) else { return nil }
        let raw = window.remainingPercent ?? window.usedPercent.map { 100.0 - $0 }
        guard let raw else { return nil }
        let percent = Int(max(0.0, min(100.0, raw)).rounded())
        let resetDate = window.resetsAt.flatMap(parseISO8601)
        return ExtraWindowUsageItem(
            providerId: provider?.id ?? "",
            windowId: window.id,
            displayTitle: title,
            percentInt: percent,
            displayValue: "\(percent)%",
            countdown: formatCountdown(from: resetDate, relativeTo: now),
            resetFormatted: resetDate.map { formatResetDate($0, timeZone: config.resolvedTimeZone) },
            status: status,
            remainingColor: RemainingColor.color(for: percent, thresholds: config.thresholds)
        )
    }

    /// Two-unit exact floored countdown:
    /// >= 1d -> Nd Hh; >= 1h -> Hh Mm; >= 1m -> Mm; < 1m or past -> now; nil -> nil.
    public static func formatCountdown(from date: Date?, relativeTo now: Date = Date()) -> String? {
        guard let date = date else { return nil }
        let interval = date.timeIntervalSince(now)
        if interval < 60 {
            return "now"
        } else if interval >= 86400 {
            let days = Int(floor(interval / 86400))
            let remSeconds = interval - Double(days * 86400)
            let hours = Int(floor(remSeconds / 3600))
            return "\(days)d \(hours)h"
        } else if interval >= 3600 {
            let hours = Int(floor(interval / 3600))
            let remSeconds = interval - Double(hours * 3600)
            let minutes = Int(floor(remSeconds / 60))
            return "\(hours)h \(minutes)m"
        } else {
            let minutes = Int(floor(interval / 60))
            return "\(minutes)m"
        }
    }

    /// Formats USD amounts: $5.59, >= $100 -> $123 (no decimals), nil -> en dash.
    public static func formatUSD(_ amount: Double?) -> String {
        guard let amount = amount else { return "\u{2013}" }
        if amount >= 100.0 {
            return "$\(Int(round(amount)))"
        } else {
            return String(format: "$%.2f", amount)
        }
    }

    public static func parseISO8601(_ string: String) -> Date? {
        let withFraction = ISO8601DateFormatter()
        withFraction.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = withFraction.date(from: string) {
            return date
        }
        let standard = ISO8601DateFormatter()
        standard.formatOptions = [.withInternetDateTime]
        return standard.date(from: string)
    }

    public static func formatResetDate(_ date: Date, timeZone: TimeZone = .current) -> String {
        let df = DateFormatter()
        df.locale = Locale(identifier: "en_US_POSIX")
        df.timeZone = timeZone
        df.dateFormat = "EEE d MMM, HH:mm"
        let formatted = df.string(from: date)
        let tzName = timeZone.abbreviation(for: date) ?? "IST"
        return "resets \(formatted) \(tzName)"
    }

    public static func formatISTResetDate(_ date: Date) -> String {
        let ist = TimeZone(identifier: "Asia/Kolkata") ?? TimeZone(secondsFromGMT: 19800)!
        return formatResetDate(date, timeZone: ist)
    }

    public static func formatUpdatedAgo(
        from date: Date?,
        relativeTo now: Date = Date(),
        isStale: Bool,
        isUnreachable: Bool = false
    ) -> String {
        if isUnreachable && date == nil {
            return "Server unreachable"
        }
        guard let date = date else {
            return isStale ? "Status stale" : "Status unknown"
        }

        let seconds = Int(now.timeIntervalSince(date))
        let timeStr: String
        if seconds < 60 {
            timeStr = "just now"
        } else if seconds < 3600 {
            let m = max(1, seconds / 60)
            timeStr = "\(m)m ago"
        } else if seconds < 86400 {
            let h = seconds / 3600
            timeStr = "\(h)h ago"
        } else {
            let d = seconds / 86400
            timeStr = "\(d)d ago"
        }

        let base = "Updated \(timeStr)"
        if isStale {
            return "\(base) (stale)"
        }
        return base
    }

    public static func providerTitle(for slot: ProviderSlot, provider: UsageProvider?) -> String {
        // A configured column title is authoritative. When it was omitted,
        // ProviderSlot uses the short label as its fallback and the API title
        // is more descriptive when available.
        if slot.defaultTitle != slot.label {
            return slot.defaultTitle
        }
        return nonEmpty(provider?.title) ?? slot.label
    }

    private static func nonEmpty(_ s: String?) -> String? {
        guard let s, !s.isEmpty else { return nil }
        return s
    }

    /// Tab-separated "title<TAB>value left<TAB>·  details…" for dropdown alignment.
    public static func formatMenuRow(item: ProviderUsageItem) -> String {
        if item.slot.isCredits {
            let valueStr = "\(item.displayValue) left"
            let detailStr: String
            if let u = item.usedCredits, let t = item.totalCredits {
                detailStr = "\t·   \(formatUSD(u)) of \(formatUSD(t)) used"
            } else {
                detailStr = ""
            }
            return "\(item.displayTitle)\t\(valueStr)\(detailStr)"
        } else {
            let valueStr = item.percentInt != nil ? "\(item.displayValue) left" : "\u{2013}"
            let cdStr = item.countdown ?? (item.percentInt != nil ? "ready" : "\u{2013}")
            let resetStr = item.resetFormattedIST ?? ""
            let detailStr = resetStr.isEmpty ? "\t·   \(cdStr)" : "\t·   \(cdStr)   ·   \(resetStr)"
            return "\(item.displayTitle)\t\(valueStr)\(detailStr)"
        }
    }

    /// Indented 5-hour sub-row aligned to the same tab stops as main provider rows.
    public static func formatFiveHourRow(item: ExtraWindowUsageItem) -> String {
        return "    \(formatExtraWindowRow(item: item))"
    }

    /// Tab-separated "title<TAB>value left<TAB>·  details…" for standalone extra rows.
    public static func formatExtraWindowRow(item: ExtraWindowUsageItem) -> String {
        if item.percentInt == nil, let text = item.valueText {
            // Value text is left-aligned at the detail tab stop; the value column stays empty.
            return "\(item.displayTitle)\t\t\(text)"
        }
        let valueStr = item.percentInt != nil ? "\(item.displayValue) left" : "\u{2013}"
        let cdStr = item.countdown ?? (item.percentInt != nil ? "ready" : "\u{2013}")
        let resetStr = item.resetFormatted ?? ""
        let detailStr = resetStr.isEmpty ? "\t·   \(cdStr)" : "\t·   \(cdStr)   ·   \(resetStr)"
        return "\(item.displayTitle)\t\(valueStr)\(detailStr)"
    }
}

// MARK: - Status Item Renderer

@MainActor
public enum StatusItemRenderer {
    public static let labelFont = NSFont.systemFont(ofSize: 8.5, weight: .semibold)
    public static let valueFontBold = NSFont.monospacedDigitSystemFont(ofSize: 9.0, weight: .bold)
    public static let valueFontNormal = NSFont.monospacedDigitSystemFont(ofSize: 9.0, weight: .medium)
    public static let countdownFont = NSFont.monospacedDigitSystemFont(ofSize: 8.0, weight: .regular)

    // Backward-compatibility aliases
    public static var topFont: NSFont { labelFont }
    public static var bottomFontNormal: NSFont { valueFontNormal }
    public static var bottomFontBold: NSFont { valueFontBold }

    public static let gap: CGFloat = 10.0
    public static let paddingX: CGFloat = 3.0
    public static let slotGap: CGFloat = 3.0
    public static let internalPadding: CGFloat = 1.0

    /// Width of the fixed percent slot (fits "100%").
    public static var percentSlotWidth: CGFloat {
        return ceil(("100%" as NSString).size(withAttributes: [.font: valueFontBold]).width)
    }

    /// Width of the fixed countdown slot (fits widest of "30d 23h", "23h 59m").
    public static var countdownSlotWidth: CGFloat {
        let samples = ["30d 23h", "23h 59m"]
        let widths = samples.map { ($0 as NSString).size(withAttributes: [.font: countdownFont]).width }
        return ceil(widths.max() ?? 36.0)
    }

    /// Total bottom row content width for a percent column (backward compatibility).
    public static var percentBottomWidth: CGFloat {
        return percentSlotWidth + slotGap + countdownSlotWidth
    }

    /// Fonts for one render. The bars style uses heavier weights so it reads from a distance.
    struct Fonts {
        let label: NSFont
        let valueBold: NSFont
        let valueNormal: NSFont
        let countdown: NSFont

        init(layout: LayoutConfig) {
            let bars = layout.usesBars
            label = NSFont.systemFont(ofSize: CGFloat(layout.labelFontSize), weight: bars ? .bold : .semibold)
            valueBold = NSFont.monospacedDigitSystemFont(ofSize: CGFloat(layout.valueFontSize), weight: bars ? .heavy : .bold)
            valueNormal = NSFont.monospacedDigitSystemFont(ofSize: CGFloat(layout.valueFontSize), weight: .medium)
            countdown = NSFont.monospacedDigitSystemFont(ofSize: CGFloat(layout.countdownFontSize), weight: bars ? .semibold : .regular)
        }
    }

    /// Bars-style row 1: "CC 3h 58m". Prefers the 5-hour countdown when active, falls back to the
    /// primary (weekly/monthly) countdown, and shows the remaining percent (e.g. "100%") when healthy
    /// with zero usage and no active timer. Only missing/errored data shows "–".
    static func barsRow1(item: ProviderUsageItem, fiveHour: ExtraWindowUsageItem?, fonts: Fonts,
                         labelColor: NSColor = .labelColor, countdownColor: NSColor = .labelColor) -> NSAttributedString {
        let r1 = NSMutableAttributedString(string: "\(item.slot.label) ", attributes: [.font: fonts.label, .foregroundColor: labelColor])
        let trailing: String
        if let fhCountdown = fiveHour?.countdown {
            trailing = fhCountdown
        } else if let primaryCountdown = item.countdown {
            trailing = primaryCountdown
        } else if let pct = item.percentInt {
            trailing = "\(pct)%"
        } else {
            trailing = "\u{2013}"
        }
        r1.append(NSAttributedString(string: trailing, attributes: [.font: fonts.countdown, .foregroundColor: countdownColor]))
        return r1
    }

    /// Content width of a column based on its actual current row 1 and row 2 values.
    public static func columnWidth(
        for item: ProviderUsageItem,
        fiveHour: ExtraWindowUsageItem? = nil,
        layout: LayoutConfig = .default
    ) -> CGFloat {
        let fonts = Fonts(layout: layout)
        if layout.usesBars, !item.slot.isCredits {
            let actual = barsRow1(item: item, fiveHour: fiveHour, fonts: fonts).size().width
            let minSample = NSMutableAttributedString(string: "\(item.slot.label) ", attributes: [.font: fonts.label])
            minSample.append(NSAttributedString(string: "0h 0m", attributes: [.font: fonts.countdown]))
            return ceil(max(actual, minSample.size().width))
        }
        let r1 = NSMutableAttributedString(string: "\(item.slot.label) ", attributes: [.font: fonts.label])
        let valueFont = item.slot.isCredits ? fonts.valueNormal : fonts.valueBold
        r1.append(NSAttributedString(string: item.displayValue, attributes: [.font: valueFont]))
        let r1Width = ceil(r1.size().width)

        let r2Width: CGFloat
        if let cd = item.countdown {
            r2Width = ceil((cd as NSString).size(withAttributes: [.font: fonts.countdown]).width)
        } else {
            r2Width = 0.0
        }

        return max(r1Width, r2Width)
    }

    /// The 5-hour item drawn as bars for column `index`, or nil when the column renders as text.
    static func barsFiveHour(_ data: UsageData, index: Int, layout: LayoutConfig) -> ExtraWindowUsageItem? {
        guard layout.usesBars, index < data.fiveHourItems.count else { return nil }
        return data.fiveHourItems[index]
    }

    /// Content width fallback based on slot label and widest possible values.
    public static func columnWidth(for slot: ProviderSlot) -> CGFloat {
        let labelAttr = [NSAttributedString.Key.font: labelFont]
        let widestRow1: CGFloat
        if slot.isCredits {
            let w1 = NSMutableAttributedString(string: "\(slot.label) ", attributes: labelAttr)
            w1.append(NSAttributedString(string: "$999", attributes: [.font: valueFontNormal]))
            let w2 = NSMutableAttributedString(string: "\(slot.label) ", attributes: labelAttr)
            w2.append(NSAttributedString(string: "$99.99", attributes: [.font: valueFontNormal]))
            widestRow1 = max(w1.size().width, w2.size().width)
        } else {
            let r1 = NSMutableAttributedString(string: "\(slot.label) ", attributes: labelAttr)
            r1.append(NSAttributedString(string: "100%", attributes: [.font: valueFontBold]))
            widestRow1 = r1.size().width
        }
        let widestCountdown: CGFloat = slot.isCredits ? 0 : ceil(
            ["30d 23h", "23h 59m", "29d 23h"].map {
                ($0 as NSString).size(withAttributes: [.font: countdownFont]).width
            }.max() ?? 36.0
        )
        return ceil(max(widestRow1, widestCountdown))
    }

    public static func columnWidth(for index: Int) -> CGFloat {
        guard index >= 0 && index < ProviderSlot.allSlots.count else { return 47.0 }
        return columnWidth(for: ProviderSlot.allSlots[index])
    }

    /// Backward-compatibility property: width of the first column.
    public static var colWidth: CGFloat {
        return columnWidth(for: ProviderSlot.allSlots[0])
    }

    /// Backward-compatibility alias.
    public static var percentColWidth: CGFloat {
        return columnWidth(for: ProviderSlot.allSlots[0])
    }

    /// Backward-compatibility property: width of the OR column.
    public static var orColWidth: CGFloat {
        return columnWidth(for: ProviderSlot.allSlots.last!)
    }

    /// Total width of the menu bar image based on current items.
    public static func totalWidth(
        for items: [ProviderUsageItem] = [],
        fiveHourItems: [ExtraWindowUsageItem?] = [],
        layout: LayoutConfig = .default
    ) -> CGFloat {
        let gap = CGFloat(layout.gap)
        let paddingX = CGFloat(layout.paddingX)
        let widths: [CGFloat]
        if !items.isEmpty {
            widths = items.enumerated().map { index, item in
                let fiveHour = layout.usesBars && index < fiveHourItems.count ? fiveHourItems[index] : nil
                return columnWidth(for: item, fiveHour: fiveHour, layout: layout)
            }
        } else {
            widths = ProviderSlot.allSlots.map { columnWidth(for: $0) }
        }
        let sumWidths = widths.reduce(0, +)
        let totalGaps = CGFloat(max(0, widths.count - 1)) * gap
        return paddingX * 2 + sumWidths + totalGaps
    }

    public static var totalWidth: CGFloat {
        return totalWidth(for: [])
    }

    public static func renderImage(
        for data: UsageData,
        appearance: NSAppearance? = nil,
        layout: LayoutConfig = .default
    ) -> NSImage {
        let items = data.items
        let totalW = totalWidth(for: items, fiveHourItems: data.fiveHourItems, layout: layout)
        let height: CGFloat = 22.0
        let gap = CGFloat(layout.gap)
        let paddingX = CGFloat(layout.paddingX)
        let fonts = Fonts(layout: layout)
        let lFont = fonts.label
        let vFontBold = fonts.valueBold
        let vFontNormal = fonts.valueNormal
        let cdFont = fonts.countdown
        let bars = layout.usesBars

        let image = NSImage(size: NSSize(width: max(1.0, totalW), height: height), flipped: false) { _ in
            let effective = appearance ?? NSAppearance.currentDrawing()
            effective.performAsCurrentDrawingAppearance {
                let centerStyle = NSMutableParagraphStyle()
                centerStyle.alignment = .center

                let isDark = effective.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
                let neutralColor = isDark ? NSColor.white : NSColor.black

                var currentX = paddingX
                for i in 0..<items.count {
                    let item = items[i]
                    let fiveHour = barsFiveHour(data, index: i, layout: layout)
                    let colW = columnWidth(for: item, fiveHour: fiveHour, layout: layout)
                    let isDimmed = data.isStale || data.isUnreachable || item.isStale
                    let alphaMultiplier: CGFloat = isDimmed ? 0.50 : 1.0

                    if bars, !item.slot.isCredits {
                        // Bars style: "CC 3h 58m", then the 5-hour bar (if any) above the weekly bar.
                        // Each bar fills to the remaining percent, coloured by thresholds.
                        let r1 = barsRow1(
                            item: item, fiveHour: fiveHour, fonts: fonts,
                            labelColor: neutralColor.withAlphaComponent(0.85 * alphaMultiplier),
                            countdownColor: neutralColor.withAlphaComponent(0.85 * alphaMultiplier)
                        )
                        r1.draw(at: NSPoint(x: currentX, y: 8.5))
                        let barRows: [(CGFloat, CGFloat, Int?, RemainingColor)]
                        if let fiveHour {
                            barRows = [
                                (5.75, 4.0, fiveHour.percentInt, fiveHour.remainingColor),
                                (0.5, 4.0, item.percentInt, item.remainingColor)
                            ]
                        } else {
                            barRows = [(2.5, 5.0, item.percentInt, item.remainingColor)]
                        }
                        for (y, barH, percent, color) in barRows {
                            let trackColor: NSColor
                            if percent == 0 {
                                trackColor = color.nsColor(for: effective).withAlphaComponent(0.30 * alphaMultiplier)
                            } else {
                                trackColor = neutralColor.withAlphaComponent(0.22 * alphaMultiplier)
                            }
                            trackColor.setFill()
                            NSBezierPath(roundedRect: NSRect(x: currentX, y: y, width: colW, height: barH),
                                         xRadius: barH / 2, yRadius: barH / 2).fill()
                            if let percent, percent > 0 {
                                color.nsColor(for: effective).withAlphaComponent(alphaMultiplier).setFill()
                                let fillW = max(barH, colW * CGFloat(percent) / 100.0)
                                NSBezierPath(roundedRect: NSRect(x: currentX, y: y, width: fillW, height: barH),
                                             xRadius: barH / 2, yRadius: barH / 2).fill()
                            } else if percent == 0 {
                                color.nsColor(for: effective).withAlphaComponent(alphaMultiplier).setFill()
                                NSBezierPath(roundedRect: NSRect(x: currentX, y: y, width: barH, height: barH),
                                             xRadius: barH / 2, yRadius: barH / 2).fill()
                            }
                        }
                        currentX += colW + gap
                        continue
                    }

                    // --- Row 1: Label + Value (one centered group per column) ---
                    let r1String = NSMutableAttributedString(
                        string: "\(item.slot.label) ",
                        attributes: [
                            .font: lFont,
                            .foregroundColor: neutralColor.withAlphaComponent(0.70 * alphaMultiplier),
                            .paragraphStyle: centerStyle
                        ]
                    )

                    let valueFont = item.slot.isCredits ? vFontNormal : vFontBold
                    let valueColor: NSColor
                    if item.slot.isCredits {
                        let valueAlpha: CGFloat = item.displayValue == "\u{2013}" ? 0.55 : 0.90
                        valueColor = neutralColor.withAlphaComponent(valueAlpha * alphaMultiplier)
                    } else if item.percentInt == nil {
                        valueColor = neutralColor.withAlphaComponent(0.55 * alphaMultiplier)
                    } else {
                        valueColor = item.remainingColor.nsColor(for: effective).withAlphaComponent(alphaMultiplier)
                    }

                    r1String.append(NSAttributedString(
                        string: item.displayValue,
                        attributes: [
                            .font: valueFont,
                            .foregroundColor: valueColor,
                            .paragraphStyle: centerStyle
                        ]
                    ))

                    r1String.draw(in: NSRect(x: currentX, y: bars ? 9.0 : 10.5, width: colW, height: bars ? 13.0 : 11.0))

                    // --- Row 2: Two-unit countdown centered beneath row 1 (or empty) ---
                    if let cd = item.countdown {
                        let r2String = NSAttributedString(
                            string: cd,
                            attributes: [
                                .font: cdFont,
                                .foregroundColor: neutralColor.withAlphaComponent(0.60 * alphaMultiplier),
                                .paragraphStyle: centerStyle
                            ]
                        )
                        r2String.draw(in: NSRect(x: currentX, y: bars ? 0.0 : 1.0, width: colW, height: bars ? 11.0 : 10.0))
                    }

                    currentX += colW + gap
                }
            }
            return true
        }

        image.isTemplate = false // Appearance-aware color rendering!
        return image
    }
}

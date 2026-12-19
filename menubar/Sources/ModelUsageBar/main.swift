import AppKit
import Foundation
import ModelUsageCore

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var statusItem: NSStatusItem?
    private let menu = NSMenu()

    private var currentConfig: MenubarConfig = .default
    private var configError: String? = nil

    private var currentUsageData: UsageData = .initialPlaceholder()
    private var lastResponse: UsageResponse?
    private var isRefreshing: Bool = false
    private var pollTimer: Timer?
    private var appearanceObservation: NSKeyValueObservation?
    private var lastAppearanceName: NSAppearance.Name?
    private var isMenuOpen: Bool = false

    private var getURL: URL {
        let base = currentConfig.endpoint.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        return URL(string: "\(base)/api/usage") ?? URL(string: "http://127.0.0.1:17321/api/usage")!
    }
    private var refreshURL: URL {
        let base = currentConfig.endpoint.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        return URL(string: "\(base)/api/usage/refresh") ?? URL(string: "http://127.0.0.1:17321/api/usage/refresh")!
    }
    private var dashboardURL: URL {
        let base = currentConfig.endpoint.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        return URL(string: "\(base)/") ?? URL(string: "http://127.0.0.1:17321/")!
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)

        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem?.menu = menu
        menu.delegate = self

        // Request low-quota notification authorization on first launch.
        NotificationManager.shared.requestAuthorization()

        // Load initial config only after the status item exists, because a
        // reload immediately re-renders the UI.
        reloadConfiguration()

        // Re-render when the menu bar's own appearance changes. Setting
        // button.image re-posts this KVO even when the appearance is unchanged,
        // so only react to a real change or updateUI() loops forever.
        appearanceObservation = statusItem?.button?.observe(\.effectiveAppearance, options: [.new]) { [weak self] _, _ in
            Task { @MainActor in
                self?.appearanceMayHaveChanged()
            }
        }

        // Setup wake notification
        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.fetchUsage()
            }
        }

        // Setup system theme appearance change notification
        DistributedNotificationCenter.default().addObserver(
            forName: NSNotification.Name("AppleInterfaceThemeChangedNotification"),
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.appearanceMayHaveChanged()
            }
        }

        setupTimer()

        // Initial fetch on launch
        fetchUsage()
    }

    private func setupTimer() {
        pollTimer?.invalidate()
        let interval = max(5.0, currentConfig.pollSeconds)
        pollTimer = Timer.scheduledTimer(withTimeInterval: interval, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self = self else { return }
                if let resp = self.lastResponse {
                    let wasUnreachable = self.currentUsageData.isUnreachable
                    let remapped = UsageMapper.map(response: resp, lastKnown: self.currentUsageData, now: Date(), config: self.currentConfig)
                    self.currentUsageData = wasUnreachable ? UsageData.unreachable(lastKnown: remapped, config: self.currentConfig) : remapped
                    self.updateUI()
                    NotificationManager.shared.checkAndNotify(data: self.currentUsageData, config: self.currentConfig)
                }
                self.fetchUsage()
            }
        }
    }

    private func reloadConfiguration() {
        let result = ConfigLoader.load()
        currentConfig = result.config
        configError = result.error

        if let resp = lastResponse {
            currentUsageData = UsageMapper.map(response: resp, lastKnown: currentUsageData, now: Date(), config: currentConfig)
        } else {
            currentUsageData = .initialPlaceholder(config: currentConfig)
        }
        setupTimer()
        updateUI()
    }

    func applicationWillTerminate(_ notification: Notification) {
        pollTimer?.invalidate()
        pollTimer = nil
    }

    // MARK: - NSMenuDelegate

    func menuWillOpen(_ menu: NSMenu) {
        isMenuOpen = true
        rebuildMenu()
    }

    func menuDidClose(_ menu: NSMenu) {
        isMenuOpen = false
    }

    // MARK: - Networking

    private func fetchUsage() {
        var request = URLRequest(url: getURL)
        request.httpMethod = "GET"
        request.timeoutInterval = 15.0

        let session = URLSession.shared
        let task = session.dataTask(with: request) { [weak self] data, response, error in
            Task { @MainActor in
                guard let self = self else { return }
                if let data = data, error == nil,
                   let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode == 200,
                   let usageResponse = try? UsageMapper.parse(jsonData: data) {
                    self.lastResponse = usageResponse
                    self.currentUsageData = UsageMapper.map(
                        response: usageResponse,
                        lastKnown: self.currentUsageData,
                        now: Date(),
                        config: self.currentConfig
                    )
                    NotificationManager.shared.checkAndNotify(data: self.currentUsageData, config: self.currentConfig)
                } else {
                    self.currentUsageData = UsageData.unreachable(lastKnown: self.currentUsageData, config: self.currentConfig)
                }
                self.updateUI()
            }
        }
        task.resume()
    }

    @objc private func refreshClicked() {
        guard !isRefreshing else { return }
        isRefreshing = true
        rebuildMenu()

        var request = URLRequest(url: refreshURL)
        request.httpMethod = "POST"
        request.timeoutInterval = 120.0

        let session = URLSession.shared
        let task = session.dataTask(with: request) { [weak self] data, response, error in
            Task { @MainActor in
                guard let self = self else { return }
                self.isRefreshing = false
                if let data = data, error == nil,
                   let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode == 200,
                   let usageResponse = try? UsageMapper.parse(jsonData: data) {
                    self.lastResponse = usageResponse
                    self.currentUsageData = UsageMapper.map(
                        response: usageResponse,
                        lastKnown: self.currentUsageData,
                        now: Date(),
                        config: self.currentConfig
                    )
                    NotificationManager.shared.checkAndNotify(data: self.currentUsageData, config: self.currentConfig)
                } else {
                    self.currentUsageData = UsageData.unreachable(lastKnown: self.currentUsageData, config: self.currentConfig)
                }
                self.updateUI()
            }
        }
        task.resume()
    }

    @objc private func reloadConfigClicked() {
        reloadConfiguration()
    }

    @objc private func toggleAlertsClicked() {
        NotificationManager.shared.isAlertsEnabled.toggle()
        rebuildMenu()
    }

    @objc private func openDashboardClicked() {
        NSWorkspace.shared.open(dashboardURL)
    }

    @objc private func quitClicked() {
        NSApp.terminate(nil)
    }

    // MARK: - UI Updates

    private func appearanceMayHaveChanged() {
        guard let name = statusItem?.button?.effectiveAppearance.name,
              name != lastAppearanceName else { return }
        updateUI()
    }

    private func updateUI() {
        if let button = statusItem?.button {
            let app = button.effectiveAppearance
            lastAppearanceName = app.name
            let image = StatusItemRenderer.renderImage(
                for: currentUsageData,
                appearance: app,
                layout: currentConfig.layout
            )
            button.image = image
            button.imagePosition = .imageOnly
        }

        // The menu is rebuilt in menuWillOpen; only refresh it here while visible.
        if isMenuOpen {
            rebuildMenu()
        }
    }

    private func rebuildMenu() {
        menu.removeAllItems()

        // 0. Config error row if present
        if let err = configError {
            let errorItem = NSMenuItem()
            errorItem.title = "⚠️ Config error: \(err)"
            errorItem.isEnabled = false
            menu.addItem(errorItem)
            menu.addItem(NSMenuItem.separator())
        }

        // 1. Provider rows + extra window rows
        let rowFont = NSFont.monospacedDigitSystemFont(ofSize: 13, weight: .regular)
        let allTitles = currentUsageData.items.map(\.displayTitle)
            + currentUsageData.fiveHourItems.compactMap { $0?.displayTitle }.map { "    \($0)" }
            + currentUsageData.detailItems.flatMap { $0 }.map { "    \($0.displayTitle)" }
            + currentUsageData.extraItems.map(\.displayTitle)
        let titleWidth = allTitles
            .map { ($0 as NSString).size(withAttributes: [.font: rowFont]).width }
            .max() ?? 0
        let maxValueWidth = max(
            ("100% left" as NSString).size(withAttributes: [.font: rowFont]).width,
            ("$99.99 left" as NSString).size(withAttributes: [.font: rowFont]).width
        )
        let valueStop = ceil(titleWidth + 16 + maxValueWidth)
        let rowStyle = NSMutableParagraphStyle()
        rowStyle.tabStops = [
            NSTextTab(textAlignment: .right, location: valueStop),
            NSTextTab(textAlignment: .left, location: valueStop + 10)
        ]

        // Main provider columns
        for (index, item) in currentUsageData.items.enumerated() {
            let title = UsageMapper.formatMenuRow(item: item)
            let attributed = NSMutableAttributedString(
                string: title,
                attributes: [.font: rowFont, .paragraphStyle: rowStyle]
            )
            if item.percentInt != nil {
                let valueRange = (title as NSString).range(of: "\(item.displayValue) left")
                if valueRange.location != NSNotFound {
                    attributed.addAttribute(.foregroundColor, value: item.remainingColor.nsColor(), range: valueRange)
                }
            }
            let menuItem = NSMenuItem()
            menuItem.title = title
            menuItem.attributedTitle = attributed
            menuItem.isEnabled = false
            menu.addItem(menuItem)

            if let err = item.error, !err.isEmpty,
               item.isStale || item.status.lowercased() == "error" || item.status.lowercased() == "unavailable" {
                let shortErr = err.count > 72 ? String(err.prefix(71)) + "…" : err
                let hintItem = NSMenuItem()
                hintItem.title = "    \(shortErr)"
                hintItem.attributedTitle = NSAttributedString(
                    string: "    \(shortErr)",
                    attributes: [
                        .font: NSFont.systemFont(ofSize: 11, weight: .regular),
                        .foregroundColor: NSColor.secondaryLabelColor
                    ]
                )
                hintItem.isEnabled = false
                menu.addItem(hintItem)
            }

            if index < currentUsageData.fiveHourItems.count,
               let fiveHour = currentUsageData.fiveHourItems[index] {
                let subrowTitle = UsageMapper.formatFiveHourRow(item: fiveHour)
                let attributed = NSMutableAttributedString(
                    string: subrowTitle,
                    attributes: [.font: rowFont, .paragraphStyle: rowStyle]
                )
                let valueRange = (subrowTitle as NSString).range(of: "\(fiveHour.displayValue) left")
                if valueRange.location != NSNotFound {
                    attributed.addAttribute(.foregroundColor, value: fiveHour.remainingColor.nsColor(), range: valueRange)
                }
                let subrow = NSMenuItem()
                subrow.title = subrowTitle
                subrow.attributedTitle = attributed
                subrow.isEnabled = false
                menu.addItem(subrow)
            }

            if index < currentUsageData.detailItems.count {
                for detail in currentUsageData.detailItems[index] {
                    let detailTitle = UsageMapper.formatFiveHourRow(item: detail)
                    let attributed = NSMutableAttributedString(
                        string: detailTitle,
                        attributes: [.font: rowFont, .paragraphStyle: rowStyle]
                    )
                    if detail.percentInt != nil {
                        let valueRange = (detailTitle as NSString).range(of: "\(detail.displayValue) left")
                        if valueRange.location != NSNotFound {
                            attributed.addAttribute(.foregroundColor, value: detail.remainingColor.nsColor(), range: valueRange)
                        }
                    }
                    let detailRow = NSMenuItem()
                    detailRow.title = detailTitle
                    detailRow.attributedTitle = attributed
                    detailRow.isEnabled = false
                    menu.addItem(detailRow)
                }
            }
        }

        // Extra window rows (e.g. Claude 5-hour, Gemini 5-hour)
        if !currentUsageData.extraItems.isEmpty {
            for extra in currentUsageData.extraItems {
                let title = UsageMapper.formatExtraWindowRow(item: extra)
                let menuItem = NSMenuItem()
                menuItem.title = title
                menuItem.attributedTitle = NSAttributedString(
                    string: title,
                    attributes: [.font: rowFont, .paragraphStyle: rowStyle]
                )
                menuItem.isEnabled = false
                menu.addItem(menuItem)
            }
        }

        menu.addItem(NSMenuItem.separator())

        // 2. Updated row
        let updatedText = UsageMapper.formatUpdatedAgo(
            from: currentUsageData.generatedAt,
            isStale: currentUsageData.isStale,
            isUnreachable: currentUsageData.isUnreachable
        )
        let updatedItem = NSMenuItem()
        updatedItem.title = updatedText
        updatedItem.isEnabled = false
        menu.addItem(updatedItem)

        menu.addItem(NSMenuItem.separator())

        // 3. Low-quota alerts toggle
        let alertItem = NSMenuItem(
            title: "Low-quota alerts",
            action: #selector(toggleAlertsClicked),
            keyEquivalent: ""
        )
        alertItem.state = NotificationManager.shared.isAlertsEnabled ? .on : .off
        alertItem.target = self
        menu.addItem(alertItem)

        // 4. Reload config
        let reloadConfigItem = NSMenuItem(
            title: "Reload config",
            action: #selector(reloadConfigClicked),
            keyEquivalent: ""
        )
        reloadConfigItem.target = self
        menu.addItem(reloadConfigItem)

        // 5. Refresh now
        let refreshItem = NSMenuItem(
            title: isRefreshing ? "Refreshing…" : "Refresh now",
            action: #selector(refreshClicked),
            keyEquivalent: "r"
        )
        refreshItem.keyEquivalentModifierMask = [.command]
        refreshItem.target = self
        refreshItem.isEnabled = !isRefreshing
        menu.addItem(refreshItem)

        // 6. Open dashboard
        let dashItem = NSMenuItem(
            title: "Open dashboard",
            action: #selector(openDashboardClicked),
            keyEquivalent: "d"
        )
        dashItem.keyEquivalentModifierMask = [.command]
        dashItem.target = self
        menu.addItem(dashItem)

        menu.addItem(NSMenuItem.separator())

        // 7. Quit
        let quitItem = NSMenuItem(
            title: "Quit",
            action: #selector(quitClicked),
            keyEquivalent: "q"
        )
        quitItem.keyEquivalentModifierMask = [.command]
        quitItem.target = self
        menu.addItem(quitItem)
    }
}

// MARK: - Main Entry Point

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()

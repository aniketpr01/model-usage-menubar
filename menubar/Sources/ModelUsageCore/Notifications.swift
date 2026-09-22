import Foundation
import UserNotifications

public final class NotificationManager: @unchecked Sendable {
    public static let shared = NotificationManager()

    private let userDefaults: UserDefaults
    private let firedKeysKey = "io.modelusage.bar.firedNotificationKeys"
    private let alertsEnabledKey = "io.modelusage.bar.alertsEnabled"

    public init(userDefaults: UserDefaults = .standard) {
        self.userDefaults = userDefaults
    }

    public var isAlertsEnabled: Bool {
        get {
            if let obj = userDefaults.object(forKey: alertsEnabledKey) as? Bool {
                return obj
            }
            return true
        }
        set {
            userDefaults.set(newValue, forKey: alertsEnabledKey)
        }
    }

    public func requestAuthorization() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in
            // Handle denial silently
        }
    }

    public var firedKeys: Set<String> {
        get {
            let list = userDefaults.stringArray(forKey: firedKeysKey) ?? []
            return Set(list)
        }
        set {
            userDefaults.set(Array(newValue), forKey: firedKeysKey)
        }
    }

    public func clearFiredKeys() {
        userDefaults.removeObject(forKey: firedKeysKey)
    }

    /// Evaluates current usage items and fires notifications for items whose remaining
    /// percent has dropped below `config.notifications.belowPercent`.
    /// Fires at most once per provider + window + resetsAt.
    /// Re-arms after a reset cycle.
    ///
    /// - Parameters:
    ///   - data: Current usage data
    ///   - config: Menubar configuration
    ///   - notifier: Optional notification handler for testing; if nil, posts to UNUserNotificationCenter.
    /// - Returns: List of newly fired deduplication keys.
    @discardableResult
    public func checkAndNotify(
        data: UsageData,
        config: MenubarConfig,
        notifier: ((_ title: String, _ body: String, _ key: String) -> Void)? = nil
    ) -> [String] {
        guard config.notifications.enabled && isAlertsEnabled else {
            return []
        }

        var currentlyFired = firedKeys
        var newlyFiredKeys: [String] = []

        for item in data.items {
            guard let percent = item.percentInt else { continue }
            guard Double(percent) < config.notifications.belowPercent else {
                continue
            }

            let resetKeyComponent = item.resetsAtDate.map { String(Int($0.timeIntervalSince1970)) } ?? "no-reset"
            let dedupeKey = "\(item.slot.providerId):\(item.slot.windowId):\(resetKeyComponent)"

            if !Self.alreadyFired(dedupeKey, in: currentlyFired) {
                currentlyFired.insert(dedupeKey)
                newlyFiredKeys.append(dedupeKey)

                let title = "Low Quota: \(item.displayTitle)"
                let resetInfo = item.resetFormattedIST.map { " (\($0))" } ?? ""
                let body = "\(item.displayTitle) has dropped to \(percent)% remaining\(resetInfo)."

                if let notifier = notifier {
                    notifier(title, body, dedupeKey)
                } else {
                    let content = UNMutableNotificationContent()
                    content.title = title
                    content.body = body
                    content.sound = .default

                    let request = UNNotificationRequest(
                        identifier: dedupeKey,
                        content: content,
                        trigger: nil
                    )
                    UNUserNotificationCenter.current().add(request) { _ in }
                }
            }
        }

        self.firedKeys = Self.pruned(currentlyFired)
        return newlyFiredKeys
    }

    /// Reset timestamps of rolling windows drift by seconds between polls, so a key counts as
    /// fired when the same provider:window already fired for a reset within this tolerance.
    static let resetJitterTolerance: TimeInterval = 3600

    static func alreadyFired(_ key: String, in fired: Set<String>) -> Bool {
        if fired.contains(key) { return true }
        guard let (prefix, reset) = split(key) else { return false }
        return fired.contains { other in
            guard let (otherPrefix, otherReset) = split(other), otherPrefix == prefix else { return false }
            return abs(otherReset - reset) < resetJitterTolerance
        }
    }

    /// Keeps only the newest few reset cycles per provider:window so UserDefaults stays bounded.
    static func pruned(_ fired: Set<String>, keepPerWindow: Int = 4) -> Set<String> {
        var byPrefix: [String: [(String, TimeInterval)]] = [:]
        var result = Set<String>()
        for key in fired {
            if let (prefix, reset) = split(key) {
                byPrefix[prefix, default: []].append((key, reset))
            } else {
                result.insert(key)
            }
        }
        for (_, entries) in byPrefix {
            for (key, _) in entries.sorted(by: { $0.1 > $1.1 }).prefix(keepPerWindow) {
                result.insert(key)
            }
        }
        return result
    }

    private static func split(_ key: String) -> (String, TimeInterval)? {
        guard let idx = key.lastIndex(of: ":"), let reset = TimeInterval(key[key.index(after: idx)...]) else {
            return nil
        }
        return (String(key[..<idx]), reset)
    }
}

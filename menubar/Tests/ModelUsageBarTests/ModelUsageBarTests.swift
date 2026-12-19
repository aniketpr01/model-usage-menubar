import XCTest
import Foundation
@testable import ModelUsageCore

final class ModelUsageBarTests: XCTestCase {

    private func loadFixtureData() throws -> Data {
        #if SWIFT_PACKAGE
        if let url = Bundle.module.url(forResource: "usage_fixture", withExtension: "json", subdirectory: "Fixtures") {
            return try Data(contentsOf: url)
        }
        if let url = Bundle.module.url(forResource: "usage_fixture", withExtension: "json") {
            return try Data(contentsOf: url)
        }
        #endif

        let testFileDir = URL(fileURLWithPath: #file).deletingLastPathComponent()
        let fixtureURL = testFileDir.appendingPathComponent("Fixtures/usage_fixture.json")
        return try Data(contentsOf: fixtureURL)
    }

    func testParsingFixture() throws {
        let data = try loadFixtureData()
        let response = try UsageMapper.parse(jsonData: data)
        XCTAssertFalse(response.providers.isEmpty)
        XCTAssertEqual(response.stale, false)
        XCTAssertEqual(response.loading, false)
    }

    func testMappingFixtureValues() throws {
        let data = try loadFixtureData()
        let response = try UsageMapper.parse(jsonData: data)
        let usageData = UsageMapper.map(response: response)

        XCTAssertEqual(usageData.items.count, 5)

        // Slot 0: OAI (codex -> codex-primary, used 0.0 -> remaining 100%)
        let oai = usageData.items[0]
        XCTAssertEqual(oai.slot.label, "OAI")
        XCTAssertEqual(oai.slot.providerId, "codex")
        XCTAssertEqual(oai.percentInt, 100)
        XCTAssertEqual(oai.displayValue, "100%")
        XCTAssertEqual(oai.remainingColor, .green)

        // Slot 1: CC (claude -> claude-weekly, used 28.0 -> remaining 72%)
        let cc = usageData.items[1]
        XCTAssertEqual(cc.slot.label, "CC")
        XCTAssertEqual(cc.slot.providerId, "claude")
        XCTAssertEqual(cc.percentInt, 72)
        XCTAssertEqual(cc.displayValue, "72%")
        XCTAssertEqual(cc.remainingColor, .green)

        // Slot 2: GRK (grok -> grok-included-allowance, used 27.0 -> remaining 73%)
        let grk = usageData.items[2]
        XCTAssertEqual(grk.slot.label, "GRK")
        XCTAssertEqual(grk.slot.providerId, "grok")
        XCTAssertEqual(grk.percentInt, 73)
        XCTAssertEqual(grk.displayValue, "73%")
        XCTAssertEqual(grk.remainingColor, .green)

        // Slot 3: GEM (gemini -> agy-gemini-weekly, remainingPercent 55.215704 -> 55%)
        let gem = usageData.items[3]
        XCTAssertEqual(gem.slot.label, "GEM")
        XCTAssertEqual(gem.slot.providerId, "gemini")
        XCTAssertEqual(gem.percentInt, 55)
        XCTAssertEqual(gem.displayValue, "55%")
        XCTAssertEqual(gem.remainingColor, .green)

        // The Claude/GPT pool is a GEM dropdown row, not its own column.
        XCTAssertFalse(usageData.items.contains { $0.slot.windowId == "agy-claudegpt-weekly" })
        XCTAssertEqual(usageData.detailItems[3].map(\.windowId), ["agy-claudegpt-weekly", "agy-claudegpt-5h"])
        XCTAssertEqual(usageData.detailItems[3].first?.percentInt, 100)

        // Slot 4: OR (openrouter -> openrouter-account-credits, remaining 5.59098 -> $5.59)
        let orItem = usageData.items[4]
        XCTAssertEqual(orItem.slot.label, "OR")
        XCTAssertEqual(orItem.slot.providerId, "openrouter")
        XCTAssertEqual(orItem.displayValue, "$5.59")
        XCTAssertNil(orItem.countdown)
        XCTAssertEqual(orItem.remainingCredits, 5.590982791)
    }

    func testMissingOrErrorProvider() {
        let errorProvider = UsageProvider(
            id: "codex",
            title: "OpenAI Codex",
            status: "error",
            windows: [UsageWindow(id: "codex-primary", label: "Weekly", usedPercent: 10.0)]
        )
        let missingWindowProvider = UsageProvider(
            id: "claude",
            title: "Claude Code",
            status: "ok",
            windows: [UsageWindow(id: "other-window", label: "Other", usedPercent: 20.0)]
        )
        let nullUsedProvider = UsageProvider(
            id: "grok",
            title: "Grok",
            status: "ok",
            windows: [UsageWindow(id: "grok-included-allowance", label: "Allowance", usedPercent: nil)]
        )

        let response = UsageResponse(
            generatedAt: "2026-09-22T03:00:00Z",
            stale: false,
            loading: false,
            providers: [errorProvider, missingWindowProvider, nullUsedProvider]
        )

        let usageData = UsageMapper.map(response: response)

        // Error provider -> "–"
        XCTAssertEqual(usageData.items[0].displayValue, "\u{2013}")
        XCTAssertNil(usageData.items[0].percentInt)

        // Missing window -> "–"
        XCTAssertEqual(usageData.items[1].displayValue, "\u{2013}")
        XCTAssertNil(usageData.items[1].percentInt)

        // Null used percent -> "–"
        XCTAssertEqual(usageData.items[2].displayValue, "\u{2013}")
        XCTAssertNil(usageData.items[2].percentInt)

        // Missing provider (gemini not in providers list) -> "–"
        XCTAssertEqual(usageData.items[3].displayValue, "\u{2013}")
        XCTAssertNil(usageData.items[3].percentInt)

        // Missing provider (openrouter not in providers list) -> "–"
        XCTAssertEqual(usageData.items[4].displayValue, "\u{2013}")
        XCTAssertNil(usageData.items[4].remainingCredits)
    }

    func testRemainingConversion() {
        // used 30 -> remaining 70
        let p1 = UsageProvider(id: "codex", title: "Codex", status: "ok",
                               windows: [UsageWindow(id: "codex-primary", label: "W", usedPercent: 30.0)])
        // remainingPercent preferred over usedPercent
        let p2 = UsageProvider(id: "claude", title: "Claude", status: "ok",
                               windows: [UsageWindow(id: "claude-weekly", label: "W", usedPercent: 30.0, remainingPercent: 85.0)])
        // clamp high: used -10 -> remaining 110 clamped to 100
        let p3 = UsageProvider(id: "grok", title: "Grok", status: "ok",
                               windows: [UsageWindow(id: "grok-included-allowance", label: "W", usedPercent: -10.0)])
        // clamp low: used 120 -> remaining -20 clamped to 0
        let p4 = UsageProvider(id: "gemini", title: "Gemini", status: "ok",
                               windows: [UsageWindow(id: "agy-gemini-weekly", label: "W", usedPercent: 120.0)])

        let data = UsageMapper.map(response: UsageResponse(providers: [p1, p2, p3, p4]))
        XCTAssertEqual(data.items[0].percentInt, 70)
        XCTAssertEqual(data.items[1].percentInt, 85)
        XCTAssertEqual(data.items[2].percentInt, 100)
        XCTAssertEqual(data.items[3].percentInt, 0)
    }

    func testColorThresholds() {
        // remaining >= 30 -> green
        XCTAssertEqual(RemainingColor.color(for: 30), .green)
        XCTAssertEqual(RemainingColor.color(for: 100), .green)

        // 29.6 -> 30 rounding decides by DISPLAYED integer -> 30 -> green
        let raw29_6 = 29.6
        let displayedInt = Int(raw29_6.rounded())
        XCTAssertEqual(RemainingColor.color(for: displayedInt), .green)

        // 10 <= remaining < 30 -> orange
        XCTAssertEqual(RemainingColor.color(for: 29), .orange)
        XCTAssertEqual(RemainingColor.color(for: 10), .orange)

        // remaining < 10 -> red
        XCTAssertEqual(RemainingColor.color(for: 9), .red)
        XCTAssertEqual(RemainingColor.color(for: 0), .red)

        // nil -> neutral
        XCTAssertEqual(RemainingColor.color(for: nil), .neutral)
    }

    func testTwoUnitCountdownFormatter() {
        let now = Date(timeIntervalSince1970: 1700000000)

        // 6d19h59m -> 6d 19h (6 * 86400 + 19 * 3600 + 59 * 60 = 590340)
        let d6h19m59 = now.addingTimeInterval(590340.0)
        XCTAssertEqual(UsageMapper.formatCountdown(from: d6h19m59, relativeTo: now), "6d 19h")

        // 1d0h5m -> 1d 0h (1 * 86400 + 5 * 60 = 86700)
        let d1h0m5 = now.addingTimeInterval(86700.0)
        XCTAssertEqual(UsageMapper.formatCountdown(from: d1h0m5, relativeTo: now), "1d 0h")

        // 19h42m30s -> 19h 42m (19 * 3600 + 42 * 60 + 30 = 70950)
        let h19m42s30 = now.addingTimeInterval(70950.0)
        XCTAssertEqual(UsageMapper.formatCountdown(from: h19m42s30, relativeTo: now), "19h 42m")

        // 42m -> 42m (42 * 60 = 2520)
        let m42 = now.addingTimeInterval(2520.0)
        XCTAssertEqual(UsageMapper.formatCountdown(from: m42, relativeTo: now), "42m")

        // 30s -> now
        let s30 = now.addingTimeInterval(30.0)
        XCTAssertEqual(UsageMapper.formatCountdown(from: s30, relativeTo: now), "now")

        // past -> now
        let past = now.addingTimeInterval(-100.0)
        XCTAssertEqual(UsageMapper.formatCountdown(from: past, relativeTo: now), "now")

        // nil -> nil
        XCTAssertNil(UsageMapper.formatCountdown(from: nil, relativeTo: now))
    }

    func testLoadingStatusTreatedLikeStale() {
        // Case 1: Status "loading" with window value present -> shows value dimmed
        let pLoading = UsageProvider(
            id: "codex",
            title: "Codex",
            status: "loading",
            windows: [UsageWindow(id: "codex-primary", label: "W", usedPercent: 20.0)]
        )
        let resp1 = UsageResponse(providers: [pLoading])
        let data1 = UsageMapper.map(response: resp1)
        XCTAssertEqual(data1.items[0].displayValue, "80%")
        XCTAssertTrue(data1.items[0].isStale)

        // Case 2: Status "loading" without window value, fallback to lastKnown
        let emptyLoading = UsageProvider(id: "codex", title: "Codex", status: "loading", windows: [])
        let resp2 = UsageResponse(providers: [emptyLoading])
        let data2 = UsageMapper.map(response: resp2, lastKnown: data1)
        XCTAssertEqual(data2.items[0].displayValue, "80%")
        XCTAssertTrue(data2.items[0].isStale)
    }

    func testStaleProviderShowsValue() {
        let staleGemini = UsageProvider(
            id: "gemini",
            title: "Gemini 3.8 Flash",
            status: "stale",
            stale: true,
            windows: [UsageWindow(id: "agy-gemini-weekly", label: "W", usedPercent: 44.784296)]
        )
        let response = UsageResponse(providers: [staleGemini])
        let data = UsageMapper.map(response: response)

        let gem = data.items[3]
        XCTAssertEqual(gem.displayValue, "55%") // 100 - 44.78 = 55.22 -> 55%
        XCTAssertEqual(gem.percentInt, 55)
        XCTAssertTrue(gem.isStale)
    }

    func testORFormatting() {
        XCTAssertEqual(UsageMapper.formatUSD(5.59098), "$5.59")
        XCTAssertEqual(UsageMapper.formatUSD(123.45), "$123")
        XCTAssertEqual(UsageMapper.formatUSD(nil), "\u{2013}")
    }

    func testISTDateFormatting() {
        let isoString = "2026-09-29T02:39:38Z"
        guard let date = UsageMapper.parseISO8601(isoString) else {
            XCTFail("Failed to parse ISO8601 date")
            return
        }
        let formatted = UsageMapper.formatISTResetDate(date)
        XCTAssertEqual(formatted, "resets Tue 29 Sep, 08:09 IST")
    }

    func testRelativeTimeFormatting() {
        let now = Date(timeIntervalSince1970: 1700000000)

        let justNowDate = Date(timeIntervalSince1970: 1700000000 - 20)
        XCTAssertEqual(
            UsageMapper.formatUpdatedAgo(from: justNowDate, relativeTo: now, isStale: false),
            "Updated just now"
        )

        let threeMinAgo = Date(timeIntervalSince1970: 1700000000 - 180)
        XCTAssertEqual(
            UsageMapper.formatUpdatedAgo(from: threeMinAgo, relativeTo: now, isStale: false),
            "Updated 3m ago"
        )
        XCTAssertEqual(
            UsageMapper.formatUpdatedAgo(from: threeMinAgo, relativeTo: now, isStale: true),
            "Updated 3m ago (stale)"
        )

        XCTAssertEqual(
            UsageMapper.formatUpdatedAgo(from: nil, relativeTo: now, isStale: true, isUnreachable: true),
            "Server unreachable"
        )
    }

    func testMenuRowFormatting() {
        let date = UsageMapper.parseISO8601("2026-09-23T17:00:00Z")
        let item = ProviderUsageItem(
            slot: ProviderSlot.allSlots[1],
            rawPercent: 70.0,
            percentInt: 70,
            displayValue: "70%",
            countdown: "1d 18h",
            remainingColor: .green,
            resetsAtDate: date,
            resetFormattedIST: "resets Wed 23 Sep, 22:29 IST",
            displayTitle: "Claude Code",
            status: "ok"
        )

        let row = UsageMapper.formatMenuRow(item: item)
        XCTAssertEqual(row, "Claude Code\t70% left\t·   1d 18h   ·   resets Wed 23 Sep, 22:29 IST")
    }

    func testOpenRouterMenuRowFormatting() {
        let item = ProviderUsageItem(
            slot: ProviderSlot.allSlots[4],
            rawPercent: nil,
            percentInt: nil,
            displayValue: "$5.59",
            countdown: nil,
            remainingColor: .neutral,
            resetsAtDate: nil,
            resetFormattedIST: nil,
            displayTitle: "OpenRouter",
            status: "ok",
            remainingCredits: 5.59,
            usedCredits: 5.41,
            totalCredits: 11.00
        )
        let row = UsageMapper.formatMenuRow(item: item)
        XCTAssertEqual(row, "OpenRouter\t$5.59 left\t·   $5.41 of $11.00 used")
    }

    @MainActor
    func testRenderer() {
        let initial = UsageData.initialPlaceholder()
        let image = StatusItemRenderer.renderImage(for: initial)

        XCTAssertEqual(image.size.height, 22.0)
        XCTAssertFalse(image.isTemplate) // Appearance aware!
        XCTAssertGreaterThan(image.size.width, 150.0)
        XCTAssertEqual(image.size.width, StatusItemRenderer.totalWidth(for: initial.items), accuracy: 0.01)
    }

    private func slotItem(_ index: Int, _ remaining: Int?, countdown: String? = nil, isStale: Bool = false) -> ProviderUsageItem {
        let slot = ProviderSlot.allSlots[index]
        if slot.isCredits {
            return ProviderUsageItem(
                slot: slot,
                rawPercent: nil,
                percentInt: nil,
                displayValue: "$5.59",
                countdown: nil,
                remainingColor: .neutral,
                resetsAtDate: nil,
                resetFormattedIST: nil,
                displayTitle: slot.defaultTitle,
                status: "ok",
                isStale: isStale,
                remainingCredits: 5.59,
                usedCredits: 5.41,
                totalCredits: 11.00
            )
        }
        return ProviderUsageItem(
            slot: slot,
            rawPercent: remaining.map(Double.init),
            percentInt: remaining,
            displayValue: remaining.map { "\($0)%" } ?? "\u{2013}",
            countdown: countdown,
            remainingColor: RemainingColor.color(for: remaining),
            resetsAtDate: nil,
            resetFormattedIST: nil,
            displayTitle: slot.defaultTitle,
            status: "ok",
            isStale: isStale
        )
    }

    /// Renders onto white at 4x and checks symmetry across all 5 columns:
    /// row 1 group centred, row 2 centred, equal gaps, vertical block centring, and equal row-1 baselines.
    @MainActor
    func testRendererSymmetry() throws {
        let cases: [[(Int?, String?)]] = [
            [(100, "6d 19h"), (72, "1d 0h"), (73, "5d 20h"), (55, "1d 1h")],
            [(100, "now"), (100, "23h 59m"), (100, "42m"), (100, "30d 23h")],
            [(5, "1d 0h"), (100, nil), (nil, "now"), (42, "2d 4h")]
        ]
        for values in cases {
            var items = values.enumerated().map { slotItem($0.offset, $0.element.0, countdown: $0.element.1) }
            items.append(slotItem(4, nil)) // 5th column: OpenRouter

            let data = UsageData(generatedAt: nil, isStale: false, isLoading: false, items: items)
            let image = StatusItemRenderer.renderImage(for: data, appearance: NSAppearance(named: .aqua))
            let scale: CGFloat = 4
            let w = Int(image.size.width * scale), h = Int(image.size.height * scale)
            let rep = try XCTUnwrap(NSBitmapImageRep(
                bitmapDataPlanes: nil, pixelsWide: w, pixelsHigh: h, bitsPerSample: 8,
                samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                bytesPerRow: 0, bitsPerPixel: 0))
            rep.size = image.size
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
            NSColor.white.setFill()
            NSRect(origin: .zero, size: image.size).fill()
            image.draw(in: NSRect(origin: .zero, size: image.size))
            NSGraphicsContext.restoreGraphicsState()

            func isInk(_ x: Int, _ y: Int) -> Bool {
                guard let c = rep.colorAt(x: x, y: y) else { return false }
                return c.redComponent < 0.90 || c.greenComponent < 0.90 || c.blueComponent < 0.90
            }
            let inkRows = (0..<h).filter { y in (0..<w).contains { isInk($0, y) } }
            let top = try XCTUnwrap(inkRows.first), bottom = try XCTUnwrap(inkRows.last)

            // Vertical: block centred within 0.5pt.
            XCTAssertEqual(CGFloat(top + bottom + 1) / 2 / scale, image.size.height / 2, accuracy: 0.5, "\(values)")

            let split = try XCTUnwrap((top..<bottom).first { !inkRows.contains($0) })

            // Total width matches expected sum of column widths + gaps + padding
            let expectedWidth = StatusItemRenderer.totalWidth(for: items)
            XCTAssertEqual(image.size.width, expectedWidth, accuracy: 0.01)

            // Verify row 1 group and row 2 countdown centering in each column
            var curX = StatusItemRenderer.paddingX
            var r1Baselines: [CGFloat] = []

            for col in 0..<5 {
                let colW = StatusItemRenderer.columnWidth(for: items[col])
                let colCentre = curX + colW / 2

                // Row 1 group centred in the column
                let r1Band = top..<split
                let r1Xs = (Int(curX * scale)..<Int((curX + colW) * scale)).filter { x in r1Band.contains { isInk(x, $0) } }
                let minX = try XCTUnwrap(r1Xs.first, "col \(col) row 1 empty")
                let maxX = try XCTUnwrap(r1Xs.last)
                let r1Centre = CGFloat(minX + maxX + 1) / 2 / scale
                XCTAssertEqual(r1Centre, colCentre, accuracy: 0.75, "col \(col) row 1 not centred \(values)")

                // Row 2 countdown centred in the column (when present)
                if items[col].countdown != nil {
                    let r2Band = split..<(bottom + 1)
                    let r2Xs = (Int(curX * scale)..<Int((curX + colW) * scale)).filter { x in r2Band.contains { isInk(x, $0) } }
                    let minCdX = try XCTUnwrap(r2Xs.first, "col \(col) countdown empty")
                    let maxCdX = try XCTUnwrap(r2Xs.last)
                    let r2Centre = CGFloat(minCdX + maxCdX + 1) / 2 / scale
                    XCTAssertEqual(r2Centre, colCentre, accuracy: 0.75, "col \(col) countdown not centred \(values)")
                } else {
                    // Missing reset (and OR, always) -> row 2 of this column carries no ink at all.
                    let r2Rows = Int((image.size.height - 10.5) * scale)..<h
                    let stray = (Int(curX * scale)..<Int((curX + colW) * scale)).contains { x in r2Rows.contains { isInk(x, $0) } }
                    XCTAssertFalse(stray, "col \(col) row 2 must be empty \(values)")
                }

                // Row 1 baseline for uppercase / digits in the label portion
                let labelStr = items[col].slot.label
                let labelW = (labelStr as NSString).size(withAttributes: [.font: StatusItemRenderer.labelFont]).width
                let fullStr = NSMutableAttributedString(string: "\(labelStr) ", attributes: [.font: StatusItemRenderer.labelFont])
                fullStr.append(NSAttributedString(string: items[col].displayValue, attributes: [.font: StatusItemRenderer.valueFontBold]))
                let fullW = fullStr.size().width
                let startX = curX + (colW - fullW) / 2
                // Lowest ink row of the label letters in row 1
                if let lBase = (top..<split).reversed().first(where: { y in
                    (Int(startX * scale)..<Int((startX + labelW) * scale)).contains { isInk($0, y) }
                }) {
                    r1Baselines.append(CGFloat(lBase) / scale)
                }

                curX += colW + StatusItemRenderer.gap
            }

            // Equal row-1 baselines across columns
            XCTAssertEqual(r1Baselines.count, 5)
            let baseMin = r1Baselines.min()!, baseMax = r1Baselines.max()!
            XCTAssertLessThanOrEqual(baseMax - baseMin, 0.25, "Row 1 baselines should be equal across all columns")
        }
    }

    // MARK: - Restored v2 coverage (adapted to v3) and v3 verification additions

    /// Restored from v2: malformed/partial JSON must decode leniently instead of failing the whole snapshot.
    func testJSONEdgeCasesDecodeLeniently() throws {
        // null providers -> empty list, all columns show en dash
        let nullProviders = try UsageMapper.parse(jsonData: Data(#"{"generatedAt":null,"stale":null,"providers":null}"#.utf8))
        XCTAssertTrue(nullProviders.providers.isEmpty)
        let emptyData = UsageMapper.map(response: nullProviders)
        XCTAssertEqual(emptyData.items.count, 5)
        XCTAssertTrue(emptyData.items.allSatisfy { $0.displayValue == "\u{2013}" && $0.countdown == nil })

        // missing providers key entirely
        XCTAssertTrue(try UsageMapper.parse(jsonData: Data("{}".utf8)).providers.isEmpty)

        // null title/status/windows on an unrelated provider, wrong-typed fields on displayed ones
        let json = #"""
        {"generatedAt":"2026-09-22T03:00:00.123Z","providers":[
          {"id":"omniroute","title":null,"status":null,"windows":null},
          {"id":"codex","title":"OpenAI Codex","status":"ok","windows":[
            {"id":"codex-primary","label":null,"usedPercent":"oops","remainingPercent":64.4,"resetsAt":"not-a-date"}]},
          {"id":"claude","status":"ok","windows":[{"id":"claude-weekly","usedPercent":null,"remainingPercent":null}]},
          {"id":"grok","title":"Grok","status":"OK","windows":[{"id":"grok-included-allowance","usedPercent":90.5}]},
          {"id":"openrouter","status":"ok","windows":[{"id":"openrouter-account-credits","remaining":"x","used":1,"total":2}]}
        ]}
        """#
        let resp = try UsageMapper.parse(jsonData: Data(json.utf8))
        XCTAssertEqual(resp.providers.count, 5)
        let omni = try XCTUnwrap(resp.providers.first { $0.id == "omniroute" })
        XCTAssertEqual(omni.title, "")
        XCTAssertEqual(omni.status, "unknown")
        XCTAssertTrue(omni.windows.isEmpty)

        let data = UsageMapper.map(response: resp)
        XCTAssertNotNil(data.generatedAt, "fractional-second ISO8601 must parse")
        XCTAssertEqual(data.items[0].displayValue, "64%", "bad usedPercent ignored, remainingPercent used")
        XCTAssertNil(data.items[0].countdown, "unparseable resetsAt -> empty countdown slot")
        XCTAssertEqual(data.items[1].displayValue, "\u{2013}", "both percents null -> en dash")
        XCTAssertEqual(data.items[1].displayTitle, "Claude Code", "missing title falls back")
        XCTAssertEqual(data.items[2].displayValue, "10%", "status is case-insensitive; 100-90.5=9.5 rounds to 10")
        XCTAssertEqual(data.items[2].remainingColor, .orange)
        XCTAssertEqual(data.items[4].displayValue, "\u{2013}", "wrong-typed remaining -> en dash")
    }

    /// Restored from v2: an unreachable server keeps the last values (with colours) and dims every column.
    func testUnreachableKeepsLastValuesAndMarksDimmed() throws {
        let data = try UsageMapper.map(response: UsageMapper.parse(jsonData: loadFixtureData()))
        let down = UsageData.unreachable(lastKnown: data)
        XCTAssertTrue(down.isUnreachable)
        XCTAssertTrue(down.isStale)
        XCTAssertEqual(down.items.map(\.displayValue), data.items.map(\.displayValue))
        XCTAssertEqual(down.items.map(\.remainingColor), data.items.map(\.remainingColor))
        XCTAssertEqual(UsageMapper.formatUpdatedAgo(from: down.generatedAt, relativeTo: Date(), isStale: down.isStale,
                                                    isUnreachable: true).hasSuffix("(stale)"), true)

        // No previous data -> all en dashes, dimmed, "Server unreachable".
        let cold = UsageData.unreachable()
        XCTAssertTrue(cold.items.allSatisfy { $0.displayValue == "\u{2013}" && $0.isStale && $0.remainingColor == .neutral })
        XCTAssertEqual(UsageMapper.formatUpdatedAgo(from: nil, isStale: true, isUnreachable: true), "Server unreachable")
    }

    /// v3: the colour is decided by the DISPLAYED (rounded, clamped) integer, through the real mapper path.
    func testColorDecidedByDisplayedIntegerThroughMapper() {
        func mapped(remaining: Double? = nil, used: Double? = nil) -> ProviderUsageItem {
            let p = UsageProvider(id: "codex", title: "Codex", status: "ok",
                                  windows: [UsageWindow(id: "codex-primary", label: "W", usedPercent: used, remainingPercent: remaining)])
            return UsageMapper.map(response: UsageResponse(providers: [p])).items[0]
        }
        let cases: [(ProviderUsageItem, String, RemainingColor)] = [
            (mapped(remaining: 29.6), "30%", .green),   // rounds up across the threshold -> green
            (mapped(remaining: 29.5), "30%", .green),
            (mapped(remaining: 29.4), "29%", .orange),
            (mapped(used: 70.4), "30%", .green),        // 100 - 70.4 = 29.6
            (mapped(remaining: 9.5), "10%", .orange),
            (mapped(remaining: 9.49), "9%", .red),
            (mapped(used: 99.6), "0%", .red),
            (mapped(remaining: 150), "100%", .green),   // clamp high
            (mapped(remaining: -3), "0%", .red),        // clamp low
        ]
        for (item, text, color) in cases {
            XCTAssertEqual(item.displayValue, text)
            XCTAssertEqual(item.remainingColor, color, text)
            XCTAssertEqual(RemainingColor.color(for: item.percentInt), item.remainingColor, "colour must follow displayed int")
        }
    }

    /// v3: countdown boundaries are floored, two units, no leading zeros.
    func testTwoUnitCountdownBoundaries() {
        let now = Date(timeIntervalSince1970: 1700000000)
        func cd(_ s: TimeInterval) -> String? { UsageMapper.formatCountdown(from: now.addingTimeInterval(s), relativeTo: now) }
        XCTAssertEqual(cd(59.9), "now")
        XCTAssertEqual(cd(60), "1m")
        XCTAssertEqual(cd(3599), "59m")
        XCTAssertEqual(cd(3600), "1h 0m")
        XCTAssertEqual(cd(3 * 3600 + 5 * 60 + 59), "3h 5m")
        XCTAssertEqual(cd(86399), "23h 59m")
        XCTAssertEqual(cd(86400), "1d 0h")
        XCTAssertEqual(cd(30 * 86400 - 30), "29d 23h")  // live 30-day codex window
        XCTAssertEqual(cd(30 * 86400 + 23 * 3600 + 3599), "30d 23h")
        XCTAssertEqual(cd(0), "now")
    }

    /// v3 loading-as-stale: a loading provider inherits the last countdown/credits; an error provider does not.
    func testLoadingInheritsButErrorDoesNotInheritPreviousValues() {
        let now = Date(timeIntervalSince1970: 1700000000)
        let reset = "2023-11-16T00:00:00Z"  // ~1d 1h after `now`
        let okResp = UsageResponse(providers: [
            UsageProvider(id: "gemini", title: "Gemini", status: "ok",
                          windows: [UsageWindow(id: "agy-gemini-weekly", label: "W", usedPercent: 92.0, resetsAt: reset)]),
            UsageProvider(id: "openrouter", title: "OR", status: "ok",
                          windows: [UsageWindow(id: "openrouter-account-credits", label: "C", usedPercent: nil,
                                                used: 5.41, total: 11.0, remaining: 5.59)])
        ])
        let ok = UsageMapper.map(response: okResp, now: now)
        XCTAssertEqual(ok.items[3].displayValue, "8%")
        XCTAssertEqual(ok.items[3].remainingColor, .red)
        XCTAssertNotNil(ok.items[3].countdown)

        let loading = UsageMapper.map(response: UsageResponse(providers: [
            UsageProvider(id: "gemini", title: "Gemini", status: "loading", windows: []),
            UsageProvider(id: "openrouter", title: "OR", status: "loading", windows: [])
        ]), lastKnown: ok, now: now)
        XCTAssertEqual(loading.items[3].displayValue, "8%")
        XCTAssertEqual(loading.items[3].remainingColor, .red, "stale/loading keeps the colour (dimmed at render)")
        XCTAssertTrue(loading.items[3].isStale)
        XCTAssertEqual(loading.items[3].countdown, ok.items[3].countdown)
        XCTAssertEqual(loading.items[4].displayValue, "$5.59")
        XCTAssertTrue(loading.items[4].isStale)
        XCTAssertEqual(UsageMapper.formatMenuRow(item: loading.items[4]), "OpenRouter\t$5.59 left\t·   $5.41 of $11.00 used")

        let unavailable = UsageMapper.map(response: UsageResponse(providers: [
            UsageProvider(id: "gemini", title: "Gemini", status: "unavailable", windows: []),
            UsageProvider(id: "openrouter", title: "OR", status: "error", windows: [])
        ]), lastKnown: ok, now: now)
        XCTAssertEqual(unavailable.items[3].displayValue, "\u{2013}")
        XCTAssertNil(unavailable.items[3].countdown, "no stale countdown next to an en dash")
        XCTAssertEqual(unavailable.items[4].displayValue, "\u{2013}")
        XCTAssertNil(unavailable.items[4].usedCredits)
        XCTAssertEqual(UsageMapper.formatMenuRow(item: unavailable.items[3]), "Google Gemini\t\u{2013}\t·   \u{2013}")
    }

    @MainActor
    private func rasterize(_ image: NSImage, scale: CGFloat, background: NSColor) throws -> NSBitmapImageRep {
        let rep = try XCTUnwrap(NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: Int(image.size.width * scale), pixelsHigh: Int(image.size.height * scale),
            bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
            bytesPerRow: 0, bitsPerPixel: 0))
        rep.size = image.size
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        background.setFill()
        NSRect(origin: .zero, size: image.size).fill()
        image.draw(in: NSRect(origin: .zero, size: image.size))
        NSGraphicsContext.restoreGraphicsState()
        return rep
    }

    /// v4: In Row 1 label and percent share their baseline; in Row 2 countdowns share their baseline across columns.
    @MainActor
    func testCountdownSharesPercentBaseline() throws {
        let items = [slotItem(0, 100, countdown: "30d 23h"), slotItem(1, 70, countdown: "1d 0h"),
                     slotItem(2, 5, countdown: "42m"), slotItem(3, 30, countdown: "23h 59m"), slotItem(4, nil)]
        let image = StatusItemRenderer.renderImage(for: UsageData(generatedAt: nil, isStale: false, isLoading: false, items: items),
                                                   appearance: NSAppearance(named: .aqua))
        let scale: CGFloat = 4
        let rep = try rasterize(image, scale: scale, background: .white)
        func lowestInkRow(x0: CGFloat, x1: CGFloat, yRange: Range<Int>) -> Int? {
            yRange.reversed().first { y in
                (Int(x0 * scale)..<Int(x1 * scale)).contains { x in
                    guard let c = rep.colorAt(x: x, y: y) else { return false }
                    return c.redComponent < 0.8 || c.greenComponent < 0.8 || c.blueComponent < 0.8
                }
            }
        }

        let split = Int(10.5 * scale)
        let r1Range = 0..<split
        let r2Range = split..<rep.pixelsHigh

        // 1. Verify that within Row 1, each column's label and percent share the same baseline.
        var curX = StatusItemRenderer.paddingX
        var cdBaselines: [CGFloat] = []
        for col in 0..<4 {
            let colW = StatusItemRenderer.columnWidth(for: items[col])
            let labelStr = items[col].slot.label
            let valStr = items[col].displayValue
            let labelW = (labelStr as NSString).size(withAttributes: [.font: StatusItemRenderer.labelFont]).width
            let fullStr = NSMutableAttributedString(string: "\(labelStr) ", attributes: [.font: StatusItemRenderer.labelFont])
            fullStr.append(NSAttributedString(string: valStr, attributes: [.font: StatusItemRenderer.valueFontBold]))
            let fullW = fullStr.size().width
            let startX = curX + (colW - fullW) / 2

            let lBase = try XCTUnwrap(lowestInkRow(x0: startX, x1: startX + labelW, yRange: r1Range))
            let vBase = try XCTUnwrap(lowestInkRow(x0: startX + labelW + 2.0, x1: startX + fullW + 1.0, yRange: r1Range))
            XCTAssertEqual(CGFloat(lBase) / scale, CGFloat(vBase) / scale, accuracy: 0.25, "col \(col) row 1 label and percent baseline mismatch")

            // 2. Check row 2 countdown baseline
            if let cBase = lowestInkRow(x0: curX, x1: curX + colW, yRange: r2Range) {
                cdBaselines.append(CGFloat(cBase) / scale)
            }

            curX += colW + StatusItemRenderer.gap
        }

        // Countdowns in row 2 across all columns share the same baseline
        XCTAssertEqual(cdBaselines.count, 4)
        let cdMin = cdBaselines.min()!, cdMax = cdBaselines.max()!
        XCTAssertLessThanOrEqual(cdMax - cdMin, 0.25, "Row 2 countdown baselines should match across columns")
    }

    /// v3/v4: only the percent is coloured; labels/countdowns stay neutral and adapt to light AND dark menu bars.
    @MainActor
    func testOnlyPercentColouredAndNeutralTextAdaptsToAppearance() throws {
        let items = [slotItem(0, 100, countdown: "6d 19h"), slotItem(1, 20, countdown: "1d 0h"),
                     slotItem(2, 5, countdown: "42m"), slotItem(3, nil), slotItem(4, nil)]
        let data = UsageData(generatedAt: nil, isStale: false, isLoading: false, items: items)
        let scale: CGFloat = 4
        let split = 10.5 * scale  // Row 1 is drawn at y=10.5pt, Row 2 at y=1.0pt

        for (name, bg, wantLightNeutral) in [(NSAppearance.Name.aqua, NSColor.white, false),
                                             (.darkAqua, NSColor(white: 0.15, alpha: 1), true)] {
            let image = StatusItemRenderer.renderImage(for: data, appearance: NSAppearance(named: name))
            let rep = try rasterize(image, scale: scale, background: bg)
            func inkPixels(x0: CGFloat, x1: CGFloat, labelRow: Bool) -> [NSColor] {
                var out: [NSColor] = []
                for y in 0..<rep.pixelsHigh where (CGFloat(rep.pixelsHigh - y) > split) == labelRow {
                    for x in Int(x0 * scale)..<Int(x1 * scale) {
                        guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else { continue }
                        let bgc = bg.usingColorSpace(.deviceRGB)!
                        if abs(c.redComponent - bgc.redComponent) + abs(c.greenComponent - bgc.greenComponent)
                            + abs(c.blueComponent - bgc.blueComponent) > 0.6 { out.append(c) }
                    }
                }
                return out
            }
            func chroma(_ c: NSColor) -> CGFloat {
                max(c.redComponent, c.greenComponent, c.blueComponent) - min(c.redComponent, c.greenComponent, c.blueComponent)
            }

            var curX = StatusItemRenderer.paddingX
            for col in 0..<3 {
                let colW = StatusItemRenderer.columnWidth(for: items[col])
                let labelStr = items[col].slot.label
                let valStr = items[col].displayValue
                let labelW = (labelStr as NSString).size(withAttributes: [.font: StatusItemRenderer.labelFont]).width
                let spaceW = (" " as NSString).size(withAttributes: [.font: StatusItemRenderer.labelFont]).width
                let fullStr = NSMutableAttributedString(string: "\(labelStr) ", attributes: [.font: StatusItemRenderer.labelFont])
                fullStr.append(NSAttributedString(string: valStr, attributes: [.font: StatusItemRenderer.valueFontBold]))
                let fullW = fullStr.size().width
                let startX = curX + (colW - fullW) / 2

                let label = inkPixels(x0: startX - 1, x1: startX + labelW + 0.5, labelRow: true)
                let percent = inkPixels(x0: startX + labelW + spaceW - 0.5, x1: startX + fullW + 1, labelRow: true)
                let countdown = inkPixels(x0: curX, x1: curX + colW, labelRow: false)

                XCTAssertFalse(percent.isEmpty || countdown.isEmpty || label.isEmpty, "\(name) col \(col) missing ink")
                let strongest = try XCTUnwrap(percent.max { chroma($0) < chroma($1) })
                XCTAssertGreaterThan(chroma(strongest), 0.4, "\(name) col \(col) percent should be coloured")
                let want: (NSColor) -> Bool = [
                    { $0.greenComponent > $0.redComponent + 0.2 && $0.greenComponent > $0.blueComponent + 0.2 },  // green
                    { $0.redComponent > $0.blueComponent + 0.4 && $0.greenComponent > $0.blueComponent + 0.1 },   // orange
                    { $0.redComponent > $0.greenComponent + 0.4 && $0.redComponent > $0.blueComponent + 0.3 }     // red
                ][col]
                XCTAssertTrue(want(strongest), "\(name) col \(col) wrong hue \(strongest)")
                for c in countdown + label {
                    XCTAssertLessThan(chroma(c), 0.08, "\(name) col \(col) neutral text must not be coloured")
                }
                // Glyph cores (strongest ink) must be dark on a light bar and light on a dark bar.
                let reds = (countdown + label).map(\.redComponent)
                if wantLightNeutral {
                    XCTAssertGreaterThan(try XCTUnwrap(reds.max()), 0.6, "\(name) col \(col) neutral text too dark")
                } else {
                    XCTAssertLessThan(try XCTUnwrap(reds.min()), 0.4, "\(name) col \(col) neutral text too light")
                }

                curX += colW + StatusItemRenderer.gap
            }
        }
    }

    /// v4: Uniform gap between columns (~10pt) and small outer padding (~3pt).
    @MainActor
    func testUniformGapsAndPadding() {
        XCTAssertEqual(StatusItemRenderer.gap, 10.0, accuracy: 0.01)
        XCTAssertEqual(StatusItemRenderer.paddingX, 3.0, accuracy: 0.01)

        let widths = ProviderSlot.allSlots.map { StatusItemRenderer.columnWidth(for: $0) }
        let expectedTotal = 2 * StatusItemRenderer.paddingX + widths.reduce(0, +) + CGFloat(widths.count - 1) * StatusItemRenderer.gap
        XCTAssertEqual(StatusItemRenderer.totalWidth, expectedTotal, accuracy: 0.01)
    }

    /// v4: Per-column content widths based on each provider's widest possible row 1 and row 2.
    @MainActor
    func testPerColumnContentWidths() {
        func w(_ s: NSAttributedString) -> CGFloat { s.size().width }
        func row1(_ label: String, _ value: String, _ font: NSFont) -> NSAttributedString {
            let a = NSMutableAttributedString(string: "\(label) ", attributes: [.font: StatusItemRenderer.labelFont])
            a.append(NSAttributedString(string: value, attributes: [.font: font]))
            return a
        }
        let widestCountdown = ["30d 23h", "23h 59m", "29d 23h"].map {
            w(NSAttributedString(string: $0, attributes: [.font: StatusItemRenderer.countdownFont]))
        }.max()!
        for slot in ProviderSlot.allSlots {
            let width = StatusItemRenderer.columnWidth(for: slot)
            XCTAssertGreaterThanOrEqual(width, 40.0)
            XCTAssertLessThanOrEqual(width, 60.0)
            // Every possible row 1 / row 2 fits the column, and the width is not padded beyond the widest content.
            let widestRow1 = slot.isCredits
                ? max(w(row1(slot.label, "$999", StatusItemRenderer.valueFontNormal)),
                      w(row1(slot.label, "$99.99", StatusItemRenderer.valueFontNormal)))
                : w(row1(slot.label, "100%", StatusItemRenderer.valueFontBold))
            XCTAssertGreaterThanOrEqual(width, widestRow1, slot.label)
            if !slot.isCredits { XCTAssertGreaterThanOrEqual(width, widestCountdown, slot.label) }
            XCTAssertLessThanOrEqual(width, ceil(max(widestRow1, slot.isCredits ? 0 : widestCountdown)), slot.label)
        }
        // OR row 2 is empty through the real mapper, even when the credits window carries a resetsAt;
        // a percent column with no resetsAt also gets an empty row 2.
        let resp = UsageResponse(providers: [
            UsageProvider(id: "codex", title: "Codex", status: "ok",
                          windows: [UsageWindow(id: "codex-primary", label: "W", usedPercent: 10)]),
            UsageProvider(id: "openrouter", title: "OR", status: "ok",
                          windows: [UsageWindow(id: "openrouter-account-credits", label: "C", usedPercent: 49,
                                                resetsAt: "2026-10-01T00:00:00Z", remaining: 5.59)])
        ])
        let mapped = UsageMapper.map(response: resp)
        XCTAssertEqual(mapped.items[0].displayValue, "90%")
        XCTAssertNil(mapped.items[0].countdown, "missing reset -> empty row 2")
        XCTAssertEqual(mapped.items[4].displayValue, "$5.59")
        XCTAssertNil(mapped.items[4].countdown, "OR row 2 must be empty")
    }

    /// v4: a stale column (and the whole bar when unreachable) keeps its colour but is drawn at ~50% alpha.
    @MainActor
    func testStaleColumnDimmedInTwoRowLayout() throws {
        let scale: CGFloat = 4
        func peakInk(_ data: UsageData, col: Int) throws -> CGFloat {
            let rep = try rasterize(StatusItemRenderer.renderImage(for: data, appearance: NSAppearance(named: .aqua)),
                                    scale: scale, background: .white)
            var x0 = StatusItemRenderer.paddingX
            for i in 0..<col { x0 += StatusItemRenderer.columnWidth(for: data.items[i]) + StatusItemRenderer.gap }
            let x1 = x0 + StatusItemRenderer.columnWidth(for: data.items[col])
            var peak: CGFloat = 0
            for y in 0..<rep.pixelsHigh {
                for x in Int(x0 * scale)..<Int(x1 * scale) {
                    guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else { continue }
                    peak = max(peak, 3 - c.redComponent - c.greenComponent - c.blueComponent)
                }
            }
            return peak
        }
        let fresh = [slotItem(0, 5, countdown: "1d 0h"), slotItem(1, 5, countdown: "1d 0h", isStale: true),
                     slotItem(2, 73), slotItem(3, 55), slotItem(4, nil)]
        let data = UsageData(generatedAt: nil, isStale: false, isLoading: false, items: fresh)
        let normal = try peakInk(data, col: 0), stale = try peakInk(data, col: 1)
        XCTAssertLessThan(stale, normal * 0.7, "stale column must be dimmed")
        XCTAssertGreaterThan(stale, normal * 0.3, "stale column must stay visible")
        let down = try peakInk(UsageData.unreachable(lastKnown: data), col: 0)
        XCTAssertLessThan(down, normal * 0.7, "unreachable dims every column")
    }

    /// v4.1: Ink-to-ink gaps between adjacent columns match the target ~10pt spacing (~10-12pt)
    /// when columns are dynamically sized to current content.
    @MainActor
    func testCurrentContentSpacingAndInkGaps() throws {
        let items: [ProviderUsageItem] = [
            slotItem(0, 100, countdown: "6d 19h"),
            slotItem(1, 100, countdown: "1d 0h"),
            slotItem(2, 20, countdown: "42m"),
            slotItem(3, nil, countdown: nil),
            slotItem(4, nil, countdown: nil),
        ]
        let data = UsageData(generatedAt: nil, isStale: false, isLoading: false, items: items)
        let image = StatusItemRenderer.renderImage(for: data, appearance: NSAppearance(named: .aqua))
        let scale: CGFloat = 4
        let rep = try rasterize(image, scale: scale, background: .white)

        var curX = StatusItemRenderer.paddingX
        var inkSpans: [(col: Int, minX: CGFloat, maxX: CGFloat)] = []

        for col in 0..<items.count {
            let colW = StatusItemRenderer.columnWidth(for: items[col])
            var minPx: Int?
            var maxPx: Int?
            let xStart = Int(curX * scale)
            let xEnd = Int((curX + colW) * scale)
            for x in xStart..<xEnd {
                for y in 0..<rep.pixelsHigh {
                    guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else { continue }
                    if c.redComponent < 0.95 || c.greenComponent < 0.95 || c.blueComponent < 0.95 {
                        if minPx == nil { minPx = x }
                        maxPx = x
                    }
                }
            }
            let minPt = CGFloat(try XCTUnwrap(minPx, "col \(col) must have ink")) / scale
            let maxPt = CGFloat(try XCTUnwrap(maxPx, "col \(col) must have ink")) / scale
            inkSpans.append((col: col, minX: minPt, maxX: maxPt))
            curX += colW + StatusItemRenderer.gap
        }

        // Check ink-to-ink gaps between adjacent columns: each is around 11pt (~10pt target)
        for i in 0..<(inkSpans.count - 1) {
            let gap = inkSpans[i + 1].minX - inkSpans[i].maxX
            XCTAssertGreaterThanOrEqual(gap, 9.5, "Ink gap between col \(i) and \(i+1) too small (\(gap)pt)")
            XCTAssertLessThanOrEqual(gap, 13.0, "Ink gap between col \(i) and \(i+1) too large (\(gap)pt)")
        }

        // Column width is exactly the current content: max(actual row 1, actual row 2), no extra padding.
        for item in items {
            let r1 = NSMutableAttributedString(string: "\(item.slot.label) ", attributes: [.font: StatusItemRenderer.labelFont])
            r1.append(NSAttributedString(string: item.displayValue, attributes: [
                .font: item.slot.isCredits ? StatusItemRenderer.valueFontNormal : StatusItemRenderer.valueFontBold]))
            let r2 = item.countdown.map { ($0 as NSString).size(withAttributes: [.font: StatusItemRenderer.countdownFont]).width } ?? 0
            XCTAssertEqual(StatusItemRenderer.columnWidth(for: item), ceil(max(r1.size().width, r2)), accuracy: 1.0, item.slot.label)
        }

        // Dynamic width should be significantly narrower than widest-possible static columns
        let dynamicTotal = StatusItemRenderer.totalWidth(for: items)
        let staticTotal = StatusItemRenderer.totalWidth(for: [])
        XCTAssertLessThan(dynamicTotal, staticTotal - 30.0, "Dynamic sizing should save space in menubar")
    }

    private func loadConfigDefaultsData() throws -> Data {
        #if SWIFT_PACKAGE
        if let url = Bundle.module.url(forResource: "config_defaults", withExtension: "json", subdirectory: "Fixtures") {
            return try Data(contentsOf: url)
        }
        if let url = Bundle.module.url(forResource: "config_defaults", withExtension: "json") {
            return try Data(contentsOf: url)
        }
        #endif

        let testFileDir = URL(fileURLWithPath: #file).deletingLastPathComponent()
        let fixtureURL = testFileDir.appendingPathComponent("Fixtures/config_defaults.json")
        return try Data(contentsOf: fixtureURL)
    }

    func testConfigParsingDefaults() throws {
        let data = try loadConfigDefaultsData()
        let result = ConfigLoader.load(jsonData: data)
        XCTAssertNil(result.error)
        let cfg = result.config

        XCTAssertEqual(cfg.endpoint, "http://127.0.0.1:17321")
        XCTAssertEqual(cfg.pollSeconds, 60.0)
        XCTAssertEqual(cfg.timeZone, "system")
        XCTAssertEqual(cfg.thresholds.green, 30.0)
        XCTAssertEqual(cfg.thresholds.orange, 10.0)
        XCTAssertEqual(cfg.notifications.enabled, true)
        XCTAssertEqual(cfg.notifications.belowPercent, 10.0)

        XCTAssertEqual(cfg.columns.count, 5)
        let labels = cfg.columns.map { $0.label }
        XCTAssertEqual(labels, ["OAI", "CC", "GRK", "GEM", "OR"])

        XCTAssertEqual(cfg.menuExtraWindows.count, 0)
        XCTAssertEqual(cfg.columns.first { $0.label == "CC" }?.fiveHourWindow, "claude-five-hour")
        XCTAssertEqual(cfg.columns.first { $0.label == "GEM" }?.fiveHourWindow, "agy-gemini-5h")
        XCTAssertNil(cfg.columns.first { $0.label == "OAI" }?.fiveHourWindow)

        XCTAssertEqual(cfg.layout.gap, 10.0)
        XCTAssertEqual(cfg.layout.paddingX, 3.0)
        XCTAssertEqual(cfg.layout.labelFontSize, 8.5)
        XCTAssertEqual(cfg.layout.valueFontSize, 9.0)
        XCTAssertEqual(cfg.layout.countdownFontSize, 8.0)
    }

    func testAGYClaudeGPTDefaultsAndFixtureWindows() throws {
        XCTAssertEqual(MenubarConfig.defaultColumns.map(\.label), ["OAI", "CC", "GRK", "GEM", "OR"])
        let gem = try XCTUnwrap(MenubarConfig.defaultColumns.first { $0.label == "GEM" })
        XCTAssertEqual(gem.details?.map(\.window), ["agy-claudegpt-weekly", "agy-claudegpt-5h"])
        XCTAssertEqual(MenubarConfig.defaultColumns.compactMap(\.fiveHourWindow), [
            "claude-five-hour", "agy-gemini-5h"
        ])
        XCTAssertTrue(MenubarConfig.defaultExtraWindows.isEmpty)

        let response = try UsageMapper.parse(jsonData: loadFixtureData())
        let gemini = try XCTUnwrap(response.providers.first { $0.id == "gemini" })
        XCTAssertNotNil(gemini.windows.first { $0.id == "agy-claudegpt-weekly" })
        XCTAssertNotNil(gemini.windows.first { $0.id == "agy-claudegpt-5h" })
    }

    func testConfigDeepMerge() throws {
        let base: [String: Any] = [
            "endpoint": "http://127.0.0.1:17321",
            "timeZone": "system",
            "thresholds": [
                "green": 30.0,
                "orange": 10.0
            ],
            "layout": [
                "gap": 10.0,
                "paddingX": 3.0
            ],
            "columns": [
                ["label": "BASE_COL"]
            ]
        ]

        let override: [String: Any] = [
            "endpoint": "http://custom-host:8080",
            "thresholds": [
                "orange": 5.0
            ],
            "columns": [
                ["label": "OVERRIDE_COL"]
            ]
        ]

        let merged = ConfigLoader.deepMerge(base: base, override: override)

        // Scalar override
        XCTAssertEqual(merged["endpoint"] as? String, "http://custom-host:8080")
        XCTAssertEqual(merged["timeZone"] as? String, "system")

        // Nested dict merge (green kept from base, orange overridden)
        guard let thresholds = merged["thresholds"] as? [String: Any] else {
            XCTFail("thresholds dictionary missing")
            return
        }
        XCTAssertEqual(thresholds["green"] as? Double, 30.0)
        XCTAssertEqual(thresholds["orange"] as? Double, 5.0)

        // Layout untouched from base
        guard let layout = merged["layout"] as? [String: Any] else {
            XCTFail("layout dictionary missing")
            return
        }
        XCTAssertEqual(layout["gap"] as? Double, 10.0)

        // Array wholesale replacement (not concatenated)
        guard let cols = merged["columns"] as? [[String: Any]] else {
            XCTFail("columns array missing")
            return
        }
        XCTAssertEqual(cols.count, 1)
        XCTAssertEqual(cols[0]["label"] as? String, "OVERRIDE_COL")
    }

    func testConfigFallbackOnError() throws {
        let invalidJsonData = Data("{ this is corrupt json !!! }".utf8)
        let result = ConfigLoader.load(jsonData: invalidJsonData)

        // Must record an error and not crash
        XCTAssertNotNil(result.error)
        // Config falls back to default
        XCTAssertEqual(result.config.columns.count, 5)
        XCTAssertEqual(result.config.endpoint, "http://127.0.0.1:17321")
        XCTAssertEqual(result.config.columns[0].label, "OAI")
    }

    func testConfigFallbackOnInvalidSchemaValues() {
        let invalid = Data(#"{"menubar":{"endpoint":"not a URL","pollSeconds":0,"columns":[{"label":"BAD","provider":"x","window":"y","metric":"tokens"}]}}"#.utf8)
        let result = ConfigLoader.load(jsonData: invalid)

        XCTAssertNotNil(result.error)
        XCTAssertEqual(result.config, .default)
    }

    func testInvalidBundledConfigReportsErrorAndUsesCompiledDefaults() throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("ModelUsageBarTests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let bundledURL = directory.appendingPathComponent("defaults.json")
        try Data("{ broken".utf8).write(to: bundledURL)

        let result = ConfigLoader.load(
            userConfigPath: directory.appendingPathComponent("missing-user.json").path,
            bundledDefaultsURL: bundledURL,
            arguments: [],
            environment: [:]
        )
        XCTAssertNotNil(result.error)
        XCTAssertEqual(result.config, .default)
    }

    @MainActor
    func testConfigGLMColumn() throws {
        // config.example-style json with GLM column added
        let configJson = """
        {
          "menubar": {
            "columns": [
              {
                "label": "GLM",
                "provider": "zai",
                "window": "weekly",
                "metric": "remainingPercent",
                "field": "remaining",
                "title": "Zhipu GLM",
                "enabled": true
              }
            ]
          }
        }
        """
        let data = Data(configJson.utf8)
        let result = ConfigLoader.load(jsonData: data)
        XCTAssertNil(result.error)
        let cfg = result.config

        XCTAssertEqual(cfg.columns.count, 1)
        XCTAssertEqual(cfg.columns[0].label, "GLM")
        XCTAssertEqual(cfg.columns[0].provider, "zai")
        XCTAssertEqual(cfg.columns[0].window, "weekly")

        // Usage response containing zai provider
        let response = UsageResponse(
            generatedAt: "2026-09-22T03:00:00Z",
            stale: false,
            loading: false,
            providers: [
                UsageProvider(
                    id: "zai",
                    title: "Zhipu GLM",
                    status: "ok",
                    windows: [
                        UsageWindow(
                            id: "weekly",
                            label: "Weekly",
                            usedPercent: 40.0,
                            remainingPercent: nil,
                            resetsAt: "2026-09-29T00:00:00Z"
                        )
                    ]
                )
            ]
        )

        let mapped = UsageMapper.map(response: response, config: cfg)
        XCTAssertEqual(mapped.items.count, 1)
        let glmItem = mapped.items[0]
        XCTAssertEqual(glmItem.slot.label, "GLM")
        XCTAssertEqual(glmItem.slot.providerId, "zai")
        XCTAssertEqual(glmItem.slot.windowId, "weekly")
        XCTAssertEqual(glmItem.percentInt, 60)
        XCTAssertEqual(glmItem.displayValue, "60%")
        XCTAssertEqual(glmItem.remainingColor, RemainingColor.green)
        XCTAssertEqual(glmItem.displayTitle, "Zhipu GLM")

        // Renderer renders GLM column cleanly
        let image = StatusItemRenderer.renderImage(for: mapped, appearance: NSAppearance(named: .aqua), layout: cfg.layout)
        XCTAssertGreaterThan(image.size.width, 0)
        XCTAssertGreaterThan(StatusItemRenderer.totalWidth(for: mapped.items, layout: cfg.layout), 0)
    }

    func testNotificationDedupToleratesResetJitterAndPrunes() throws {
        let suiteName = "testNotificationJitter_\(UUID().uuidString)"
        guard let userDefaults = UserDefaults(suiteName: suiteName) else {
            XCTFail("Could not create test userDefaults")
            return
        }
        defer { userDefaults.removePersistentDomain(forName: suiteName) }
        let manager = NotificationManager(userDefaults: userDefaults)
        let cfg = MenubarConfig(notifications: NotificationsConfig(enabled: true, belowPercent: 10.0))
        func data(_ reset: TimeInterval) -> UsageData {
            let item = ProviderUsageItem(
                slot: ProviderSlot(label: "OAI", providerId: "codex", windowId: "codex-primary", defaultTitle: "OpenAI Codex"),
                rawPercent: 5.0,
                percentInt: 5,
                displayValue: "5%",
                resetsAtDate: Date(timeIntervalSince1970: reset),
                resetFormattedIST: nil,
                displayTitle: "OpenAI Codex",
                status: "ok"
            )
            return UsageData(generatedAt: nil, isStale: false, isLoading: false, items: [item])
        }
        XCTAssertEqual(manager.checkAndNotify(data: data(1_800_000_000), config: cfg, notifier: { _, _, _ in }).count, 1)
        // A rolling window's reset drifting by 30 s is the same cycle: no second alert.
        XCTAssertTrue(manager.checkAndNotify(data: data(1_800_000_030), config: cfg, notifier: { _, _, _ in
            XCTFail("jittered reset must not re-fire")
        }).isEmpty)
        // A genuinely new cycle re-arms.
        XCTAssertEqual(manager.checkAndNotify(data: data(1_800_604_800), config: cfg, notifier: { _, _, _ in }).count, 1)
        for week in 2...8 {
            _ = manager.checkAndNotify(data: data(1_800_000_000 + Double(week) * 604_800), config: cfg, notifier: { _, _, _ in })
        }
        XCTAssertEqual(manager.firedKeys.count, 4, "fired keys are capped per provider:window")
        XCTAssertTrue(manager.firedKeys.contains("codex:codex-primary:\(1_800_000_000 + 8 * 604_800)"))
    }

    func testNotificationDeduplication() throws {
        let suiteName = "testNotificationDeduplication_\(UUID().uuidString)"
        guard let userDefaults = UserDefaults(suiteName: suiteName) else {
            XCTFail("Could not create test userDefaults")
            return
        }
        defer {
            userDefaults.removePersistentDomain(forName: suiteName)
        }

        let manager = NotificationManager(userDefaults: userDefaults)
        let cfg = MenubarConfig(
            notifications: NotificationsConfig(enabled: true, belowPercent: 10.0)
        )

        let exactlyAtThreshold = ProviderUsageItem(
            slot: ProviderSlot(label: "OAI", providerId: "codex", windowId: "codex-primary", defaultTitle: "OpenAI Codex"),
            rawPercent: 10.0,
            percentInt: 10,
            displayValue: "10%",
            resetsAtDate: Date(timeIntervalSince1970: 1699000000),
            resetFormattedIST: "resets soon",
            displayTitle: "OpenAI Codex",
            status: "ok"
        )
        XCTAssertTrue(manager.checkAndNotify(
            data: UsageData(generatedAt: nil, isStale: false, isLoading: false, items: [exactlyAtThreshold]),
            config: cfg,
            notifier: { _, _, _ in XCTFail("threshold is exclusive") }
        ).isEmpty)

        let resetDate1 = Date(timeIntervalSince1970: 1700000000)
        let lowQuotaItem = ProviderUsageItem(
            slot: ProviderSlot(label: "CC", providerId: "claude", windowId: "claude-weekly", defaultTitle: "Claude Code"),
            rawPercent: 5.0,
            percentInt: 5,
            displayValue: "5%",
            countdown: "2h",
            remainingColor: .red,
            resetsAtDate: resetDate1,
            resetFormattedIST: "resets today",
            displayTitle: "Claude Code",
            status: "ok",
            isStale: false
        )

        let data1 = UsageData(
            generatedAt: Date(),
            isStale: false,
            isLoading: false,
            items: [lowQuotaItem]
        )

        var notificationsFired: [(title: String, body: String, key: String)] = []
        let fired1 = manager.checkAndNotify(data: data1, config: cfg) { title, body, key in
            notificationsFired.append((title, body, key))
        }

        // Must fire on first observation below threshold
        XCTAssertEqual(fired1.count, 1)
        XCTAssertEqual(notificationsFired.count, 1)
        XCTAssertEqual(fired1[0], "claude:claude-weekly:1700000000")
        XCTAssertTrue(notificationsFired[0].title.contains("Claude Code"))

        // Second call with same data must deduplicate (fire 0)
        notificationsFired.removeAll()
        let fired2 = manager.checkAndNotify(data: data1, config: cfg) { title, body, key in
            notificationsFired.append((title, body, key))
        }
        XCTAssertEqual(fired2.count, 0)
        XCTAssertEqual(notificationsFired.count, 0)

        // Persistence check: new NotificationManager with same UserDefaults still deduplicates
        let manager2 = NotificationManager(userDefaults: userDefaults)
        let firedPersisted = manager2.checkAndNotify(data: data1, config: cfg) { title, body, key in
            notificationsFired.append((title, body, key))
        }
        XCTAssertEqual(firedPersisted.count, 0)

        // Re-arm after reset advances (resetsAtDate changes)
        let resetDate2 = Date(timeIntervalSince1970: 1700604800)
        let rearmedItem = ProviderUsageItem(
            slot: ProviderSlot(label: "CC", providerId: "claude", windowId: "claude-weekly", defaultTitle: "Claude Code"),
            rawPercent: 8.0,
            percentInt: 8,
            displayValue: "8%",
            countdown: "6d",
            remainingColor: .red,
            resetsAtDate: resetDate2,
            resetFormattedIST: "resets next week",
            displayTitle: "Claude Code",
            status: "ok",
            isStale: false
        )
        let data2 = UsageData(
            generatedAt: Date(),
            isStale: false,
            isLoading: false,
            items: [rearmedItem]
        )
        let firedRearmed = manager.checkAndNotify(data: data2, config: cfg) { title, body, key in
            notificationsFired.append((title, body, key))
        }
        XCTAssertEqual(firedRearmed.count, 1)
        XCTAssertEqual(firedRearmed[0], "claude:claude-weekly:1700604800")

        // Alerts toggle: when disabled, does not fire even for new reset
        manager.isAlertsEnabled = false
        notificationsFired.removeAll()
        let resetDate3 = Date(timeIntervalSince1970: 1701209600)
        let toggleOffItem = ProviderUsageItem(
            slot: ProviderSlot(label: "CC", providerId: "claude", windowId: "claude-weekly", defaultTitle: "Claude Code"),
            rawPercent: 4.0,
            percentInt: 4,
            displayValue: "4%",
            countdown: "1d",
            remainingColor: .red,
            resetsAtDate: resetDate3,
            resetFormattedIST: "resets soon",
            displayTitle: "Claude Code",
            status: "ok",
            isStale: false
        )
        let data3 = UsageData(
            generatedAt: Date(),
            isStale: false,
            isLoading: false,
            items: [toggleOffItem]
        )
        let firedDisabled = manager.checkAndNotify(data: data3, config: cfg) { title, body, key in
            notificationsFired.append((title, body, key))
        }
        XCTAssertEqual(firedDisabled.count, 0)
    }

    /// Exercises the real shipped config/defaults.json (bundled into the app), not the test fixture copy.
    func testRepoDefaultsJSONAndGLMExampleDriveColumnsAndExtraTitles() throws {
        let repo = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let defaultsURL = repo.appendingPathComponent("config/defaults.json")
        let result = ConfigLoader.load(
            userConfigPath: "/nonexistent/modelusage-test.json",
            bundledDefaultsURL: defaultsURL,
            environment: [:]
        )
        XCTAssertNil(result.error)
        XCTAssertEqual(result.config.activeColumns.map(\.label), ["OAI", "CC", "GRK", "GEM", "OR"])

        let response = try UsageMapper.parse(jsonData: try loadFixtureData())
        let usage = UsageMapper.map(response: response, config: result.config)
        XCTAssertTrue(usage.extraItems.isEmpty)
        XCTAssertEqual(usage.fiveHourItems.compactMap { $0?.windowId }, ["claude-five-hour", "agy-gemini-5h"])
        let loading = UsageData.initialPlaceholder(config: result.config)
        XCTAssertTrue(loading.fiveHourItems.allSatisfy { $0 == nil })

        let example = ConfigLoader.load(
            userConfigPath: repo.appendingPathComponent("config/config.example.json").path,
            bundledDefaultsURL: defaultsURL,
            environment: [:]
        )
        XCTAssertNil(example.error)
        XCTAssertEqual(example.config.activeColumns.map(\.label), ["OAI", "CC", "GRK", "GEM", "OR", "GLM"])
        let glm = UsageMapper.map(response: response, config: example.config).items.last
        XCTAssertEqual(glm?.slot.providerId, "zai")
        XCTAssertEqual(glm?.slot.windowId, "weekly")
        XCTAssertNotNil(glm?.percentInt, "GLM column must resolve zai/weekly remaining percent from the fixture")

        // The example's standalone GLM row keeps its configured title and is not repeated as a sub-row.
        let exampleUsage = UsageMapper.map(response: response, config: example.config)
        XCTAssertEqual(exampleUsage.extraItems.map(\.displayTitle), ["GLM 5-hour credits"])
        XCTAssertEqual(exampleUsage.extraItems.map(\.windowId), ["rolling_5h"])
        XCTAssertNil(exampleUsage.fiveHourItems.last ?? nil, "rolling_5h is already a menuExtraWindows row")
    }

    func testFiveHourSubrowSkipsOwnWindowAndNullOrMissingData() throws {
        var root = try XCTUnwrap(JSONSerialization.jsonObject(with: loadFixtureData()) as? [String: Any])
        var providers = try XCTUnwrap(root["providers"] as? [[String: Any]])
        for p in providers.indices {
            guard var windows = providers[p]["windows"] as? [[String: Any]] else { continue }
            for w in windows.indices {
                if windows[w]["id"] as? String == "codex-primary" { windows[w]["label"] = "5-hour extra limit" }
                if windows[w]["id"] as? String == "claude-five-hour" {
                    windows[w]["remainingPercent"] = NSNull()
                    windows[w]["usedPercent"] = NSNull()
                }
            }
            providers[p]["windows"] = windows
        }
        root["providers"] = providers
        var response = try UsageMapper.parse(jsonData: JSONSerialization.data(withJSONObject: root))
        var usage = UsageMapper.map(response: response, config: .default)
        XCTAssertEqual(usage.fiveHourItems.count, usage.items.count)
        XCTAssertNil(usage.fiveHourItems[0], "a 5-hour primary window must not be repeated under its own column")
        XCTAssertNil(usage.fiveHourItems[1], "null 5-hour values omit the sub-row")
        XCTAssertEqual(usage.fiveHourItems[3]?.windowId, "agy-gemini-5h")

        root["providers"] = providers.filter { $0["id"] as? String != "gemini" }
        response = try UsageMapper.parse(jsonData: JSONSerialization.data(withJSONObject: root))
        usage = UsageMapper.map(response: response, config: .default)
        XCTAssertNil(usage.fiveHourItems[3])
    }

    func testFiveHourRowsAreMappedUnderTheirColumnsAndFormattedAsIndentedSubrows() throws {
        let fixtureData = try loadFixtureData()
        let response = try UsageMapper.parse(jsonData: fixtureData)
        let config = MenubarConfig.default

        let usageData = UsageMapper.map(response: response, config: config)
        XCTAssertEqual(usageData.fiveHourItems.count, usageData.items.count)

        // Claude 5-hour
        let claude5h = try XCTUnwrap(usageData.fiveHourItems[1])
        XCTAssertEqual(claude5h.providerId, "claude")
        XCTAssertEqual(claude5h.windowId, "claude-five-hour")
        XCTAssertEqual(claude5h.displayTitle, "5-hour")
        // In fixture: claude-five-hour has usedPercent=4.0, remainingPercent=96.0
        XCTAssertEqual(claude5h.percentInt, 96)
        XCTAssertEqual(claude5h.displayValue, "96%")

        let formattedRow0 = UsageMapper.formatFiveHourRow(item: claude5h)
        XCTAssertTrue(formattedRow0.hasPrefix("    5-hour\t"))
        XCTAssertTrue(formattedRow0.contains("96% left"))

        // Gemini 5-hour
        let gemini5h = try XCTUnwrap(usageData.fiveHourItems[3])
        XCTAssertEqual(gemini5h.providerId, "gemini")
        XCTAssertEqual(gemini5h.windowId, "agy-gemini-5h")
        XCTAssertEqual(gemini5h.displayTitle, "5-hour")
        // In fixture: agy-gemini-5h has remainingPercent = 100.0
        XCTAssertEqual(gemini5h.percentInt, 100)
        XCTAssertEqual(gemini5h.displayValue, "100%")

        let formattedRow1 = UsageMapper.formatFiveHourRow(item: gemini5h)
        XCTAssertTrue(formattedRow1.hasPrefix("    5-hour\t"))
        XCTAssertTrue(formattedRow1.contains("100% left"))

        let agyClaudeGPT5h = try XCTUnwrap(usageData.detailItems[3].first { $0.windowId == "agy-claudegpt-5h" })
        XCTAssertEqual(agyClaudeGPT5h.providerId, "gemini")
        XCTAssertEqual(agyClaudeGPT5h.displayTitle, "Claude/GPT 5-hour")
        XCTAssertEqual(agyClaudeGPT5h.percentInt, 100)
        XCTAssertTrue(UsageMapper.formatExtraWindowRow(item: agyClaudeGPT5h).contains("100% left"))
        XCTAssertNil(usageData.fiveHourItems[0])
        XCTAssertNil(usageData.fiveHourItems[2])
        XCTAssertNil(usageData.fiveHourItems[4])
    }

    func testFiveHourAutoDetectionAndMissingDataOmitSubrow() throws {
        let response = try UsageMapper.parse(jsonData: loadFixtureData())
        let auto = MenubarConfig(columns: [
            ColumnConfig(label: "AUTO", provider: "claude", window: "claude-weekly", title: "Claude")
        ], menuExtraWindows: [])
        let usage = UsageMapper.map(response: response, config: auto)
        XCTAssertEqual(usage.fiveHourItems.count, 1)
        XCTAssertEqual(usage.fiveHourItems[0]?.windowId, "claude-five-hour")

        let missing = MenubarConfig(columns: [
            ColumnConfig(label: "MISS", provider: "claude", window: "claude-weekly", title: "Claude", fiveHourWindow: "not-present")
        ], menuExtraWindows: [])
        XCTAssertNil(UsageMapper.map(response: response, config: missing).fiveHourItems[0])

        let legacyGemini = MenubarConfig(columns: [
            ColumnConfig(label: "GEM", provider: "gemini", window: "agy-gemini-weekly"),
            ColumnConfig(label: "AGC", provider: "gemini", window: "agy-claudegpt-weekly")
        ], menuExtraWindows: [])
        XCTAssertEqual(
            UsageMapper.map(response: response, config: legacyGemini).fiveHourItems.compactMap { $0?.windowId },
            ["agy-gemini-5h", "agy-claudegpt-5h"]
        )
    }

    func testTimeZoneFormatting() throws {
        var utcCal = Calendar(identifier: .gregorian)
        utcCal.timeZone = TimeZone(identifier: "UTC")!
        let fixedDate = utcCal.date(from: DateComponents(year: 2026, month: 9, day: 22, hour: 12, minute: 0, second: 0))!

        let utc = TimeZone(identifier: "UTC")!
        let formattedUTC = UsageMapper.formatResetDate(fixedDate, timeZone: utc)
        XCTAssertTrue(formattedUTC.contains("12:00 UTC") || formattedUTC.contains("12:00 GMT"), "Expected UTC time, got \(formattedUTC)")

        let ist = TimeZone(identifier: "Asia/Kolkata")!
        let formattedIST = UsageMapper.formatResetDate(fixedDate, timeZone: ist)
        // UTC 12:00 is IST 17:30 (+5:30)
        XCTAssertTrue(formattedIST.contains("17:30 IST") || formattedIST.contains("17:30 GMT+5:30"), "Expected IST 17:30, got \(formattedIST)")
    }

    // MARK: - Detail rows, hidden columns and bars style

    private let detailNow = UsageMapper.parseISO8601("2026-10-24T00:00:00Z")!

    private func detailResponse() -> UsageResponse {
        UsageResponse(generatedAt: "2026-10-24T00:00:00Z", providers: [
            UsageProvider(id: "claude", title: "Claude Code", status: "ok", windows: [
                UsageWindow(id: "claude-five-hour", label: "5-hour", usedPercent: 18, resetsAt: "2026-10-24T03:40:00Z"),
                UsageWindow(id: "claude-weekly", label: "Weekly", usedPercent: 6, resetsAt: "2026-10-28T17:00:00Z"),
                UsageWindow(id: "claude-weekly-scoped-fable", label: "Fable weekly", usedPercent: 5, resetsAt: "2026-10-28T17:00:00Z", unit: "percent"),
                UsageWindow(id: "claude-extra-usage", label: "Extra usage spend / cap", usedPercent: nil, used: 1.25, unit: "usd")
            ]),
            UsageProvider(id: "grok", title: "Grok", status: "ok", windows: [
                UsageWindow(id: "grok-included-allowance", label: "Weekly", usedPercent: 74, resetsAt: "2026-10-26T00:06:12Z"),
                UsageWindow(id: "grok-prepaid", label: "Prepaid", usedPercent: nil, remaining: 0, unit: "usd"),
                UsageWindow(id: "grok-local-tokens", label: "This Mac · last 8 CLI sessions", usedPercent: nil, used: 272_066, unit: "tokens", estimatedCostUsd: 0.18),
                UsageWindow(id: "grok-local-model-grok-4.7-build", label: "grok-4.7-build", usedPercent: nil, used: 272_066, unit: "tokens")
            ])
        ])
    }

    func testDetailRowsResolveWildcardsUnitsAndSkipMissingWindows() {
        let usage = UsageMapper.map(response: detailResponse(), now: detailNow, config: .default)
        let labels = usage.items.map(\.slot.label)
        let cc = usage.detailItems[labels.firstIndex(of: "CC")!]
        XCTAssertEqual(cc.map(\.windowId), ["claude-weekly-scoped-fable", "claude-extra-usage"], "missing Opus/Sonnet/balance rows are skipped")
        XCTAssertEqual(cc[0].displayTitle, "Fable weekly")
        XCTAssertEqual(cc[0].percentInt, 95)
        XCTAssertEqual(cc[1].valueText, "$1.25 used")

        let grk = usage.detailItems[labels.firstIndex(of: "GRK")!]
        XCTAssertEqual(grk.map(\.valueText), ["$0.00 left", "272.1k tokens   ·   ~$0.18", "272.1k tokens"])
        XCTAssertEqual(grk[2].displayTitle, "grok-4.7-build")
        XCTAssertEqual(UsageMapper.formatExtraWindowRow(item: grk[0]), "Prepaid credits\t\t$0.00 left")

        let gem = usage.detailItems[labels.firstIndex(of: "GEM")!]
        XCTAssertTrue(gem.isEmpty, "a provider absent from the response has no detail rows")
    }

    func testFormatTokens() {
        XCTAssertEqual(UsageMapper.formatTokens(950), "950")
        XCTAssertEqual(UsageMapper.formatTokens(272_066), "272.1k")
        XCTAssertEqual(UsageMapper.formatTokens(29_220_068), "29.2M")
        XCTAssertEqual(UsageMapper.formatTokens(1_239_656_365), "1.24B")
    }

    func testHiddenColumnsAndBarsStyleConfig() {
        let json = #"{"menubar": {"hiddenColumns": ["OAI", "OR"], "layout": {"style": "bars"}}}"#
        let result = ConfigLoader.load(jsonData: Data(json.utf8))
        XCTAssertNil(result.error)
        XCTAssertEqual(result.config.activeColumns.map(\.label), ["CC", "GRK", "GEM"])
        XCTAssertTrue(result.config.layout.usesBars)

        let bad = ConfigLoader.load(jsonData: Data(#"{"layout": {"style": "rings"}}"#.utf8))
        XCTAssertNotNil(bad.error)
        let empty = ConfigLoader.load(jsonData: Data(#"{"hiddenColumns": ["OAI", "CC", "GRK", "GEM", "OR"]}"#.utf8))
        XCTAssertNotNil(empty.error, "hiding every column is rejected")
    }

    @MainActor
    func testBarsStyleWidthUsesFiveHourRowAndTextColumnsStayText() {
        var layout = LayoutConfig(labelFontSize: 10, valueFontSize: 11, countdownFontSize: 9.5, style: "bars")
        let config = MenubarConfig(layout: layout, hiddenColumns: ["OAI", "OR"])
        let usage = UsageMapper.map(response: detailResponse(), now: detailNow, config: config)
        XCTAssertEqual(usage.items.map(\.slot.label), ["CC", "GRK", "GEM"])
        let cc = usage.items[0]
        let fiveHour = usage.fiveHourItems[0]
        XCTAssertEqual(fiveHour?.percentInt, 82)

        let barsWidth = StatusItemRenderer.columnWidth(for: cc, fiveHour: fiveHour, layout: layout)
        let fonts = StatusItemRenderer.Fonts(layout: layout)
        let expected = StatusItemRenderer.barsRow1(item: cc, fiveHour: fiveHour!, fonts: fonts).size().width
        XCTAssertEqual(barsWidth, ceil(expected), accuracy: 0.01)
        XCTAssertEqual(expected, StatusItemRenderer.barsRow1(item: cc, fiveHour: fiveHour, fonts: fonts).size().width)
        let ccRow = StatusItemRenderer.barsRow1(item: cc, fiveHour: fiveHour, fonts: fonts).string
        XCTAssertEqual(ccRow, "CC \(fiveHour!.countdown!)", "bars row shows the 5-hour countdown, not a percent")
        // GRK has no 5-hour window: one weekly bar, labelled with the weekly countdown.
        let grkRow = StatusItemRenderer.barsRow1(item: usage.items[1], fiveHour: nil, fonts: fonts).string
        XCTAssertEqual(grkRow, "GRK \(usage.items[1].countdown!)")
        let image = StatusItemRenderer.renderImage(for: usage, layout: layout)
        XCTAssertEqual(
            image.size.width,
            StatusItemRenderer.totalWidth(for: usage.items, fiveHourItems: usage.fiveHourItems, layout: layout),
            accuracy: 0.01
        )
        layout.style = "text"
        XCTAssertNotEqual(StatusItemRenderer.columnWidth(for: cc, fiveHour: fiveHour, layout: layout), barsWidth)
    }

    @MainActor
    func testBarsRow1FallbackForZeroUsageAndMinBarWidth() {
        let layout = LayoutConfig(labelFontSize: 10, valueFontSize: 11, countdownFontSize: 9.5, style: "bars")
        let fonts = StatusItemRenderer.Fonts(layout: layout)
        let config = MenubarConfig(layout: layout, hiddenColumns: ["OAI", "OR"])

        // CC: 5-hour is 0% used (resetsAt nil), weekly has active reset -> falls back to weekly countdown.
        // GRK: 0% used and no reset at all -> shows "100%", never "–".
        // GEM: error -> shows "–" and exposes error string for dropdown hint.
        let resp = UsageResponse(generatedAt: "2026-10-24T00:00:00Z", providers: [
            UsageProvider(id: "claude", title: "Claude Code", status: "ok", windows: [
                UsageWindow(id: "claude-five-hour", label: "5-hour", usedPercent: 0, remainingPercent: 100, resetsAt: nil),
                UsageWindow(id: "claude-weekly", label: "Weekly", usedPercent: 12, remainingPercent: 88, resetsAt: "2026-10-30T10:00:00Z")
            ]),
            UsageProvider(id: "grok", title: "Grok", status: "ok", windows: [
                UsageWindow(id: "grok-included-allowance", label: "Free plan usage", usedPercent: 0, remainingPercent: 100, resetsAt: nil)
            ]),
            UsageProvider(id: "gemini", title: "Google Gemini", status: "error", error: "quota unreachable", windows: [])
        ])
        let usage = UsageMapper.map(response: resp, now: detailNow, config: config)

        let ccRow = StatusItemRenderer.barsRow1(item: usage.items[0], fiveHour: usage.fiveHourItems[0], fonts: fonts).string
        XCTAssertEqual(ccRow, "CC 6d 10h", "unused 5-hour window falls back to weekly countdown instead of en dash")

        let grkRow = StatusItemRenderer.barsRow1(item: usage.items[1], fiveHour: usage.fiveHourItems[1], fonts: fonts).string
        XCTAssertEqual(grkRow, "GRK 100%", "healthy zero-usage provider with no timer shows remaining percent instead of en dash")

        let gemRow = StatusItemRenderer.barsRow1(item: usage.items[2], fiveHour: usage.fiveHourItems[2], fonts: fonts).string
        XCTAssertEqual(gemRow, "GEM \u{2013}", "errored provider shows en dash")
        XCTAssertEqual(usage.items[2].error, "quota unreachable")

        // Dropdown rows for healthy zero-usage windows show "ready", never "·   –".
        XCTAssertEqual(UsageMapper.formatFiveHourRow(item: usage.fiveHourItems[0]!), "    5-hour\t100% left\t·   ready")
        XCTAssertEqual(UsageMapper.formatMenuRow(item: usage.items[1]), "Grok\t100% left\t·   ready")
        XCTAssertEqual(UsageMapper.formatMenuRow(item: usage.items[2]), "Google Gemini\t\u{2013}\t·   \u{2013}")

        // Even an errored column with a short en dash keeps at least the "0h 0m" bar width floor.
        let gemW = StatusItemRenderer.columnWidth(for: usage.items[2], fiveHour: nil, layout: layout)
        let dashOnlyW = StatusItemRenderer.barsRow1(item: usage.items[2], fiveHour: nil, fonts: fonts).size().width
        XCTAssertGreaterThan(gemW, dashOnlyW)
    }
}

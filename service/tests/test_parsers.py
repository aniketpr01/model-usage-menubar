import unittest
from datetime import datetime, timezone

from modelusage_service.collectors import (
    parse_agy_quota,
    parse_codex_rate_limits,
    parse_codex_usage,
    parse_grok_billing,
    parse_grok_usage_payload,
    parse_omniroute,
    parse_openrouter,
    parse_zai_quota,
)


NOW = datetime(2026, 9, 10, 12, 0, tzinfo=timezone.utc)


class ParserTests(unittest.TestCase):
    def test_agy_claude_gpt_group_has_separate_weekly_and_five_hour_windows(self):
        parsed = parse_agy_quota({}, summary={"groups": [{"name": "Claude and GPT models", "buckets": [
            {"id": "weekly", "name": "Weekly Limit Remaining", "remaining_fraction": 0.42, "reset_time": "2026-09-23T00:00:00Z"},
            {"id": "5h", "name": "Five Hour Limit Remaining", "remaining_fraction": 0.75, "reset_time": "2026-09-22T12:00:00Z"},
        ]}]}, now=NOW)
        by_id = {row["id"]: row for row in parsed["windows"]}
        self.assertEqual(by_id["agy-claudegpt-weekly"]["usedPercent"], 58.0)
        self.assertEqual(by_id["agy-claudegpt-5h"]["remainingPercent"], 75.0)
    def test_omniroute_catalog_and_all_provider_activity(self):
        catalog = {"data": [{"id": "x/model", "owned_by": "x", "secret": "do-not-copy"},
                            {"id": "x/model", "owned_by": "x", "context_length": 100000,
                             "capabilities": {"tool_calling": True, "vision": False}},
                            {"id": "auto/fast", "owned_by": "combo"}]}
        quota = {"providers": [{"provider": "x", "name": "private@example.com", "quotaTotal": None,
                                "quotaUsed": 0, "percentRemaining": 100, "tokenStatus": "valid"}]}
        analytics = {"summary": {"totalRequests": 4, "avgLatencyMs": 120},
                     "byModel": [{"model": "other-model", "provider": "x", "requests": 4}],
                     "byProvider": [{"provider": "x", "requests": 4, "successRatePct": "75"}]}
        p = parse_omniroute({}, analytics, {}, quota, now=NOW, catalog=catalog)
        self.assertEqual(p["metrics"]["advertisedRouteCount"], 2)
        self.assertEqual(p["metrics"]["routingPresetCount"], 1)
        self.assertEqual(p["metrics"]["advertisedCatalog"][0]["contextTokens"], 100000)
        self.assertIs(p["metrics"]["advertisedCatalog"][0]["tools"], True)
        self.assertEqual(p["metrics"]["providerQuotaCoverage"][0]["remaining"], None)
        self.assertEqual(p["models"][0]["model"], "other-model")
        self.assertEqual(p["metrics"]["providerActivity"][0]["successRatePct"], 75)
        self.assertNotIn("do-not-copy", str(p))
        self.assertNotIn("private@example.com", str(p))

    def test_omniroute_missing_catalog_is_unknown_not_empty(self):
        p = parse_omniroute({}, None, None, None, now=NOW)
        self.assertIsNone(p["metrics"]["advertisedRouteCount"])

    def test_omniroute_connection_status_is_distinct_from_catalog(self):
        status = {"providers": {"configured": 1, "active": 1, "healthy": 1, "disabled": 0,
                  "connections": [{"id": "private-id", "provider": "x", "active": True, "health": "healthy"}]},
                  "quotaMonitoring": {"authoritative": 0, "unsupported": 1, "status": "unknown"}}
        catalog = {"data": [{"id": "x/a", "owned_by": "x"}, {"id": "y/a", "owned_by": "y"}]}
        p = parse_omniroute({}, None, None, None, catalog=catalog, router_status=status)
        self.assertEqual(p["metrics"]["configuredConnections"], 1)
        self.assertTrue(p["metrics"]["advertisedCatalog"][0]["configured"])
        self.assertFalse(p["metrics"]["advertisedCatalog"][1]["configured"])
        self.assertNotIn("private-id", str(p))

    def test_openrouter_account_vs_key_and_null_limit(self):
        credits = {"data": {"total_credits": 11, "total_usage": 3}}
        key = {
            "data": {
                "limit": None,
                "limit_remaining": None,
                "usage": 0.75,
                "usage_daily": 0.4,
                "usage_weekly": 0.4,
                "usage_monthly": 0.45,
                "is_free_tier": False,
            }
        }
        parsed = parse_openrouter(credits, key, now=NOW)
        account = next(w for w in parsed["windows"] if w["id"] == "openrouter-account-credits")
        self.assertEqual(account["total"], 11)
        self.assertEqual(account["used"], 3)
        self.assertEqual(account["remaining"], 8)
        self.assertFalse(any(w["id"] == "openrouter-key-cap" for w in parsed["windows"]))
        self.assertTrue(any("not DeepSeek-model-specific" in n for n in parsed["notes"]))
        daily = next(w for w in parsed["windows"] if w["id"] == "openrouter-usage_daily")
        self.assertEqual(daily["used"], 0.4)
        self.assertEqual(daily["kind"], "cash_balance")

    def test_openrouter_missing_credits_are_unavailable(self):
        parsed = parse_openrouter(None, {"data": {"usage_daily": None}}, now=NOW)
        self.assertFalse(any(w["id"] == "openrouter-account-credits" for w in parsed["windows"]))
        daily = next(w for w in parsed["windows"] if w["id"] == "openrouter-usage_daily")
        self.assertIsNone(daily["used"])

    def test_zai_unit_mapping_and_used_percent(self):
        payload = {
            "success": True,
            "data": {
                "level": "lite",
                "limits": [
                    {
                        "type": "CREDIT_LIMIT",
                        "unit": 3,
                        "number": 5,
                        "usage": 2000,
                        "currentValue": 767,
                        "remaining": 1232,
                        "percentage": 38,
                        "nextResetTime": 1789038696447,
                    },
                    {
                        "type": "CREDIT_LIMIT",
                        "unit": 6,
                        "number": 1,
                        "usage": 10000,
                        "currentValue": 767,
                        "remaining": 9232,
                        "percentage": 7,
                        "nextResetTime": 1789624757986,
                    },
                ],
            },
        }
        parsed = parse_zai_quota(payload, now=NOW)
        five = next(w for w in parsed["windows"] if w["id"] == "rolling_5h")
        week = next(w for w in parsed["windows"] if w["id"] == "weekly")
        self.assertEqual(five["kind"], "plan_allowance")
        self.assertEqual(five["used"], 767)
        self.assertEqual(five["total"], 2000)
        self.assertEqual(five["remaining"], 1232)
        self.assertEqual(five["usedPercent"], 38)
        self.assertIsNotNone(five["resetsAt"])
        self.assertEqual(week["total"], 10000)
        self.assertEqual(parsed["metrics"]["planLevel"], "lite")

    def test_omniroute_null_quota_total_unknown(self):
        quota = {
            "providers": [
                {"name": "Known", "provider": "x", "quotaUsed": 20, "quotaTotal": 100, "percentRemaining": 80, "resetAt": "2026-08-22T00:00:00.000Z"},
                {"name": "Unknown", "provider": "y", "quotaUsed": 0, "quotaTotal": None, "percentRemaining": 100, "resetAt": None},
            ]
        }
        analytics = {
            "summary": {"totalRequests": 12, "successfulRequests": 9, "successRatePct": 75, "promptTokens": None, "completionTokens": "", "totalTokens": 1250, "totalCost": 3.5},
            "byModel": [{"model": "deepseek/deepseek-v4-flash-0731", "provider": "openrouter", "requests": 2, "totalTokens": 9, "cost": 0.01}],
            "byProvider": [{"provider": "DeepSeek", "requests": 3, "totalTokens": 0, "cost": 0}],
        }
        history = {"totalCost": 0, "pending": {"details": {}}, "activeRequests": []}
        parsed = parse_omniroute({"status": "healthy", "version": "3.8.49"}, analytics, history, quota, now=NOW)
        self.assertEqual(parsed["metrics"]["quotaKnownTotals"], 1)
        self.assertEqual(parsed["metrics"]["quotaUnknownTotals"], 1)
        self.assertEqual(len(parsed["windows"]), 1)
        self.assertEqual(parsed["windows"][0]["remaining"], 80)
        self.assertIsNone(parsed["metrics"]["promptTokens"])
        self.assertEqual(parsed["metrics"]["nominalCostUsd"], 3.5)
        self.assertEqual(parsed["metrics"]["recordedBillableUsd"], 0)
        self.assertEqual(parsed["models"][0]["model"], "deepseek/deepseek-v4-flash-0731")

    def test_grok_local_usage_aggregates_per_model(self):
        from modelusage_service.providers.grok import aggregate_grok_models

        recorded = [
            {"models": [{"model": "grok-4.7-build", "totalTokens": 100, "estimatedCostUsd": 0.5},
                        {"model": "grok-4.7-fast", "totalTokens": 30, "estimatedCostUsd": None}]},
            {"models": [{"model": "grok-4.7-build", "totalTokens": 50, "estimatedCostUsd": 0.25}]},
            {"models": [], "primaryModelId": "grok-4.7-fast", "totalTokens": 20, "estimatedCostUsd": 0.1},
        ]
        rows = aggregate_grok_models(recorded)
        self.assertEqual([r["model"] for r in rows], ["grok-4.7-build", "grok-4.7-fast"])
        self.assertEqual(rows[0]["totalTokens"], 150)
        self.assertEqual(rows[0]["estimatedCostUsd"], 0.75)
        self.assertFalse(rows[0]["costPartial"])
        self.assertEqual(rows[1]["totalTokens"], 50)
        self.assertTrue(rows[1]["costPartial"], "an unknown session cost must mark the sum partial")

    def test_grok_usage_nulls_and_ticks(self):
        payload = {
            "sessionId": "abc",
            "updatedAt": "2026-09-10T08:48:39Z",
            "session": {
                "inputTokens": 10,
                "outputTokens": None,
                "cachedReadTokens": "",
                "reasoningTokens": 2,
                "totalTokens": 12,
                "modelCalls": 1,
                "costUsdTicks": 10000000000,
                "turnCount": 1,
                "primaryModelId": "grok-4.6-build",
                "modelUsage": {"grok-4.6-build": {"inputTokens": 10, "outputTokens": None, "totalTokens": 12, "modelCalls": 1, "costUsdTicks": 10000000000}},
            },
        }
        parsed = parse_grok_usage_payload(payload)
        self.assertIsNone(parsed["outputTokens"])
        self.assertIsNone(parsed["cachedReadTokens"])
        self.assertEqual(parsed["estimatedCostUsd"], 1.0)
        self.assertIsNone(parsed["models"][0]["outputTokens"])

    def test_codex_plan_vs_cash_and_percent_windows(self):
        payload = {
            "rateLimits": {"planType": "pro", "primary": {"usedPercent": 37, "windowDurationMins": 10080, "resetsAt": 1789444346}, "credits": {"hasCredits": True, "unlimited": False, "balance": "26.5"}},
            "rateLimitsByLimitId": {
                "codex": {
                    "planType": "pro",
                    "primary": {"usedPercent": 37, "windowDurationMins": 10080, "resetsAt": 1789444346},
                    "credits": {"hasCredits": True, "unlimited": False, "balance": "26.5"},
                },
                "codex_bengalfox": {
                    "planType": "pro",
                    "primary": {"usedPercent": 0, "windowDurationMins": 300, "resetsAt": 1789049647},
                    "secondary": {"usedPercent": 0, "windowDurationMins": 10080, "resetsAt": 1789636447},
                    "credits": None,
                },
            },
            "rateLimitResetCredits": {
                "availableCount": 3,
                "credits": [
                    {
                        "title": "Full reset",
                        "status": "available",
                        "grantedAt": 1787386341,
                        "expiresAt": 1789978341,
                    }
                ],
            },
        }
        windows, metrics, notes = parse_codex_rate_limits(payload, now=NOW)
        ids = [w["id"] for w in windows]
        self.assertIn("codex-primary", ids)
        self.assertIn("codex-credit-balance", ids)
        cash = next(w for w in windows if w["kind"] == "credit_balance")
        plan = next(w for w in windows if w["id"] == "codex-primary")
        self.assertEqual(cash["remaining"], 26.5)
        self.assertEqual(cash["unit"], "credits")
        self.assertEqual(plan["usedPercent"], 37)
        self.assertEqual(plan["remainingPercent"], 63)
        self.assertIsNone(plan["total"])
        self.assertEqual(windows[0]["id"], "codex-primary")
        self.assertEqual(windows[0]["label"], "Weekly plan")
        self.assertTrue(any("bengalfox" in w["id"] for w in windows))
        self.assertGreater(next(i for i, w in enumerate(windows) if "bengalfox" in w["id"]), 0)
        self.assertEqual(metrics["rateLimitResetCreditsAvailable"], 3)
        self.assertEqual(metrics["rateLimitResetCredits"][0]["title"], "Full reset")
        self.assertTrue(metrics["rateLimitResetCredits"][0]["expiresAt"])
        usage = parse_codex_usage({"summary": {"lifetimeTokens": 10, "peakDailyTokens": None}, "dailyUsageBuckets": [{"startDate": "2026-09-09", "tokens": 1}, {"startDate": "2026-09-10", "tokens": 2}]})
        self.assertEqual(usage["lifetimeTokens"], 10)
        self.assertEqual(usage["latestDailyTokens"], 2)
        self.assertNotIn("peakDailyTokens", usage)

    def test_grok_billing_prefers_percent_and_cent_semantics(self):
        modern = {
            "config": {
                "creditUsagePercent": 11.0,
                "currentPeriod": {
                    "type": "USAGE_PERIOD_TYPE_WEEKLY",
                    "start": "2026-09-07T00:00:00Z",
                    "end": "2026-09-14T00:00:00Z",
                },
                "onDemandCap": {"val": 0},
                "onDemandUsed": {},
                "prepaidBalance": {"val": 0},
                "isUnifiedBillingUser": True,
            },
            "subscription_tier": "SuperGrok",
        }
        parsed = parse_grok_billing(modern, now=NOW)
        allow = next(w for w in parsed["windows"] if w["id"] == "grok-included-allowance")
        self.assertEqual(allow["usedPercent"], 11.0)
        self.assertEqual(allow["remainingPercent"], 89.0)
        self.assertTrue(allow["resetsAt"].startswith("2026-09-14"))
        prepaid = next(w for w in parsed["windows"] if w["id"] == "grok-prepaid")
        self.assertEqual(prepaid["remaining"], 0.0)
        ondemand = next(w for w in parsed["windows"] if w["id"] == "grok-on-demand")
        self.assertEqual(ondemand["used"], 0.0)
        self.assertEqual(ondemand["total"], 0.0)
        self.assertEqual(parsed["metrics"]["subscriptionTier"], "SuperGrok")
        self.assertFalse(any(w["id"] == "grok-legacy-monthly" for w in parsed["windows"]))

        legacy = {
            "config": {
                "monthlyLimit": {"val": 2000},
                "used": {"val": 500},
                "billingPeriodEnd": "2025-05-01T00:00:00Z",
            }
        }
        parsed_legacy = parse_grok_billing(legacy, now=NOW)
        monthly = next(w for w in parsed_legacy["windows"] if w["id"] == "grok-legacy-monthly")
        self.assertEqual(monthly["used"], 500)
        self.assertEqual(monthly["total"], 2000)
        absent = parse_grok_billing({"config": {"creditUsagePercent": 5.0}}, now=NOW)
        self.assertFalse(any(w["id"] == "grok-prepaid" for w in absent["windows"]))

    def test_grok_cli_usage_json_shape_including_zero_usage(self):
        payload = {
            "status": "ok",
            "plan": "Free",
            "period": None,
            "usedPercent": 53.5,
            "resetsAt": "2027-01-02T02:31:01Z",
            "payAsYouGo": {"mode": "disabled"},
            "partialFailure": None,
        }
        parsed = parse_grok_billing(payload, now=NOW)
        allow = next(w for w in parsed["windows"] if w["id"] == "grok-included-allowance")
        self.assertEqual(allow["usedPercent"], 53.5)
        self.assertEqual(allow["remainingPercent"], 46.5)
        self.assertEqual(allow["resetsAt"], "2027-01-02T02:31:01Z")
        self.assertEqual(allow["label"], "Free plan usage")
        self.assertEqual(parsed["metrics"]["subscriptionTier"], "Free")
        self.assertIs(parsed["metrics"]["onDemandEnabled"], False)

        zero_payload = {
            "status": "ok",
            "plan": "SuperGrok",
            "period": "weekly",
            "usedPercent": 0,
            "resetsAt": None,
            "payAsYouGo": {"mode": "enabled"},
        }
        parsed_zero = parse_grok_billing(zero_payload, now=NOW)
        allow_zero = next(w for w in parsed_zero["windows"] if w["id"] == "grok-included-allowance")
        self.assertEqual(allow_zero["usedPercent"], 0.0)
        self.assertEqual(allow_zero["remainingPercent"], 100.0)
        self.assertEqual(allow_zero["label"], "Weekly included usage")
        self.assertIs(parsed_zero["metrics"]["onDemandEnabled"], True)

    def test_agy_first_party_keeps_38_fraction_not_other_models(self):
        quota = {
            "buckets": [
                {
                    "modelId": "gemini-3-flash-agent",
                    "remainingFraction": 0.5,
                    "resetTime": "2026-09-10T11:51:31Z",
                    "tokenType": "WTUS",
                },
                {
                    "modelId": "gemini-3.8-flash-tiered",
                    "remainingFraction": 0.9929604,
                    "resetTime": "2026-09-10T11:51:31Z",
                    "tokenType": "WTUS",
                },
            ]
        }
        summary = {
            "groups": [
                {
                    "displayName": "Gemini Models",
                    "description": "Models within this group: Gemini Flash, Gemini Pro",
                    "buckets": [
                        {
                            "bucketId": "gemini-weekly",
                            "displayName": "Weekly Limit Remaining",
                            "window": "weekly",
                            "resetTime": "2026-09-14T05:29:17Z",
                            "remainingFraction": 0.9835157,
                        }
                    ],
                }
            ]
        }
        parsed = parse_agy_quota(quota, summary=summary, now=NOW)
        flash = next(w for w in parsed["windows"] if "3.8" in w["id"])
        self.assertAlmostEqual(flash["remainingPercent"], 99.29604, places=4)
        self.assertIsNone(flash["total"])
        self.assertIsNone(flash["used"])
        self.assertTrue(flash["resetsAt"].startswith("2026-09-10"))
        self.assertFalse(any("flash-agent" in (w.get("id") or "") for w in parsed["windows"]))
        self.assertFalse(any("closest" in (w.get("notes") or "").lower() for w in parsed["windows"]))
        weekly = next(w for w in parsed["windows"] if w["id"] == "agy-gemini-weekly")
        self.assertIn("shared", (weekly.get("notes") or "").lower())
        self.assertAlmostEqual(weekly["remainingPercent"], 98.35157, places=4)

    def test_agy_without_38_has_no_primary_38_windows(self):
        parsed = parse_agy_quota(
            {
                "buckets": [
                    {
                        "modelId": "gemini-3-flash-agent",
                        "remainingFraction": 0.993,
                        "resetTime": "2026-09-10T11:51:31Z",
                        "tokenType": "WTUS",
                    }
                ]
            },
            now=NOW,
        )
        self.assertFalse(any("3.8" in (w.get("id") or "") for w in parsed["windows"]))
        self.assertEqual(parsed["metrics"]["gemini38FlashAllowance"], "unavailable")
        self.assertEqual(parsed["models"][0]["model"], "gemini-3-flash-agent")

    def test_agy_catalog_without_fraction_is_not_available(self):
        parsed = parse_agy_quota(
            {"buckets": []},
            models_payload={"models": {"gemini-3.8-flash-high": {"displayName": "Gemini 3.8 Flash (High)"}}},
            now=NOW,
        )
        self.assertEqual(parsed["metrics"]["gemini38FlashAllowance"], "unavailable")
        self.assertEqual(parsed["metrics"]["gemini38FlashQuotaRows"], 0)
        self.assertFalse(any("3.8" in (w.get("id") or "") for w in parsed["windows"]))

    def test_agy_flash_windows_require_flash_model_id(self):
        parsed = parse_agy_quota(
            {
                "buckets": [
                    {
                        "modelId": "gemini-3.8-pro-high",
                        "remainingFraction": 0.4,
                        "resetTime": "2026-09-10T11:51:31Z",
                        "tokenType": "WTUS",
                    },
                    {
                        "modelId": "gemini-3.8-flash-tiered",
                        "remainingFraction": 0.9,
                        "resetTime": "2026-09-10T11:51:31Z",
                        "tokenType": "WTUS",
                    },
                ]
            },
            now=NOW,
        )
        self.assertEqual(parsed["metrics"]["gemini38FlashAllowance"], "available")
        self.assertEqual(parsed["metrics"]["gemini38FlashQuotaRows"], 1)
        self.assertTrue(all("flash" in (w.get("id") or "") for w in parsed["windows"] if "3.8" in (w.get("id") or "")))
        self.assertFalse(any("pro-high" in (w.get("id") or "") for w in parsed["windows"]))
        self.assertFalse(any("Flash" in (w.get("label") or "") and "pro" in (w.get("id") or "") for w in parsed["windows"]))


if __name__ == "__main__":
    unittest.main()

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from modelusage_service.claude import collect_claude, parse_claude_usage, read_claude_oauth
from modelusage_service.collectors import Collector, loading_snapshot

NOW = datetime(2026, 9, 13, 10, tzinfo=timezone.utc)
PAYLOAD = {
    'five_hour': {'utilization': 10, 'resets_at': '2026-09-13T13:50:00+00:00'},
    'seven_day': {'utilization': 1, 'resets_at': '2026-09-16T17:00:00+00:00'},
    'seven_day_sonnet': None,
    'extra_usage': {'is_enabled': True},
    'spend': {'enabled': True, 'used': {'amount_minor': 125, 'currency': 'USD', 'exponent': 2}, 'limit': None, 'balance': None},
    'seven_day_breakdown': {'rows': [{'display_name': 'Claude Code', 'percent': 100}]},
}


class ClaudeTests(unittest.TestCase):
    def test_windows_and_cash_are_separate_and_missing_stays_unknown(self):
        parsed = parse_claude_usage(PAYLOAD, NOW)
        rows = {w['id']: w for w in parsed['windows']}
        self.assertEqual(rows['claude-five-hour']['remainingPercent'], 90)
        self.assertEqual(rows['claude-weekly']['usedPercent'], 1)
        self.assertEqual(rows['claude-five-hour']['resetsAt'], '2026-09-13T13:50:00Z')
        self.assertIsNone(rows['claude-five-hour']['total'])
        self.assertEqual(rows['claude-extra-usage']['used'], 1.25)
        self.assertIsNone(rows['claude-extra-usage']['total'])
        self.assertIsNone(rows['claude-extra-usage']['remaining'])
        self.assertNotIn('claude-weekly-sonnet', rows)
        self.assertEqual(parsed['metrics']['weeklyUsageShare'][0]['sharePercent'], 100)

    def test_null_boolean_and_nonfinite_percentages_are_unavailable(self):
        for value in [None, True, False, '', float('nan'), float('inf')]:
            parsed = parse_claude_usage({'five_hour': {'utilization': value}}, NOW)
            self.assertIsNone(parsed['windows'][0]['usedPercent'])
            self.assertIsNone(parsed['windows'][0]['remainingPercent'])

    def test_structured_limits_fallback_and_no_duplicate_windows(self):
        parsed = parse_claude_usage({'limits': [{'kind': 'session', 'percent': 25}, {'kind': 'weekly_all', 'percent': 8}]}, NOW)
        self.assertEqual([w['usedPercent'] for w in parsed['windows']], [25, 8])
        both = dict(PAYLOAD, limits=[{'kind': 'session', 'percent': 99}])
        self.assertEqual(parse_claude_usage(both, NOW)['windows'][0]['usedPercent'], 10)

    def test_keychain_is_scoped_to_current_account_and_never_leaked(self):
        secret = json.dumps({'claudeAiOauth': {'accessToken': 'TEST_PRIVATE_TOKEN', 'subscriptionType': 'pro'}})
        with mock.patch('modelusage_service.providers.claude.subprocess.run', return_value=mock.Mock(returncode=0, stdout=secret)) as run:
            with mock.patch('modelusage_service.providers.claude.getpass.getuser', return_value='fixture-user'):
                result = read_claude_oauth(Path.home())
        self.assertIn('fixture-user', run.call_args.args[0])
        self.assertIn('-a', run.call_args.args[0])
        self.assertEqual(result['accessToken'], 'TEST_PRIVATE_TOKEN')

    def test_collector_only_sends_oauth_to_usage_endpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home/'.claude').mkdir()
            (home/'.claude/settings.json').write_text('{"model":"sonnet","effortLevel":"low"}')
            fetch = mock.Mock(return_value=PAYLOAD)
            with mock.patch('modelusage_service.providers.claude.read_claude_oauth', return_value={'accessToken': 'TEST_PRIVATE_TOKEN', 'refreshToken': 'PRIVATE_REFRESH', 'subscriptionType': 'pro'}):
                card = collect_claude(home, fetch, NOW)
        self.assertEqual(card['status'], 'ok')
        self.assertEqual(card['metrics']['coordinatorModel'], 'sonnet')
        self.assertEqual(card['metrics']['coordinatorEffort'], 'low')
        self.assertEqual(fetch.call_args.args[0], 'https://api.anthropic.com/api/oauth/usage')
        self.assertEqual(fetch.call_args.kwargs['headers']['Authorization'], 'Bearer TEST_PRIVATE_TOKEN')
        self.assertNotIn('TEST_PRIVATE_TOKEN', json.dumps(card))
        self.assertNotIn('PRIVATE_REFRESH', json.dumps(card))

    def test_empty_usage_is_unavailable_not_healthy(self):
        with mock.patch('modelusage_service.providers.claude.read_claude_oauth', return_value={'accessToken': 'test'}):
            card = collect_claude(Path('/tmp/no-claude-fixture'), lambda *a, **kw: {}, NOW)
        self.assertEqual(card['primaryStatus'], 'unavailable')

    def test_prior_allowance_retained_on_failure(self):
        collector = Collector(home=Path('/tmp/no-claude-fixture'))
        with mock.patch('modelusage_service.providers.claude.read_claude_oauth', return_value={'accessToken': 'test'}):
            good = collect_claude(collector.home, lambda *a, **kw: PAYLOAD, NOW)
        collector._retain(good)
        failed = dict(good, status='error', primaryStatus='error', windows=[], error='HTTP 401')
        retained = collector._retain(failed)
        self.assertEqual(retained['status'], 'stale')
        self.assertEqual(retained['sourceTimestamp'], good['sourceTimestamp'])
        self.assertEqual(retained['windows'][0]['usedPercent'], 10)
        self.assertIn('claude', [p['id'] for p in loading_snapshot()['providers']])
        collector.close()


if __name__ == '__main__':
    unittest.main()

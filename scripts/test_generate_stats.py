"""Offline regression tests. Synthetic fixtures never reach published files."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, MagicMock
import xml.etree.ElementTree as ET

import generate_stats as generator

FILES = ("stats.svg", "streak.svg", "langs.svg", "year.svg")


def sample_user():
    today = datetime.now(timezone.utc).date()
    return {
        "contributionsCollection": {
            "totalCommitContributions": 7,
            "totalPullRequestContributions": 0,
            "totalIssueContributions": 0,
            "totalPullRequestReviewContributions": 0,
            "contributionCalendar": {"totalContributions": 7, "weeks": [
                {"contributionDays": [{"date": today.isoformat(), "weekday": (today.weekday() + 1) % 7, "contributionCount": 7}]}
            ]},
        },
        "repositories": {"nodes": [{"languages": {"edges": [{"size": 23, "node": {"name": "Python", "color": "#3572A5"}}]}}]},
    }


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old_cwd = Path.cwd()
        self.addCleanup(os.chdir, self.old_cwd)
        os.chdir(self.tmp.name)
        for file in FILES:
            Path(file).write_text("previous verified " + file)

    def assert_cards_unchanged(self):
        for file in FILES:
            self.assertEqual(Path(file).read_text(), "previous verified " + file)
        self.assertEqual(sorted(p.name for p in Path('.').iterdir()), sorted(FILES))

    def test_no_token_fails_without_network_or_publication(self):
        with patch.object(generator, "GITHUB_TOKEN", ""), patch.object(generator, "get_stats_data") as fetch:
            self.assertEqual(generator.main(), 1)
            fetch.assert_not_called()
        self.assert_cards_unchanged()

    def test_fetch_failure_retains_existing_cards(self):
        with patch.object(generator, "GITHUB_TOKEN", "test-token"), patch.object(generator, "get_stats_data", side_effect=RuntimeError("API unavailable")):
            self.assertEqual(generator.main(), 1)
        self.assert_cards_unchanged()

    def test_partial_data_retains_existing_cards(self):
        data = sample_user()
        del data["contributionsCollection"]["totalCommitContributions"]
        with patch.object(generator, "GITHUB_TOKEN", "test-token"), patch.object(generator, "get_stats_data", return_value={"user": data}):
            self.assertEqual(generator.main(), 1)
        self.assert_cards_unchanged()

    def test_graphql_errors_rejected_even_with_partial_data(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({"data": {"user": sample_user()}, "errors": [{"message": "partial response"}]}).encode()
        with patch.object(generator.urllib.request, "urlopen", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "GraphQL returned errors"):
                generator.fetch_graphql("query", {})
        self.assert_cards_unchanged()

    def test_render_failure_does_not_publish_partial_files(self):
        with patch.object(generator, "GITHUB_TOKEN", "test-token"), patch.object(generator, "get_stats_data", return_value={"user": sample_user()}), patch.object(generator, "generate_year_svg", side_effect=OSError("render failed")):
            self.assertEqual(generator.main(), 1)
        self.assert_cards_unchanged()

    def test_success_publishes_all_four_valid_svg_files(self):
        with patch.object(generator, "GITHUB_TOKEN", "test-token"), patch.object(generator, "get_stats_data", return_value={"user": sample_user()}):
            self.assertEqual(generator.main(), 0)
        for file in FILES:
            self.assertEqual(ET.parse(file).getroot().tag, "{http://www.w3.org/2000/svg}svg")
        self.assertIn('>7</text>', Path("stats.svg").read_text())
        self.assertIn('Python', Path("langs.svg").read_text())

    def test_window_is_365_utc_days_not_a_fixed_calendar_year(self):
        today = datetime.now(timezone.utc).date()
        with patch.object(generator, "fetch_graphql", return_value={}) as fetch:
            generator.get_stats_data("test-login")
        variables = fetch.call_args.args[1]
        self.assertEqual(variables["login"], "test-login")
        self.assertEqual(variables["from"], f"{today - timedelta(days=364)}T00:00:00Z")
        self.assertEqual(variables["to"], f"{today}T23:59:59Z")


if __name__ == "__main__":
    unittest.main()

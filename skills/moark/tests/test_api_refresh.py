"""Offline tests for the read-only API contract probe."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(__file__)
os.environ.setdefault("JLAB_URL", "http://host:1234/vm-abc")
os.environ.setdefault("JLAB_TOKEN", "t" * 48)
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import moark  # noqa: E402
import moark_api_refresh as refresh  # noqa: E402


class FakeClient:
    cookie = None
    token = None
    base = "https://moark.com/api/base"
    timeout = 30


class TestApiRefresh(unittest.TestCase):
    def test_committed_baseline_is_valid(self):
        baseline = refresh.load_baseline()
        self.assertEqual(baseline["schema_version"], refresh.SCHEMA_VERSION)
        self.assertTrue(baseline["endpoints"])
        names = [item["name"] for item in baseline["endpoints"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("openapi_instances", names)

    def test_shape_of_dict_and_list(self):
        self.assertEqual(
            refresh.shape_of({"a": 1, "b": 2}),
            {"type": "object", "count": 1, "fields": ["a", "b"]},
        )
        self.assertEqual(
            refresh.shape_of([{"a": 1}, {"b": 2}]),
            {"type": "list", "count": 2, "fields": ["a", "b"]},
        )

    def test_probe_skips_without_credentials(self):
        record = refresh.probe_endpoint(
            {"name": "userinfo", "auth": "cookie", "path": "/userinfo"},
            FakeClient(), "ns",
        )
        self.assertEqual(record["status"], "skipped")
        self.assertIn("cookie", record["error"])

    def test_compare_detects_missing_fields(self):
        baseline = {
            "endpoints": [{
                "name": "instances", "expected_fields": ["id", "status"],
            }]
        }
        report = {
            "endpoints": [{
                "name": "instances", "status": "ok",
                "shape": {"type": "list", "fields": ["id"], "count": 1},
            }]
        }
        result = refresh.compare(report, baseline)
        self.assertFalse(result["ok"])
        self.assertEqual(result["drift"][0]["type"], "missing_fields")

    def test_compare_passes_when_fields_present(self):
        baseline = {
            "endpoints": [{
                "name": "instances", "expected_fields": ["id", "status"],
            }]
        }
        report = {
            "endpoints": [{
                "name": "instances", "status": "ok",
                "shape": {"type": "list", "fields": ["id", "status", "extra"],
                          "count": 1},
            }]
        }
        result = refresh.compare(report, baseline)
        self.assertTrue(result["ok"])
        self.assertEqual(result["drift"], [])

    def test_cli_parser_wires_command(self):
        for argv in (["api-refresh"], ["api-refresh", "--write"],
                     ["api-refresh", "--json"]):
            args = moark.build_parser().parse_args(argv)
            self.assertEqual(args.command, "api-refresh")
            self.assertTrue(hasattr(args, "func"))
            self.assertTrue(hasattr(args, "write"))


if __name__ == "__main__":
    unittest.main()

"""Offline tests for the moark CLI (no network)."""
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import moark_api as api  # noqa: E402
import moark_cmds as cmds  # noqa: E402
import moark_datasets as datatsets  # noqa: E402
import moark_hub as hub  # noqa: E402
import moark_logs as logs  # noqa: E402
import moark_market as market  # noqa: E402
import moark_model_hub as model_hub  # noqa: E402
import moark_models as models  # noqa: E402
import moark_orgapi as orgapi  # noqa: E402
import moark_orders as orders  # noqa: E402
import moark_rent as rent  # noqa: E402
import moark_ssh as sshmod  # noqa: E402
import moark_training as training  # noqa: E402
import moark_workflows as workflows  # noqa: E402
import moark_team_members as team_members  # noqa: E402
import moark_team_settings as team_settings  # noqa: E402
import moark_teams as teams  # noqa: E402
import moark_teams_data as teams_data  # noqa: E402
import moark_teams_http as teams_http  # noqa: E402
import moark_teams_render as teams_render  # noqa: E402
import moark_tokens as tokens  # noqa: E402
import moark_usage as usage  # noqa: E402
import moark_util as util  # noqa: E402

INSTANCE = {
    "id": 30578,
    "ident": "EXAMPLEINST0000001",
    "status": "stopped",
    "gpu_model": "RTX 5090",
    "gpu_num": 2,
    "gpu_idle": 1,
    "cpu_num": 25,
    "ram": 48,
    "system_disk": 30,
    "data_disk": 50,
    "billing_type": "pay_as_you_go",
    "runtime": 17185,
    "machine_ident": "suanjia-nvidia5090-node01",
    "machine_expired_at": 4102444800000,
    "ssh_props": {
        "vm_id": "vm-example00000001",
        "ssh_host": "192.0.2.10",
        "ssh_port": 32222,
        "ssh_user": "root+vm-example00000001",
        "jupyter_host": "192.0.2.10",
        "jupyter_port": 38080,
        "jupyter_token": "",
    },
}


class TestUtil(unittest.TestCase):
    def test_normalize_bare_token(self):
        cookie = util.normalize_cookie("abc-123")
        self.assertEqual(cookie, f"{util.SESSION_COOKIE}=abc-123")

    def test_normalize_full_header_unchanged(self):
        raw = "__Secure-next-auth.session-token=abc; other=1"
        self.assertEqual(util.normalize_cookie(raw), raw)

    def test_normalize_cookie_file(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as handle:
            handle.write("token-from-file\n")
            path = handle.name
        try:
            self.assertEqual(util.normalize_cookie("@" + path),
                             f"{util.SESSION_COOKIE}=token-from-file")
        finally:
            os.unlink(path)

    def test_human_duration(self):
        self.assertEqual(util.human_duration(0), "0m")
        self.assertEqual(util.human_duration(95), "1m")
        self.assertEqual(util.human_duration(3660), "1h1m")
        self.assertEqual(util.human_duration(90000), "1d1h")

    def test_shutdown_retention_text(self):
        self.assertEqual(util.shutdown_retention_text({"status": "running",
                                                       "stopped_at": 1}), "-")
        stopped = 1798080000000
        text = util.shutdown_retention_text({"status": "stopped",
                                             "stopped_at": stopped})
        self.assertIn("auto-release", text)
        self.assertIn("36h", text)
        self.assertIn(util.fmt_ms(stopped + 36 * 3600 * 1000), text)

    def test_pad_counts_cjk_width(self):
        self.assertEqual(util.disp_width("曦云"), 4)
        self.assertEqual(util.pad("曦云", 6), "曦云  ")

    def test_jupyter_base_adds_scheme_and_port(self):
        self.assertEqual(
            util.jupyter_base(INSTANCE),
            "http://192.0.2.10:38080/vm-example00000001",
        )

    def test_jupyter_url_includes_token(self):
        url = util.jupyter_url(INSTANCE, "a b")
        self.assertTrue(url.endswith("/lab?token=a%20b"))

    def test_ssh_argv(self):
        self.assertEqual(
            util.ssh_argv(INSTANCE),
            ["ssh", "root+vm-example00000001@192.0.2.10", "-p", "32222"],
        )

    def test_mask_cookie(self):
        masked = util.mask_cookie("name=abcdefgh")
        self.assertNotIn("abcdefgh", masked)
        self.assertIn("efgh", masked)

    def test_date_range_and_parse_date(self):
        self.assertEqual(util.parse_date("2026-12-20"), "2026-12-20")
        self.assertEqual(
            util.date_range("2026-01-01", "2026-12-20", 7),
            ("2026-01-01", "2026-12-20"),
        )
        start, end = util.date_range(None, None, 7)
        self.assertEqual(len(start), 10)
        self.assertEqual(len(end), 10)
        with self.assertRaises(ValueError):
            util.parse_date("2026-13-40")
        with self.assertRaises(ValueError):
            util.date_range("2026-12-21", "2026-12-20", 7)


class FakeClient:
    def request(self, method, path, **kwargs):
        return [INSTANCE]


class TestApiHelpers(unittest.TestCase):
    def test_recently_started_guard(self):
        now = time.time() * 1000
        self.assertTrue(cmds.recently_started({"started_at": now}))
        self.assertFalse(cmds.recently_started({"started_at": now - 10 * 60 * 1000}))
        self.assertFalse(cmds.recently_started({}))

    def test_pick_by_prefix(self):
        self.assertIs(api.pick_instance(FakeClient(), "ns", "EXA"), INSTANCE)

    def test_pick_by_id(self):
        self.assertIs(api.pick_instance(FakeClient(), "ns", "30578"), INSTANCE)

    def test_pick_missing(self):
        with self.assertRaises(api.MoarkError):
            api.pick_instance(FakeClient(), "ns", "nope")

    def test_http_error_401_mentions_auth(self):
        message = api.Client._http_error(401, '{"message":"Unauthorized"}')
        self.assertIn("authentication failed", message)

    def test_http_error_risk_control_hint(self):
        message = api.Client._http_error(400, '{"message":"当前实例已触发安全风控策略"}')
        self.assertIn("risk control", message)
        self.assertIn("from-firefox", message)

    def test_browser_headers_look_like_chrome(self):
        headers = api.browser_headers("exampleuser")
        self.assertEqual(headers["Origin"], "https://moark.com")
        self.assertEqual(headers["Sec-Fetch-Site"], "same-origin")
        self.assertIn("Chrome/", headers["User-Agent"])
        self.assertIn("/exampleuser/dashboard/compute/instances", headers["Referer"])

    def test_client_headers_derive_namespace_from_path(self):
        client = api.Client("a=b", namespace=None)
        headers = client._headers("/market/derived/instances")
        self.assertIn("/derived/dashboard", headers["Referer"])
        self.assertEqual(headers["Cookie"], "a=b")

    def test_firefox_cookie_reads_copied_database(self):
        import sqlite3
        from unittest import mock

        with tempfile.TemporaryDirectory() as profile:
            con = sqlite3.connect(os.path.join(profile, "cookies.sqlite"))
            con.execute("CREATE TABLE moz_cookies "
                        "(host TEXT, name TEXT, value TEXT, lastAccessed INTEGER)")
            con.execute("INSERT INTO moz_cookies VALUES (?,?,?,?)",
                        (".moark.com", util.SESSION_COOKIE, "XYZ", 1))
            con.commit()
            con.close()
            with mock.patch.dict(os.environ, {"MOARK_FIREFOX_PROFILE": profile}):
                cookie, found = api.firefox_cookie()
        self.assertEqual(cookie, f"{util.SESSION_COOKIE}=XYZ")
        self.assertEqual(found, profile)


class SessionLifecycleClient:
    def __init__(self, instances):
        self.cookie = "cookie=1"
        self.token = None
        self.base = "https://moark.com/api/base"
        self.access_base = "https://api.moark.com/v1"
        self.timeout = 30
        self.instances = [dict(item) for item in instances]
        self.calls = []

    def request(self, method, path, query=None, body=None, raw=False):
        self.calls.append((method, path, query, body))
        if method == "GET" and path.endswith("/instances"):
            return [dict(item) for item in self.instances]
        if method == "POST" and path.endswith("/shutdown"):
            target = path.rsplit("/", 2)[-2]
            for item in self.instances:
                if str(item.get("id")) == target:
                    item["status"] = "stopped"
                    item["stopped_at"] = 1798080000000
            return {"success": True}
        if method == "DELETE" and "/instances/" in path:
            target = path.rsplit("/", 1)[-1]
            self.instances = [
                item for item in self.instances
                if str(item.get("id")) != target
            ]
            return {"success": True}
        return {}


class TokenLifecycleClient:
    def __init__(self, instance):
        self.cookie = ""
        self.token = "tok-test"
        self.base = "https://moark.com/api/base"
        self.access_base = "https://api.moark.com/v1"
        self.timeout = 30
        self.instance = dict(instance)
        self.calls = []

    def request(self, method, path, **kwargs):
        raise AssertionError("session request used in access-only mode: " + path)

    def openapi_request(self, method, path, query=None, body=None, raw=False):
        self.calls.append((method, path, query, body))
        if method == "GET" and path == "/compute/instances":
            return [dict(self.instance)]
        if method == "POST" and path == "/compute/instances/shutdown":
            self.instance["status"] = "stopped"
            return {"success": True}
        return {"success": True}


class TestLifecycle(unittest.TestCase):
    def setUp(self):
        import moark
        self.moark = moark
        self.old_started = int(time.time() * 1000) - 10 * 60 * 1000

    def running_instance(self, **overrides):
        item = dict(INSTANCE, status="running", started_at=self.old_started,
                    stopped_at=None)
        item.update(overrides)
        return item

    def run_with_client(self, argv, client, cfg=None):
        original = cmds.build_client
        cmds.build_client = lambda args: (
            client, cfg if cfg is not None else {"namespace": "ns"}, "fake"
        )
        try:
            args = self.moark.build_parser().parse_args(argv)
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                args.func(args)
            return out.getvalue(), err.getvalue()
        finally:
            cmds.build_client = original

    def test_stop_uses_shutdown_not_delete(self):
        client = SessionLifecycleClient([self.running_instance()])
        out, _err = self.run_with_client(
            ["stop", "EXAMPLEINST0000001", "--namespace", "ns", "--json"],
            client,
        )
        payload = json.loads(out)
        receipt = payload["receipts"][0]
        self.assertEqual(receipt["desired"], "stopped")
        self.assertEqual(receipt["after"], "stopped")
        self.assertTrue(receipt["settled"])
        self.assertTrue(receipt["request_sent"])
        self.assertIn("moark start", receipt["next_step"])
        self.assertEqual(payload["settled_count"], 1)
        posts = [c for c in client.calls if c[0] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][1], "/market/ns/instances/30578/shutdown")
        self.assertFalse(any(c[0] == "DELETE" for c in client.calls))

    def test_stop_plain_output_mentions_retained_disks(self):
        client = SessionLifecycleClient([self.running_instance()])
        out, _err = self.run_with_client(
            ["stop", "EXA", "--namespace", "ns"], client
        )
        self.assertIn("disks kept ~36h", out)
        self.assertIn("关机保留磁盘", out)
        self.assertIn("settled=True", out)

    def test_shutdown_and_off_aliases_dispatch_stop(self):
        for alias in ("shutdown", "off", "poweroff"):
            args = self.moark.build_parser().parse_args([alias, "ABC"])
            self.assertIs(args.func, cmds.cmd_stop)
        client = SessionLifecycleClient([self.running_instance()])
        out, _err = self.run_with_client(
            ["shutdown", "EXAMPLEINST0000001", "--namespace", "ns", "--wait",
             "--json"],
            client,
        )
        self.assertTrue(json.loads(out)["receipts"][0]["settled"])
        self.assertEqual(
            client.calls[-2][1] if len(client.calls) >= 2 else "",
            "/market/ns/instances/30578/shutdown",
        )

    def test_stop_already_stopped_is_idempotent(self):
        stopped = dict(INSTANCE, status="stopped", stopped_at=1798080000000)
        client = SessionLifecycleClient([stopped])
        out, _err = self.run_with_client(
            ["stop", "EXA", "--namespace", "ns", "--json"], client
        )
        payload = json.loads(out)
        self.assertTrue(payload["receipts"][0]["settled"])
        self.assertFalse(payload["receipts"][0]["request_sent"])
        self.assertFalse(any(c[0] == "POST" for c in client.calls))

    def test_stop_recently_started_guard_and_force(self):
        fresh = self.running_instance(started_at=int(time.time() * 1000))
        client = SessionLifecycleClient([fresh])
        with self.assertRaises(api.MoarkError) as ctx:
            self.run_with_client(
                ["stop", "EXA", "--namespace", "ns"], client
            )
        self.assertIn("less than 2 minutes ago", str(ctx.exception))
        self.assertFalse(any(c[0] == "POST" for c in client.calls))

        client = SessionLifecycleClient([fresh])
        self.run_with_client(
            ["stop", "EXA", "--namespace", "ns", "--force", "--json"], client
        )
        self.assertTrue(any(
            c[0] == "POST" and c[1].endswith("/shutdown")
            for c in client.calls
        ))

    def test_stop_via_openapi_token(self):
        instance = dict(OPENAPI_INSTANCE, status="running")
        client = TokenLifecycleClient(instance)
        out, err = self.run_with_client(
            ["stop", "EXAMPLEINST0000001", "--namespace", "ns", "--json"],
            client,
        )
        # namespace_of is overridden by --namespace, so no /userinfo call.
        self.assertEqual(err, "")
        self.assertTrue(json.loads(out)["receipts"][0]["settled"])
        shutdown_calls = [
            c for c in client.calls
            if c[0] == "POST" and c[1] == "/compute/instances/shutdown"
        ]
        self.assertEqual(len(shutdown_calls), 1)
        self.assertEqual(shutdown_calls[0][2], {"ids": "EXAMPLEINST0000001"})
        self.assertFalse(any(c[0] == "DELETE" for c in client.calls))

    def test_rm_requires_confirmation_and_points_to_stop(self):
        from unittest import mock

        client = SessionLifecycleClient([self.running_instance()])
        with mock.patch("sys.stdin.isatty", return_value=False):
            with self.assertRaises(api.MoarkError) as ctx:
                self.run_with_client(
                    ["rm", "EXA", "--namespace", "ns"], client
                )
        self.assertIn("moark stop EXAMPLEINST0000001", str(ctx.exception))
        self.assertIn("36h", str(ctx.exception))
        self.assertFalse(any(c[0] == "DELETE" for c in client.calls))

        client = SessionLifecycleClient([self.running_instance()])
        out, _err = self.run_with_client(
            ["rm", "EXA", "--namespace", "ns", "-y"], client
        )
        self.assertIn("destroy requested (disks wiped)", out)
        self.assertTrue(any(
            c[0] == "DELETE" and c[1] == "/market/ns/instances/30578"
            for c in client.calls
        ))

    def test_show_stopped_instance_prints_retention(self):
        stopped = dict(INSTANCE, status="stopped", stopped_at=1798080000000)
        client = SessionLifecycleClient([stopped])
        out, _err = self.run_with_client(
            ["show", "EXAMPLEINST0000001", "--namespace", "ns"], client
        )
        self.assertIn("retained", out)
        self.assertIn("auto-release", out)
        self.assertIn("36h", out)


class TestRender(unittest.TestCase):
    def test_table_contains_instance(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            cmds.render_table([INSTANCE], wide=True)
        text = buf.getvalue()
        self.assertIn("EXAMPLEINST0000001", text)
        self.assertIn("RTX 5090", text)
        self.assertIn("VM_ID", text)
        self.assertIn("192.0.2.10:32222", text)

    def test_empty_table(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            cmds.render_table([])
        self.assertEqual(buf.getvalue().strip(), "no instances")


class TestSsh(unittest.TestCase):
    def test_password_policy(self):
        self.assertIsNone(sshmod.password_problems("Str0ng!Passw0rd#Xyz"))
        self.assertIn("length", sshmod.password_problems("short"))
        self.assertIn("upper", sshmod.password_problems("alllowercase123!"))
        self.assertIn("sequential", sshmod.password_problems("Abcdefgh12345!"))
        self.assertIn("repeated", sshmod.password_problems("Xy12abc12abc!"))

    def test_generate_password_valid_and_unique(self):
        seen = set()
        for _ in range(50):
            password = sshmod.generate_password(20)
            self.assertEqual(len(password), 20)
            self.assertTrue(password.isalnum())
            self.assertIsNone(sshmod.password_problems(password))
            seen.add(password)
        self.assertEqual(len(seen), 50)

    def test_generate_password_rejects_bad_length(self):
        with self.assertRaises(api.MoarkError):
            sshmod.generate_password(8)
        with self.assertRaises(api.MoarkError):
            sshmod.generate_password(40)

    def test_validate_forward(self):
        self.assertEqual(sshmod.validate_forward("8188:127.0.0.1:8188"),
                         "8188:127.0.0.1:8188")
        self.assertEqual(
            sshmod.validate_forward("127.0.0.1:8188:127.0.0.1:8188"),
            "127.0.0.1:8188:127.0.0.1:8188",
        )
        with self.assertRaises(api.MoarkError):
            sshmod.validate_forward("127.0.0.1:8188")
        with self.assertRaises(api.MoarkError):
            sshmod.validate_forward("70000:127.0.0.1:8188")
        with self.assertRaises(api.MoarkError):
            sshmod.validate_forward("8188:127.0.0.1:abc")

    def test_tunnel_forwards_shorthand_and_bind(self):
        class Args:
            forward = []
            port = [8080]
            bind = "127.0.0.1"

        self.assertEqual(sshmod.tunnel_forwards(Args()),
                         ["127.0.0.1:8080:127.0.0.1:8080"])

    def test_apply_password_saves_to_config(self):
        class Client:
            calls = []

            def request(self, method, path, **kwargs):
                self.calls.append((method, path, kwargs.get("body")))

        with tempfile.TemporaryDirectory() as tmp:
            config_path = os.path.join(tmp, "config.json")
            cfg = {"namespace": "ns1"}
            args = type("Args", (), {"config": config_path, "length": 20})()
            client = Client()
            password = sshmod.apply_password(client, cfg, args, INSTANCE)
            self.assertIsNone(sshmod.password_problems(password))
            self.assertEqual(client.calls[0][0], "PATCH")
            self.assertTrue(client.calls[0][1].endswith("/instances/30578/password"))
            self.assertEqual(cfg["ssh_passwords"][INSTANCE["ident"]], password)
            saved = api.load_config(config_path)
            self.assertEqual(saved["ssh_passwords"][INSTANCE["ident"]], password)
            self.assertEqual(os.stat(config_path).st_mode & 0o777, 0o600)

    def test_ssh_auth_without_password(self):
        argv, env = sshmod.ssh_auth(["ssh", "host"], None)
        self.assertEqual(argv, ["ssh", "host"])
        self.assertNotIn("SSHPASS", env)


class TestMarket(unittest.TestCase):
    def test_product_availability_rules(self):
        now = 1000
        base = {"gpu_idle": 2, "health_status": 1, "expired_at": 2000}
        self.assertTrue(market.product_available(base, now))
        self.assertFalse(market.product_available({**base, "gpu_idle": 0}, now))
        self.assertFalse(market.product_available({**base, "health_status": 0}, now))
        self.assertFalse(market.product_available({**base, "expired_at": 500}, now))
        self.assertEqual(market.product_state({**base, "gpu_idle": 0}, now), "full")
        self.assertEqual(market.product_state({**base, "health_status": 0}, now), "down")
        self.assertEqual(market.product_state({**base, "expired_at": 500}, now), "expired")

    def test_aggregate_models_counts_and_prices(self):
        catalog = [
            {"gpu_model": "X", "vendor_label": "V", "vram": 64, "type": "gpu"},
            {"gpu_model": "CPU", "vendor_label": "I", "vram": 0, "type": "cpu", "cpu": True},
        ]
        products = [
            {"gpu_model": "X", "gpu_num": 8, "gpu_idle": 4, "health_status": 1,
             "expired_at": 2000, "hour_price": 5},
            {"gpu_model": "X", "gpu_num": 8, "gpu_idle": 3, "health_status": 0,
             "expired_at": 2000, "hour_price": 4},
            {"gpu_model": "X", "gpu_num": 8, "gpu_idle": 2, "health_status": 1,
             "expired_at": 500, "hour_price": 3},
            {"gpu_model": "Y", "gpu_num": 4, "gpu_idle": 1, "health_status": 1,
             "expired_at": 2000, "hour_price": 2.5, "vram": 32},
            {"gpu_model": "CPU", "gpu_num": 4, "gpu_idle": 4, "health_status": 1,
             "expired_at": 2000, "hour_price": 0.5, "cpu_product": True},
        ]
        rows = {r["model"]: r for r in market.aggregate_models(catalog, products, 1000)}
        self.assertEqual(rows["X"]["machines"], 3)
        self.assertEqual(rows["X"]["total"], 24)
        self.assertEqual(rows["X"]["idle"], 4)  # only the healthy live machine
        self.assertEqual(rows["X"]["hour_price"], 5)
        self.assertEqual(rows["Y"]["type"], "gpu")
        self.assertEqual(rows["Y"]["vendor"], "-")
        self.assertEqual(rows["CPU"]["type"], "cpu")
        order = [r["model"] for r in market.aggregate_models(catalog, products, 1000)]
        self.assertEqual(order[0], "X")
        self.assertEqual(order[-1], "Y")

    def test_pay_base_derivation(self):
        self.assertEqual(market.pay_base_for("https://moark.com/api/base"),
                         "https://moark.com/api/pay")
        self.assertEqual(market.pay_base_for("https://example.test/api/base/"),
                         "https://example.test/api/pay")

    def test_coupon_scope_matching(self):
        coupon = {
            "id": 147064, "ident": "THHLZBE2R1BK0R1L",
            "balance": 350.97, "expired_at": 1804953600000,
            "scope": {
                "coupon_scope": True,
                "vendor": "gitee",
                "region": "gitee-xili-arm-vms",
                "hosts": ["xili-metax-node03"],
            },
        }
        covered = {
            "product_id": 143, "vendor": "gitee",
            "region": "gitee-xili-arm-vms", "machine_ident": "xili-metax-node03",
        }
        uncovered = {
            "product_id": 149, "vendor": "metax",
            "region": "metax-vms-ygf", "machine_ident": "cloud-factory-metax-c550-node04",
        }
        self.assertTrue(market.coupon_matches_product(coupon, covered))
        self.assertFalse(market.coupon_matches_product(coupon, uncovered))
        self.assertTrue(market.coupon_matches_product(
            {"scope": {"coupon_scope": False}}, uncovered
        ))
        self.assertIn("xili-metax-node03", market.coupon_scope_text(coupon))
        self.assertIn("gitee-xili-arm-vms", market.coupon_scope_text(coupon))
        self.assertEqual(
            market.coupon_scope_text({"scope": {"coupon_scope": False}}),
            "all vendors/regions",
        )


class TestModels(unittest.TestCase):
    def test_token_price_range(self):
        service = {
            "operation_summary": {
                "operation_count": 2, "unit_tag": 1216,
                "min_input_million_tokens_price": 1,
                "max_input_million_tokens_price": 2,
                "min_output_million_tokens_price": 4,
                "max_output_million_tokens_price": 8,
            },
            "discount_summary": {"has_effective_discount": False},
        }
        info = models.price_info(service, {1216: "百万Token"})
        self.assertEqual(info["kind"], "token")
        self.assertEqual(info["text"], "入 ¥1~2 / 出 ¥4~8 /百万Token")
        self.assertEqual(info["value"], 1.0)
        self.assertEqual(info["input"], [1.0, 2.0])
        self.assertEqual(info["output"], [4.0, 8.0])

    def test_call_price_with_discount(self):
        service = {
            "operation_summary": {
                "operation_count": 2, "unit_tag": 1264,
                "min_price": 0.3, "max_price": 1.2,
            },
            "discount_summary": {
                "has_effective_discount": True,
                "minimum_effective_discount_factor": 0.8,
            },
        }
        info = models.price_info(service, {1264: "秒"})
        self.assertEqual(info["kind"], "call")
        self.assertEqual(info["text"], "¥0.24~0.96/秒 (8折)")
        self.assertEqual(info["value"], 0.24)

    def test_free_and_missing_price(self):
        free = {"operation_summary": {
            "operation_count": 1, "unit_tag": 0, "min_price": 0, "max_price": 0,
        }}
        self.assertEqual(models.price_info(free)["kind"], "free")
        self.assertEqual(models.price_info(free)["text"], "免费")
        self.assertEqual(models.price_info({})["kind"], "none")
        self.assertEqual(models.price_info({"operation_summary": {
            "operation_count": 0,
        }})["text"], "-")

    def test_categories_filter_and_sort(self):
        cats = [
            {"id": 234, "slug": "text-generation", "name": "大语言模型", "sort": -1},
            {"id": 1148, "slug": "image_generation", "name": "图像生成与处理", "sort": 7},
        ]
        services = [
            {
                "ident": "m1", "name": "M1", "props": {"owned_by": "qwen"},
                "total_calls": 5, "created_at": 10,
                "tags": [{"id": 1148}, {"id": 234}],
                "operation_summary": {"operation_count": 1, "min_price": 0, "max_price": 0},
            },
            {
                "ident": "m2", "name": "M2", "props": {"owned_by": "deepseek"},
                "total_calls": 9, "created_at": 20,
                "tags": [{"id": 234}],
                "operation_summary": {
                    "operation_count": 1, "unit_tag": 1216,
                    "min_input_million_tokens_price": 1,
                    "max_input_million_tokens_price": 1,
                    "min_output_million_tokens_price": 4,
                    "max_output_million_tokens_price": 4,
                },
            },
        ]
        rows = models.build_rows(services, cats, {1216: "百万Token"})
        self.assertEqual(rows[0]["category"], "大语言模型")
        self.assertEqual(rows[0]["category_slug"], "text-generation")
        self.assertEqual(models.sort_rows(rows, "calls")[0]["ident"], "m2")
        self.assertEqual(models.sort_rows(rows, "price-low")[0]["ident"], "m1")
        self.assertEqual(models.sort_rows(rows, "price-high")[0]["ident"], "m2")
        self.assertEqual(models.filter_rows(rows, category="大语言模型")[0]["ident"], "m1")
        self.assertEqual(models.filter_rows(rows, provider="qwen")[0]["ident"], "m1")
        self.assertEqual(len(models.filter_rows(rows, search="m2")), 1)
        self.assertEqual(models.filter_rows(rows, search="nothing"), [])
        hidden = {"ident": "x", "name": "x", "provider": "-", "category": "-",
                  "category_slug": "", "price": models.price_info({}),
                  "calls": 0, "created_at": 0, "operation_count": 0,
                  "free_operation_count": 0, "available": False,
                  "discount_factor": 1.0, "tags": []}
        self.assertEqual(models.filter_rows([hidden]), [])
        self.assertEqual(len(models.filter_rows([hidden], include_unavailable=True)), 1)


class TestTokens(unittest.TestCase):
    def test_charge_types_parse_and_text(self):
        self.assertEqual(tokens.parse_charge_types(None), [0, 1, 2, 4])
        self.assertEqual(tokens.parse_charge_types(None, "app"), [0])
        self.assertEqual(
            tokens.parse_charge_types("package, balance,coupon,4"), [0, 1, 2, 4]
        )
        self.assertEqual(
            tokens.charge_types_text([0, 1, 2, 4]),
            "package,coupon,balance,subscription",
        )
        with self.assertRaises(api.MoarkError):
            tokens.parse_charge_types("bulshit")

    def test_quota_limit_normalize(self):
        self.assertIsNone(tokens.normalize_quota_limit(None))
        self.assertIsNone(tokens.normalize_quota_limit("never"))
        self.assertIsNone(tokens.normalize_quota_limit("0"))
        self.assertEqual(tokens.normalize_quota_limit("100"), 100)
        self.assertEqual(tokens.normalize_quota_limit("1.5"), 1.5)
        with self.assertRaises(api.MoarkError):
            tokens.normalize_quota_limit("-1")

    def test_expiry_parse(self):
        self.assertIsNone(tokens.parse_expiry("never"))
        self.assertEqual(tokens.parse_expiry("2027-01-01"),
                         "2027-01-01T23:59:59Z")
        self.assertEqual(tokens.parse_expiry("2027-01-01T00:00:00Z"),
                         "2027-01-01T00:00:00Z")
        self.assertEqual(tokens.parse_expiry("2027-01-01T12:30:00+08:00"),
                         "2027-01-01T04:30:00Z")
        with self.assertRaises(api.MoarkError):
            tokens.parse_expiry("2027-13-40")

    def test_ip_whitelist_objects(self):
        self.assertIsNone(tokens.parse_ip_whitelist(None))
        self.assertEqual(
            tokens.parse_ip_whitelist("1.2.3.4/24=office, 5.6.7.8"),
            [
                {"cidr": "1.2.3.4/24", "remark": "office"},
                {"cidr": "5.6.7.8", "remark": "moark-cli"},
            ],
        )
        self.assertEqual(tokens.parse_ip_whitelist(""), [])

    def test_id_and_string_list_parse(self):
        self.assertEqual(tokens.parse_id_list("1, 2 2"), [1, 2])
        self.assertEqual(tokens.parse_str_list("1.2.3.4,5.6.7.8"), ["1.2.3.4", "5.6.7.8"])
        with self.assertRaises(api.MoarkError):
            tokens.parse_id_list("abc")


class TestUsage(unittest.TestCase):
    ROWS = [
        {"operation_id": 470, "service_name": "Qwen3Guard-Gen-0.6B",
         "service_operation_name": "文本风控识别",
         "model_info": {"id": 23182, "name": "Qwen3Guard-Gen-0.6B"},
         "total": 4, "success": 3, "failed": 1, "bytes": 298, "took": 464,
         "free": 4, "paid": 0,
         "daily_stats": [
             {"date_as_string": "2026-07-22", "total": 3, "success": 3,
              "failed": 0, "bytes": 398, "took": 619, "free": 3, "paid": 0},
             {"date_as_string": "2026-08-05", "total": 1, "success": 0,
              "failed": 1, "bytes": 0, "took": 1, "free": 1, "paid": 0},
         ]},
        {"operation_id": 480, "service_name": "Qwen3-Embedding-8B",
         "service_operation_name": "Embedding(小批量)",
         "model_info": {"id": 22551, "name": "Qwen3-Embedding-8B"},
         "total": 2, "success": 2, "failed": 0, "bytes": 22978, "took": 447,
         "free": 2, "paid": 0,
         "daily_stats": [
             {"date_as_string": "2026-12-02", "total": 1, "success": 1,
              "failed": 0, "bytes": 22989, "took": 404, "free": 1, "paid": 0},
         ]},
    ]

    def test_filter_operation_stats(self):
        self.assertEqual(len(usage.filter_operation_stats(self.ROWS)), 2)
        self.assertEqual(
            usage.filter_operation_stats(self.ROWS, operation="480")[0]["operation_id"],
            480,
        )
        self.assertEqual(
            usage.filter_operation_stats(self.ROWS, operation="风控")[0]["operation_id"],
            470,
        )
        self.assertEqual(
            usage.filter_operation_stats(self.ROWS, model="Embedding")[0]["operation_id"],
            480,
        )
        self.assertEqual(
            usage.filter_operation_stats(self.ROWS, model="23182")[0]["operation_id"],
            470,
        )
        self.assertEqual(
            usage.filter_operation_stats(self.ROWS, operation="480", model="470"), []
        )

    def test_flatten_daily_sorts_desc_by_date(self):
        entries = usage.flatten_daily(self.ROWS)
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0]["date"], "2026-12-02")
        self.assertEqual(entries[0]["operation_id"], 480)
        self.assertEqual(entries[0]["took"], 404)
        self.assertEqual(entries[-1]["date"], "2026-07-22")

    def test_sort_summary(self):
        rows = [
            {"model_name": "B", "call_count": 1, "total_cost": 0.5},
            {"model_name": "A", "call_count": 5, "total_cost": 0.1},
        ]
        self.assertEqual(usage.sort_summary(rows, "cost")[0]["model_name"], "B")
        self.assertEqual(usage.sort_summary(rows, "calls")[0]["model_name"], "A")
        self.assertEqual(usage.sort_summary(rows, "name")[0]["model_name"], "A")

    def test_render_summary_contains_total(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            usage.render_summary([
                {"model_name": "M", "api_type": "text2text", "call_count": 3,
                 "input_tokens": 10, "output_tokens": 2, "cache_hit_tokens": 0,
                 "total_cost": 0.0},
            ])
        text = buf.getvalue()
        self.assertIn("MODEL", text)
        self.assertIn("TOTAL", text)
        self.assertIn("M", text)


class FakeCataloguePay:
    def __init__(self, data):
        self.data = data
        self.urls = []

    def request(self, method, path, **kwargs):
        self.urls.append((method, path))
        return self.data


class TestLogs(unittest.TestCase):
    CATALOGUE = [
        {"service": {"id": 2113, "ident": "Qwen3-Embedding-8B", "name": "Qwen3-Embedding-8B",
                     "model": 22551,
                     "model_info": {"id": 22551, "name": "Qwen3-Embedding-8B"}},
         "operations": [
             {"id": 480, "name": "Embedding(小批量)"},
             {"id": 800, "name": "Embedding(大批量)"},
         ]},
        {"service": {"id": 2568, "ident": "Qwen3Guard-Gen-0.6B",
                     "name": "Qwen3Guard-Gen-0.6B", "model": 23182,
                     "model_info": {"id": 23182, "name": "Qwen3Guard-Gen-0.6B"}},
         "operations": [{"id": 470, "name": "文本风控识别"}]},
    ]

    def test_parse_status(self):
        self.assertIsNone(logs.parse_status(None))
        self.assertIsNone(logs.parse_status("all"))
        self.assertEqual(logs.parse_status("success"), 1)
        self.assertEqual(logs.parse_status("failed"), 0)
        self.assertEqual(logs.parse_status("1"), 1)
        self.assertEqual(logs.parse_status("2"), 0)
        self.assertEqual(logs.parse_status("0"), 0)
        with self.assertRaises(api.MoarkError):
            logs.parse_status("weird")

    def test_flatten_refs(self):
        self.assertEqual(logs._flatten_refs(["1,2", " 3 "]), ["1", "2", "3"])
        self.assertEqual(logs._flatten_refs("a,b"), ["a", "b"])
        self.assertEqual(logs._flatten_refs(None), [])

    def test_resolve_model_ref(self):
        pay = FakeCataloguePay(self.CATALOGUE)
        self.assertEqual(logs.resolve_model_ref(pay, "ns", "22551"), 22551)
        self.assertEqual(logs.resolve_model_ref(pay, "ns", "Qwen3-Embedding-8B"), 22551)
        self.assertEqual(logs.resolve_model_ref(pay, "ns", "Guard"), 23182)
        with self.assertRaises(api.MoarkError):
            logs.resolve_model_ref(pay, "ns", "no-model")

    def test_resolve_operation_refs(self):
        pay = FakeCataloguePay(self.CATALOGUE)
        self.assertEqual(logs.resolve_operation_refs(pay, "ns", ["480"]), [480])
        self.assertEqual(
            logs.resolve_operation_refs(pay, "ns", ["Embedding"]), [480, 800]
        )
        self.assertEqual(
            logs.resolve_operation_refs(pay, "ns", ["Embedding"], model_id=22551),
            [480, 800],
        )
        with self.assertRaises(api.MoarkError):
            logs.resolve_operation_refs(pay, "ns", ["风控"], model_id=22551)
        with self.assertRaises(api.MoarkError):
            logs.resolve_operation_refs(pay, "ns", ["no-op"])

    def test_fliter_logs_by_creator(self):
        items = [
            {"account": 100001, "creator_info": {"id": 100001}},
            {"account": 7, "creator_info": {"id": 7}},
            {"account": 100001},
        ]
        self.assertEqual(len(logs.filter_logs(items, None)), 3)
        self.assertEqual(len(logs.filter_logs(items, "100001")), 2)
        self.assertEqual(logs.filter_logs(items, 7), [items[1]])

    def test_duration_text(self):
        self.assertEqual(logs.duration_text(None), "-")
        self.assertEqual(logs.duration_text(404), "404ms")


class TestOrders(unittest.TestCase):
    def test_status_and_helpers(self):
        self.assertIn("已支付", orders.status_text("paid"))
        self.assertIn("订单关闭", orders.status_text("audit_rejected"))
        self.assertEqual(orders.order_resource({"resource": 0, "service_obj_id": 30578}), 30578)
        self.assertEqual(orders.order_resource({"resource": 77}), 77)
        order = {"service_type": "market", "props": {"name": "算力市场"}}
        self.assertEqual(orders.order_name(order), "market: 算力市场")

    def test_build_query(self):
        class Args:
            page = 2
            size = 5
            status = "paid"
            service_type = "market"
            name = "5090"
            resource = "30578"
            creator = "100001"

        query = orders.build_query(Args())
        self.assertEqual(query["page"], 2)
        self.assertEqual(query["size"], 5)
        self.assertEqual(query["status"], "paid")
        self.assertEqual(query["service_types"], ["market"])
        self.assertEqual(query["name"], "5090")
        self.assertEqual(query["resource"], 30578)
        self.assertEqual(query["creator"], 100001)

        class Defaults:
            page = 1
            size = 20
            status = "all"
            service_type = "all"
            name = None
            resource = None
            creator = None

        query = orders.build_query(Defaults())
        self.assertNotIn("status", query)
        self.assertNotIn("service_types", query)
        self.assertNotIn("resource", query)

    def test_build_query_rejects_bad_resource(self):
        class Args:
            page = 1
            size = 20
            status = "all"
            service_type = "all"
            name = None
            resource = "abc"
            creator = None

        with self.assertRaises(api.MoarkError):
            orders.build_query(Args())

    def test_render_order_with_price_detail(self):
        buf = io.StringIO()
        order = {
            "ident": "20261220003140-OBZD2", "id": 76341, "status": "paid",
            "service_type": "market", "amount": 0.0, "price": 0.0,
            "created_at": 1797697900000,
            "price_detail": {"origin_amount": 0, "amount": 0.0, "coupons": []},
            "props": {"name": "算力市场", "billing_type": "pay_as_you_go",
                      "machine_info": {"ident": "suanjia-node01", "gpu_model": "RTX 5090"}},
        }
        with redirect_stdout(buf):
            orders.render_order(order)
        text = buf.getvalue()
        self.assertIn("20261220003140-OBZD2", text)
        self.assertIn("已支付", text)
        self.assertIn("Price breakdown", text)
        self.assertIn("RTX 5090", text)


class TestRent(unittest.TestCase):
    PRODUCT = {
        "product_id": 148,
        "machine_ident": "cloud-factory-metax-c550-node02",
        "ident": "cloud-factory-metax-c550-node02",
        "vendor": "metax",
        "region": "metax-vms-ygf",
        "gpu_model": "曦云 C550",
        "gpu_model_id": 25,
        "gpu_num": 16,
        "gpu_idle": 8,
        "vram": 32,
        "health_status": 1,
        "expired_at": 4102444800000,
        "product_type": "virtual_gpu",
        "hour_price": 3.5,
        "day_price": 84.0,
        "week_price": 588.0,
        "month_price": 2520.0,
    }
    PRODUCT2 = {
        **PRODUCT,
        "product_id": 90,
        "machine_ident": "suanjia-nvidia5090-node01",
        "ident": "suanjia-nvidia5090-node01",
        "gpu_model": "RTX 5090",
        "gpu_num": 8,
        "gpu_idle": 2,
        "product_type": "physical_gpu",
        "hour_price": 4.0,
    }
    IMAGE_TREE = [
        {"label": "Pytorch", "value": "Pytorch", "children": [
            {"label": "2.10", "value": "2.10", "children": [
                {"label": "Python 3.12", "value": "Python 3.12", "children": [
                    {"label": "maca 3.9.0.0", "value": "maca 3.9.0.0", "image": {
                        "id": 206, "ident": "metax/maca-pytorch:2.10",
                        "framework": "Pytorch", "framework_version": "2.10",
                        "language": "Python", "language_version": "3.12",
                        "driver": "maca", "driver_version": "3.9.0.0",
                    }},
                ]},
            ]},
        ]},
        {"label": "vLLM", "value": "vLLM", "children": [
            {"label": "0.30.0", "value": "0.30.0", "image": {
                "id": 209, "ident": "metax/vllm-metax:0.30.0",
                "framework": "vLLM", "framework_version": "0.30.0",
                "language": "Python", "language_version": "3.12",
                "driver": "maca", "driver_version": "3.9.0.1010",
            }},
        ]},
    ]

    def parser_args(self, argv):
        import moark
        return moark.build_parser().parse_args(argv)

    def test_flatten_and_resolve_image(self):
        images = rent.flatten_images(self.IMAGE_TREE)
        self.assertEqual([item["id"] for item in images], [206, 209])
        self.assertEqual(rent.resolve_image(images)["id"], 206)
        self.assertEqual(rent.resolve_image(images, "209")["id"], 209)
        self.assertEqual(rent.resolve_image(images, "vllm")["id"], 209)
        self.assertEqual(rent.resolve_image(images, "Python 3.12 maca 3.9.0.0")["id"], 206)
        with self.assertRaises(api.MoarkError):
            rent.resolve_image(images, "missing")
        with self.assertRaises(api.MoarkError):
            rent.resolve_image(images, "Python")

    def test_resolve_product(self):
        products = [self.PRODUCT, self.PRODUCT2]
        self.assertEqual(rent.resolve_product(products, "148")["product_id"], 148)
        self.assertEqual(
            rent.resolve_product(products, "node02")["product_id"], 148
        )
        self.assertEqual(rent.resolve_product(products, "RTX 5090")["product_id"], 90)
        with self.assertRaises(api.MoarkError):
            rent.resolve_product(products, "node")
        with self.assertRaises(api.MoarkError):
            rent.resolve_product(products, "999")

    def test_payg_funding_guard(self):
        self.assertIsNotNone(rent.payg_funding_error(
            self.PRODUCT, {"balance": 0}, []
        ))
        self.assertIsNone(rent.payg_funding_error(
            self.PRODUCT, {"balance": 0}, [{"id": 1}]
        ))
        self.assertIsNone(rent.payg_funding_error(
            self.PRODUCT, {"balance": 10}, []
        ))
        self.assertIsNone(rent.payg_funding_error(
            self.PRODUCT, {"balance": 0}, None
        ))
        self.assertIsNone(rent.payg_funding_error(
            self.PRODUCT, {"balance": 0, "credit_overview": {
                "available_amount": 5}}, []
        ))

    def test_validate_and_payload(self):
        image = {"id": 206}
        payload = rent.build_rent_payload(
            self.PRODUCT, image, gpu_num=1, billing="pay_as_you_go", quantity=5
        )
        self.assertEqual(payload, {
            "product_id": 148, "image_id": 206, "gpu_num": 1,
            "billing_type": "pay_as_you_go", "purchase_quantity": 1,
            "service_type": "market",
        })
        timed = rent.build_rent_payload(
            self.PRODUCT, image, gpu_num=1, billing="weekly", quantity=3
        )
        self.assertEqual(timed["billing_type"], "weekly")
        self.assertEqual(timed["purchase_quantity"], 3)
        self.assertEqual(rent.normalize_billing_type("pay-as-you-go"),
                         "pay_as_you_go")
        with self.assertRaises(api.MoarkError):
            rent.normalize_billing_type("nope")
        with self.assertRaises(api.MoarkError):
            rent.validate_product(self.PRODUCT, 2)
        with self.assertRaises(api.MoarkError):
            rent.validate_product(self.PRODUCT2, 3)
        self.assertEqual(rent.validate_product(self.PRODUCT2, 2), 2)
        with self.assertRaises(api.MoarkError):
            rent.validate_product({**self.PRODUCT, "gpu_idle": 0}, 1)
        with self.assertRaises(api.MoarkError):
            rent.build_rent_payload(self.PRODUCT, image, quantity=0)

    def test_quote_and_create_flow_with_fake_client(self):
        outer = self

        class FakeBase:
            cookie = "cookie"
            base = "https://moark.com/api/base"
            timeout = 30
            calls = []

            def request(self, method, path, query=None, body=None, raw=False):
                self.calls.append((method, path, query, body))
                if path == "/market/products":
                    return {"total": 2, "items": [outer.PRODUCT, outer.PRODUCT2]}
                if path == "/market/images":
                    return outer.IMAGE_TREE
                raise api.MoarkError(f"unexpected {method} {path}", 2)

        class FakePay:
            cookie = "cookie"
            base = "https://moark.com/api/pay"
            timeout = 30

            def __init__(self):
                self.calls = []
                self.responses = {
                    ("POST", "/ns/order/price"): {
                        "origin_amount": 0, "amount": 84.0, "price": 84.0,
                        "available_balance": 0.0, "coupon_amount": 0,
                    },
                    ("POST", "/ns/orders"): {"ident": "ORDER1", "status": "pending"},
                    ("GET", "/ns/order"): {
                        "ident": "ORDER1", "status": "pending",
                        "resource": 42, "props": {"instance_ident": "INST1"},
                    },
                }

            def request(self, method, path, query=None, body=None, raw=False):
                self.calls.append((method, path, query, body))
                value = self.responses.get((method, path))
                if value is None:
                    raise api.MoarkError(f"unexpected {method} {path}", 2)
                return value

        base = FakeBase()
        pay = FakePay()
        original_build = rent.build_client
        original_pay = rent.pay_client_for
        rent.build_client = lambda args: (base, {"namespace": "ns"}, "fake")
        rent.pay_client_for = lambda client, ns: pay
        try:
            args = self.parser_args([
                "rent", "quote", "148", "--namespace", "ns",
                "--billing", "daily", "--quantity", "2", "--json",
            ])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rent.cmd_rent(args)
            out = json.loads(buf.getvalue())
            self.assertEqual(out["request"], {
                "product_id": 148, "image_id": 206, "gpu_num": 1,
                "billing_type": "daily", "purchase_quantity": 2,
                "service_type": "market",
            })
            self.assertEqual(out["price"]["price"], 84.0)
            self.assertTrue(any(
                call[0] == "POST" and call[1] == "/ns/order/price"
                for call in pay.calls
            ))
            self.assertFalse(any(
                call[0] == "POST" and call[1] == "/ns/orders"
                for call in pay.calls
            ))

            pay.calls.clear()
            args = self.parser_args([
                "rent", "148", "--namespace", "ns", "-y", "--json",
            ])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rent.cmd_rent(args)
            out = json.loads(buf.getvalue())
            self.assertEqual(out["order_ident"], "ORDER1")
            self.assertEqual(out["status"], "pending")
            self.assertTrue(out["pay_url"].endswith(
                "/ns/dashboard/billing/orders/ORDER1/pay"
            ))
            create_call = next(
                call for call in pay.calls
                if call[0] == "POST" and call[1] == "/ns/orders"
            )
            self.assertEqual(create_call[3], {
                "product_id": 148, "image_id": 206, "gpu_num": 1,
                "billing_type": "pay_as_you_go", "purchase_quantity": 1,
                "service_type": "market",
            })

            pay.responses[("POST", "/ns/orders")] = {
                "ident": "ORDER2", "status": "paid",
            }
            pay.responses[("GET", "/ns/order")] = {
                "ident": "ORDER2", "status": "paid", "resource": 77,
                "props": {"instance_ident": "INST2"},
            }
            original_wait = rent.list_instances
            rent.list_instances = lambda client, ns: [{
                "id": 77, "ident": "INST2", "status": "running",
                "gpu_model": "RTX 5090", "gpu_num": 1,
            }]
            try:
                args = self.parser_args([
                    "rent", "148", "--namespace", "ns", "-y", "--wait",
                    "-t", "0", "--json",
                ])
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rent.cmd_rent(args)
                out = json.loads(buf.getvalue())
                self.assertEqual(out["status"], "paid")
                self.assertTrue(out["waited"])
                self.assertFalse(out["wait_timed_out"])
                self.assertEqual(out["instance"]["ident"], "INST2")
            finally:
                rent.list_instances = original_wait

            pay.calls.clear()
            args = self.parser_args([
                "rent", "images", "148", "--namespace", "ns", "--json",
            ])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rent.cmd_rent(args)
            self.assertEqual([item["id"] for item in json.loads(buf.getvalue())],
                             [206, 209])
        finally:
            rent.build_client = original_build
            rent.pay_client_for = original_pay


class OrgFakeClient:
    base = "https://moark.com/api/base"

    def __init__(self):
        self.calls = []
        self.namespaces = [
            {"path": "exampleuser", "name": "example-user", "account_type": 1},
            {"path": "exampleorg", "name": "exampleorg", "status": "enable",
             "account_type": 2},
        ]
        self.teams = [
            {"id": 11, "name": "data team", "leader": {"user_id": 100001,
             "username": "exampleuser"}, "member_count": 2,
             "available_model_count": 3, "model_limit_mode": "organization"},
        ]
        self.members = [
            {"user_id": 100001, "username": "exampleuser", "nickname": "example-user",
             "role": "owner", "status": "enable"},
            {"user_id": 700001, "username": "alice", "nickname": "Alice",
             "role": "member", "status": "enable",
             "quota": {"remaining_quota": 1.5, "total_quota": 10}},
        ]

    def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if path == "/namespaces":
            return self.namespaces
        if path.endswith("/org/teams"):
            if method == "POST":
                return {"id": 12, "name": kwargs.get("body", {}).get("name")}
            return {"total": len(self.teams), "items": self.teams}
        if "/org/teams/" in path:
            if "/model-config" in path:
                return {"model_limit_mode": "custom", "service_ids": [1, 2]}
            return {}
        if "/org/members/list" in path:
            return {"total": len(self.members), "items": self.members}
        if "/org/members/statistics" in path:
            return {"disabled_count": 1}
        if "/org/members/" in path:
            return self.members[0]
        if path.endswith("/org/quota"):
            return {"member_quota_enabled": False,
                    "member_quota_apply_enabled": True,
                    "member_monthly_quota": 5}
        if path.endswith("/organizations"):
            if method == "PUT":
                return kwargs.get("body", {})
            return {"id": 200001, "name": "exampleorg", "path": "exampleorg"}
        if path.endswith("/org/model-config/services"):
            return [{"service_id": 1, "name": "Embedding", "ident": "emb",
                     "operations": [1, 2]}]
        if path.endswith("/members/invite/link"):
            return {"invite": "abc-token"}
        if path.endswith("/invite/apply/list"):
            return {"total": 0, "items": []}
        return {}


class TestTeems(unittest.TestCase):
    def test_normalizers(self):
        self.assertEqual(teams_data.normalize_role("Admin"), "admin")
        with self.assertRaises(api.MoarkError):
            teams_data.normalize_role("root")
        self.assertIsNone(teams_data.normalize_member_filter_status(None))
        self.assertIsNone(teams_data.normalize_member_filter_status("all"))
        self.assertEqual(
            teams_data.normalize_member_filter_status("disabled"), "disable"
        )
        self.assertEqual(teams_data.normalize_invite_role(None), "member")
        self.assertEqual(teams_data.normalize_scene("dissolve"),
                         "DISSOLVE_ORG")
        with self.assertRaises(api.MoarkError):
            teams_data.normalize_scene("nope")
        self.assertIsNone(teams_data.normalize_apply_status("all"))
        self.assertEqual(teams_data.normalize_apply_status("pending"), "PENDING")
        self.assertEqual(teams_data.normalize_apply_status("approoved"),
                         "APPROVED")
        self.assertEqual(teams_data.normalize_apply_status("rejected"),
                         "REJECTED")

    def test_build_queries(self):
        class Args:
            page = 2
            perpage = 10
            keyword = "data"
            role = "admin"
            status = "enable"

        query = teams_data.build_teams_query(Args())
        self.assertEqual(query, {"page": 2, "size": 10, "keyword": "data"})
        query = teams_data.build_members_query(Args(), team_id=11)
        self.assertEqual(query["role"], "admin")
        self.assertEqual(query["status"], "enable")
        self.assertEqual(query["team_id"], 11)

        class BadPage:
            page = 0
            perpage = 20
            keyword = None

        with self.assertRaises(api.MoarkError):
            teams_data.build_teams_query(BadPage())

    def test_build_payloads(self):
        body = teams_data.build_team_body("data team", leader_id=100001,
                                          member_ids=[700001, 700001])
        self.assertEqual(body, {
            "name": "data team",
            "leader_user_id": 100001,
            "members": [{"user_id": 700001}],
        })
        self.assertEqual(
            teams_data.build_team_quota_body("organization"),
            {"member_monthly_quota": -1},
        )
        self.assertEqual(
            teams_data.build_team_quota_body("120"),
            {"member_monthly_quota": 120},
        )
        self.assertEqual(
            teams_data.build_member_quota_body([1, 2], "organization"),
            {"user_ids": [1, 2], "base_quota_source": "organization"},
        )
        with self.assertRaises(api.MoarkError):
            teams_data.build_member_quota_body([1], "personal")
        body = teams_data.build_member_quota_body(
            [1], "personal", personal_quota="50"
        )
        self.assertEqual(body["personal_base_quota"], 50)
        self.assertEqual(
            teams_data.build_org_model_body("all"), {"model_limit_mode": "all"}
        )
        with self.assertRaises(api.MoarkError):
            teams_data.build_org_model_body("custom", None)
        self.assertEqual(
            teams_data.build_org_model_body("custom", "1,2"),
            {"model_limit_mode": "custom", "service_ids": [1, 2]},
        )
        self.assertEqual(
            teams_data.build_team_model_body("organization"),
            {"model_limit_mode": "organization"},
        )
        self.assertEqual(
            teams_data.build_member_default_body("custom", "3", "20"),
            {"member_model_limit_mode": "custom", "service_ids": [3],
             "member_monthly_quota": 20},
        )
        with self.assertRaises(api.MoarkError):
            teams_data.build_team_quota_body("-5")

    def test_build_org_bodies_preserve_current(self):
        current = {"name": "exampleorg", "details": "d", "homepage": "h"}
        body = teams_data.build_org_info_body(current, homepage="https://x")
        self.assertEqual(body, {"name": "exampleorg", "details": "d",
                                "homepage": "https://x"})
        quota = {"member_quota_enabled": True,
                 "member_quota_apply_enabled": False,
                 "member_monthly_quota": 9}
        body = teams_data.build_org_quota_body(quota, enabled=False)
        self.assertEqual(body, {"member_quota_enabled": False,
                                "member_quota_apply_enabled": False,
                                "member_monthly_quota": 9})
        body = teams_data.build_org_quota_body(quota, monthly_quota="12")
        self.assertEqual(body["member_monthly_quota"], 12)
        with self.assertRaises(api.MoarkError):
            teams_data.build_org_quota_body(quota, monthly_quota="-2")

    def test_resolve_org_namespace(self):
        client = OrgFakeClient()
        client.__init__()

        class Args:
            namespace = "exampleorg"

        self.assertEqual(
            orgapi.resolve_org_namespace(client, Args(), {}), "exampleorg"
        )

        class Personal:
            namespace = "exampleuser"

        with self.assertRaises(api.MoarkError):
            orgapi.resolve_org_namespace(client, Personal(), {})

        class Auto:
            namespace = None

        self.assertEqual(
            orgapi.resolve_org_namespace(client, Auto(), {"namespace": "x"}),
            "exampleorg",
        )
        self.assertEqual(
            orgapi.resolve_org_namespace(
                client, Auto(), {"org_namespace": "exampleorg"}
            ),
            "exampleorg",
        )
        client.namespaces = [client.namespaces[0]]
        with self.assertRaises(api.MoarkError):
            orgapi.resolve_org_namespace(client, Auto(), {})

    def test_resolve_member_and_team(self):
        client = OrgFakeClient()
        client.__init__()
        member = orgapi.resolve_member(client, "exampleorg", "alice")
        self.assertEqual(member["user_id"], 700001)
        member = orgapi.resolve_member(client, "exampleorg", "700001")
        self.assertEqual(member["username"], "alice")
        with self.assertRaises(api.MoarkError):
            orgapi.resolve_member(client, "exampleorg", "nobody")
        team = orgapi.resolve_team(client, "exampleorg", "11")
        self.assertEqual(team["name"], "data team")
        team = orgapi.resolve_team(client, "exampleorg", "data")
        self.assertEqual(team["id"], 11)
        with self.assertRaises(api.MoarkError):
            orgapi.resolve_team(client, "exampleorg", "nope")

    def test_http_paths_and_payloads(self):
        client = OrgFakeClient()
        client.__init__()
        teams_http.put_team_member(client, "exampleorg", 11, 700001)
        teams_http.delete_team_member(client, "exampleorg", 11, 700001)
        teams_http.put_team_leader(client, "exampleorg", 11, 700001)
        teams_http.put_member_role(client, "exampleorg", 700001, "admin")
        teams_http.put_member_status(client, "exampleorg", 700001, "disable")
        teams_http.put_member_remark(client, "exampleorg", 700001, "boss")
        teams_http.put_team_quota(client, "exampleorg", 11,
                                  {"member_monthly_quota": -1})
        teams_http.put_member_quota(
            client, "exampleorg",
            {"user_ids": [700001], "base_quota_source": "organization"},
        )
        methods = [(c[0], c[1]) for c in client.calls]
        self.assertIn(("PUT", "/exampleorg/org/teams/11/members/700001"),
                      methods)
        self.assertIn(("DELETE", "/exampleorg/org/teams/11/members/700001"),
                      methods)
        self.assertIn(("PUT", "/exampleorg/org/teams/11/leader/700001"),
                      methods)
        self.assertIn(("PUT", "/exampleorg/org/members/700001"), methods)
        self.assertEqual(client.calls[0][2], {})
        status_call = [c for c in client.calls
                       if c[1] == "/exampleorg/org/members/status/700001"][0]
        self.assertEqual(status_call[2]["query"], {"status": "disable"})
        remark_call = [c for c in client.calls
                       if c[1] == "/exampleorg/org/members/700001/remark-name"][0]
        self.assertEqual(remark_call[2]["body"], {"remark_name": "boss"})
        quota_call = [c for c in client.calls
                      if c[1] == "/exampleorg/org/teams/11/quota"][0]
        self.assertEqual(quota_call[2]["body"], {"member_monthly_quota": -1})

    def test_render_tables_and_pairs(self):
        client = OrgFakeClient()
        client.__init__()
        buf = io.StringIO()
        with redirect_stdout(buf):
            teams_render.render_namespaces(client.namespaces)
            teams_render.render_teams(client.teams)
            teams_render.render_members(client.members)
            teams_render.render_org_quota({
                "member_quota_enabled": True,
                "member_quota_apply_enabled": False,
                "member_monthly_quota": 5,
            })
            teams_render.render_model_services([
                {"service_id": 1, "name": "Embedding", "ident": "emb",
                 "operations": [1, 2]},
            ])
        text = buf.getvalue()
        self.assertIn("organization", text)
        self.assertIn("data team", text)
        self.assertIn("100001", text)
        self.assertIn("alice", text)
        self.assertIn("QUOTA LEFT/TOTAL", text)
        self.assertIn("Embedding", text)

    def test_members_action_json_and_stats(self):
        client = OrgFakeClient()
        client.__init__()

        class Args:
            page = 1
            perpage = 20
            keyword = None
            role = None
            status = None
            team = None

        buf = io.StringIO()
        with redirect_stdout(buf):
            team_members.run_members_action(
                "members", Args(), client, "exampleorg", [], True
            )
        text = buf.getvalue()
        self.assertIn("\"total\": 2", text)
        self.assertIn("alice", text)

        buf = io.StringIO()
        with redirect_stdout(buf):
            team_members.run_members_action(
                "members", Args(), client, "exampleorg", [], False
            )
        text = buf.getvalue()
        self.assertIn("disabled: 1", text)
        self.assertIn("QUOTA LEFT/TOTAL", text)

    def test_json_out_cmd_teems_with_monkeypatch(self):
        client = OrgFakeClient()
        client.__init__()
        original = teams.build_client
        teams.build_client = lambda args: (client, {"namespace": "exampleorg"},
                                           "fake")
        try:
            class Args:
                teems_cmd = "orgs"
                namespace = None
                json = True
                page = 1
                perpage = 20
                keyword = None
                teem_ref = []

            buf = io.StringIO()
            with redirect_stdout(buf):
                teams.cmd_teems(Args())
            text = buf.getvalue()
            self.assertIn("exampleorg", text)
            self.assertIn("account_type", text)

            class ListArgs(Args):
                teems_cmd = "list"

            buf = io.StringIO()
            with redirect_stdout(buf):
                teams.cmd_teems(ListArgs())
            text = buf.getvalue()
            self.assertIn("data team", text)
        finally:
            teams.build_client = original


class HubFakeClient:
    def __init__(self):
        self.calls = []
        self.model = {
            "id": 1, "user_id": 100001, "namespace_id": 300001,
            "namespace": "ns", "name": "m1", "title": "m1 title",
            "model_type": "base", "visibility": 1, "downloads": 2, "likes": 3,
            "created_at": 1797754120000, "updated_at": 1797754120000,
            "organization_id": 0, "readme_updated_at": 1797754120000,
            "parent_id": 0, "level": "normal", "score": 1.5,
            "inference_switch": "AUTO",
        }
        self.dataset = {
            "id": 2, "user_id": 100001, "namespace_id": 300001,
            "namespace": "ns", "name": "ds1", "title": "ds1 title",
            "visibility": 0, "downloads": 0, "likes": 0, "view_type": 0,
            "organization_id": 0, "parent_id": 0, "level": "normal",
            "score": 0.0, "created_at": 1797754120000,
            "updated_at": 1797754120000, "readme_updated_at": 1797754120000,
        }
        self.workflow = {
            "id": 3420, "ident": "WF1", "name": "wf one",
            "description": "demo", "created_by": 100001,
        }
        self.task = {
            "id": 3507, "name": "t1", "type": "image_generate",
            "status": "PREPARING", "step": 0, "total_step": 0,
        }

    def request(self, method, path, query=None, body=None, raw=False):
        self.calls.append((method, path, query, body))
        if path == "/models":
            item = dict(self.model)
            item["namespace"] = "pub"
            return {"total": 1, "models": [item]}
        if path == "/datasets":
            item = dict(self.dataset)
            item["namespace"] = "pub"
            return {"total": 1, "datasets": [item]}
        if path == "/ns/models":
            if method == "PATCH":
                return body
            return {"total": 1, "items": [self.model]}
        if path == "/ns/datasets":
            if method == "PATCH":
                return body
            return {"total": 1, "items": [self.dataset]}
        if path == "/ns/model/m1":
            return dict(self.model)
        if path == "/ns/model/m1/tags":
            if method == "POST":
                return True
            return []
        if path == "/ns/dataset/ds1":
            return dict(self.dataset)
        if path == "/ns/dataset/ds1/tags":
            if method == "POST":
                return True
            return [{"id": 46, "slug": "en", "name": "English",
                     "categories": [{"name": "语言"}]}]
        if path == "/ns/training":
            if method == "POST":
                return {"id": 3508, "name": body.get("name")}
            return {"total": 1, "items": [self.task]}
        if path == "/ns/training/3507":
            if method == "DELETE":
                return True
            if method == "POST":
                return True
            return dict(self.task)
        if path == "/ns/training/3507/token":
            return {"ak": "a", "sk": "s", "endpoint": "https://su.bcebos.com"}
        if path == "/ns/training/3507/image":
            return {"total": 0, "items": []}
        if path == "/ns/training/3507/checkpoint":
            return {"total": 0, "items": []}
        if path == "/ns/workflows":
            if method == "POST":
                return {"id": 3421, "ident": "WF2",
                        "name": body.get("name"), "current_version_id": 0}
            return {"total": 1, "items": [self.workflow]}
        if path == "/ns/workflows/WF1":
            if method == "PUT":
                return body
            if method == "DELETE":
                return True
            return {}
        if path == "/ns/workflows/WF1/draft":
            if method == "POST":
                return True
            return {
                "ident": "WF1", "name": "wf one", "current_version_id": 0,
                "definition": {
                    "nodes": [{"id": 0, "type": "start"},
                              {"id": 2, "type": "model", "name": "n",
                               "operation_id": 1, "model": {"name": "ns/m1"}}],
                    "edges": [{"source": 0, "target": 2}],
                },
            }
        if path == "/ns/workflows/WF1/publish":
            if method == "POST":
                return True
            return {"id": 3420, "ident": "WF1", "name": "wf one",
                    "current_version_id": 1, "definition": "{}"}
        if path == "/ns/workflows/WF1/historys":
            return {"total": 0, "items": []}
        if path == "/ns/workflows/WF1/logs":
            return {"total": 0, "items": []}
        if path == "/workflows/demo":
            return [{"name": "demo one",
                     "definition": {"nodes": [{"id": 0}], "edges": []}}]
        if path == "/workflows/param-templates":
            return [{"id": 2, "operation_id": 0, "path": "v1",
                     "model": "", "content_type": "application/json"}]
        return {}


class TestModelHub(unittest.TestCase):
    def test_helpers_and_queries(self):
        self.assertEqual(hub.split_ref("ns/name"), ("ns", "name"))
        self.assertEqual(hub.split_ref("name"), (None, "name"))
        self.assertEqual(hub.visibility_int("public"), 1)
        self.assertEqual(hub.visibility_int("private"), 0)
        self.assertEqual(hub.visibility_text(1), "public")
        self.assertEqual(hub.visibility_name(None), "private")
        with self.assertRaises(api.MoarkError):
            hub.visibility_int("nope")
        self.assertIsNone(hub.parse_model_type("all"))
        self.assertEqual(hub.parse_model_type("LoRa"), "lora")
        with self.assertRaises(api.MoarkError):
            hub.parse_model_type("nope")
        query = hub.build_list_query(2, 5, "downloads", {"keywords": "cat"})
        self.assertEqual(query, {"page": 2, "size": 5, "sort_field": "downloads",
                                 "keywords": "cat"})
        with self.assertRaises(api.MoarkError):
            hub.build_list_query(1, 20, "nope")
        self.assertEqual(hub.list_items({"total": 9, "items": [1]}),
                         ([1], 9))
        self.assertEqual(hub.list_items({"total": 2, "models": [1, 2]}, "models"),
                         ([1, 2], 2))
        self.assertEqual(hub.ms_to_iso(1797754120000), "2026-12-20T08:08:40Z")
        self.assertEqual(hub.parse_json_text('{"a": 1}'), {"a": 1})
        with self.assertRaises(api.MoarkError):
            hub.parse_json_text("{bad")

    def test_model_payloads(self):
        body = model_hub.build_model_create_body(
            "proj", title="My Model", model_type="lora",
            base_model="ns/SomeBase",
        )
        self.assertEqual(body, {
            "project": "proj", "title": "My Model",
            "license": "apache-2.0", "visible": "public",
            "model_type": "lora", "parent_model_path": "hf-models/SomeBase",
        })
        with self.assertRaises(api.MoarkError):
            model_hub.build_model_create_body("proj", model_type="lora")
        record = {"id": 1, "user_id": 2, "namespace_id": 3, "name": "m",
                  "visibility": 0, "created_at": 1797754120000}
        patch = model_hub.build_model_patch(record, {"visibility": 1})
        self.assertEqual(patch["id"], 1)
        self.assertEqual(patch["visibility"], 1)
        self.assertEqual(patch["level"], "normal")
        with self.assertRaises(api.MoarkError):
            model_hub.build_model_patch({"name": "x"})

    def test_dataset_payloads(self):
        record = datatsets.build_dataset_create_record(
            "ds", 100001, 300001, title="Ti", visibility="public"
        )
        self.assertEqual(record["name"], "ds")
        self.assertEqual(record["title"], "Ti")
        self.assertEqual(record["visibility"], 1)
        patch = datatsets.build_dataset_patch(
            {"id": 2, "name": "ds", "visibility": 1}, {"title": "new"}
        )
        self.assertEqual(patch["id"], 2)
        self.assertEqual(patch["title"], "new")
        self.assertEqual(patch["visibility"], 1)

    def test_model_commands_with_fake_client(self):
        client = HubFakeClient()
        client.__init__()
        original = model_hub.build_client
        model_hub.build_client = lambda args: (client, {}, "fake")
        try:
            args = self.parser_args(
                ["models", "market", "deep", "--type", "lora",
                 "--sort-field", "hot", "--size", "2", "--namespace", "ns"]
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                model_hub.cmd_models(args)
            self.assertEqual(client.calls[-1][1], "/models")
            self.assertEqual(client.calls[-1][2]["keywords"], "deep")
            self.assertEqual(client.calls[-1][2]["type"], "lora")
            self.assertEqual(client.calls[-1][2]["sort_field"], "hot")
            self.assertIn("pub/m1", buf.getvalue())

            args = self.parser_args(["models", "show", "m1",
                                     "--namespace", "ns"])
            model_hub.cmd_models(args)
            self.assertEqual(client.calls[-1][1], "/ns/model/m1")

            args = self.parser_args(["models", "tags", "ns/m1", "set",
                                     "46", "117", "--namespace", "ns"])
            model_hub.cmd_models(args)
            self.assertEqual(client.calls[-1][1], "/ns/model/m1/tags")
            self.assertEqual(client.calls[-1][2], None)
            self.assertEqual(client.calls[-1][3], [46, 117])

            args = self.parser_args(["models", "update", "m1",
                                     "--visible", "private",
                                     "--namespace", "ns"])
            model_hub.cmd_models(args)
            patch_call = client.calls[-1]
            self.assertEqual(patch_call[0], "PATCH")
            self.assertEqual(patch_call[1], "/ns/models")
            self.assertEqual(patch_call[3]["id"], 1)

            args = self.parser_args(["models", "delete", "m1", "-y",
                                     "--namespace", "ns"])
            model_hub.cmd_models(args)
            delete_call = client.calls[-1]
            self.assertEqual(delete_call[0], "DELETE")
            self.assertEqual(delete_call[1], "/ns/models")
            self.assertEqual(delete_call[2], {"id": 1})
        finally:
            model_hub.build_client = original

    def test_dataset_commands_with_fake_client(self):
        client = HubFakeClient()
        client.__init__()
        original = datatsets.build_client
        datatsets.build_client = lambda args: (client, {}, "fake")
        try:
            args = self.parser_args(
                ["datasets", "list", "--namespace", "ns", "--json"]
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                datatsets.cmd_datasets(args)
            self.assertEqual(client.calls[-1][1], "/ns/datasets")

            args = self.parser_args(["datasets", "show", "ds1",
                                     "--namespace", "ns"])
            datatsets.cmd_datasets(args)
            self.assertEqual(client.calls[-1][1], "/ns/dataset/ds1")

            args = self.parser_args(["datasets", "tags", "ns/ds1",
                                     "--namespace", "ns"])
            datatsets.cmd_datasets(args)
            self.assertEqual(client.calls[-1][1], "/ns/dataset/ds1/tags")

            args = self.parser_args(["datasets", "update", "ds1",
                                     "--title", "new", "--namespace", "ns"])
            datatsets.cmd_datasets(args)
            patch_call = client.calls[-1]
            self.assertEqual(patch_call[0], "PATCH")
            self.assertEqual(patch_call[1], "/ns/datasets")
            self.assertEqual(patch_call[3]["title"], "new")
            self.assertEqual(patch_call[3]["id"], 2)

            args = self.parser_args(["datasets", "delete", "ds1", "-y",
                                     "--namespace", "ns"])
            datatsets.cmd_datasets(args)
            delete_call = client.calls[-1]
            self.assertEqual(delete_call[0], "DELETE")
            self.assertEqual(delete_call[1], "/ns/datasets")
            self.assertEqual(delete_call[2], {"id": 2})
        finally:
            datatsets.build_client = original

    def parser_args(self, argv):
        import moark
        return moark.build_parser().parse_args(argv)


class TestTraining(unittest.TestCase):
    def test_status_and_type_parsing(self):
        self.assertEqual(training.parse_training_status("paused"), "PAUSED")
        with self.assertRaises(api.MoarkError):
            training.parse_training_status("nope")
        self.assertEqual(training.parse_training_type("sdxl_lora"), "sdxl_lora")
        with self.assertRaises(api.MoarkError):
            training.parse_training_type("nope")
        self.assertEqual(training.parse_task_ref("3507"), 3507)
        self.assertEqual(training.parse_task_ref("name"), "name")
        self.assertEqual(training.lora_parent_path("hf-models/SDXL"),
                         "hf-models/SDXL")

    def test_payloads(self):
        body = training.build_training_create_body("task")
        self.assertEqual(body, {"name": "task", "type": "image_generate",
                                "compute_id": ""})
        body = training.build_training_update_body(
            base_model="hf-models/SDXL", training_type="sdxl_lora",
            instance_prompt="a cat", step=1,
        )
        self.assertEqual(body["base_model_path"], "hf-models/SDXL")
        self.assertEqual(body["type"], "image_generate")
        params = hub.parse_json_text(body["params"])
        self.assertEqual(params["step"], 1)
        self.assertEqual(params["category"], "image_generate")
        self.assertEqual(params["training_type"], "sdxl_lora")
        self.assertEqual(params["base_model_path"], "hf-models/SDXL")
        self.assertEqual(params["instance_prompt"], "a cat")
        with self.assertRaises(api.MoarkError):
            training.build_training_update_body(training_type="nope")
        cp = training.build_checkpoint_body(
            "proj", title="Ti", base_model="hf-models/SDXL", with_model=True
        )
        self.assertEqual(cp["model_type"], "lora")
        self.assertEqual(cp["parent_model_path"], "hf-models/SDXL")
        with self.assertRaises(api.MoarkError):
            training.build_checkpoint_body("proj", with_model=True)

    def test_training_commands_with_fake_client(self):
        client = HubFakeClient()
        client.__init__()
        original = training.build_client
        training.build_client = lambda args: (client, {}, "fake")
        try:
            args = self.parser_args(
                ["training", "list", "--namespace", "ns", "--json"]
            )
            with redirect_stdout(io.StringIO()):
                training.cmd_training(args)
            self.assertEqual(client.calls[-1][1], "/ns/training")

            args = self.parser_args(
                ["training", "show", "3507", "--namespace", "ns"]
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                training.cmd_training(args)
            self.assertEqual(client.calls[-1][1], "/ns/training/3507")
            self.assertIn("PREPARING", buf.getvalue())

            args = self.parser_args(
                ["training", "update", "3507", "--base-model",
                 "hf-models/SDXL", "--training-type", "sdxl_lora",
                 "--instance-prompt", "a cat", "--namespace", "ns"]
            )
            with redirect_stdout(io.StringIO()):
                training.cmd_training(args)
            call = client.calls[-1]
            self.assertEqual(call[0], "POST")
            self.assertEqual(call[1], "/ns/training/3507")
            self.assertEqual(call[3]["base_model_path"], "hf-models/SDXL")

            args = self.parser_args(
                ["training", "set-status", "3507", "paused",
                 "--namespace", "ns"]
            )
            with redirect_stdout(io.StringIO()):
                training.cmd_training(args)
            call = client.calls[-1]
            self.assertEqual(call[1], "/ns/training/3507/update-status")
            self.assertEqual(call[3], {"status": "PAUSED"})

            args = self.parser_args(
                ["training", "token", "3507", "--namespace", "ns"]
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                training.cmd_training(args)
            self.assertIn("su.bcebos.com", buf.getvalue())

            args = self.parser_args(
                ["training", "images", "3507", "--namespace", "ns"]
            )
            with redirect_stdout(io.StringIO()):
                training.cmd_training(args)
            self.assertEqual(client.calls[-1][1], "/ns/training/3507/image")

            args = self.parser_args(
                ["training", "save-checkpoint-model", "3507", "cp1", "proj",
                 "--base-model", "hf-models/SDXL", "--namespace", "ns"]
            )
            with redirect_stdout(io.StringIO()):
                training.cmd_training(args)
            call = client.calls[-1]
            self.assertEqual(
                call[1], "/ns/training/3507/checkpoint/cp1/save-with-model"
            )
            self.assertEqual(call[3]["model_type"], "lora")

            args = self.parser_args(
                ["training", "delete", "3507", "-y", "--namespace", "ns"]
            )
            with redirect_stdout(io.StringIO()):
                training.cmd_training(args)
            call = client.calls[-1]
            self.assertEqual(call[0], "DELETE")
            self.assertEqual(call[1], "/ns/training/3507")
        finally:
            training.build_client = original

    def parser_args(self, argv):
        import moark
        return moark.build_parser().parse_args(argv)


OPENAPI_INSTANCE = {
    "id": "EXAMPLEINST0000001",
    "gpu_model": "RTX 5090",
    "gpu_num": 2,
    "billing_type": "pay_as_you_go",
    "system_disk_rate": 0.0,
    "data_disk_rate": 0.0,
    "ssh_props": {
        "vm_id": "vm-example00000001",
        "ssh_host": "192.0.2.10",
        "ssh_port": 32222,
        "ssh_user": "root+vm-example00000001",
        "jupyter_host": "192.0.2.10",
        "jupyter_port": 38080,
        "jupyter_token": "",
    },
    "created_at": 1797697901000,
    "updated_at": 1797748370000,
    "status": "stopped",
}


class OpenAPIFakeClient:
    def __init__(self):
        self.cookie = ""
        self.token = "tok-1234567890"
        self.access_base = "https://api.moark.com/v1"
        self.calls = []

    def request(self, method, path, **kwargs):
        raise AssertionError("session request used in access-only mode: " + path)

    def openapi_request(self, method, path, query=None, body=None, raw=False):
        self.calls.append((method, path, query, body))
        if path == "/compute/instances":
            return [dict(OPENAPI_INSTANCE)]
        if path == "/compute/instances/jupyter-token":
            return [{"id": "EXAMPLEINST0000001", "success": True,
                     "jupyter_token": "jl-tok"}]
        return {"success": True}


class TestAccessToken(unittest.TestCase):
    def test_resolve_access_token_precedence(self):
        from unittest import mock

        class Args:
            access_token = "explicit-tok"

        cfg = {"access_token": "cfg-tok"}
        with mock.patch.dict(os.environ, {"MOARK_TOKEN": "env-tok"}):
            self.assertEqual(api.resolve_access_token(Args(), cfg),
                             ("explicit-tok", "--access-token"))

        class EmptyArgs:
            access_token = None

        with mock.patch.dict(os.environ, {"MOARK_TOKEN": "env-tok"}):
            self.assertEqual(api.resolve_access_token(EmptyArgs(), cfg),
                             ("env-tok", "environment"))
        with mock.patch.dict(os.environ,
                             {"MOARK_TOKEN": "", "MOARK_ACCESS_TOKEN": ""}):
            self.assertEqual(api.resolve_access_token(EmptyArgs(), cfg),
                             ("cfg-tok", "config"))
            self.assertEqual(api.resolve_access_token(EmptyArgs(), {}),
                             ("", ""))

    def test_build_client_with_access_token_only(self):
        from unittest import mock
        import moark

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            api.save_config({"access_token": "tok-abc"}, path)
            args = moark.build_parser().parse_args(
                ["ls", "--config", path]
            )
            with mock.patch.dict(os.environ, {
                "MOARK_TOKEN": "", "MOARK_ACCESS_TOKEN": "",
                "MOARK_COOKIE": "", "MOARK_SESSION_TOKEN": "",
            }):
                client, cfg, source = api.build_client(args)
        self.assertEqual(client.token, "tok-abc")
        self.assertEqual(client.cookie, "")
        self.assertIn("access-token:config", source)

    def test_list_instances_via_openapi_normalizes_ident(self):
        client = OpenAPIFakeClient()
        client.__init__()
        items = api.list_instances(client, "")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["ident"], "EXAMPLEINST0000001")
        self.assertEqual(client.calls[0][0:2],
                         ("GET", "/compute/instances"))
        found = api.pick_instance(client, "", "EXA")
        self.assertEqual(found["id"], "EXAMPLEINST0000001")
        with self.assertRaises(api.MoarkError):
            api.list_instances(client, "", creator=7)

    def test_action_maps_to_openapi(self):
        client = OpenAPIFakeClient()
        client.__init__()
        with redirect_stdout(io.StringIO()):
            api.action(client, "", OPENAPI_INSTANCE, "start-without-gpu")
        call = client.calls[-1]
        self.assertEqual(call[0:2], ("POST", "/compute/instances/start"))
        self.assertEqual(call[2], {"ids": "EXAMPLEINST0000001",
                                   "with_gpu": "false"})
        with redirect_stdout(io.StringIO()):
            api.action(client, "", OPENAPI_INSTANCE, "start-with-gpu")
        self.assertEqual(client.calls[-1][2],
                         {"ids": "EXAMPLEINST0000001", "with_gpu": "true"})
        with redirect_stdout(io.StringIO()):
            api.action(client, "", OPENAPI_INSTANCE, "shutdown")
        self.assertEqual(client.calls[-1][0:2],
                         ("POST", "/compute/instances/shutdown"))
        self.assertEqual(client.calls[-1][2],
                         {"ids": "EXAMPLEINST0000001"})

    def test_jupyter_token_uses_openapi_fallback(self):
        client = OpenAPIFakeClient()
        client.__init__()
        self.assertEqual(
            api.jupyter_token(client, "", OPENAPI_INSTANCE), "jl-tok"
        )

    def test_prepare_jlab_works_with_access_token_only(self):
        import moark

        running = dict(OPENAPI_INSTANCE, status="running")
        client = OpenAPIFakeClient()
        client.__init__()
        client.openapi_request = lambda method, path, query=None, body=None, raw=False: (
            [running] if path == "/compute/instances"
            else [{"id": running["id"], "success": True,
                   "jupyter_token": "jl-tok"}]
        )
        with tempfile.TemporaryDirectory() as tmp:
            config_path = os.path.join(tmp, "missing-config.json")
            args = moark.build_parser().parse_args(
                ["jlab", "EXA", "doctor", "--config", config_path]
            )
            import jlab
            old_base, old_token = jlab.BASE, jlab.TOKEN
            try:
                inst, base, token = api.prepare_jlab(args, client, "EXA")
            finally:
                jlab.BASE, jlab.TOKEN = old_base, old_token
        self.assertEqual(inst["ident"], "EXAMPLEINST0000001")
        self.assertEqual(base, "http://192.0.2.10:38080/vm-example00000001")
        self.assertEqual(token, "jl-tok")

    def test_session_request_without_cookie_explains_token_limit(self):
        client = api.Client("", token="tok")
        try:
            client.request("GET", "/market/ns/instances")
            self.fail("expected MoarkError")
        except api.MoarkError as exc:
            text = str(exc)
            self.assertIn("session cookie", text)
            self.assertIn("OpenAPI", text)

    def test_cmd_auth_set_and_clear_access_token(self):
        import moark

        class AuthFake:
            def __init__(self, cookie, base=None, timeout=30, retries=2,
                         namespace=None, token=None, access_base=None):
                self.cookie = cookie
                self.token = token
                self.access_base = access_base
                self.calls = []

            def openapi_request(self, method, path, query=None, body=None,
                                raw=False):
                self.calls.append((method, path))
                return [1, 2]

        original = cmds.Client
        cmds.Client = AuthFake
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "config.json")
                api.save_config({"cookie": "name=secret"}, path)
                args = moark.build_parser().parse_args(
                    ["auth", "set", "--access-token", "tok-xyz",
                     "--config", path]
                )
                buf = io.StringIO()
                with redirect_stdout(buf):
                    cmds.cmd_auth(args)
                self.assertIn("openapi", buf.getvalue())
                saved = api.load_config(path)
                self.assertEqual(saved["access_token"], "tok-xyz")
                self.assertEqual(saved["cookie"], "name=secret")

                args = moark.build_parser().parse_args(
                    ["auth", "clear", "--openapi", "--config", path]
                )
                with redirect_stdout(io.StringIO()):
                    cmds.cmd_auth(args)
                saved = api.load_config(path)
                self.assertNotIn("access_token", saved)
                self.assertEqual(saved["cookie"], "name=secret")
        finally:
            cmds.Client = original


class TestWorkflows(unittest.TestCase):
    def test_payloads(self):
        body = workflows.build_workflow_create_body(
            "wf", "desc"
        )
        self.assertEqual(body, {"name": "wf", "description": "desc"})
        with self.assertRaises(api.MoarkError):
            workflows.build_workflow_create_body(None)
        body = workflows.build_workflow_update_body(
            None, "new", current_name="old"
        )
        self.assertEqual(body, {"name": "old", "description": "new"})

        class Args:
            body_json = '{"nodes": [{"id": 0}], "edges": []}'
            body_file = None
            nodes_json = None
            edges_json = None

        self.assertEqual(workflows.build_draft_body(Args()),
                         {"edges": [], "nodes": [{"id": 0}]})

        class Empty:
            body_json = None
            body_file = None
            nodes_json = None
            edges_json = None

        with self.assertRaises(api.MoarkError):
            workflows.build_draft_body(Empty(), ["[1, 2]"])

    def test_workflow_commands_with_fake_client(self):
        client = HubFakeClient()
        client.__init__()
        original = workflows.build_client
        workflows.build_client = lambda args: (client, {}, "fake")
        try:
            args = self.parser_args(
                ["workflows", "list", "--namespace", "ns", "--json"]
            )
            with redirect_stdout(io.StringIO()):
                workflows.cmd_workflows(args)
            self.assertEqual(client.calls[-1][1], "/ns/workflows")

            args = self.parser_args(
                ["workflows", "show", "WF1", "--namespace", "ns"]
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                workflows.cmd_workflows(args)
            self.assertEqual(client.calls[-1][1], "/ns/workflows/WF1/draft")
            self.assertIn("nodes: 2", buf.getvalue())

            args = self.parser_args(
                ["workflows", "update", "WF1", "--description", "new",
                 "--namespace", "ns"]
            )
            with redirect_stdout(io.StringIO()):
                workflows.cmd_workflows(args)
            call = client.calls[-1]
            self.assertEqual(call[0], "PUT")
            self.assertEqual(call[1], "/ns/workflows/WF1")
            self.assertEqual(call[3], {"name": "wf one", "description": "new"})

            args = self.parser_args(
                ["workflows", "save-draft", "WF1", "--body-json",
                 '{"nodes": [{"id": 0}], "edges": []}', "--namespace", "ns"]
            )
            with redirect_stdout(io.StringIO()):
                workflows.cmd_workflows(args)
            call = client.calls[-1]
            self.assertEqual(call[0], "POST")
            self.assertEqual(call[1], "/ns/workflows/WF1/draft")
            self.assertEqual(call[3], {"edges": [], "nodes": [{"id": 0}]})

            args = self.parser_args(
                ["workflows", "publish", "WF1", "--namespace", "ns"]
            )
            with redirect_stdout(io.StringIO()):
                workflows.cmd_workflows(args)
            call = client.calls[-1]
            self.assertEqual(call[0], "POST")
            self.assertEqual(call[1], "/ns/workflows/WF1/publish")

            args = self.parser_args(
                ["workflows", "param-templates", "--path", "v1",
                 "--operation-id", "0"]
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                workflows.cmd_workflows(args)
            self.assertEqual(client.calls[-1][2],
                             {"path": "v1", "operation_id": "0", "model": ""})
            self.assertIn("v1", buf.getvalue())

            args = self.parser_args(
                ["workflows", "delete", "WF1", "-y", "--namespace", "ns"]
            )
            with redirect_stdout(io.StringIO()):
                workflows.cmd_workflows(args)
            call = client.calls[-1]
            self.assertEqual(call[0], "DELETE")
            self.assertEqual(call[1], "/ns/workflows/WF1")
        finally:
            workflows.build_client = original

    def parser_args(self, argv):
        import moark
        return moark.build_parser().parse_args(argv)


class TestParser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import moark

        cls.moark = moark

    def test_alias_and_global_flag_before_subcommand(self):
        args = self.moark.build_parser().parse_args(
            ["--cookie", "tok", "--json", "ls", "--status", "running"]
        )
        self.assertEqual(args.command, "ls")
        self.assertEqual(args.cookie, "tok")
        self.assertTrue(args.json)
        self.assertEqual(args.status, "running")

    def test_global_flag_after_subcommand(self):
        args = self.moark.build_parser().parse_args(
            ["instances", "--namespace", "ns1"]
        )
        self.assertEqual(args.namespace, "ns1")

    def test_jlab_remainder(self):
        args = self.moark.build_parser().parse_args(
            ["jlab", "ABC", "sh", "echo", "hi"]
        )
        self.assertEqual(args.jlab_cmd, "sh")
        self.assertEqual(args.rest, ["echo", "hi"])

    def test_ports_add(self):
        args = self.moark.build_parser().parse_args(
            ["ports", "ABC", "add", "8188", "8189"]
        )
        self.assertEqual(args.ports_cmd, "add")
        self.assertEqual(args.ports, ["8188", "8189"])

    def test_stop_force_flag(self):
        args = self.moark.build_parser().parse_args(["stop", "ABC", "--force"])
        self.assertTrue(args.force)

    def test_shutdown_alias_parser(self):
        args = self.moark.build_parser().parse_args(["shutdown", "ABC"])
        self.assertIs(args.func, cmds.cmd_stop)
        self.assertEqual(args.ident, "ABC")

    def test_ssh_remainder_after_dashdash(self):
        args = self.moark.build_parser().parse_args(
            ["ssh", "ABC", "--", "nvidia-smi", "-L"]
        )
        self.assertEqual(args.remote_cmd, ["nvidia-smi", "-L"])

    def test_passwd_defaults_autogenerate(self):
        args = self.moark.build_parser().parse_args(["passwd", "ABC"])
        self.assertIsNone(args.password)
        self.assertEqual(args.length, 20)
        self.assertFalse(args.no_save)

    def test_tunnel_flags(self):
        args = self.moark.build_parser().parse_args(
            ["tunnel", "ABC", "--port", "8188", "--background", "--forward",
             "9000:127.0.0.1:9000"]
        )
        self.assertEqual(args.port, [8188])
        self.assertTrue(args.background)
        self.assertEqual(args.forward, ["9000:127.0.0.1:9000"])

    def test_gpus_flags(self):
        args = self.moark.build_parser().parse_args(
            ["gpus", "--available", "--machines", "--type", "all", "--model", "5090"]
        )
        self.assertTrue(args.available)
        self.assertTrue(args.machines)
        self.assertEqual(args.type, "all")
        self.assertEqual(args.model, "5090")

    def test_balance_defaults(self):
        args = self.moark.build_parser().parse_args(["balance"])
        self.assertFalse(args.no_coupons)
        self.assertEqual(args.command, "balance")

    def test_models_flags(self):
        args = self.moark.build_parser().parse_args(
            ["models", "--category", "text-generation", "--sort", "price-low",
             "--limit", "5", "--include-unavailable"]
        )
        self.assertEqual(args.category, "text-generation")
        self.assertEqual(args.sort, "price-low")
        self.assertEqual(args.limit, 5)
        self.assertTrue(args.include_unavailable)
        self.assertFalse(args.all)
        self.assertFalse(args.categories)

    def test_ssh_short_forward_alias(self):
        args = self.moark.build_parser().parse_args(
            ["ssh", "ABC", "-L", "8188:127.0.0.1:8188", "--shell"]
        )
        self.assertEqual(args.forward, ["8188:127.0.0.1:8188"])
        self.assertTrue(args.shell)

    def test_tunnels_subcommands(self):
        args = self.moark.build_parser().parse_args(["tunnels", "kill", "ABC"])
        self.assertEqual(args.tunnels_cmd, "kill")
        self.assertEqual(args.target, "ABC")

    def test_tokens_parser(self):
        args = self.moark.build_parser().parse_args([
            "tokens", "create", "my-token", "--type", "app",
            "--charge-types", "package,balance", "--quota-limit", "100",
            "--quota-cycle", "monthly", "--expires", "2027-01-01",
            "--model-whitelist", "22551",
        ])
        self.assertEqual(args.tokens_cmd, "create")
        self.assertEqual(args.token_ref, ["my-token"])
        self.assertEqual(args.type, "app")
        self.assertEqual(args.charge_types, "package,balance")
        self.assertEqual(args.quota_limit, "100")
        self.assertEqual(args.quota_cycle, "monthly")
        self.assertEqual(args.expires, "2027-01-01")
        self.assertEqual(args.model_whitelist, "22551")
        args = self.moark.build_parser().parse_args(
            ["tokens", "delete", "446415", "771433", "-y"]
        )
        self.assertEqual(args.token_ref, ["446415", "771433"])
        self.assertTrue(args.yes)

    def test_usage_parser(self):
        args = self.moark.build_parser().parse_args(
            ["usage", "daily", "--days", "7", "--operation", "480"]
        )
        self.assertEqual(args.usage_cmd, "daily")
        self.assertEqual(args.days, 7)
        self.assertEqual(args.operation, "480")
        args = self.moark.build_parser().parse_args(["usage"])
        self.assertEqual(args.usage_cmd, "summary")
        self.assertEqual(args.days, 30)
        self.assertEqual(args.sort, "cost")

    def test_logs_parser(self):
        args = self.moark.build_parser().parse_args([
            "logs", "--model", "Qwen3-Embedding-8B", "--token", "446415",
            "--status", "failed", "--operation", "480", "--days", "30",
            "--page", "2", "--size", "5",
        ])
        self.assertEqual(args.model, "Qwen3-Embedding-8B")
        self.assertEqual(args.token, ["446415"])
        self.assertEqual(args.status, "failed")
        self.assertEqual(args.operation, ["480"])
        self.assertEqual(args.days, 30)
        self.assertEqual(args.page, 2)
        self.assertEqual(args.size, 5)

    def test_orders_parser(self):
        args = self.moark.build_parser().parse_args(
            ["orders", "show", "20261220003140-OBZD2"]
        )
        self.assertEqual(args.orders_cmd, "show")
        self.assertEqual(args.ident, "20261220003140-OBZD2")
        args = self.moark.build_parser().parse_args(
            ["orders", "--status", "paid", "--service-type", "market",
             "--resource", "30578", "--page", "2", "--size", "5"]
        )
        self.assertEqual(args.orders_cmd, "list")
        self.assertEqual(args.status, "paid")
        self.assertEqual(args.service_type, "market")
        self.assertEqual(args.resource, "30578")
        self.assertEqual(args.page, 2)
        self.assertEqual(args.size, 5)

    def test_teems_parser_defaults_and_orgs(self):
        args = self.moark.build_parser().parse_args(["teems"])
        self.assertEqual(args.teems_cmd, "list")
        self.assertEqual(args.teem_ref, [])
        args = self.moark.build_parser().parse_args(["teems", "orgs"])
        self.assertEqual(args.teems_cmd, "orgs")

    def test_teems_parser_create_and_update(self):
        args = self.moark.build_parser().parse_args([
            "teems", "create", "data team", "--leader", "exampleuser",
            "--members", "100001,abc",
        ])
        self.assertEqual(args.teems_cmd, "create")
        self.assertEqual(args.teem_ref, ["data team"])
        self.assertEqual(args.leader, "exampleuser")
        self.assertEqual(args.members, "100001,abc")
        args = self.moark.build_parser().parse_args([
            "teems", "update", "data", "new name", "--members", "",
        ])
        self.assertEqual(args.teems_cmd, "update")
        self.assertEqual(args.teem_ref, ["data", "new name"])
        self.assertEqual(args.members, "")

    def test_teems_parser_settings_flags(self):
        args = self.moark.build_parser().parse_args([
            "teems", "member-quota", "set", "alice", "bob",
            "--base-quota-source", "personal", "--personal-quota", "10",
        ])
        self.assertEqual(args.teems_cmd, "member-quota")
        self.assertEqual(args.teem_ref, ["set", "alice", "bob"])
        self.assertEqual(args.base_quota_source, "personal")
        self.assertEqual(args.personal_quota, "10")
        args = self.moark.build_parser().parse_args([
            "teems", "model-config", "set", "--model-limit-mode", "custom",
            "--service-ids", "1,2",
        ])
        self.assertEqual(args.model_limit_mode, "custom")
        self.assertEqual(args.service_ids, "1,2")
        args = self.moark.build_parser().parse_args([
            "teems", "quota", "set", "--quota-enabled",
            "--apply-disabled", "--monthly-quota", "100",
        ])
        self.assertTrue(args.quota_enabled)
        self.assertTrue(args.apply_disabled)
        self.assertEqual(args.monthly_quota, "100")
        args = self.moark.build_parser().parse_args([
            "teems", "dissolve", "--code", "abc", "-y",
        ])
        self.assertEqual(args.code, "abc")
        self.assertTrue(args.yes)


    def test_access_token_parser(self):
        args = self.moark.build_parser().parse_args(
            ["instances", "--access-token", "tok-abc", "--access-base",
             "https://example.test/v1"]
        )
        self.assertEqual(args.access_token, "tok-abc")
        self.assertEqual(args.access_base, "https://example.test/v1")
        args = self.moark.build_parser().parse_args(
            ["auth", "set", "--access-token", "tok-def"]
        )
        self.assertEqual(args.auth_cmd, "set")
        self.assertEqual(args.access_token, "tok-def")
        args = self.moark.build_parser().parse_args(
            ["auth", "clear", "--openapi"]
        )
        self.assertTrue(args.openapi)
        args = self.moark.build_parser().parse_args(
            ["auth", "clear", "--all"]
        )
        self.assertTrue(args.all)


if __name__ == "__main__":
    unittest.main()

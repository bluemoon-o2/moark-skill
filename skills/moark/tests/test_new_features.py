"""Offline tests for parity features: terminals, jobs, transfers and CLI."""
import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(__file__)
os.environ.setdefault("JLAB_URL", "http://host:1234/vm-abc")
os.environ.setdefault("JLAB_TOKEN", "t" * 48)
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import jlab  # noqa: E402
import jlab_ops  # noqa: E402
import moark  # noqa: E402
import moark_cmds  # noqa: E402


def parse(argv):
    return moark.build_parser().parse_args(argv)


class TestEnvelope(unittest.TestCase):
    def test_envelope_schema(self):
        data = jlab_ops.envelope("x", {"ok": 1}, started=1.0)
        self.assertEqual(data["schema_version"], "1.0")
        self.assertEqual(data["command"], "x")
        self.assertTrue(data["success"])
        self.assertIsNone(data["error"])
        self.assertEqual(data["data"], {"ok": 1})
        self.assertGreaterEqual(data["elapsed_seconds"], 0)

    def test_error_payload(self):
        payload = jlab_ops.error_payload("bad", "test_error", True)
        self.assertEqual(payload["code"], "test_error")
        self.assertTrue(payload["retryable"])

    def test_emit_envelope_json(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            jlab_ops.emit_envelope("x", {"a": 1})
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["data"], {"a": 1})
        self.assertTrue(parsed["success"])


class TestFlags(unittest.TestCase):
    def test_parse_rest_flags_anywhere(self):
        flags, positions = jlab_ops.parse_rest_flags(
            ["run", "echo", "--json", "hi", "--timeout", "5", "--", "--raw"],
            value_flags=("--timeout",), bool_flags=("--json",),
        )
        self.assertTrue(flags["--json"])
        self.assertEqual(flags["--timeout"], "5")
        self.assertEqual(positions, ["run", "echo", "hi", "--raw"])

    def test_parse_rest_flags_equals(self):
        flags, positions = jlab_ops.parse_rest_flags(
            ["--timeout=9", "echo", "hi"], value_flags=("--timeout",)
        )
        self.assertEqual(flags["--timeout"], "9")
        self.assertEqual(positions, ["echo", "hi"])

    def test_job_name_validation(self):
        self.assertEqual(jlab_ops.validate_job_name("run.1-x"), "run.1-x")
        with self.assertRaises(SystemExit) as caught:
            jlab_ops.validate_job_name("bad/name")
        self.assertEqual(caught.exception.code, 1)

    def test_terminal_name_validation(self):
        self.assertEqual(jlab_ops.validate_terminal_name("dev:1"), "dev:1")
        with self.assertRaises(SystemExit) as caught:
            jlab_ops.validate_terminal_name("bad name")
        self.assertEqual(caught.exception.code, 1)


class TestTerminalLauncher(unittest.TestCase):
    def test_launcher_is_single_physical_command(self):
        script = "printf 'hello\\n'\necho done\n"
        launcher = jlab_ops.build_terminal_launcher(script)
        self.assertTrue(launcher.startswith("bash -c"))
        self.assertTrue(launcher.endswith("\n"))
        encoded = launcher.split("printf %s ", 1)[1].split(" | base64 -d", 1)[0]
        self.assertEqual(base64.b64decode(encoded.strip("'\"")).decode(), script)


class TestJobs(unittest.TestCase):
    def test_job_start_code_has_detached_identity(self):
        captured = {}

        def fake_execute(code, timeout=None, quiet=False):
            captured["code"] = code
            captured["timeout"] = timeout
            return ([("stdout", '{"name":"r1","status":"running","pid":7}\n')], False)

        with unittest.mock.patch.object(jlab, "execute", fake_execute):
            report = jlab_ops.job_start(
                "r1", "python train.py", cwd="/data", timeout=12
            )
        self.assertEqual(report["status"], "running")
        self.assertEqual(captured["timeout"], 12)
        code = captured["code"]
        self.assertIn("MOARK_JOB_ID", code)
        self.assertIn("start_new_session=True", code)
        self.assertIn("os.killpg", code)
        self.assertIn("pid_start_ticks", code)
        self.assertIn("identity_marker", code)
        compile(code, "<generated-job-start>", "exec")

    def test_job_status_parses_report(self):
        payload = {"name": "r1", "status": "completed", "exit_code": 0,
                   "identity_verified": False}
        with unittest.mock.patch.object(
            jlab, "execute",
            lambda code, timeout=None, quiet=False: (
                [("stdout", json.dumps(payload) + "\n")], False
            ),
        ):
            report = jlab_ops.job_status("r1")
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["exit_code"], 0)

    def test_cmd_job_json_envelope(self):
        jobs = {"jobs": [{"name": "r1", "status": "running", "pid": 7}], "count": 1}
        buf = io.StringIO()
        with unittest.mock.patch.object(jlab_ops, "job_list", lambda: jobs):
            with contextlib.redirect_stdout(buf):
                jlab_ops.cmd_job(["list", "--json"], as_json=False)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["command"], "jlab job list")
        self.assertEqual(parsed["data"]["count"], 1)

    def test_cmd_job_wait_accepts_interval_spelling(self):
        captured = {}

        def fake_wait(name, timeout=600, intervel=2):
            captured.update({"name": name, "timeout": timeout, "intervel": intervel})
            return {"name": name, "status": "completed", "exit_code": 0}

        with unittest.mock.patch.object(jlab_ops, "job_wait", fake_wait):
            with contextlib.redirect_stdout(io.StringIO()):
                jlab_ops.cmd_job(["wait", "r1", "--interval", "0.5", "--json"])
        self.assertEqual(captured, {"name": "r1", "timeout": 600.0, "intervel": 0.5})


class TestTransfers(unittest.TestCase):
    def test_put_contents_verifies_hash_and_reports(self):
        data = b"hello moark"
        digest = jlab_ops.sha256_bytes(data)
        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, "file.txt")
            with open(local, "wb") as handle:
                handle.write(data)
            with unittest.mock.patch.object(jlab, "contents_path", lambda p: "dir/file.txt"), \
                    unittest.mock.patch.object(jlab, "remote_dir", lambda p: None), \
                    unittest.mock.patch.object(jlab, "api", lambda *a, **k: None), \
                    unittest.mock.patch.object(
                        jlab_ops, "remote_stat",
                        lambda p, timeout=None: {"exists": True, "sha256": digest, "size": len(data)},
                    ):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    report = jlab_ops.cmd_put(local, "dir/file.txt", as_json=True)
        self.assertTrue(report["hash_match"])
        self.assertEqual(report["transport"], "contents")
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["data"]["sha256"], digest)

    def test_put_refuses_existing_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, "file.txt")
            with open(local, "wb") as handle:
                handle.write(b"x")
            with unittest.mock.patch.object(jlab, "contents_path", lambda p: "dir/file.txt"), \
                    unittest.mock.patch.object(
                        jlab, "api", lambda *a, **k: {"type": "file"}
                    ):
                with self.assertRaises(SystemExit) as caught:
                    jlab_ops.cmd_put(local, "dir/file.txt", overwrite=False)
        self.assertEqual(caught.exception.code, 1)

    def test_get_atomic_write_and_hash(self):
        data = b"remote data"
        digest = jlab_ops.sha256_bytes(data)
        info = {"type": "file", "format": "base64",
                "content": base64.b64encode(data).decode()}
        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, "out", "file.txt")
            with unittest.mock.patch.object(jlab, "contents_path", lambda p: "remote/file.txt"), \
                    unittest.mock.patch.object(
                        jlab, "api", lambda *a, **k: info
                    ), \
                    unittest.mock.patch.object(
                        jlab_ops, "remote_stat",
                        lambda p, timeout=None: {"exists": True, "sha256": digest, "size": len(data)},
                    ):
                report = jlab_ops.cmd_get("remote/file.txt", local)
            with open(local, "rb") as handle:
                self.assertEqual(handle.read(), data)
        self.assertTrue(report["hash_match"])
        self.assertFalse(os.path.exists(local + ".part"))

    def test_get_refuses_existing_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, "file.txt")
            with open(local, "wb") as handle:
                handle.write(b"old")
            with self.assertRaises(SystemExit) as caught:
                jlab_ops.cmd_get("remote/file.txt", local, overwrite=False)
        self.assertEqual(caught.exception.code, 1)


class TestLifecycle(unittest.TestCase):
    def test_all_receipts_and_alias_resolution(self):
        instances = [
            {"id": 1, "ident": "AAA", "status": "stopped"},
            {"id": 2, "ident": "BBB", "status": "running"},
        ]
        cfg = {"aliases": {"dev": "AAA"}}
        client = object()
        with unittest.mock.patch.object(
            moark_cmds, "build_client", return_value=(client, cfg, "fake")
        ), unittest.mock.patch.object(
            moark_cmds, "namespace_of", return_value="ns"
        ), unittest.mock.patch.object(
            moark_cmds, "list_instances", return_value=instances
        ), unittest.mock.patch.object(
            moark_cmds, "action", return_value={}
        ), unittest.mock.patch.object(
            moark_cmds, "wait_status", return_value={}
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                moark_cmds.cmd_start(parse(["start", "--all", "--json"]))
            first = json.loads(buf.getvalue())
            self.assertEqual(first["target"], "--all")
            self.assertEqual(first["count"], 2)
            self.assertEqual(len(first["receipts"]), 2)
            self.assertTrue(first["receipts"][1]["settled"])

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                moark_cmds.cmd_start(parse(["start", "dev", "--json"]))
            second = json.loads(buf.getvalue())
            self.assertEqual(second["target"], "dev")
            self.assertEqual(second["receipts"][0]["instance_ident"], "AAA")
            self.assertEqual(second["receipts"][0]["local_aliases"], ["dev"])

            with contextlib.redirect_stdout(io.StringIO()):
                moark_cmds.cmd_start(parse(["start", "dev", "--json", "--wait"]))



class TestCLIAdditions(unittest.TestCase):
    def test_parser_accepts_new_commands(self):
        cases = [
            ["start", "--all", "--json"],
            ["stop", "--all", "--wait"],
            ["jlab", "ID", "job", "start", "r1", "echo", "hi", "--json"],
            ["jlab", "ID", "term", "run", "echo", "hi", "--json"],
            ["jlab", "ID", "put", "a", "b", "--overwrite", "--json"],
            ["alias", "set", "dev", "ABCDE"],
            ["self-test", "--deep"],
        ]
        for case in cases:
            args = parse(case)
            self.assertTrue(hasattr(args, "func"), case)

    def test_alias_set_list_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = os.path.join(tmp, "config.json")
            args = parse(["alias", "set", "dev", "ABCDE", "--config", config])
            with contextlib.redirect_stdout(io.StringIO()):
                moark_cmds.cmd_alias(args)
            args = parse(["alias", "list", "--config", config, "--json"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                moark_cmds.cmd_alias(args)
            parsed = json.loads(buf.getvalue())
            self.assertEqual(parsed["data"]["aliases"]["dev"], "ABCDE")
            args = parse(["alias", "rm", "dev", "--config", config])
            with contextlib.redirect_stdout(io.StringIO()):
                moark_cmds.cmd_alias(args)
            args = parse(["alias", "list", "--config", config])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                moark_cmds.cmd_alias(args)
            self.assertIn("no aliases", buf.getvalue())

    def test_self_test_without_credentials_is_json_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = os.path.join(tmp, "missing.json")
            args = parse(["self-test", "--config", config, "--json"])
            buf = io.StringIO()
            with unittest.mock.patch.object(
                moark_cmds, "build_client",
                side_effect=moark_cmds.MoarkError("no credentials"),
            ):
                with contextlib.redirect_stdout(buf):
                    with self.assertRaises(moark_api_error()) as caught:
                        moark_cmds.cmd_self_test(args)
            self.assertEqual(caught.exception.code, 2)
            parsed = json.loads(buf.getvalue())
            self.assertFalse(parsed["success"])
            self.assertEqual(parsed["error"]["code"], "self_test_failed")


def moark_api_error():
    return moark_cmds.MoarkError


if __name__ == "__main__":
    unittest.main()

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import mcp_pathcheck as m


class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = self.root / "config.toml"
        (self.root / "bin").mkdir()
        (self.root / "bin" / "app").touch()

    def check(self, body, *options, code=0):
        self.cfg.write_text(body, encoding="utf8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            actual = m.main([str(self.cfg), "--json", *options])
        self.assertNotIn("SECRET", out.getvalue() + err.getvalue())
        self.assertEqual(actual, code, err.getvalue())
        return json.loads(out.getvalue()) if actual != 2 else []

    def test_cwd(self):
        rows = self.check('[mcp_servers.SECRET]\ncwd="bin"\ncommand="./app"\n'
                          'env={NODE_REPL_NODE_PATH="app", TOKEN="SECRET"}',
                          "--base", str(self.root))
        self.assertEqual([r["status"] for r in rows], ["ok"] * 3)

    def test_runtime(self):
        rows = self.check('[mcp_servers.x]\ncommand="./bin/app"\n'
                          'env={CODEX_CLI_PATH="SECRET"}', "--base", str(self.root), code=1)
        self.assertEqual(rows[1]["status"], "missing")

    def test_custom(self):
        rows = self.check('[mcp_servers.x]\ncommand="./bin"\nenv={ROOT="bin", EXE="bin/app"}',
                          "--base", str(self.root), "--env-file", "EXE", "--env-dir", "ROOT",
                          "--names", code=1)
        self.assertEqual(rows[0]["name"], "x")
        self.assertEqual([r["status"] for r in rows], ["wrong-type", "ok", "ok"])

    def test_disabled_remote(self):
        rows = self.check('[mcp_servers.a]\nenabled=false\n[mcp_servers.b]\nurl="SECRET"')
        self.assertEqual([r["status"] for r in rows], ["disabled", "remote"])

    def test_bad_toml(self):
        self.check("SECRET=[", code=2)

    def test_bad_table(self):
        self.check("mcp_servers=4", code=2)

    def test_invalid(self):
        for body in ["enabled=3", "env=1", "command=4", 'command="tool"\nurl="SECRET"']:
            self.check("[mcp_servers.x]\n" + body, code=1)

    def test_empty(self):
        self.assertEqual(self.check(""), [])

    def test_unknown(self):
        for value, state in [("node", "search-path"), ("./tool", "needs-base"),
                             ("//host/share", "unsupported"), ("$HOME/tool", "dynamic"),
                             ("%APP%/tool", "dynamic"), ("~/tool", "dynamic"),
                             ("https://SECRET", "unsupported")]:
            with patch.object(Path, "stat", side_effect=AssertionError):
                rows = self.check('[mcp_servers.x]\ncommand="' + value + '"', code=3)
            self.assertEqual(rows[0]["status"], state)

    def test_absolute(self):
        path = (self.root / "bin" / "app").as_posix()
        self.check(f'[mcp_servers.x]\ncommand="{path}"')

    def test_bad_cwd(self):
        rows = self.check('[mcp_servers.x]\ncwd="bin/app"\ncommand="./bin/app"',
                          "--base", str(self.root), code=1)
        self.assertEqual([r["status"] for r in rows], ["wrong-type", "needs-base"])

    def test_access(self):
        with patch.object(Path, "stat", side_effect=PermissionError("SECRET")):
            self.assertEqual(m.probe("./app", self.root, "file")[1], "inaccessible")

    def test_null(self):
        self.assertEqual(m.probe("a\0b", self.root, "file")[1], "invalid")

    def test_base_file(self):
        self.check("", "--base", str(self.cfg), code=2)

    def test_conflict(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            m.main(["x", "--env-dir", "CODEX_CLI_PATH"])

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

    def compare(self, arg, code, selector="--arg-file", number="1", index="0"):
        body = json.dumps({"mcpServers": {"SECRET": {"args": [arg]}}})
        return self.check(body, "--base", str(self.root), "--plugin-root",
                          str(self.root / "bin"), selector, number, index, code=code)

    def nested(self, directory, file, code, *options, indices=("0", "1")):
        body = json.dumps({"mcpServers": {"SECRET": {"args": [directory, file]}}})
        return self.check(body, "--base", str(self.root), "--plugin-root",
                          str(self.root / "bin"), "--arg-file-in", "1", *indices,
                          *options, code=code)

    def test_directory_step(self):
        row, = self.nested("bin", "app", 1)
        self.assertEqual((row["base_step"], row["plugin_step"]), ("file", "directory"))
        self.assertEqual((row["base"], row["plugin"]), ("ok", "missing"))
        self.assertEqual(row["directory_field"], "args[0]")

    def test_file_step(self):
        row, = self.nested(".", "app", 1)
        self.assertEqual((row["base_step"], row["plugin_step"]), ("file", "file"))
        self.assertEqual(row["base"], "missing")
        (self.root / "app").touch()
        self.assertEqual(self.nested(".", "app", 1)[0]["status"], "different-target")

    def test_shared_dir(self):
        self.assertEqual(self.nested(str(self.root / "bin"), "app", 0)[0]["status"], "ok")

    def test_directory_required_even_for_absolute_file(self):
        self.assertEqual(self.nested("absent", str(self.root / "bin/app"), 1)[0]["base_step"],
                         "directory")

    def test_directory_placeholder(self):
        row, = self.nested("${CLAUDE_PLUGIN_ROOT}", "app", 1, "--compare-claude-root")
        self.assertEqual((row["base"], row["plugin"]), ("missing", "ok"))
        self.nested("$SECRET", "app", 3)

    def test_bad_pair(self):
        for pair in [("0", "0"), ("2", "1"), ("-1", "1")]:
            self.nested(".", "app", 2, indices=pair)

    def test_plugin_only(self):
        row = self.compare("app", 1)[0]
        self.assertEqual((row["base"], row["plugin"]), ("missing", "ok"))

    def test_different_target(self):
        (self.root / "app").touch()
        self.assertEqual(self.compare("app", 1)[0]["status"], "different-target")

    def test_same_target(self):
        (self.root / "app").hardlink_to(self.root / "bin" / "app")
        self.assertEqual(self.compare("app", 0)[0]["status"], "ok")

    def test_directory(self):
        self.assertEqual(self.compare("app", 1, "--arg-dir")[0]["plugin"], "wrong-type")

    def test_bad_selection(self):
        for pair in [("0", "0"), ("1", "-1"), ("2", "0"), ("1", "1"), ("SECRET", "0")]:
            self.compare("app", 2, "--arg-file", *pair)

    def test_dynamic_plugin(self):
        self.assertEqual(self.compare("$SECRET/app", 3)[0]["status"], "dynamic")

    def placeholder(self, arg, code=1, selector="--arg-file"):
        body = json.dumps({"mcpServers": {"SECRET": {"args": [arg]}}})
        return self.check(body, "--base", str(self.root), "--plugin-root",
                          str(self.root / "bin"), selector, "1", "0",
                          "--compare-claude-root", code=code)

    def test_root_file(self):
        arg = "${CLAUDE_PLUGIN_ROOT}/app"
        self.assertEqual(self.compare(arg, 3)[0]["status"], "dynamic")
        with patch.dict("os.environ", CLAUDE_PLUGIN_ROOT="SECRET"):
            row = self.placeholder(arg)[0]
        self.assertEqual(row["comparison"], "literal-vs-claude-root")
        self.assertEqual((row["base"], row["plugin"]), ("missing", "ok"))

    def test_root_directory(self):
        token = "${CLAUDE_PLUGIN_ROOT}"
        self.assertEqual(self.placeholder(token, 1, "--arg-dir")[0]["plugin"], "ok")
        (self.root / token).mkdir()
        self.assertEqual(self.placeholder(token, 1, "--arg-dir")[0]["status"], "different-target")

    def test_root_operands(self):
        token = "${CLAUDE_PLUGIN_ROOT}"
        for value in [None, 42, "$SECRET/x", token + "x", token + "/../x",
                      token + "/C:/x", token + "//x", token + "/$SECRET",
                      token + "/a\\x", token + "/%SECRET%", token + "/"]:
            self.placeholder(value, 2)
        self.assertEqual(self.placeholder(token + "/SECRET/app")[0]["plugin"], "missing")

    def test_root_requires_plugin_mode(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            m.main(["x", "--compare-claude-root"])

    def test_duplicate(self):
        self.check('{"mcpServers": {}, "mcpServers": {"SECRET":{"args":["."]}}}',
                   "--base", ".", "--plugin-root", ".", "--arg-dir", "1", "0", code=2)

    def test_invalid_arg(self):
        self.assertEqual(self.compare(42, 1)[0]["status"], "invalid")

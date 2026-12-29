"""Inspect literal local paths in a Codex TOML file without executing servers."""
import argparse
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
import tomllib

DEFAULT_FILES = ("CODEX_CLI_PATH", "NODE_REPL_NODE_PATH")
UNKNOWN = {"dynamic", "needs-base", "search-path", "unsupported", "inaccessible"}


def resolve(value, base, command=False):
    if not isinstance(value, str) or not value or "\x00" in value:
        return None, "invalid"
    if value.replace("\\", "/").startswith("//") or "://" in value:
        return None, "unsupported"
    if value.startswith("~") or "$" in value or re.search(r"%[^%]+%", value):
        return None, "dynamic"
    win = PureWindowsPath(value)
    path = Path(value)
    if os.name == "nt":
        reserved = os.path.isreserved(value) if hasattr(os.path, "isreserved") else win.is_reserved()
        if bool(win.drive) != bool(win.root) or reserved:
            return None, "unsupported"
    elif win.drive or "\\" in value:
        return None, "unsupported"
    if command and "/" not in value and "\\" not in value:
        return None, "search-path"
    if not path.is_absolute():
        if base is None:
            return None, "needs-base"
        path = base / path
    return path, None


def probe(value, base, kind, command=False):
    path, status = resolve(value, base, command)
    if status:
        return None, status
    try:
        mode = path.stat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return path, "missing"
    except (OSError, ValueError, OverflowError):
        return None, "inaccessible"
    matches = stat.S_ISREG if kind == "file" else stat.S_ISDIR
    return path, "ok" if matches(mode) else "wrong-type"


def inspect(config, base=None, files=DEFAULT_FILES, dirs=(), names=False):
    servers = config.get("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError
    rows = []
    for i, (name, server) in enumerate(servers.items(), 1):
        def add(field, status):
            row = {"server": i, "field": field, "status": status}
            if names:
                row["name"] = name
            rows.append(row)

        if not isinstance(server, dict) or type(server.get("enabled", True)) is not bool:
            add("server", "invalid")
            continue
        if not server.get("enabled", True):
            add("server", "disabled")
            continue
        if "url" in server:
            add("server", "remote" if "command" not in server and
                isinstance(server["url"], str) and server["url"] else "invalid")
            continue
        cwd = base
        if "cwd" in server:
            cwd, result = probe(server["cwd"], base, "dir")
            add("cwd", result)
            if result != "ok":
                cwd = None
        add("command", probe(server.get("command"), cwd, "file", True)[1])
        env = server.get("env", {})
        if not isinstance(env, dict):
            add("env", "invalid")
            continue
        for kind, keys in (("file", files), ("dir", dirs)):
            for key in keys:
                if key in env:
                    add("env." + key, probe(env[key], cwd, kind)[1])
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("config", type=Path)
    parser.add_argument("--base", type=Path, help="assumed launch directory")
    parser.add_argument("--env-file", action="append", default=[], metavar="KEY")
    parser.add_argument("--env-dir", action="append", default=[], metavar="KEY")
    parser.add_argument("--names", action="store_true", help="include server names")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    files = tuple(dict.fromkeys([*DEFAULT_FILES, *args.env_file]))
    dirs = tuple(dict.fromkeys(args.env_dir))
    if set(files) & set(dirs) or any(not re.fullmatch(r"[A-Za-z_]\w*", key, re.ASCII)
                                    for key in files + dirs):
        parser.error("expected distinct file and directory keys in identifier syntax")
    try:
        base = args.base.absolute() if args.base else None
        if base and not stat.S_ISDIR(base.stat().st_mode):
            raise ValueError
        with args.config.open("rb") as stream:
            config = tomllib.load(stream)
        rows = inspect(config, base, files, dirs, args.names)
    except (OSError, ValueError, RecursionError, OverflowError):
        print("Cannot read config, parse MCP tables or use base directory.", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rows))
    elif not rows:
        print("No MCP entries.")
    else:
        for row in rows:
            suffix = " " + json.dumps(row["name"]) if args.names else ""
            print(f'#{row["server"]}{suffix} {row["field"]} {row["status"]}')
    states = {r["status"] for r in rows}
    if states & {"missing", "wrong-type", "invalid"}:
        return 1
    return 3 if states & UNKNOWN else 0


if __name__ == "__main__":
    sys.exit(main())

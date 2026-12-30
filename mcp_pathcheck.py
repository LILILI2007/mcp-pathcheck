"""Inspect literal local paths in Codex TOML or plugin JSON without executing servers."""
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


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def root_operand(value):
    """Split the documented placeholder form without consulting the environment."""
    token = "${CLAUDE_PLUGIN_ROOT}"
    if value == token:
        return token, "."
    if not isinstance(value, str) or not value.startswith(token + "/"):
        raise ValueError
    suffix = value[len(token) + 1:]
    if (any(part in ("", ".", "..") for part in suffix.split("/"))
            or any(char in suffix for char in "\\:$%\x00") or suffix.startswith("~")):
        raise ValueError
    return token, suffix


def after_chdir(directory, value, root):
    parent, status = probe(directory, root, "dir")
    if status != "ok":
        return None, status, "directory"
    target, status = probe(value, parent, "file")
    return target, status, "file"


def compare_args(config, base, plugin, selections, names=False, claude_root=False):
    """Compare literal arguments under two explicitly chosen directories."""
    if not isinstance(config, dict) or not isinstance(config.get("mcpServers"), dict):
        raise ValueError
    entries = list(config["mcpServers"].items())
    rows = []
    for kind, server_id, arg_index, *parent_indices in selections:
        number, index = int(server_id), int(arg_index)
        if not (1 <= number <= len(entries)) or index < 0:
            raise ValueError
        name, entry = entries[number - 1]
        if not isinstance(entry, dict) or "url" in entry or not isinstance(entry.get("args"), list):
            raise ValueError
        if index >= len(entry["args"]):
            raise ValueError
        value = entry["args"][index]
        operand = value
        details = {}
        if parent_indices:
            parent_index = int(parent_indices[0])
            if not 0 <= parent_index < len(entry["args"]) or parent_index == index:
                raise ValueError
            operand = entry["args"][parent_index]
            details["directory_field"] = f"args[{parent_index}]"
        launch = base
        if claude_root:
            token, operand = root_operand(operand)
            launch = base / token
        if parent_indices:
            left, a, details["base_step"] = after_chdir(operand, value, launch)
            right, b, details["plugin_step"] = after_chdir(operand, value, plugin)
        else:
            left, a = probe(operand, launch, kind)
            right, b = probe(operand, plugin, kind)
        if a == b == "ok":
            try:
                status = "ok" if left.samefile(right) else "different-target"
            except (OSError, ValueError, OverflowError):
                status = "inaccessible"
        elif "invalid" in (a, b):
            status = "invalid"
        elif "wrong-type" in (a, b):
            status = "wrong-type"
        elif "missing" in (a, b):
            status = "missing"
        else:
            status = next(state for state in (a, b) if state != "ok")
        row = {"server": number, "field": f"args[{index}]", "kind": kind,
               "base": a, "plugin": b, "status": status, **details}
        if claude_root:
            row["comparison"] = "literal-vs-claude-root"
        if names:
            row["name"] = name
        rows.append(row)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("config", type=Path)
    parser.add_argument("--base", type=Path, help="assumed launch directory")
    parser.add_argument("--env-file", action="append", default=[], metavar="KEY")
    parser.add_argument("--env-dir", action="append", default=[], metavar="KEY")
    parser.add_argument("--names", action="store_true", help="include server names")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--plugin-root", type=Path, help="compare .mcp.json arguments with --base")
    parser.add_argument("--compare-claude-root", action="store_true",
                        help="compare literal and substituted Claude plugin root operands")
    for kind in ("file", "dir"):
        parser.add_argument("--arg-" + kind, action="append", default=[],
                            metavar=("SERVER", "INDEX"), nargs=2)
    parser.add_argument("--arg-file-in", action="append", default=[], nargs=3,
                        metavar=("SERVER", "DIR_INDEX", "FILE_INDEX"),
                        help="check a file after changing to a directory argument")
    args = parser.parse_args(argv)
    selections = [("file", *pair) for pair in args.arg_file]
    selections.extend(("dir", *pair) for pair in args.arg_dir)
    selections.extend(("file", server, file, directory)
                      for server, directory, file in args.arg_file_in)
    if selections or args.plugin_root or args.compare_claude_root:
        if not (selections and args.plugin_root and args.base) or args.env_file or args.env_dir:
            parser.error("plugin comparison requires --base, --plugin-root and argument selectors only")
    files = tuple(dict.fromkeys([*DEFAULT_FILES, *args.env_file]))
    dirs = tuple(dict.fromkeys(args.env_dir))
    if set(files) & set(dirs) or any(not re.fullmatch(r"[A-Za-z_]\w*", key, re.ASCII)
                                    for key in files + dirs):
        parser.error("expected distinct file and directory keys in identifier syntax")
    try:
        base = args.base.absolute() if args.base else None
        if base and not stat.S_ISDIR(base.stat().st_mode):
            raise ValueError
        if selections:
            plugin = args.plugin_root.absolute()
            if not stat.S_ISDIR(plugin.stat().st_mode):
                raise ValueError
            with args.config.open("r", encoding="utf-8-sig") as stream:
                config = json.load(stream, object_pairs_hook=unique_keys)
            rows = compare_args(config, base, plugin, selections, args.names,
                                args.compare_claude_root)
        else:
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
            if "plugin" in row:
                if "directory_field" in row:
                    suffix += (f' via={row["directory_field"]} base-step={row["base_step"]}'
                               f' plugin-step={row["plugin_step"]}')
                if "comparison" in row:
                    suffix += " " + row["comparison"]
                suffix += f' base={row["base"]} plugin={row["plugin"]}'
            print(f'#{row["server"]}{suffix} {row["field"]} {row["status"]}')
    states = {r["status"] for r in rows}
    if states & {"missing", "wrong-type", "invalid", "different-target"}:
        return 1
    return 3 if states & UNKNOWN else 0


if __name__ == "__main__":
    sys.exit(main())

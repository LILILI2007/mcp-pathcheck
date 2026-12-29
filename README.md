# MCP Pathcheck

Check a single Codex TOML file for stale local MCP paths after an update.
A launcher can still exist while a runtime it points to has disappeared.
This tool tests each literal path separately without starting servers or rewriting configuration.

## Run

Download and extract the [latest release](https://github.com/LILILI2007/mcp-pathcheck/releases/latest).
Use Python 3.11+ from the extracted directory. No pip dependencies.

```powershell
py -3.11 mcp_pathcheck.py "$HOME/.codex/config.toml" --base "$PWD"
```

On other systems use python3. Run tests with `python3 -m unittest -q`.
Tested on Windows. Example input for a workspace containing a tools folder

```toml
[mcp_servers.local]
cwd = "tools"
command = "./launcher.exe"
[mcp_servers.local.env]
NODE_REPL_NODE_PATH = "runtime/node.exe"
CACHE_DIR = "cache"
```

```sh
python3 mcp_pathcheck.py config.toml --base . --env-dir CACHE_DIR
```

If only the node binary is missing the expected report is

```text
#1 cwd ok
#1 command ok
#1 env.NODE_REPL_NODE_PATH missing
#1 env.CACHE_DIR ok
```

Locate the installed runtime, check its provenance and compatibility, update the stale value and rerun.
Numbers refer to server table order in the parsed file, including skipped entries.
Use `--names` to reveal names locally. Use `--json` for an array of server, field and status records.
Paths and environment values are omitted. Field labels include selected key names.

## Scope and exit codes

- 0 means no issues in checked fields. Empty configurations, disabled servers and remote URL entries can all yield 0.
- 1 indicates a missing path, wrong file type or invalid checked field. This takes precedence over 3.
- 2 indicates a CLI, input, base directory or top-level table error.
- 3 indicates unresolved checks only. Bare commands need PATH search, dynamic values need expansion, and some paths are unsupported, inaccessible or need a base.

`--base` models the intended launch directory. Relative cwd uses this directory.
Relative commands with a separator and relative runtime paths use the resulting cwd.
Supply an absolute cwd in the config or pass a base for relative checks.
These are explicit assumptions. Clients and servers can resolve paths differently.

The built-in file keys are CODEX_CLI_PATH and NODE_REPL_NODE_PATH.
Repeat `--env-file KEY` and `--env-dir KEY` for other literal paths in the server env table.
Absent keys are ignored. No inherited environment, arguments, PATH lookup, plugin discovery,
profile merging, executable permissions, version matching or connectivity tests.
This complements [Codex Doctor](https://github.com/openai/codex/blob/main/codex-rs/cli/src/doctor.rs).
Motivated by [Codex issue 26011](https://github.com/openai/codex/issues/26011).

Use trusted local inputs. The checker skips explicit UNC server paths and common variable syntax.
Filesystem metadata checks follow links and may access mapped drives or mounts.
Inspect the report before sharing it. MIT license.

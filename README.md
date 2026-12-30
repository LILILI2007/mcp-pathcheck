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

## TOML scope and exit codes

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

## Compare plugin argument paths

For a plugin .mcp.json with this shape

```json
{"mcpServers":{"demo":{"command":"uv","args":["run","--no-sync","--directory","./bundled-mcp-server","server.py"]}}}
```

compare the directory argument under two possible launch directories

```sh
python3 mcp_pathcheck.py plugin/.mcp.json --base workspace --plugin-root plugin --arg-dir 1 3 --json
```

Both roots must exist. SERVER is **one-based** in JSON object order. INDEX is **zero-based** in args.
Repeat `--arg-dir SERVER INDEX` or `--arg-file SERVER INDEX` to check more paths.
Select only literal path operands. The tool does not infer flag semantics. Here server.py is interpreted
by uv after changing directory. To check the script itself, use the
paired selector below.

Each row gives separate base and plugin results. Exit 1 also covers `different-target`,
where both paths have the expected type but refer to different filesystem objects.
Hard links to one file count as the same target. Exit 2 includes invalid selectors or duplicate JSON keys.
Unexpanded variable expressions yield an unresolved check.

This mode checks only selected arguments, even for disabled entries. It does not apply cwd,
invoke commands or predict which root a client uses. Choose the effective directories to compare.
See [the relative argument report](https://github.com/openai/codex/issues/22842)
and [a plugin cwd report](https://github.com/openai/codex/issues/37903).

### Resolve a file after changing directory

For the uv example above, argument 3 selects the directory and argument
4 names the script. Both directories can exist while only one contains
the expected script. Run

~~~sh
python3 mcp_pathcheck.py plugin/.mcp.json --base workspace --plugin-root plugin --arg-file-in 1 3 4 --json
~~~

Repeat --arg-file-in SERVER DIR_INDEX FILE_INDEX for more pairs.
The checker tests the directory under each root, then resolves the
file from that directory. Even an absolute file needs a usable directory
for the change to succeed. JSON base_step and plugin_step show whether
each check stopped at directory or reached file. A different-target
finding compares the final files, so separate folders containing hard
links to the same file can pass. Use --arg-dir separately to compare
the directories themselves.

With --compare-claude-root the placeholder applies to the directory
operand only. The file is still a literal. Select arguments manually.
This models a directory change such as uv --directory, not a project
selection flag such as uv --project. No process changes directory.

### Compare literal and substituted plugin roots

The [Claude plugin manifest](https://code.claude.com/docs/en/plugins/manifest-reference)
shows `${CLAUDE_PLUGIN_ROOT}/server.js` as an MCP argument. A
[Codex issue](https://github.com/openai/codex/issues/19582) describes
a client passing the placeholder literally. To test both interpretations
for a plugin with this configuration

```json
{"mcpServers":{"sample":{"command":"node","args":["${CLAUDE_PLUGIN_ROOT}/server.js"]}}}
```

run the following from the parent of the workspace and plugin directories.

```sh
python3 mcp_pathcheck.py plugin/.mcp.json --base workspace --plugin-root plugin --arg-file 1 0 --compare-claude-root
```

Here `base=missing plugin=ok` means the file is absent beneath a directory
literally named `${CLAUDE_PLUGIN_ROOT}` in the workspace but present under
the supplied plugin root. If both files exist, `different-target` warns
that the two interpretations could launch different code. JSON adds
`"comparison": "literal-vs-claude-root"`. The tool neither reads that
environment variable nor determines how a particular client behaves.

Each selected operand must be the exact placeholder or that placeholder
followed by a slash and a simple relative path. Empty, dot and parent
components, backslashes, colons, dollar or percent signs in the suffix
and a leading tilde in the suffix give exit 2. Use the bare placeholder
with `--arg-dir` for a directory option. Without this flag, placeholders
remain dynamic.

# quietfail

[![PyPI](https://img.shields.io/pypi/v/quietfail-sh.svg)](https://pypi.org/project/quietfail-sh/)
[![CI](https://github.com/jl-segurayuste/quietfail/actions/workflows/ci.yml/badge.svg)](https://github.com/jl-segurayuste/quietfail/actions/workflows/ci.yml)
[![Python 3.11–3.15](https://img.shields.io/badge/python-3.11%20%E2%80%93%203.15-blue.svg)](pyproject.toml)
[![MIT License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

[Español](README.md) · **English**

Finds scripts, systemd units, crontabs and GitHub Actions workflows that **log an error but still
finish successfully**.

The pattern looks like this: a job runs every night, something inside it notices that a setting is
missing or an operation failed, and it writes a very visible `echo "ERROR: ..."` to the log. Then the
script carries on to its natural end without ever calling `exit 1`. systemd, cron and CI only look at
the exit code, so the job is marked as a success. It can stay that way for months, because the only
trace is an error message buried in a log nobody reads.

`quietfail` is a static analyser. It runs nothing and needs no execution history or ping service: it
reads the source and checks whether a detected error has a real path to a non-zero exit code.

## What it looks like

![quietfail output on a sample project](https://raw.githubusercontent.com/jl-segurayuste/quietfail/main/docs/img/demo.svg)

<sub>A real run over a backup script, a systemd unit, a crontab and a CI workflow that hide their failures. All data is fictitious. The tool's messages are in Spanish.</sub>

## Installation

```bash
pipx install quietfail-sh    # recommended for command-line tools
# or
pip install quietfail-sh
```

The package is called `quietfail-sh` because `quietfail` was already taken on PyPI. The command is
still `quietfail`.

## Usage

```bash
quietfail .                     # analyse the current directory
quietfail scripts/backup.sh     # or a single file
quietfail --keyword ALERT .     # add your own error keyword
quietfail --json .              # output for other tools
```

It exits with 1 if it finds something, which makes it useful as a CI step, and with 0 if everything is clean.

## What it detects

| Format | Pattern |
|---|---|
| Bash/sh scripts | A branch, loop, function body or group logs an error message (`echo`, `printf` or `logger` with ERROR, CRITICAL, FATAL or FAIL by default), and that same block neither exits or returns with a non-zero code afterwards nor records the failure in a status variable |
| systemd units (`.service`) | `ExecStart=-…`, where the `-` prefix ignores the exit code, and a trailing `\|\| true`, `\|\| :` or `\|\| exit 0`, also inside `sh -c '…'` |
| Crontabs | An entry that silences both stdout and stderr (`>/dev/null 2>&1`) with no heartbeat or ping afterwards |
| GitHub Actions workflows | A step with `continue-on-error: true` whose `steps.<id>.outcome` is never checked, or a `run:` line ending in `\|\| true`, `\|\| :`, `\|\| exit 0` or `; true` |

Distribution units in `/usr/lib/systemd/system` use `ExecStart=-` on purpose, so point it at your own
units in `/etc/systemd/system`.

## What it leaves out on purpose

This is a mechanical, high-precision check, not a full control-flow analyser. It reports fewer cases so
that the ones it does report are worth reading.

- It only looks at the block that contains the error message. It does not follow the failure into outer
  blocks, except for an `exit` after a `case`.
- It does not know what `echo "$dynamic_message"` prints: only literal text counts.
- A dynamic `exit $?` or `exit "$status"` gets the benefit of the doubt.
- Normal ways of handling errors in bash are not reported: recording the failure in a variable to exit
  with it later, log functions that forward their arguments, `trap … ERR` handlers, and messages at
  DEBUG, INFO, NOTICE or WARNING level.

## Why not just use a dead man's switch?

Services such as Healthchecks.io or Cronitor tell you when a job **did not run or did not ping**. That
is very useful, but it is production monitoring: the job has to be deployed and failing before the alarm
goes off. `quietfail` works on the code itself, so it can run in CI before anything is deployed.

## How it is built

Four independent scanners live in `quietfail/scanners/` (bash, systemd, cron and GitHub Actions), each
with its own logic and tests. `cli.py` only decides which scanner gets each file.

Scripts are parsed with [tree-sitter-bash](https://github.com/tree-sitter/tree-sitter-bash), which
understands real bash and recovers from syntax errors. If a file cannot be read in full, `quietfail`
says so on stderr and analyses the rest: silently skipping a file would be exactly the kind of failure
it looks for.

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ruff check .
pytest
```

## License

MIT. See [LICENSE](LICENSE).

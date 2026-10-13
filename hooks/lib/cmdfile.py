"""Keep a command's text out of every process command line.

`pkill -f PAT` and `pgrep -f PAT` match against /proc/*/cmdline. When the
command arrives as `bash -c '<cmd>'` (Claude Code's shell, cache-wrap.py's
argv, cache-wrap's own `bash -c`), every ancestor's cmdline contains PAT, so
the call kills its own shell (exit 144) or lists it. Excluding `$$` does not
help: the matches are the ancestors, not the current shell.

The fix is to write the command to a mode-600 file and run `bash FILE`. The
file path carries no part of the command, so nothing in the process tree
matches. Only commands that look for processes take this route; the rest keep
the inline form, which is easier to read in logs.
"""

import os
import re
import time
import uuid
from pathlib import Path
from typing import Optional

CMD_DIR = Path.home() / '.claude' / 'cache' / 'cch' / 'cmds'
_MAX_AGE_S = 86400

# Tools that match on process command lines.
_SELF_MATCH_RE = re.compile(
    r'\b(?:pkill|pgrep|killall)\b|\bps\b[^|\n]*\|\s*(?:grep|rg)\b')


def needs_cmdfile(cmd: str) -> bool:
    return bool(_SELF_MATCH_RE.search(cmd or ''))


def _prune() -> None:
    cutoff = time.time() - _MAX_AGE_S
    try:
        for p in CMD_DIR.iterdir():
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
            except OSError:
                pass
    except OSError:
        pass


def stash(cmd: str) -> Optional[Path]:
    """Write cmd to a private file and return its path, or None on failure.

    A file is left behind only when the call never runs (e.g. the user
    rejects it); those are pruned after a day.
    """
    try:
        CMD_DIR.mkdir(parents=True, exist_ok=True)
        _prune()
        path = CMD_DIR / f'{uuid.uuid4().hex}.sh'
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(cmd)
            if not cmd.endswith('\n'):
                f.write('\n')
        return path
    except OSError:
        return None


def run_and_remove_line(path: Path) -> str:
    """Shell line that runs a stashed command, removes it, keeps its exit code."""
    q = str(path)
    return f"bash {q}; __cch_rc=$?; rm -f {q}; exit $__cch_rc"

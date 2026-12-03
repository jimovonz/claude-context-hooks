"""Commands that match on process command lines must not kill their own shell."""

import json
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK = REPO_ROOT / 'hooks' / 'intercept-bash.py'


def _as_claude_code_runs_it(command: str) -> subprocess.CompletedProcess:
    """Rewrite through the hook, then run under `bash -c` as Claude Code does."""
    hook = subprocess.run(
        ['python3', str(HOOK)],
        input=json.dumps({'tool_input': {'command': command}, 'session_id': 't'}),
        capture_output=True, text=True, check=True)
    out = json.loads(hook.stdout)
    rewritten = out.get('hookSpecificOutput', {}).get('updatedInput', {}).get(
        'command', command)
    return subprocess.run(['bash', '-c', rewritten], capture_output=True,
                          text=True, timeout=30)


def test_pkill_f_does_not_kill_own_shell():
    proc = _as_claude_code_runs_it(
        'sleep 397 & sleep 0.2; pkill -f "sleep 397"; echo survived')
    assert 'survived' in proc.stdout


def test_pgrep_f_sees_only_the_target():
    proc = _as_claude_code_runs_it(
        'sleep 398 & sleep 0.2; pgrep -fc "sleep 398"; pkill -f "sleep 398"')
    assert proc.stdout.strip().splitlines()[0] == '1'


def test_pkill_inside_batch_keeps_other_lines():
    proc = _as_claude_code_runs_it(
        "cch-batch.py << 'B'\n"
        "sleep 399 & sleep 0.2; pkill -f 'sleep 399'; echo first survived\n"
        "echo second ran\n"
        "B")
    assert 'first survived' in proc.stdout
    assert 'second ran' in proc.stdout


def test_ordinary_commands_stay_inline(run_hook):
    rc, out, _ = run_hook(HOOK, {'tool_input': {'command': 'ls -la'}})
    assert '--cmd-file' not in out['hookSpecificOutput']['updatedInput']['command']

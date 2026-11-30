"""Tests for hooks/lib/readlog.py: which source ranges a Bash command reads."""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / 'hooks'))

from lib import readlog  # noqa: E402


def _src(tmp_path, name='a.cpp', lines=50):
    p = tmp_path / name
    p.write_text('\n'.join(f'line {i}' for i in range(1, lines + 1)) + '\n')
    return p


# Verifies: sed -n ranges, quoted or not, are recorded with their bounds.
def test_sed_range(tmp_path):
    p = _src(tmp_path)
    assert readlog.parse_reads(f"sed -n '10,20p' {p}", '/') == [(str(p), 10, 20, 'sed')]
    assert readlog.parse_reads(f'sed -n 5,6p {p}', '/') == [(str(p), 5, 6, 'sed')]


# Verifies: shell variables set earlier in the same command are expanded,
# since reads are usually written as H=...; sed -n A,Bp $H/file.
def test_variable_expansion_and_separators(tmp_path):
    p = _src(tmp_path)
    cmd = f'H={tmp_path}; sed -n 1,3p $H/a.cpp && sed -n 7,9p ${{H}}/a.cpp'
    assert [r[1:3] for r in readlog.parse_reads(cmd, '/')] == [(1, 3), (7, 9)]


# Verifies: cd changes the base for relative paths, a pipeline counts only its
# first command, cat reads the whole file and head reads its first N lines.
def test_cd_pipe_cat_head(tmp_path):
    p = _src(tmp_path, lines=12)
    assert readlog.parse_reads(f'cd {tmp_path} && head -n 4 a.cpp | rg x', '/') == [(str(p), 1, 4, 'head')]
    assert readlog.parse_reads(f'cat {p}', '/') == [(str(p), 1, 12, 'cat')]


# Verifies: non-source files, missing files and non-read commands are ignored.
def test_ignores_non_reads(tmp_path):
    (tmp_path / 'notes.txt').write_text('x\n')
    assert readlog.parse_reads(f'cat {tmp_path}/notes.txt', '/') == []
    assert readlog.parse_reads(f'sed -n 1,2p {tmp_path}/missing.cpp', '/') == []
    assert readlog.parse_reads('git status; rg -n foo src', '/') == []


# Verifies: record appends one JSON line per read under the log directory and
# never raises on an unparseable command.
def test_record_writes_jsonl(tmp_path, monkeypatch):
    p = _src(tmp_path)
    monkeypatch.setattr(readlog, 'LOG_DIR', tmp_path / 'log')
    assert readlog.record(f'sed -n 2,4p {p}', '/', 'sess-1') == 1
    assert readlog.record("sed -n '1,2p", '/', 'sess-1') == 0
    (log,) = (tmp_path / 'log').iterdir()
    e = json.loads(log.read_text().splitlines()[0])
    assert (e['path'], e['ls'], e['le'], e['session']) == (str(p), 2, 4, 'sess-1')

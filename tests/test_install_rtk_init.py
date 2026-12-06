"""Tests for install.py's rtk init step: it must never wait on a hidden prompt.

rtk's output is captured by the installer, so any prompt it prints is invisible.
If rtk inherits a terminal stdin it blocks until someone types, which looked
like a hung install (seen with rtk 1.3.0's custom-filter trust prompt).
"""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALLER = REPO_ROOT / 'install.py'

FAKE_RTK = '''#!{python}
import pathlib, sys, time
args = sys.argv[1:]
if args[:2] == ["init", "--help"]:
    print("Options:\\n  --auto-patch\\n" + ({has_flag!r} and "  --no-trust-filters\\n" or ""))
    sys.exit(0)
pathlib.Path(__file__).with_suffix(".args").write_text(" ".join(args))
mode = {mode!r}
if mode == "prompt":
    print("? Trust 1 untrusted custom filter(s)? [y/N] ", end="", flush=True)
    sys.stdin.readline()
    sys.exit(0)
if mode == "sleep":
    time.sleep(30)
if mode == "fail":
    print("failure reported on stdout")
    sys.exit(2)
'''


def _fake_rtk(tmp_path, mode="prompt", has_flag=True):
    bindir = tmp_path / 'bin'
    bindir.mkdir(exist_ok=True)
    rtk = bindir / 'rtk'
    rtk.write_text(FAKE_RTK.format(python=sys.executable, mode=mode, has_flag=has_flag))
    rtk.chmod(0o755)
    return rtk


def _recorded_args(rtk):
    return rtk.with_suffix('.args').read_text().split()


@pytest.fixture
def install(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    spec = importlib.util.spec_from_file_location('cch_install', INSTALLER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_rtk_init_does_not_wait_on_an_open_terminal_stdin(tmp_path):
    """The installer's own stdin stays open and silent, like a terminal nobody
    types into. rtk must not inherit it."""
    rtk = _fake_rtk(tmp_path, mode="prompt")
    env = dict(os.environ, HOME=str(tmp_path),
               PATH=f"{rtk.parent}{os.pathsep}{os.environ.get('PATH', '')}")
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('cch_install', {str(INSTALLER)!r})\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "sys.exit(0 if m._rtk_init() else 1)\n"
    )
    proc = subprocess.Popen([sys.executable, '-c', code], env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        pytest.fail("rtk init blocked on the installer's stdin (hidden prompt)")
    finally:
        proc.stdin.close()
    assert proc.returncode == 0, proc.stdout.read().decode() + proc.stderr.read().decode()
    assert _recorded_args(rtk) == ['init', '-g', '--auto-patch', '--no-trust-filters']


def test_rtk_without_the_flag_is_not_passed_it(install, tmp_path, monkeypatch, capsys):
    rtk = _fake_rtk(tmp_path, mode="ok", has_flag=False)
    monkeypatch.setattr(install.shutil, 'which', lambda name: str(rtk))
    assert install._rtk_init() is True
    assert _recorded_args(rtk) == ['init', '-g', '--auto-patch']
    assert 'INIT  rtk init -g --auto-patch' in capsys.readouterr().out


def test_rtk_init_that_never_returns_times_out(install, tmp_path, monkeypatch, capsys):
    rtk = _fake_rtk(tmp_path, mode="sleep")
    monkeypatch.setattr(install.shutil, 'which', lambda name: str(rtk))
    monkeypatch.setattr(install, 'RTK_INIT_TIMEOUT_S', 1)
    assert install._rtk_init() is False
    assert 'timed out after 1s' in capsys.readouterr().out


def test_rtk_init_failure_shows_stdout_when_stderr_is_empty(install, tmp_path, monkeypatch, capsys):
    rtk = _fake_rtk(tmp_path, mode="fail")
    monkeypatch.setattr(install.shutil, 'which', lambda name: str(rtk))
    assert install._rtk_init() is False
    assert 'failure reported on stdout' in capsys.readouterr().out

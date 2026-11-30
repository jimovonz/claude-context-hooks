"""Append-only log of which source line ranges a session has read.

The cache wrapper sees every Bash command, and in this environment every file
read is a Bash command, so it can record reads without the agent's help. Each
event is one JSON line in ~/.cache/cairn/readlog/YYYY-MM-DD.jsonl:

    {"ts": 1764543210.1, "session": "...", "path": "/abs/file.cpp", "ls": 860, "le": 1032, "via": "sed"}

Consumers (cairn.readlog) map ranges to graph symbols: a memory about a symbol
whose lines were read is recorded with evidence "read", and a review can list
the changed symbols nobody read. Recording is best-effort: an unparsed command
is simply not logged.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import time
from pathlib import Path
from typing import Optional

LOG_DIR = Path(os.environ.get("CAIRN_READLOG_DIR", str(Path.home() / ".cache" / "cairn" / "readlog")))
SOURCE_EXTS = {".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".ipp", ".py", ".js", ".ts",
               ".tsx", ".jsx", ".go", ".rs", ".java", ".kt", ".cs", ".rb", ".php", ".swift", ".m",
               ".mm", ".sv", ".v", ".vhd", ".lua", ".sh", ".msg", ".srv", ".action", ".proto"}
_ASSIGN = re.compile(r"^([A-Za-z_]\w*)=(\S*)$")


def _expand(tok: str, env: dict) -> str:
    def sub(m):
        name = m.group(1) or m.group(2)
        return env.get(name, os.environ.get(name, m.group(0)))
    return re.sub(r"\$\{(\w+)\}|\$(\w+)", sub, tok)


def _segments(command: str):
    """Split on newlines, ';' and '&&' / '||' outside quotes; keep only the
    first command of a pipeline (the one that reads the file)."""
    out, cur, q = [], [], None
    i = 0
    while i < len(command):
        c = command[i]
        if q:
            cur.append(c)
            if c == q:
                q = None
        elif c in "'\"":
            q = c; cur.append(c)
        elif c in "\n;" or command.startswith("&&", i) or command.startswith("||", i):
            out.append("".join(cur)); cur = []
            if c in "&|":
                i += 1
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return [s.split("|", 1)[0].strip() if "'" not in s and '"' not in s else s.strip() for s in out if s.strip()]


def _line_count(p: Path) -> int:
    try:
        with open(p, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def parse_reads(command: str, cwd: str):
    """[(abs_path, ls, le, via)] for the source-file reads in a command."""
    env: dict = {}
    reads = []
    for seg in _segments(command):
        try:
            toks = shlex.split(seg)
        except ValueError:
            continue
        while toks and _ASSIGN.match(toks[0]):
            k, v = _ASSIGN.match(toks[0]).groups()
            env[k] = _expand(v, env)
            toks = toks[1:]
        if not toks:
            continue
        if toks[0] == "rtk" and len(toks) > 1:
            toks = toks[1:]
        toks = [_expand(t, env) for t in toks]
        cmd = os.path.basename(toks[0])
        if cmd == "cd" and len(toks) > 1:
            cwd = toks[1] if os.path.isabs(toks[1]) else os.path.join(cwd, toks[1])
            continue
        files = []
        rng = None
        if cmd == "sed" and "-n" in toks:
            args = [t for t in toks[1:] if t != "-n"]
            for a in args:
                m = re.fullmatch(r"(\d+)(?:,(\d+))?p", a)
                if m and rng is None:
                    rng = (int(m.group(1)), int(m.group(2) or m.group(1)))
                elif not a.startswith("-"):
                    files.append(a)
            via = "sed"
        elif cmd in ("cat", "nl", "bat", "batcat"):
            files = [t for t in toks[1:] if not t.startswith("-")]
            via = "cat"
        elif cmd == "head":
            n, rest, skip = 10, [], False
            for j, t in enumerate(toks[1:], 1):
                if skip:
                    skip = False; continue
                m = re.fullmatch(r"-n?(\d+)", t) or (re.fullmatch(r"-n", t) and None)
                if t == "-n" and j + 1 < len(toks):
                    n = int(toks[j + 1]) if toks[j + 1].isdigit() else n; skip = True
                elif m:
                    n = int(m.group(1))
                elif not t.startswith("-"):
                    rest.append(t)
            files, rng, via = rest, (1, n), "head"
        else:
            continue
        for f in files:
            p = Path(f if os.path.isabs(f) else os.path.join(cwd, f))
            if p.suffix.lower() not in SOURCE_EXTS or not p.is_file():
                continue
            ls, le = rng if rng else (1, _line_count(p))
            reads.append((str(p.resolve()), ls, le, via))
    return reads


def record(command: str, cwd: str, session: Optional[str] = None) -> int:
    """Log the reads in a command. Never raises."""
    try:
        reads = parse_reads(command, cwd)
        if not reads:
            return 0
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        now = time.time()
        with open(LOG_DIR / time.strftime("%Y-%m-%d.jsonl", time.localtime(now)), "a") as f:
            for p, ls, le, via in reads:
                f.write(json.dumps({"ts": round(now, 2), "session": session or "", "path": p,
                                    "ls": ls, "le": le, "via": via}) + "\n")
        return len(reads)
    except Exception:
        return 0

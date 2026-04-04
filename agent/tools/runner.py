# agent/tools/runner.py
from __future__ import annotations

import re
import subprocess
from typing import Tuple

from agent.tools.schemas import ToolResult


# ---------------------------
# Redaction
# ---------------------------

_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 _-]+-----.*?-----END [A-Z0-9 _-]+-----",
    flags=re.DOTALL,
)

# Matches common secret assignments like:
# token=..., api_key: "...", password = '...'
_SECRET_KV_RE = re.compile(
    r"(?i)\b(api[-_]?key|token|secret|password)\b\s*[:=]\s*([\"']?)[^\s\"']+\2"
)

# Matches Authorization: Bearer <token>
_BEARER_RE = re.compile(r"(?i)\bAuthorization\s*:\s*Bearer\s+[A-Za-z0-9._~-]+\b")


def redact(text: str) -> str:
    if not text:
        return text

    text = _PEM_BLOCK_RE.sub("[REDACTED_PEM_BLOCK]", text)
    text = _BEARER_RE.sub("Authorization: Bearer [REDACTED_TOKEN]", text)

    def _kv_repl(m: re.Match) -> str:
        key = m.group(1)
        sep = ":" if ":" in m.group(0) else "="
        return f"{key}{sep}[REDACTED]"

    text = _SECRET_KV_RE.sub(_kv_repl, text)
    return text


# ---------------------------
# Truncation (max bytes TOTAL)
# ---------------------------

def _truncate_to_bytes(s: str, max_bytes: int) -> str:
    if max_bytes <= 0 or not s:
        return ""
    b = s.encode("utf-8", errors="replace")
    if len(b) <= max_bytes:
        return s
    return b[:max_bytes].decode("utf-8", errors="ignore")


def _truncate_stdout_stderr(stdout: str, stderr: str, max_output_bytes: int) -> Tuple[str, str, bool]:
    """
    Truncate stdout/stderr so that (stdout_bytes + stderr_bytes) <= max_output_bytes.
    We try to keep both by allocating budgets fairly, then rebalancing.
    """
    if max_output_bytes <= 0:
        return "", "", (bool(stdout) or bool(stderr))

    out_b = stdout.encode("utf-8", errors="replace")
    err_b = stderr.encode("utf-8", errors="replace")
    total = len(out_b) + len(err_b)

    if total <= max_output_bytes:
        return stdout, stderr, False

    # Start with a 50/50 split, then reallocate unused budget to the other stream.
    out_budget = max_output_bytes // 2
    err_budget = max_output_bytes - out_budget

    out_used = min(len(out_b), out_budget)
    err_used = min(len(err_b), err_budget)

    remaining = max_output_bytes - (out_used + err_used)
    if remaining > 0:
        # Give remaining bytes to whichever stream still has more data.
        if len(out_b) - out_used > 0:
            give = min(remaining, len(out_b) - out_used)
            out_used += give
            remaining -= give
        if remaining > 0 and len(err_b) - err_used > 0:
            give = min(remaining, len(err_b) - err_used)
            err_used += give
            remaining -= give

    out_trunc = out_b[:out_used].decode("utf-8", errors="ignore")
    err_trunc = err_b[:err_used].decode("utf-8", errors="ignore")
    return out_trunc, err_trunc, True


# ---------------------------
# Runner
# ---------------------------

def run_command(cmd: list[str], timeout_s: int, max_output_bytes: int) -> ToolResult:
    """
    Execute a command list safely:
      - shell=False
      - timeout
      - capture stdout/stderr
      - redact sensitive patterns
      - truncate output to max_output_bytes total (stdout + stderr)
    """
    if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x for x in cmd):
        raise ValueError("cmd must be a non-empty list[str]")

    if timeout_s <= 0:
        raise ValueError("timeout_s must be positive")

    if max_output_bytes < 0:
        raise ValueError("max_output_bytes must be >= 0")

    try:
        proc = subprocess.run(
            cmd,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        stdout = redact(proc.stdout or "")
        stderr = redact(proc.stderr or "")

        stdout, stderr, truncated = _truncate_stdout_stderr(stdout, stderr, max_output_bytes)

        return ToolResult(
            stdout=stdout,
            stderr=stderr,
            exit_code=int(proc.returncode),
            truncated=truncated,
        )

    except subprocess.TimeoutExpired as e:
        stdout = redact((e.stdout or "") if isinstance(e.stdout, str) else "")
        stderr = redact((e.stderr or "") if isinstance(e.stderr, str) else "")
        msg = f"Command timed out after {timeout_s}s: {cmd!r}"
        stderr = (stderr + ("\n" if stderr else "") + msg)

        stdout, stderr, truncated = _truncate_stdout_stderr(stdout, stderr, max_output_bytes)

        # 124 is a common timeout exit code convention
        return ToolResult(stdout=stdout, stderr=stderr, exit_code=124, truncated=truncated)

    except FileNotFoundError as e:
        msg = f"Command not found: {cmd[0]} ({e})"
        stdout, stderr, truncated = _truncate_stdout_stderr("", msg, max_output_bytes)
        # 127 is a common "command not found" exit code convention
        return ToolResult(stdout=stdout, stderr=stderr, exit_code=127, truncated=truncated)

    except Exception as e:
        msg = f"Runner error executing {cmd!r}: {e}"
        stdout, stderr, truncated = _truncate_stdout_stderr("", msg, max_output_bytes)
        return ToolResult(stdout=stdout, stderr=stderr, exit_code=1, truncated=truncated)
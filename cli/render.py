# cli/render.py
from __future__ import annotations

import json
from typing import Any, Optional

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.text import Text
    from rich import box
    RICH = True
except Exception:
    RICH = False
    Console = None  # type: ignore


def _safe_json(obj: Any) -> str:
    try:
        return json.dumps(obj, indent=2, sort_keys=True)
    except Exception:
        return str(obj)


class LifecycleRenderer:
    """
    CLI-side lifecycle rendering.
    Works with Rich if available, falls back to plain prints.
    """
    def __init__(self) -> None:
        self.console = Console() if RICH else None
        self._current_status: Optional[Any] = None  # rich.status.Status
        self._last_state: Optional[str] = None

    def _print(self, s: str) -> None:
        if RICH and self.console:
            self.console.print(s)
        else:
            print(s)

    def set_state(self, label: str) -> None:
        # Keep state changes minimal to avoid spam.
        if label == self._last_state:
            return
        self._last_state = label

        if RICH and self.console:
            # lazy import to avoid hard dep
            from rich.status import Status
            if self._current_status is None:
                self._current_status = Status(label, spinner="dots", console=self.console)
                self._current_status.__enter__()
            else:
                self._current_status.update(label)
        else:
            self._print(f"... {label}")

    def clear_state(self) -> None:
        if self._current_status is not None:
            try:
                self._current_status.__exit__(None, None, None)
            except Exception:
                pass
            self._current_status = None
        self._last_state = None

    def ok(self, msg: str) -> None:
        self._print(f"✓ {msg}")

    def fail(self, msg: str) -> None:
        self._print(f"✗ {msg}")

    def panel(self, title: str, body: Any, border_style: str = "cyan") -> None:
        if RICH and self.console:
            p = Panel(
                _safe_json(body) if not isinstance(body, str) else body,
                title=title,
                border_style=border_style,
                box=box.SQUARE,
            )
            self.console.print(p)
        else:
            self._print(f"\n--- {title} ---\n{_safe_json(body) if not isinstance(body, str) else body}\n")

    def assistant_text(self, text: str) -> None:
        self.clear_state()
        if RICH and self.console:
            self.console.print(Text("\nAssistant\n", style="bold"))
            self.console.print(text)
        else:
            self._print("\nAssistant\n")
            self._print(text)
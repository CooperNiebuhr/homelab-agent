from __future__ import annotations
import json
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class PolicyConfig:
    allowed_tools: list[str]
    default_timeout_s: int
    max_output_bytes: int
    max_tool_calls_per_request: int


def _default_policy_path() -> Path:
    return Path(__file__).resolve().parents[1] / "configs" / "policy.json"


def _parse_policy_json(text: str, path: Path) -> dict[str, object]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid policy config JSON in {path}: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"Invalid policy config: top-level object must be a mapping in {path}")
    return data


def _require_positive_int(
    data: dict[str, object],
    key: str,
    *,
    min_value: int = 1,
    max_value: int | None = None,
) -> int:
    value = data.get(key)
    if not isinstance(value, int):
        raise ValueError(f"Invalid policy config: {key} must be an integer")
    if value < min_value:
        raise ValueError(f"Invalid policy config: {key} must be >= {min_value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"Invalid policy config: {key} must be <= {max_value}")
    return value


def load_policy_config(path: str | Path | None = None) -> PolicyConfig:
    policy_path = Path(path) if path is not None else _default_policy_path()
    try:
        raw = policy_path.read_text(encoding="utf-8")
    except FileNotFoundError as e:
        raise FileNotFoundError(f"Policy config not found: {policy_path}") from e

    data = _parse_policy_json(raw, policy_path)

    tools = data.get("allowed_tools")
    if not isinstance(tools, list) or not all(isinstance(t, str) and t for t in tools):
        raise ValueError("Invalid policy config: allowed_tools must be a list[str]")

    return PolicyConfig(
    allowed_tools=tools,
    default_timeout_s=_require_positive_int(data, "default_timeout_s", min_value=1, max_value=300),
    max_output_bytes=_require_positive_int(data, "max_output_bytes", min_value=1024, max_value=10_485_760),
    max_tool_calls_per_request=_require_positive_int(data, "max_tool_calls_per_request", min_value=1, max_value=20),
)

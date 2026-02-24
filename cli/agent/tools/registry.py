# agent/tools/registry.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Generic, Optional, Type, TypeVar

from pydantic import BaseModel


ArgsT = TypeVar("ArgsT", bound=BaseModel)

# Function that, given validated args, can build the command payload later.
# Keep it generic so you can return list[str] or a richer structure.
CommandBuilder = Callable[[BaseModel], Any]


@dataclass(frozen=True, slots=True)
class ToolSpec(Generic[ArgsT]):
    """
    Definition of a tool: its schema and execution metadata.

    No execution is performed here; command_builder is just metadata for later.
    """
    name: str
    description: str
    args_model: Type[ArgsT]
    command_builder: CommandBuilder
    timeout_override: Optional[float] = None  # seconds, if you want per-tool overrides


class UnknownToolError(KeyError):
    """Raised when a tool name is not registered."""


class ToolRegistrationError(ValueError):
    """Raised when registering an invalid/duplicate tool spec."""


class ToolArgsValidationError(ValueError):
    """Raised when args_json fails schema validation."""


class ToolRegistry:
    """
    Registry mapping tool_name -> ToolSpec.

    API:
      - register(spec)
      - get_spec(tool_name)
      - validate_args(tool_name, args_json) -> (spec, validated_args)
    """

    def __init__(self) -> None:
        self._specs: Dict[str, ToolSpec[Any]] = {}

    def register(self, spec: ToolSpec[Any]) -> None:
        if not spec.name or not spec.name.strip():
            raise ToolRegistrationError("ToolSpec.name must be a non-empty string")

        name = spec.name.strip()

        if name in self._specs:
            raise ToolRegistrationError(f"Tool '{name}' is already registered")

        # Basic sanity: args_model must be a pydantic BaseModel subclass
        if not isinstance(spec.args_model, type) or not issubclass(spec.args_model, BaseModel):
            raise ToolRegistrationError("ToolSpec.args_model must be a pydantic BaseModel subclass")

        # command_builder must be callable (even if you won't use it yet)
        if not callable(spec.command_builder):
            raise ToolRegistrationError("ToolSpec.command_builder must be callable")

        self._specs[name] = spec

    def get_spec(self, tool_name: str) -> ToolSpec[Any]:
        name = (tool_name or "").strip()
        try:
            return self._specs[name]
        except KeyError as e:
            raise UnknownToolError(f"Unknown tool '{name}'") from e

    def validate_args(self, tool_name: str, args_json: Any) -> tuple[ToolSpec[Any], BaseModel]:
        """
        Resolve tool_name, and validate args_json into the tool's args_model.

        - Rejects unknown tools.
        - Rejects non-dict args_json unless the model supports it (we keep it strict here).
        """
        spec = self.get_spec(tool_name)

        if args_json is None:
            args_json = {}

        if not isinstance(args_json, dict):
            raise ToolArgsValidationError("args_json must be an object/dict")

        try:
            validated = spec.args_model.model_validate(args_json)
        except Exception as e:
            # Keep it intentionally simple; upstream can log details if needed.
            raise ToolArgsValidationError(str(e)) from e

        return spec, validated

    def __contains__(self, tool_name: str) -> bool:
        return (tool_name or "").strip() in self._specs

    def list_tools(self) -> list[str]:
        """Optional helper; remove if you want *only* the 3-method API."""
        return sorted(self._specs.keys())
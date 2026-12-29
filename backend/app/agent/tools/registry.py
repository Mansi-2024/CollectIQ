"""Strict typed ToolRegistry for AgentIQ.

SECURITY INVARIANTS:
- Zero raw SQL, shell, filesystem, or arbitrary HTTP tools.
- ExecutionContext (organization_id, user_id, role, request_id) is ALWAYS backend-injected.
- `propose` tools NEVER mutate core business state directly; they queue ApprovalRequest rows.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.exceptions import CollectIQError
from app.models.agent_recovery import AgentToolCall


@dataclass(frozen=True)
class ExecutionContext:
    organization_id: UUID
    user_id: UUID | None
    role: str
    request_id: str | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    permission_level: str  # "read" | "propose"
    description: str
    args_schema: type[BaseModel]
    handler: Callable[[Session, ExecutionContext, BaseModel], dict[str, Any]]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.permission_level not in {"read", "propose"}:
            raise ValueError(f"Unsupported tool permission level: {spec.permission_level}")
        self._tools[spec.name] = spec

    def list_tools(self) -> list[dict[str, str]]:
        return [
            {
                "name": t.name,
                "permission_level": t.permission_level,
                "description": t.description,
            }
            for t in self._tools.values()
        ]

    def execute(
        self,
        db: Session,
        *,
        ctx: ExecutionContext,
        agent_run_id: UUID | None,
        tool_name: str,
        raw_args: dict[str, Any],
    ) -> dict[str, Any]:
        spec = self._tools.get(tool_name)
        if spec is None:
            raise CollectIQError(
                f"Tool '{tool_name}' is not registered or permitted.",
                code="TOOL_NOT_ALLOWED",
                status_code=403,
            )

        started = time.perf_counter()
        validated_args = spec.args_schema.model_validate(raw_args)
        try:
            output = spec.handler(db, ctx, validated_args)
            latency_ms = int((time.perf_counter() - started) * 1000)
            if agent_run_id is not None:
                db.add(
                    AgentToolCall(
                        organization_id=ctx.organization_id,
                        agent_run_id=agent_run_id,
                        tool_name=tool_name,
                        permission_level=spec.permission_level,
                        redacted_args_json=validated_args.model_dump(mode="json"),
                        output_summary_json={"keys": sorted(output.keys())[:10]},
                        status="executed",
                        latency_ms=latency_ms,
                    )
                )
            return output
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            if agent_run_id is not None:
                db.add(
                    AgentToolCall(
                        organization_id=ctx.organization_id,
                        agent_run_id=agent_run_id,
                        tool_name=tool_name,
                        permission_level=spec.permission_level,
                        redacted_args_json=validated_args.model_dump(mode="json"),
                        status="failed",
                        latency_ms=latency_ms,
                        error_message=exc.__class__.__name__,
                    )
                )
            raise

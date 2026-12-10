"""MCP Tasks (extension io.modelcontextprotocol/tasks), built on our own job store.

The MCP Python SDK 2.x no longer ships Tasks, so this is a small hand-rolled version of the spec:
- a client that declares the extension and calls a long tool (detonate_url) gets a task id at once
  ({"resultType": "task", "taskId": ..., "status": "working"}) instead of waiting;
- tasks/get reports working -> completed (with the tool's normal result), failed or cancelled;
- tasks/cancel stops the check.
Clients without the extension get a normal tool call, so nothing breaks for them.
Each task is one job in app/jobs.py, the same store POST /check uses.
"""

import json
from datetime import UTC, datetime
from typing import Any

import mcp_types as types
from mcp.server.mcpserver import Extension, MethodBinding
from mcp.shared.exceptions import MCPError

from app.jobs import KEEP_SECONDS, jobs

TASKS = "io.modelcontextprotocol/tasks"
POLL_MS = 1000


class TaskParams(types.RequestParams):
    task_id: str  # taskId on the wire


def iso(timestamp=None):
    when = datetime.now(UTC) if timestamp is None else datetime.fromtimestamp(timestamp, UTC)
    return when.isoformat(timespec="seconds").replace("+00:00", "Z")


def tool_result(verdict):
    """The same CallToolResult the tool itself would have returned."""
    return {"content": [{"type": "text", "text": json.dumps(verdict, ensure_ascii=False)}],
            "structuredContent": verdict, "isError": False}


def task_state(job):
    """The task as the spec's DetailedTask: base fields, plus result/error when finished."""
    task = {"taskId": job.id, "createdAt": job.mcp_created, "lastUpdatedAt": iso(),
            "ttlMs": KEEP_SECONDS * 1000, "pollIntervalMs": POLL_MS}
    if not job.done:
        latest = next((data for name, data in reversed(job.events) if name in ("hop", "step")), None)
        message = latest and (latest.get("url") or f"{latest.get('helper')} {latest.get('status')}")
        return {**task, "status": "working", "statusMessage": message or "starting"}
    name, data = job.events[-1]
    if name == "verdict":
        return {**task, "status": "completed", "result": tool_result(job.mcp_shape(data))}
    if name == "cancelled":
        return {**task, "status": "cancelled"}
    return {**task, "status": "failed", "error": {"code": types.INTERNAL_ERROR, "message": data.get("error", "failed")}}


def client_declared(ctx, identifier):
    capabilities = ctx.session.client_capabilities
    return bool(capabilities and capabilities.extensions and identifier in capabilities.extensions)


def find(params):
    job = jobs.get(params.task_id)
    if job is None or not hasattr(job, "mcp_created"):
        raise MCPError(types.INVALID_PARAMS, f"Unknown task {params.task_id!r}")
    return job


async def get_task(ctx, params: TaskParams):
    return {"resultType": "complete", **task_state(find(params))}


async def cancel_task(ctx, params: TaskParams):
    job = find(params)
    if not job.done:
        job.task.cancel()
        await job.finish("cancelled", {})
    return {"resultType": "complete"}


class TasksExtension(Extension):
    identifier = TASKS

    def __init__(self, starters=None, shape=lambda verdict: verdict):
        """starters: tool name -> function(arguments) that starts a job. shape: verdict -> tool result."""
        self.starters = starters or {}
        self.shape = shape

    def methods(self):
        return [MethodBinding("tasks/get", TaskParams, get_task),
                MethodBinding("tasks/cancel", TaskParams, cancel_task)]

    async def intercept_tool_call(self, params, ctx, call_next) -> Any:
        start = self.starters.get(params.name)
        if start is None or not client_declared(ctx, TASKS):
            return await call_next(ctx)  # a normal, blocking tool call
        try:
            job = start(params.arguments or {})
        except ValueError:
            return await call_next(ctx)  # bad input: let the tool report the error the usual way
        job.mcp_created, job.mcp_shape = iso(), self.shape
        return {"resultType": "task", **task_state(job)}

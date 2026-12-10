"""The MCP server: five tools, detonate_url as an MCP Task, rescue_steps by elicitation, Skills over MCP.

Offline, with the same fake sandbox and fake Claude as test_orchestrator.py. Most tests talk to the
server in-process with the SDK's own Client; the last ones go through HTTP at /mcp.
"""

import asyncio
import base64
import hashlib
from typing import Any, Literal

import mcp_types as types
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.extension import ClientExtension, ResultClaim, advertise
from pydantic import ConfigDict, Field

from app.main import app
from app.mcp_server import mcp
from app.mcp_skills import SKILLS, SKILLS_DIR
from app.mcp_tasks import TASKS
from tests.test_orchestrator import (DEMO, SMS, SMS_LINK, classifier, codes, quickship_sandbox, use_claude,
                                     use_real_domain_checks, use_sandbox)

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def fakes():
    use_real_domain_checks()
    use_sandbox(quickship_sandbox)
    use_claude(haiku=classifier("url", "safe", urls=[SMS_LINK]))
    yield
    app.dependency_overrides.clear()


def b64(name):
    return base64.b64encode((DEMO / "files" / name).read_bytes()).decode()


# ---------------------------------------------------------------- the tools


async def test_lists_the_five_tools_and_none_can_pay():
    async with Client(mcp) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert set(tools) == {"detonate_url", "check_bill", "scan_contract", "guardian_verdict", "rescue_steps"}
    for tool in tools.values():
        assert not any(word in tool.name for word in ("pay", "approve", "transfer", "send"))
    assert tools["detonate_url"].input_schema["required"] == ["url"]
    assert tools["check_bill"].input_schema["properties"]["content_type"]["enum"] == [
        "application/pdf", "image/png", "image/jpeg"]
    assert "answer" not in tools["rescue_steps"].input_schema["properties"]  # filled by asking the user


async def test_detonate_url_gives_the_guardian_verdict_with_progress():
    progress = []

    async def show(done, total, message):
        progress.append(message)

    async with Client(mcp) as client:
        result = await client.call_tool("detonate_url", {"url": SMS_LINK}, progress_callback=show)
    verdict = result.structured_content
    assert not result.is_error
    assert verdict["level"] == "danger" and verdict["rule_override"] is True  # the fake AI said safe
    assert {"link.card_and_otp_together", "domain.look_alike"} <= codes(verdict)
    hops = [e for e in verdict["evidence"] if e["type"] == "hop"]
    assert len(hops) == 3 and not any("screenshot" in hop for hop in hops)  # no images for Claude
    assert any(message.startswith("Page 3: ") for message in progress)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "not a link"])
async def test_detonate_url_refuses_non_web_links(url):
    async with Client(mcp) as client:
        result = await client.call_tool("detonate_url", {"url": url})
    assert result.is_error
    assert "only http and https links can be checked" in result.content[0].text


async def test_check_bill_sample_3_blocks():
    async with Client(mcp) as client:
        result = await client.call_tool("check_bill", {"file_base64": b64("invoice_qr_mismatch.pdf"),
                                                       "content_type": "application/pdf"})
    assert result.structured_content["level"] == "block"


async def test_scan_contract_sample_5_finds_the_trap_clauses():
    async with Client(mcp) as client:
        result = await client.call_tool("scan_contract", {"file_base64": b64("rental_agreement_unfair.pdf")})
    verdict = result.structured_content
    assert verdict["level"] == "danger"
    clauses = [e for e in verdict["evidence"] if e["type"] == "clause"]
    assert {"c_009", "c_010", "c_011"} <= {c["clause_id"] for c in clauses}
    assert all(c["boxes"] for c in clauses)


@pytest.mark.parametrize("file_base64, problem", [
    ("not base64!", "not valid base64"),
    ("", "The file is empty"),
    (base64.b64encode(b"x" * (10 * 1024 * 1024 + 1)).decode(), "larger than 10 MB"),
])
async def test_bad_files_get_a_clear_error(file_base64, problem):
    async with Client(mcp) as client:
        result = await client.call_tool("scan_contract", {"file_base64": file_base64})
    assert result.is_error and problem in result.content[0].text


async def test_guardian_verdict_is_rules_only():
    sent = use_claude()  # records every Claude request
    async with Client(mcp) as client:
        result = await client.call_tool("guardian_verdict", {"text": SMS})
    verdict = result.structured_content
    assert verdict["level"] == "caution"  # pressure + pay-by-link; opening the link is detonate_url's job
    assert {"text.urgent_pressure", "text.pay_by_link"} <= codes(verdict)
    assert sent == []  # no AI at all


# ---------------------------------------------------------------- rescue_steps and elicitation


def answering(already_acted=None, action="accept"):
    asked = []

    async def callback(context, params):
        asked.append(params.message)
        content = None if already_acted is None else {"already_acted": already_acted}
        return types.ElicitResult(action=action, content=content)

    return callback, asked


async def rescue(language="en", arguments=None, **answer):
    callback, asked = answering(**answer)
    async with Client(mcp, elicitation_callback=callback) as client:
        result = await client.call_tool("rescue_steps", {"language": language, **(arguments or {})})
    return result.structured_content, asked


async def test_rescue_asks_and_yes_gives_the_seven_steps():
    plan, asked = await rescue(already_acted=True)
    assert asked == ["Did you already share an OTP, send money, or install an app?"]
    assert [step["id"] for step in plan["steps"]] == [
        "call_1930", "report_online", "block_bank", "change_pins", "remove_apps", "report_number", "save_proof"]
    assert plan["steps"][0]["phone"] == "1930"
    assert plan["steps"][1]["url"] == "https://cybercrime.gov.in"
    assert plan["steps"][5]["url"] == "https://sancharsaathi.gov.in"


async def test_rescue_no_gives_the_stay_safe_advice():
    plan, _ = await rescue(already_acted=False)
    assert plan["steps"] == [] and plan["advice"].startswith("Good. Don’t open the link")


@pytest.mark.parametrize("action", ["decline", "cancel"])
async def test_rescue_without_an_answer_gives_the_steps(action):
    plan, _ = await rescue(action=action)
    assert len(plan["steps"]) == 7  # the safer default


async def test_rescue_does_not_ask_when_the_answer_is_given():
    plan, asked = await rescue(arguments={"already_acted": False})
    assert asked == [] and plan["steps"] == []


async def test_rescue_in_hindi():
    plan, asked = await rescue(language="hi", already_acted=True)
    assert asked == ["क्या आपने पहले ही OTP बताया, पैसे भेजे या कोई ऐप इंस्टॉल किया?"]
    assert plan["steps"][0]["title"] == "अभी 1930 पर कॉल करें" and plan["steps"][0]["phone"] == "1930"


async def test_rescue_for_a_client_that_cannot_ask():
    async with Client(mcp) as client:  # no elicitation_callback
        result = await client.call_tool("rescue_steps", {})
    assert len(result.structured_content["steps"]) == 7


# ---------------------------------------------------------------- detonate_url as an MCP Task


class CreatedTask(types.Result):
    model_config = ConfigDict(extra="allow", populate_by_name=True)
    result_type: Literal["task"] = Field(alias="resultType")
    task_id: str = Field(alias="taskId")
    status: str


class TaskState(types.Result):
    model_config = ConfigDict(extra="allow")


class TasksClient(ClientExtension):
    """A minimal Tasks client: takes the task id, polls tasks/get until it is finished."""

    identifier = TASKS

    def __init__(self):
        self.seen = []  # every status, in order

    def claims(self):
        return [ResultClaim(result_type="task", model=CreatedTask, resolve=self.finish)]

    async def finish(self, created, context):
        self.seen.append(created.status)
        while True:
            state = await get_task(context.session, created.task_id)
            self.seen.append(state["status"])
            if state["status"] == "completed":
                return types.CallToolResult.model_validate(state["result"])
            await asyncio.sleep(0.01)


class AnyParams(types.RequestParams):
    model_config = ConfigDict(extra="allow")


async def send(session, method, **params) -> dict[str, Any]:
    """An extension request (tasks/get, skills/list, ...) and its result as a dict."""
    result = await session.send_request(types.Request(method=method, params=AnyParams(**params)), TaskState)
    return result.model_dump(by_alias=True)


async def get_task(session, task_id):
    return await send(session, "tasks/get", taskId=task_id)


async def test_detonate_url_runs_as_a_task():
    tasks = TasksClient()
    async with Client(mcp, extensions=[tasks]) as client:
        result = await client.call_tool("detonate_url", {"url": SMS_LINK})
    assert tasks.seen[0] == "working" and tasks.seen[-1] == "completed"
    assert result.structured_content["level"] == "danger"
    assert not any("screenshot" in e for e in result.structured_content["evidence"])


async def test_a_task_can_be_cancelled_and_unknown_tasks_are_refused():
    use_sandbox(lambda request: asyncio.sleep(60))  # never answers
    async with Client(mcp, extensions=[TasksClient()]) as client:
        created = await client.session.call_tool("detonate_url", {"url": SMS_LINK}, allow_claimed=True)
        task_id = created.task_id
        await send(client.session, "tasks/cancel", taskId=task_id)
        assert (await get_task(client.session, task_id))["status"] == "cancelled"
        with pytest.raises(Exception, match="Unknown task"):
            await get_task(client.session, "nope")


async def test_without_the_tasks_extension_it_is_a_normal_call():
    async with Client(mcp) as client:
        result = await client.call_tool("detonate_url", {"url": SMS_LINK})
    assert result.structured_content["level"] == "danger"


# ---------------------------------------------------------------- Skills over MCP


async def test_skills_are_listed_with_digests_and_readable():
    async with Client(mcp, extensions=[advertise(SKILLS)]) as client:
        listing = await send(client.session, "skills/list")
        skills = {s["frontmatter"]["name"]: s for s in listing["skills"]}
        assert set(skills) == {"contract-traps", "detonate-ai"}

        traps = skills["contract-traps"]
        files = {r["uri"]: r for r in traps["resources"]}
        assert set(files) == {"skill://contract-traps/SKILL.md", "skill://contract-traps/traps.toml"}
        data = (SKILLS_DIR / "contract-traps" / "traps.toml").read_bytes()
        assert files["skill://contract-traps/traps.toml"]["digest"] == "sha256:" + hashlib.sha256(data).hexdigest()

        got = await send(client.session, "skills/get", uri="skill://detonate-ai/SKILL.md")
        assert got["skill"]["frontmatter"]["name"] == "detonate-ai"

        text = (await client.read_resource("skill://detonate-ai/SKILL.md")).contents[0].text
        assert "untrusted data" in text


# ---------------------------------------------------------------- over HTTP at /mcp

INITIALIZE = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                         "clientInfo": {"name": "test", "version": "1"}}}
HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


def test_http_endpoint_answers_local_clients():
    with TestClient(app, base_url="http://localhost:8001") as client:
        response = client.post("/mcp", json=INITIALIZE, headers=HEADERS)
        assert response.status_code == 200, response.text
        assert "detonate-ai" in response.text
        assert client.get("/health").json() == {"status": "ok"}  # the API still works next to it


def test_http_endpoint_refuses_other_host_names():
    with TestClient(app, base_url="http://evil.example") as client:
        assert client.post("/mcp", json=INITIALIZE, headers=HEADERS).status_code == 421

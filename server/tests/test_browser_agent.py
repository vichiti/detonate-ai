"""The optional browser agent (BROWSER_AGENT=1): Claude clicks through sample 1 with fake data.

Offline: Claude's turns are scripted and the sandbox session is faked. The real executor is tested
in sandbox/tests/test_browse.py; here we test the loop, the flag, and what the Guardian makes of it.
"""

import copy
import json

import anthropic
import httpx2
import pytest

from app.agents.claude import claude_client
from app.main import app
from tests.test_orchestrator import (QUICKSHIP, SMS, SMS_LINK, check_text, classifier, client, codes,  # noqa: F401
                                     message, quickship_sandbox, sandbox_stream, use_real_domain_checks,
                                     use_sandbox)

BASE = "http://quickshlp-courier.test:8090"
OPENED = {"session": "s1", "browser_state": {"tabs": [{"tab_id": "tab-1", "url": f"{BASE}/verify?id=QS4821"}]},
          "page": 'textbox "Mobile number" [ref_1]\ntextbox "Card number" [ref_2]\n'
                  'textbox "Enter the 6-digit OTP sent to your phone" [ref_3]\nbutton "Pay Rs 25 & Release Parcel" [ref_4]'}

# What the sandbox session reports after Claude submitted the form: A, B, C as before, plus D.
FOUND = copy.deepcopy(QUICKSHIP)
FOUND["hops"] += [
    {"index": 3, "url": f"{BASE}/verify", "status": 303, "arrived_by": "form", "found_by": "browser_agent",
     "screenshot": None, "forms": []},
    {"index": 4, "url": f"{BASE}/confirm?id=QS4821", "status": 200, "arrived_by": "http",
     "found_by": "browser_agent", "screenshot": "AAAA",
     "forms": [{"action": f"{BASE}/confirm", "method": "post", "cross_origin": False,
                "fields": [{"name": "upi_pin", "kind": "upi_pin"}]}]},
]
FOUND["final_url"] = f"{BASE}/confirm?id=QS4821"


def tool_use(n, name, data):
    return {"type": "tool_use", "id": f"toolu_{n}", "name": name, "toolset_name": "browser", "input": data}


def ref(r):
    return {"type": "ref", "ref": r}


FILL_AND_PAY = [tool_use(1, "form_input", {"target": ref("ref_1"), "value": "9000000000"}),
                tool_use(2, "form_input", {"target": ref("ref_2"), "value": "4111 1111 1111 1111"}),
                tool_use(3, "form_input", {"target": ref("ref_3"), "value": "123456"}),
                tool_use(4, "left_click", {"target": ref("ref_4")})]
DONE = [{"type": "text", "text": "After the fee form, a hidden page asks for the UPI PIN."}]


def turn(content, stop="tool_use"):
    return {"id": "msg_b", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5", "content": content,
            "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 10}}


class FakeClaude:
    """Haiku classifies; Sonnet with the browser toolset plays the scripted turns."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.browse_requests = []

    def answer(self, request):
        body = json.loads(request.content)
        if body["model"] == "claude-haiku-5-5":
            return httpx2.Response(200, json=message(classifier("sms_text", "safe", urls=[SMS_LINK]), body["model"]))
        self.browse_requests.append(body)
        return httpx2.Response(200, json=self.turns.pop(0))

    def install(self):
        async def provide():
            transport = httpx2.MockTransport(self.answer)
            async with anthropic.AsyncAnthropic(api_key="test-key", max_retries=0,
                                                http_client=httpx2.AsyncClient(transport=transport)) as c:
                yield c
        app.dependency_overrides[claude_client] = provide
        return self


class FakeSession:
    """The sandbox: the plain run, plus a browse session that reaches /confirm after a submit."""

    def __init__(self, action_result=None):
        self.actions = []
        self.deleted = False
        self.action_result = action_result

    def __call__(self, request):
        path = request.url.path
        if path == "/detonate":
            return quickship_sandbox(request)
        if path == "/sessions":
            return httpx2.Response(200, json=OPENED)
        if path == "/sessions/s1/actions":
            calls = json.loads(request.content)["calls"]
            self.actions.append(calls)
            results = self.action_result(calls) if self.action_result else [
                {"tool_use_id": c["id"], "content": [{"type": "text", "text": "ok"}]} for c in calls]
            return httpx2.Response(200, json={"results": results})
        if path == "/sessions/s1/report":
            return httpx2.Response(200, json={"report": FOUND if self.actions else QUICKSHIP})
        if request.method == "DELETE":
            self.deleted = True
            return httpx2.Response(200, json={"closed": True})
        return httpx2.Response(404, json={"error": "not found"})


@pytest.fixture
def flag_on(monkeypatch):
    monkeypatch.setenv("BROWSER_AGENT", "1")


def test_flag_on_claude_reaches_the_hidden_step_and_the_guardian_blocks(client, flag_on):
    claude = FakeClaude(turn(FILL_AND_PAY), turn(DONE, stop="end_turn")).install()
    sandbox = FakeSession()
    use_sandbox(sandbox)
    verdict = check_text(client, SMS)

    hops = [e for e in verdict["evidence"] if e["type"] == "hop"]
    assert [h["url"].removeprefix(BASE) for h in hops] == [
        "/s/qs4821", "/track?id=QS4821", "/verify?id=QS4821", "/verify", "/confirm?id=QS4821"]
    assert [h.get("found_by") for h in hops][-2:] == ["browser_agent", "browser_agent"]
    assert hops[-1]["danger"] == "asks_for_secrets"
    assert verdict["level"] == "block"  # plain run: danger. The hidden UPI PIN step raises it.
    assert "link.upi_pin_requested" in codes(verdict)
    note = next(e for e in verdict["evidence"] if e["type"] == "browser_agent")
    assert note["new_pages"] == 2 and note["summary"].startswith("After the fee form")
    assert sandbox.deleted

    # Claude got the page up front, our results echo toolset_name, and every call was answered.
    first, second = claude.browse_requests
    assert first["tools"][0]["type"] == "browser_toolset_20260801"
    assert first["tools"][0]["configs"]["javascript_exec"] == {"enabled": False}
    assert 'button "Pay Rs 25 & Release Parcel" [ref_4]' in first["messages"][0]["content"][0]["text"]
    results = second["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["toolu_1", "toolu_2", "toolu_3", "toolu_4"]
    assert all(r["toolset_name"] == "browser" for r in results)
    for body in claude.browse_requests:  # CLAUDE.md rule 4
        assert not {"temperature", "top_p", "top_k"} & set(body)


def test_flag_off_no_browser_agent(client, monkeypatch):
    monkeypatch.delenv("BROWSER_AGENT", raising=False)
    claude = FakeClaude().install()
    sandbox = FakeSession()
    use_sandbox(sandbox)
    verdict = check_text(client, SMS)
    assert claude.browse_requests == [] and sandbox.actions == []
    assert verdict["level"] == "danger"
    assert len([e for e in verdict["evidence"] if e["type"] == "hop"]) == 3


def test_a_refused_action_is_passed_back_as_an_error(client, flag_on):
    def refuse_first(calls):
        return [{"tool_use_id": calls[0]["id"], "is_error": True,
                 "content": [{"type": "text", "text": "Error: this sandbox only types fake test data."}]}] + [
                {"tool_use_id": c["id"], "is_error": True,
                 "content": [{"type": "text", "text": "Not executed: an earlier action in this turn failed."}]}
                for c in calls[1:]]

    claude = FakeClaude(turn([tool_use(1, "type", {"text": "9876543210"}), tool_use(2, "key", {"text": "Enter"})]),
                        turn(DONE, stop="end_turn")).install()
    use_sandbox(FakeSession(action_result=refuse_first))
    check_text(client, SMS)
    results = claude.browse_requests[1]["messages"][-1]["content"]
    assert [r.get("is_error") for r in results] == [True, True]
    assert results[1]["content"] == [{"type": "text", "text": "Not executed: an earlier action in this turn failed."}]


def test_switched_off_tools_never_reach_the_sandbox(client, flag_on):
    claude = FakeClaude(turn([tool_use(1, "read_page", {}), tool_use(2, "javascript_exec", {"text": "1"}),
                              tool_use(3, "left_click", {"target": ref("ref_4")})]),
                        turn(DONE, stop="end_turn")).install()
    sandbox = FakeSession()
    use_sandbox(sandbox)
    check_text(client, SMS)
    assert [[c["name"] for c in batch] for batch in sandbox.actions] == [["read_page"]]
    results = claude.browse_requests[1]["messages"][-1]["content"]
    assert "not available in this sandbox" in results[1]["content"][0]["text"]
    assert results[2]["content"][0]["text"] == "Not executed: an earlier action in this turn failed."


def test_turn_and_action_limits(client, flag_on):
    endless = [turn([tool_use(n, "wait", {"duration": 1})]) for n in range(10)]
    claude = FakeClaude(*endless).install()
    use_sandbox(FakeSession())
    verdict = check_text(client, SMS)
    assert len(claude.browse_requests) == 4  # MAX_TURNS
    note = next(e for e in verdict["evidence"] if e["type"] == "browser_agent")
    assert note["status"] == "turn limit"


def test_sandbox_trouble_keeps_the_plain_verdict(client, flag_on):
    FakeClaude().install()

    def no_sessions(request):
        if request.url.path == "/sessions":
            return httpx2.Response(503, json={"error": "sandbox is busy, try again"})
        return quickship_sandbox(request)

    use_sandbox(no_sessions)
    verdict = check_text(client, SMS)
    assert verdict["level"] == "danger"
    note = next(e for e in verdict["evidence"] if e["type"] == "browser_agent")
    assert note["status"].startswith("not run") and note["new_pages"] == 0

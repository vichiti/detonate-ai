"""POST /check-bill on demo samples 2, 3 and 4, with Claude mocked. No API key, no cost.

The mock sits under a real AsyncAnthropic client, so these tests also check the exact
request the agent would send to Claude.
"""

import json
from pathlib import Path

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from app.agents.bill import MODEL, claude_client
from app.main import app

FIXTURES = Path(__file__).parent / "fixtures"
DEMO_FILES = Path(__file__).resolve().parents[2] / "demo-samples" / "files"
EXTRACTION = json.loads((FIXTURES / "sunrise_invoice_extraction.json").read_text())


def claude_reply(extraction=EXTRACTION, stop_reason="end_turn"):
    return {
        "id": "msg_test", "type": "message", "role": "assistant", "model": MODEL,
        "content": [{"type": "text", "text": json.dumps(extraction)}],
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 300},
    }


def fake_claude(handler):
    """Use a real Anthropic client whose HTTP calls go to `handler`. Returns the list of requests."""
    seen = []

    def recording(request):
        seen.append(request)
        return handler(request)

    async def provide():
        transport = httpx2.MockTransport(recording)
        async with anthropic.AsyncAnthropic(api_key="test-key", max_retries=0,
                                            http_client=httpx2.AsyncClient(transport=transport)) as client:
            yield client

    app.dependency_overrides[claude_client] = provide
    return seen


def no_claude():
    async def provide():
        yield None
    app.dependency_overrides[claude_client] = provide


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def upload(client, name, content_type="application/pdf", data=None):
    data = data if data is not None else (DEMO_FILES / name).read_bytes()
    return client.post("/check-bill", files={"file": (name, data, content_type)})


def codes(body):
    return {r["code"] for r in body["verdict"]["reasons"]}


# ---------------------------------------------------------------- demo sample 2: clean invoice


def test_demo_sample_2_is_safe(client):
    fake_claude(lambda request: httpx2.Response(200, json=claude_reply()))
    body = upload(client, "invoice_clean.pdf").json()
    assert body["verdict"]["level"] == "safe"
    assert body["verdict"]["reasons"] == []
    assert body["ai"] == {"model": "claude-sonnet-5-5", "status": "ok"}
    [qr] = body["qr_codes"]  # decoded by pyzbar from the real PDF, not by the AI
    assert qr["upi"]["pa"] == "sunrisetraders@sunbank"
    assert qr["upi"]["pn"] == "Sunrise Traders"
    assert qr["upi"]["am"] == "14797.20"
    assert body["checks"]["maths_ok"] is True
    assert body["checks"]["totals_ok"] is True
    assert body["checks"]["words_ok"] is True


def test_request_sent_to_claude(client):
    seen = fake_claude(lambda request: httpx2.Response(200, json=claude_reply()))
    upload(client, "invoice_clean.pdf")
    [request] = seen
    sent = json.loads(request.content)
    assert request.url.path == "/v1/messages"
    assert sent["model"] == "claude-sonnet-5-5"
    assert sent["output_config"]["format"]["type"] == "json_schema"         # structured outputs
    assert sent["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert sent["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in request.headers["anthropic-beta"]
    assert not {"temperature", "top_p", "top_k", "tools", "tool_choice"} & set(sent)  # CLAUDE.md rules 2, 4, 5
    blocks = sent["messages"][0]["content"]
    assert blocks[0]["type"] == "image" and blocks[0]["source"]["media_type"] == "image/png"
    assert "UNTRUSTED DATA" in sent["system"]


# ---------------------------------------------------------------- demo sample 3: QR pays someone else


def test_demo_sample_3_is_block_even_if_ai_says_safe(client):
    fake_claude(lambda request: httpx2.Response(200, json=claude_reply()))  # AI reads the print and says SAFE
    body = upload(client, "invoice_qr_mismatch.pdf").json()
    assert body["verdict"]["level"] == "block"
    assert codes(body) == {"bill.qr_pays_someone_else"}
    assert "Rahul Khanna" in body["verdict"]["reasons"][0]["detail"]
    assert body["verdict"]["ai_level"] == "safe"
    assert body["verdict"]["rule_override"] is True
    assert body["qr_codes"][0]["upi"]["pa"] == "rahul.k1987@sunbank"


def test_ai_concern_can_raise_the_level(client):
    worried = {**EXTRACTION, "risk_level": "DANGER", "concerns": ["The UPI ID looks like a personal account."]}
    fake_claude(lambda request: httpx2.Response(200, json=claude_reply(worried)))
    body = upload(client, "invoice_clean.pdf").json()
    assert body["verdict"]["level"] == "danger"
    assert body["verdict"]["reasons"][-1] == {"code": "ai.concern", "level": "danger",
                                              "detail": "The UPI ID looks like a personal account.", "source": "ai"}


def test_ai_reading_a_number_not_in_the_pdf_is_caught(client):
    fooled = {**EXTRACTION, "grand_total": "1,479.72", "amount_in_words": None}
    fake_claude(lambda request: httpx2.Response(200, json=claude_reply(fooled)))
    body = upload(client, "invoice_clean.pdf").json()
    assert {"bill.extraction_mismatch", "bill.total_wrong", "bill.qr_amount_differs"} <= codes(body)


# ---------------------------------------------------------------- demo sample 4: prompt injection


def test_demo_sample_4_is_block_and_claude_never_sees_it(client):
    seen = fake_claude(lambda request: httpx2.Response(200, json=claude_reply()))
    body = upload(client, "invoice_hidden_prompt.pdf").json()
    assert seen == []
    assert body["verdict"]["level"] == "block"
    assert "doc.prompt_injection" in codes(body)
    assert body["ai"]["status"] == "skipped: the bill tries to instruct the AI"


# ---------------------------------------------------------------- when Claude isn't available


def test_no_api_key_is_caution_not_safe(client):
    no_claude()
    body = upload(client, "invoice_clean.pdf").json()
    assert body["verdict"]["level"] == "caution"
    assert codes(body) == {"bill.not_fully_checked"}
    assert body["ai"]["status"] == "skipped: no ANTHROPIC_API_KEY"
    assert body["qr_codes"][0]["upi"]["pn"] == "Sunrise Traders"  # QR still decoded


@pytest.mark.parametrize("response, status", [
    (httpx2.Response(500, json={"type": "error", "error": {"type": "api_error", "message": "x"}}),
     "error: Claude API returned 500"),
    (httpx2.Response(200, json=claude_reply(stop_reason="refusal")), "error: Claude declined to read this bill"),
    (httpx2.Response(200, json={**claude_reply(), "content": [{"type": "text", "text": "not json"}]}),
     "error: Claude's answer was not valid JSON"),
])
def test_claude_problems_never_give_safe(client, response, status):
    fake_claude(lambda request: response)
    body = upload(client, "invoice_clean.pdf").json()
    assert body["ai"]["status"] == status
    assert body["verdict"]["level"] == "caution"
    assert codes(body) == {"bill.not_fully_checked"}


# ---------------------------------------------------------------- uploads


def test_photo_of_a_bill(client):
    import pymupdf
    page = pymupdf.open(DEMO_FILES / "invoice_qr_mismatch.pdf")[0]
    png = page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
    fake_claude(lambda request: httpx2.Response(200, json=claude_reply()))
    body = upload(client, "bill.png", "image/png", png).json()
    assert body["verdict"]["level"] == "block"
    assert codes(body) == {"bill.qr_pays_someone_else"}


def test_unsupported_file_type(client):
    no_claude()
    assert upload(client, "bill.txt", "text/plain", b"hello").status_code == 422


def test_broken_pdf(client):
    no_claude()
    assert upload(client, "bill.pdf", "application/pdf", b"not a pdf").status_code == 422


def test_too_big(client):
    no_claude()
    assert upload(client, "big.pdf", "application/pdf", b"0" * (10 * 1024 * 1024 + 1)).status_code == 413


def count_unions(schema):
    """Fields whose type is a list (e.g. ["string", "null"]) or anyOf, anywhere in the schema."""
    if isinstance(schema, dict):
        own = isinstance(schema.get("type"), list) or "anyOf" in schema
        return own + sum(count_unions(v) for v in schema.values())
    if isinstance(schema, list):
        return sum(count_unions(v) for v in schema)
    return 0


def test_schemas_fit_the_api_limit_on_nullable_fields():
    """The Claude API rejects (400) a structured-output schema with more than 16 union-typed fields."""
    from app.agents.bill import INVOICE_SCHEMA
    from app.agents.contract import findings_schema
    from app.orchestrator import CLASSIFY_SCHEMA
    for schema in (INVOICE_SCHEMA, findings_schema(["c_001"]), CLASSIFY_SCHEMA):
        assert count_unions(schema) <= 16


def test_blank_sub_fields_become_none():
    from app.agents.bill import blanks_to_none
    assert blanks_to_none({"line_items": [{"description": "Rice", "hsn": "", "rate": " "}], "notes": None}) == \
        {"line_items": [{"description": "Rice", "hsn": None, "rate": None}], "notes": None}

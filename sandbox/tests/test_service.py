"""The sandbox service's streaming mode: hops arrive one by one, then the report."""

import service
from tests.test_detonate import demo_port  # noqa: F401  (pytest fixture)


def test_stream_sends_each_hop_then_the_report(demo_port, monkeypatch):  # noqa: F811
    base = f"http://127.0.0.1:{demo_port}"
    monkeypatch.setattr(service, "ALLOW_PRIVATE", [f"127.0.0.1:{demo_port}"])
    lines = []
    service.stream_detonation(f"{base}/s/qs4821", lines.append)

    assert [line["event"] for line in lines] == ["hop", "hop", "hop", "report"]
    assert [line["hop"] for line in lines[:3]] == [
        {"index": 0, "url": f"{base}/s/qs4821", "arrived_by": "initial"},
        {"index": 1, "url": f"{base}/track?id=QS4821", "arrived_by": "http"},
        {"index": 2, "url": f"{base}/verify?id=QS4821", "arrived_by": "js"},
    ]
    report = lines[-1]["report"]
    assert [h["status"] for h in report["hops"]] == [302, 200, 200]


def test_stream_ends_with_an_error_line_when_the_run_fails(monkeypatch):
    monkeypatch.setattr(service, "ALLOW_PRIVATE", [])
    lines = []
    service.stream_detonation("ftp://not-allowed.example/", lines.append)  # detonate.py refuses it
    assert lines[-1] == {"event": "error", "error": "sandbox run failed"}

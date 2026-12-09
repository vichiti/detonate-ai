"""Link helper: open a link in the sandbox, check its domains, and judge it with rules.py.

Used by POST /detonate (one link, plain JSON) and by the orchestrator (live hops).
"""

import json

import httpx2

from app.guardian.rules import check_link


class SandboxProblem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


async def run_sandbox(sandbox, url, on_hop=None):
    """The sandbox report for url. With on_hop, hops are passed on live as the browser follows them."""
    try:
        if on_hop is None:
            response = await sandbox.post("/detonate", json={"url": url})
            return sandbox_answer(response.status_code, response.json())
        async with sandbox.stream("POST", "/detonate", params={"stream": "1"}, json={"url": url}) as response:
            if response.status_code != 200:
                await response.aread()
                return sandbox_answer(response.status_code, response.json())
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                item = json.loads(line)
                if item.get("event") == "hop":
                    await on_hop(item["hop"])
                elif item.get("event") == "report":
                    return item["report"]
                elif item.get("event") == "error":
                    raise SandboxProblem(502, item.get("error", "sandbox run failed"))
            raise SandboxProblem(502, "sandbox stopped without a report")
    except httpx2.TimeoutException:
        raise SandboxProblem(504, "sandbox did not answer in time")
    except httpx2.HTTPError:
        raise SandboxProblem(502, "sandbox is unavailable")


def sandbox_answer(status, body):
    if status == 200:
        return body
    if status == 400:
        raise SandboxProblem(422, body.get("error", "invalid url"))
    if status in (503, 504):
        raise SandboxProblem(status, body.get("error", "sandbox busy"))
    raise SandboxProblem(502, "sandbox run failed")


async def check_link_url(url, sandbox, checker, on_hop=None, strict=True):
    """Sandbox report + domain checks + verdict.

    strict=False (orchestrator): if the sandbox can't open the link, still return the domain
    checks, with the link marked "not checked fully" (never safe) instead of raising.
    """
    first_host = checker.start(url)  # domain checks run while the sandbox works
    try:
        try:
            report = await run_sandbox(sandbox, url, on_hop)
        except SandboxProblem as problem:
            if strict:
                raise
            report = {"input_url": url, "final_url": None, "timed_out": problem.status == 504,
                      "error": str(problem), "hops": [], "blocked_requests": [], "downloads_blocked": []}
        report["domain_checks"] = await checker.finish(url, report, first_host)
        report["verdict"] = check_link(report).to_dict()  # rules.py has the final say
        return report
    finally:
        first_host.cancel()  # no-op if it already finished

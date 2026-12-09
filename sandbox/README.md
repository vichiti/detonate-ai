# sandbox

Home of the isolated browser that opens suspicious links for the Link Agent:
Playwright Chromium in Docker, with outbound traffic going through mitmproxy.

Rules (from CLAUDE.md):
- runs as a non-root user on a read-only filesystem
- 30 second timeout per page
- private IP ranges are blocked
- downloads are blocked

Not built yet.

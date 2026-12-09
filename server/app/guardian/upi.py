"""Read UPI payment links like upi://pay?pa=shop@bank&pn=Shop&am=100.00"""

from urllib.parse import parse_qs, urlsplit


def parse_upi(link):
    """Return the link's fields as a dict (pa, pn, am, ...), or None if it isn't a UPI pay link."""
    parts = urlsplit(link.strip())
    if parts.scheme.lower() != "upi" or parts.netloc.lower() != "pay":
        return None
    return {key.lower(): values[0] for key, values in parse_qs(parts.query).items()}


def same_name(a, b):
    """Compare names ignoring case and extra spaces."""
    return " ".join(a.lower().split()) == " ".join(b.lower().split())

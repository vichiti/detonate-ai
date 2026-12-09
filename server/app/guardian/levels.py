"""Risk levels, reasons and verdicts."""

from dataclasses import dataclass, field
from enum import IntEnum


class Level(IntEnum):
    """Ordered so that max() picks the riskier one."""

    SAFE = 0      # nothing found
    CAUTION = 1   # something odd: look closer
    DANGER = 2    # very likely a scam
    BLOCK = 3     # do not proceed: it attacks us or is a known threat

    def __str__(self):
        return self.name.lower()

    @property
    def colour(self):
        """The red / amber / green the UI shows."""
        return {0: "green", 1: "amber", 2: "red", 3: "red"}[self.value]


@dataclass(frozen=True)
class Reason:
    code: str            # stable id, e.g. "link.upi_pin_requested" (the UI translates it)
    level: Level
    detail: str          # short English explanation
    source: str = "rule"  # "rule" or "ai"

    def to_dict(self):
        return {"code": self.code, "level": str(self.level), "detail": self.detail, "source": self.source}


@dataclass
class Verdict:
    level: Level
    reasons: list[Reason] = field(default_factory=list)
    ai_level: Level | None = None
    rule_override: bool = False      # the AI said safer; the rules overruled it
    ai_ignored: bool = False         # the item tried to instruct the AI, so its opinion wasn't used

    @classmethod
    def from_reasons(cls, reasons):
        return cls(level=max((r.level for r in reasons), default=Level.SAFE), reasons=list(reasons))

    def to_dict(self):
        return {
            "level": str(self.level),
            "colour": self.level.colour,
            "reasons": [r.to_dict() for r in self.reasons],
            "ai_level": None if self.ai_level is None else str(self.ai_level),
            "rule_override": self.rule_override,
            "ai_ignored": self.ai_ignored,
        }

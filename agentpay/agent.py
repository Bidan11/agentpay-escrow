"""The agents: a buyer with a spending policy and a verifier that checks work.

Two safety ideas from the Stellar agent-payments track are enforced here:

1. **Spending policy** — the buyer agent can never commit more than a
   per-task cap and a rolling daily cap, no matter what it is asked to hire.
   The policy is checked before any funds move on-chain.
2. **Verified release** — the verifier agent only co-signs a release when
   the deliverable matches the hash the worker anchored on-chain *and*
   passes the task's acceptance checks. Checks are deterministic and
   explainable; an LLM judge can be plugged in behind the same interface.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .escrow import Task, deliverable_digest


@dataclass
class SpendingPolicy:
    """Hard caps on what a buyer agent may commit."""

    per_task_cap_xlm: float = 50.0
    daily_cap_xlm: float = 200.0
    _spent: list[tuple[float, float]] = field(default_factory=list)  # (ts, xlm)

    def spent_last_24h(self, now: float | None = None) -> float:
        now = time.time() if now is None else now
        return sum(amount for ts, amount in self._spent if now - ts < 86_400)

    def check(self, budget_xlm: float, now: float | None = None) -> tuple[bool, str]:
        if budget_xlm <= 0:
            return False, "budget must be positive"
        if budget_xlm > self.per_task_cap_xlm:
            return False, (
                f"{budget_xlm} XLM exceeds per-task cap "
                f"{self.per_task_cap_xlm} XLM"
            )
        if self.spent_last_24h(now) + budget_xlm > self.daily_cap_xlm:
            return False, (
                f"daily cap {self.daily_cap_xlm} XLM would be exceeded "
                f"(already committed {self.spent_last_24h(now)} XLM in 24h)"
            )
        return True, "within policy"

    def record(self, budget_xlm: float, now: float | None = None) -> None:
        self._spent.append((time.time() if now is None else now, budget_xlm))


@dataclass
class AcceptanceCriteria:
    """Deterministic checks a deliverable must pass before payment releases."""

    min_words: int = 1
    required_terms: tuple[str, ...] = ()
    forbidden_terms: tuple[str, ...] = ()

    def evaluate(self, deliverable: str) -> tuple[bool, list[str]]:
        reasons: list[str] = []
        words = deliverable.split()
        if len(words) < self.min_words:
            reasons.append(f"only {len(words)} words, need at least {self.min_words}")
        lowered = deliverable.lower()
        for term in self.required_terms:
            if term.lower() not in lowered:
                reasons.append(f"missing required term: {term!r}")
        for term in self.forbidden_terms:
            if term.lower() in lowered:
                reasons.append(f"contains forbidden term: {term!r}")
        return (not reasons), reasons


@dataclass
class Verdict:
    approved: bool
    reasons: list[str]


class VerifierAgent:
    """Co-signs releases only for work that provably matches what was anchored."""

    def verify(self, task: Task, deliverable: str,
               criteria: AcceptanceCriteria,
               anchored_digest: str | None) -> Verdict:
        reasons: list[str] = []
        if anchored_digest is None:
            reasons.append("worker has not anchored a deliverable hash on-chain")
        elif anchored_digest != deliverable_digest(deliverable):
            reasons.append(
                "deliverable does not match the hash anchored on-chain "
                "(work was changed after delivery)"
            )
        passed, check_reasons = criteria.evaluate(deliverable)
        reasons.extend(check_reasons)
        return Verdict(approved=not reasons, reasons=reasons or ["all checks passed"])

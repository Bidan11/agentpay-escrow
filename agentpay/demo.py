"""End-to-end demo on Stellar testnet — run with:  python -m agentpay.demo

Creates three fresh testnet accounts (buyer agent, worker, verifier agent),
then runs two hired tasks through the full escrow lifecycle:

1. Happy path — work delivered, hash anchored on-chain, verifier approves,
   2-of-3 release pays the worker.
2. Refund path — work fails verification, buyer + verifier refund the escrow.

Every transaction hash is printed with a stellar.expert link and saved to
proof/demo-proof.json so judges can verify the run without re-running it.
No real funds are involved; testnet XLM comes from Friendbot.
"""

from __future__ import annotations

import json
import os
import sys

from stellar_sdk import Keypair

from .agent import AcceptanceCriteria, SpendingPolicy, VerifierAgent
from .escrow import Escrow, Task
from .stellar_client import EXPLORER_ACCOUNT, StellarClient

PROOF_PATH = os.path.join(os.path.dirname(__file__), "..", "proof", "demo-proof.json")


def show(label: str, task: Task) -> None:
    tx = task.tx_hashes
    latest = list(tx.values())[-1]
    print(f"  {label:<28} tx {latest[:16]}…  "
          f"https://stellar.expert/explorer/testnet/tx/{latest}")


def main() -> int:
    client = StellarClient()
    escrow = Escrow(client)
    verifier = VerifierAgent()
    policy = SpendingPolicy(per_task_cap_xlm=50, daily_cap_xlm=200)

    print("AgentPay Escrow — agent-to-agent task payments on Stellar testnet\n")
    buyer, worker, arbiter = Keypair.random(), Keypair.random(), Keypair.random()
    for name, kp in [("buyer agent", buyer), ("worker", worker),
                     ("verifier agent", arbiter)]:
        client.fund_with_friendbot(kp.public_key)
        print(f"  {name:<16} {kp.public_key}")
        print(f"  {'':<16} {EXPLORER_ACCOUNT.format(account_id=kp.public_key)}")

    tasks: list[Task] = []

    # -- Task 1: delivered and verified -> worker gets paid ----------------
    print("\nTask 1: buyer hires worker to write a product summary (25 XLM)")
    ok, why = policy.check(25)
    print(f"  spending policy: {'approved' if ok else 'rejected'} ({why})")
    if not ok:
        return 1
    task1 = Task(
        title="Write a product summary",
        description="Summarize AgentPay Escrow in at least 30 words, "
                    "mentioning escrow and Stellar.",
        budget_xlm=25,
        buyer=buyer.public_key, worker=worker.public_key,
        verifier=arbiter.public_key,
    )
    escrow.fund_and_lock(task1, buyer)
    policy.record(25)
    print(f"  escrow account   {task1.escrow_account} (2-of-3, master disabled)")
    show("fund + lock escrow", task1)

    deliverable = (
        "AgentPay Escrow lets AI agents hire each other for small tasks and "
        "pay safely on Stellar: the budget sits in a 2-of-3 multisig escrow "
        "account, the worker anchors a hash of the finished work on-chain, "
        "and a verifier agent releases the payment only after checking the "
        "deliverable against the task criteria."
    )
    escrow.deliver(task1, worker, deliverable)
    show("worker anchors proof hash", task1)

    criteria = AcceptanceCriteria(min_words=30, required_terms=("escrow", "Stellar"))
    verdict = verifier.verify(task1, deliverable, criteria,
                              escrow.anchored_digest(task1))
    print(f"  verifier verdict: {'APPROVED' if verdict.approved else 'REJECTED'} "
          f"({'; '.join(verdict.reasons)})")
    if not verdict.approved:
        return 1
    worker_before = client.balance_xlm(worker.public_key)
    escrow.release(task1, buyer, arbiter)
    show("release (verifier+buyer)", task1)
    worker_after = client.balance_xlm(worker.public_key)
    print(f"  worker balance: {worker_before:.2f} -> {worker_after:.2f} XLM "
          f"(+{worker_after - worker_before:.2f})")
    tasks.append(task1)

    # -- Task 2: bad delivery -> refund ------------------------------------
    print("\nTask 2: buyer hires worker again (10 XLM), delivery fails checks")
    task2 = Task(
        title="Write a launch announcement",
        description="At least 40 words mentioning the launch date.",
        budget_xlm=10,
        buyer=buyer.public_key, worker=worker.public_key,
        verifier=arbiter.public_key,
    )
    escrow.fund_and_lock(task2, buyer)
    policy.record(10)
    show("fund + lock escrow", task2)
    bad_deliverable = "coming soon lol"
    escrow.deliver(task2, worker, bad_deliverable)
    show("worker anchors proof hash", task2)
    verdict2 = verifier.verify(
        task2, bad_deliverable,
        AcceptanceCriteria(min_words=40, required_terms=("launch",)),
        escrow.anchored_digest(task2),
    )
    print(f"  verifier verdict: {'APPROVED' if verdict2.approved else 'REJECTED'} "
          f"({'; '.join(verdict2.reasons)})")
    buyer_before = client.balance_xlm(buyer.public_key)
    escrow.refund(task2, buyer, arbiter)
    show("refund (buyer+verifier)", task2)
    buyer_after = client.balance_xlm(buyer.public_key)
    print(f"  buyer balance: {buyer_before:.2f} -> {buyer_after:.2f} XLM "
          f"(escrow merged back)")
    tasks.append(task2)

    os.makedirs(os.path.dirname(PROOF_PATH), exist_ok=True)
    with open(PROOF_PATH, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "network": "stellar-testnet",
                "accounts": {
                    "buyer_agent": buyer.public_key,
                    "worker": worker.public_key,
                    "verifier_agent": arbiter.public_key,
                },
                "tasks": [t.to_dict() for t in tasks],
            },
            fh, indent=2,
        )
    print(f"\nProof saved to {os.path.normpath(PROOF_PATH)}")
    print("All steps verified on Stellar testnet. No real funds used.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

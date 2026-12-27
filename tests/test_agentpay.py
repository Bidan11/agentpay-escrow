"""Offline unit tests: policy, verification, state machine, tx construction.

Run:  python -m pytest tests/ -q     (no network needed)
"""

import pytest
from stellar_sdk import Account, Keypair

from agentpay.agent import AcceptanceCriteria, SpendingPolicy, VerifierAgent
from agentpay.escrow import Escrow, Task, TaskStatus, deliverable_digest
from agentpay.stellar_client import StellarClient


def make_task(budget=25.0) -> Task:
    return Task(
        title="t", description="d", budget_xlm=budget,
        buyer=Keypair.random().public_key,
        worker=Keypair.random().public_key,
        verifier=Keypair.random().public_key,
    )


# -- spending policy -------------------------------------------------------

def test_policy_allows_within_caps():
    policy = SpendingPolicy(per_task_cap_xlm=50, daily_cap_xlm=200)
    assert policy.check(25)[0]


def test_policy_blocks_over_per_task_cap():
    policy = SpendingPolicy(per_task_cap_xlm=50, daily_cap_xlm=200)
    ok, why = policy.check(51)
    assert not ok and "per-task cap" in why


def test_policy_blocks_over_daily_cap():
    policy = SpendingPolicy(per_task_cap_xlm=50, daily_cap_xlm=60)
    policy.record(50, now=1_000_000)
    ok, why = policy.check(20, now=1_000_100)
    assert not ok and "daily cap" in why
    # ...but the window rolls: a day later the same spend is fine.
    assert policy.check(20, now=1_000_000 + 86_401)[0]


def test_policy_blocks_non_positive():
    assert not SpendingPolicy().check(0)[0]


# -- acceptance criteria + verifier ----------------------------------------

def test_criteria_word_count_and_terms():
    criteria = AcceptanceCriteria(min_words=3, required_terms=("Stellar",))
    assert criteria.evaluate("built on Stellar today")[0]
    passed, reasons = criteria.evaluate("too short")
    assert not passed and len(reasons) == 2


def test_verifier_approves_matching_anchor():
    task = make_task()
    work = "a finished deliverable about Stellar escrow payments"
    verdict = VerifierAgent().verify(
        task, work, AcceptanceCriteria(min_words=3), deliverable_digest(work)
    )
    assert verdict.approved


def test_verifier_rejects_tampered_deliverable():
    task = make_task()
    anchored = deliverable_digest("the original work product here")
    verdict = VerifierAgent().verify(
        task, "swapped work product here now",
        AcceptanceCriteria(min_words=3), anchored,
    )
    assert not verdict.approved
    assert any("does not match" in r for r in verdict.reasons)


def test_verifier_rejects_missing_anchor():
    task = make_task()
    verdict = VerifierAgent().verify(
        task, "some work", AcceptanceCriteria(), anchored_digest=None
    )
    assert not verdict.approved


# -- transaction construction (offline XDR checks) --------------------------

@pytest.fixture
def escrow():
    return Escrow(StellarClient())


def test_lock_tx_is_2_of_3_with_master_disabled(escrow):
    task = make_task()
    escrow_kp = Keypair.random()
    tx = escrow.build_lock_tx(task, Account(escrow_kp.public_key, 1))
    ops = tx.transaction.operations
    assert len(ops) == 4  # 3 signer additions + thresholds/master
    signer_keys = {op.signer.signer_key.signer_key for op in ops[:3]}
    assert len(signer_keys) == 3
    assert all(op.signer.weight == 1 for op in ops[:3])
    final = ops[3]
    assert final.master_weight == 0
    assert (final.low_threshold, final.med_threshold, final.high_threshold) == (2, 2, 2)


def test_fund_tx_covers_budget_plus_reserve(escrow):
    task = make_task(budget=25)
    tx = escrow.build_fund_tx(task, Account(task.buyer, 1),
                              Keypair.random().public_key)
    op = tx.transaction.operations[0]
    assert float(op.starting_balance) == pytest.approx(28.0)


def test_release_tx_pays_worker_then_merges_to_buyer(escrow):
    task = make_task(budget=25)
    escrow_kp = Keypair.random()
    tx = escrow.build_release_tx(task, Account(escrow_kp.public_key, 5))
    pay, merge = tx.transaction.operations
    assert pay.destination.account_id == task.worker
    assert float(pay.amount) == pytest.approx(25.0)
    assert merge.destination.account_id == task.buyer


def test_deliver_tx_anchors_hash(escrow):
    task = make_task()
    digest = deliverable_digest("hello")
    tx = escrow.build_deliver_tx(task, Account(task.worker, 1), digest)
    op = tx.transaction.operations[0]
    assert op.data_name == f"ap:{task.task_id}"
    assert op.data_value == bytes.fromhex(digest)


# -- state machine guards ----------------------------------------------------

def test_release_before_delivery_rejected(escrow):
    task = make_task()
    task.status = TaskStatus.FUNDED
    with pytest.raises(ValueError):
        escrow.release(task, Keypair.random(), Keypair.random())


def test_task_roundtrip_serialization():
    task = make_task()
    task.status = TaskStatus.DELIVERED
    task.tx_hashes["fund"] = "abc"
    restored = Task.from_dict(task.to_dict())
    assert restored.status is TaskStatus.DELIVERED
    assert restored.tx_hashes["fund"] == "abc"
    assert restored.task_id == task.task_id

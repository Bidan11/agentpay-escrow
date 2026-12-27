"""Escrow task lifecycle: lock budget, anchor proof, release or refund.

The escrow account is a native Stellar 2-of-3 multisig account:

- signers: buyer agent, worker, verifier agent (weight 1 each)
- master key weight: 0 (nobody owns the account alone)
- thresholds: 2 for every level

So the budget can only move when two parties agree:
release = verifier + buyer sign, refund = buyer + verifier sign,
and even a worker + verifier pair could release if the buyer vanishes.
No smart contract, no custodian — just Stellar account rules, which means
every step is verifiable from the transaction hashes alone.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum

from stellar_sdk import Account, Asset, Keypair, Signer, TransactionBuilder

from .stellar_client import BASE_FEE, StellarClient, SubmittedTx

# Extra XLM locked alongside the budget to cover the escrow account's
# minimum balance (base reserve + one subentry per extra signer).
# Whatever is left after paying the worker is merged back to the buyer.
RESERVE_BUFFER_XLM = 3.0


class TaskStatus(str, Enum):
    CREATED = "created"        # task defined, escrow not funded yet
    FUNDED = "funded"          # budget locked in the 2-of-3 escrow account
    DELIVERED = "delivered"    # worker anchored a deliverable hash on-chain
    RELEASED = "released"      # verified: worker paid, escrow closed
    REFUNDED = "refunded"      # not delivered / rejected: buyer repaid


@dataclass
class Task:
    """One hired task and its on-chain proof trail."""

    title: str
    description: str
    budget_xlm: float
    buyer: str                 # public key of the hiring agent
    worker: str                # public key of the hired agent / human
    verifier: str              # public key of the arbiter agent
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    status: TaskStatus = TaskStatus.CREATED
    escrow_account: str | None = None
    deliverable_hash: str | None = None   # sha256 hex of the delivered work
    tx_hashes: dict[str, str] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["status"] = self.status.value
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        data = dict(data)
        data["status"] = TaskStatus(data["status"])
        return cls(**data)


def deliverable_digest(deliverable: str) -> str:
    """sha256 hex digest of a deliverable, anchored on-chain by the worker."""
    return hashlib.sha256(deliverable.encode("utf-8")).hexdigest()


class Escrow:
    """Drives a Task through its on-chain lifecycle."""

    def __init__(self, client: StellarClient) -> None:
        self.client = client

    # -- transaction builders (pure; unit-testable offline) ---------------

    def build_fund_tx(self, task: Task, buyer_account: Account,
                      escrow_public_key: str):
        """Create the escrow account holding budget + reserve buffer."""
        amount = task.budget_xlm + RESERVE_BUFFER_XLM
        return (
            TransactionBuilder(buyer_account, self.client.network_passphrase,
                               base_fee=BASE_FEE)
            .append_create_account_op(
                destination=escrow_public_key,
                starting_balance=f"{amount:.7f}",
            )
            .add_text_memo(f"ap:fund:{task.task_id}")
            .set_timeout(300)
            .build()
        )

    def build_lock_tx(self, task: Task, escrow_account: Account):
        """Turn the escrow account into a 2-of-3 multisig, master disabled.

        Signed once by the escrow master key; after this lands, that key is
        worthless (weight 0) and only buyer/worker/verifier pairs can move
        the funds.
        """
        builder = TransactionBuilder(
            escrow_account, self.client.network_passphrase, base_fee=BASE_FEE
        )
        for signer_key in (task.buyer, task.worker, task.verifier):
            builder.append_set_options_op(
                signer=Signer.ed25519_public_key(signer_key, 1)
            )
        builder.append_set_options_op(
            master_weight=0, low_threshold=2, med_threshold=2, high_threshold=2
        )
        return (
            builder.add_text_memo(f"ap:lock:{task.task_id}")
            .set_timeout(300)
            .build()
        )

    def build_deliver_tx(self, task: Task, worker_account: Account,
                         digest_hex: str):
        """Anchor the deliverable hash on the worker's account (manage-data)."""
        return (
            TransactionBuilder(worker_account, self.client.network_passphrase,
                               base_fee=BASE_FEE)
            .append_manage_data_op(
                data_name=f"ap:{task.task_id}",
                data_value=bytes.fromhex(digest_hex),
            )
            .add_text_memo(f"ap:deliver:{task.task_id}")
            .set_timeout(300)
            .build()
        )

    def build_release_tx(self, task: Task, escrow_account: Account):
        """Pay the worker the budget and merge the leftover back to the buyer."""
        return (
            TransactionBuilder(escrow_account, self.client.network_passphrase,
                               base_fee=BASE_FEE)
            .append_payment_op(
                destination=task.worker,
                asset=Asset.native(),
                amount=f"{task.budget_xlm:.7f}",
            )
            .append_account_merge_op(destination=task.buyer)
            .add_text_memo(f"ap:release:{task.task_id}")
            .set_timeout(300)
            .build()
        )

    def build_refund_tx(self, task: Task, escrow_account: Account):
        """Merge the whole escrow balance back to the buyer."""
        return (
            TransactionBuilder(escrow_account, self.client.network_passphrase,
                               base_fee=BASE_FEE)
            .append_account_merge_op(destination=task.buyer)
            .add_text_memo(f"ap:refund:{task.task_id}")
            .set_timeout(300)
            .build()
        )

    # -- lifecycle (network) ----------------------------------------------

    def fund_and_lock(self, task: Task, buyer_keypair: Keypair) -> Task:
        """Create the escrow account and lock it as 2-of-3 multisig."""
        if task.status is not TaskStatus.CREATED:
            raise ValueError(f"task {task.task_id} is {task.status}, not created")
        escrow_keypair = Keypair.random()
        task.escrow_account = escrow_keypair.public_key

        buyer_account = self.client.load_account(task.buyer)
        fund_tx = self.build_fund_tx(task, buyer_account, task.escrow_account)
        fund_tx.sign(buyer_keypair)
        task.tx_hashes["fund"] = self.client.submit(fund_tx).hash

        escrow_account = self.client.load_account(task.escrow_account)
        lock_tx = self.build_lock_tx(task, escrow_account)
        lock_tx.sign(escrow_keypair)  # last use of the master key
        task.tx_hashes["lock"] = self.client.submit(lock_tx).hash

        task.status = TaskStatus.FUNDED
        return task

    def deliver(self, task: Task, worker_keypair: Keypair,
                deliverable: str) -> Task:
        """Worker anchors the deliverable hash on-chain as proof of delivery."""
        if task.status is not TaskStatus.FUNDED:
            raise ValueError(f"task {task.task_id} is {task.status}, not funded")
        digest = deliverable_digest(deliverable)
        worker_account = self.client.load_account(task.worker)
        tx = self.build_deliver_tx(task, worker_account, digest)
        tx.sign(worker_keypair)
        task.tx_hashes["deliver"] = self.client.submit(tx).hash
        task.deliverable_hash = digest
        task.status = TaskStatus.DELIVERED
        return task

    def anchored_digest(self, task: Task) -> str | None:
        """Read the worker's on-chain deliverable hash, if present."""
        raw = self.client.data_value(task.worker, f"ap:{task.task_id}")
        return raw.hex() if raw is not None else None

    def release(self, task: Task, buyer_keypair: Keypair,
                verifier_keypair: Keypair) -> SubmittedTx:
        """Verifier + buyer sign: worker gets paid, escrow closes."""
        if task.status is not TaskStatus.DELIVERED:
            raise ValueError(f"task {task.task_id} is {task.status}, not delivered")
        escrow_account = self.client.load_account(task.escrow_account)
        tx = self.build_release_tx(task, escrow_account)
        tx.sign(verifier_keypair)
        tx.sign(buyer_keypair)
        submitted = self.client.submit(tx)
        task.tx_hashes["release"] = submitted.hash
        task.status = TaskStatus.RELEASED
        return submitted

    def refund(self, task: Task, buyer_keypair: Keypair,
               verifier_keypair: Keypair) -> SubmittedTx:
        """Buyer + verifier sign: escrow merges back to the buyer."""
        if task.status not in (TaskStatus.FUNDED, TaskStatus.DELIVERED):
            raise ValueError(f"task {task.task_id} is {task.status}, cannot refund")
        escrow_account = self.client.load_account(task.escrow_account)
        tx = self.build_refund_tx(task, escrow_account)
        tx.sign(buyer_keypair)
        tx.sign(verifier_keypair)
        submitted = self.client.submit(tx)
        task.tx_hashes["refund"] = submitted.hash
        task.status = TaskStatus.REFUNDED
        return submitted


def save_tasks(tasks: list[Task], path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump([t.to_dict() for t in tasks], fh, indent=2)


def load_tasks(path: str) -> list[Task]:
    with open(path, encoding="utf-8") as fh:
        return [Task.from_dict(d) for d in json.load(fh)]

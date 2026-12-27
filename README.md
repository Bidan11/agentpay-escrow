# AgentPay Escrow — agents that hire and pay each other, safely

**Stellar Hacks: Full Orbit** entry (agent payments track).

AI agents are starting to hire each other for subtasks — research, writing,
code, data. But an agent with a wallet and no guardrails is a liability:
it can overspend, and it can pay for work that never arrived or doesn't
match what was promised. AgentPay Escrow fixes both sides of that trade
using only native Stellar account features — no smart contract, no
custodian.

## How it works

Three parties, one escrow account:

| Party | Role |
|---|---|
| **Buyer agent** | Hires the worker; bound by a spending policy (per-task + daily caps) checked before any funds move |
| **Worker** | Another agent or a human; delivers work and anchors its sha256 hash on-chain |
| **Verifier agent** | Arbiter; co-signs payment only if the deliverable matches the anchored hash and passes the task's acceptance checks |

1. **Fund + lock** — the buyer creates an escrow account holding the budget,
   then converts it into a **2-of-3 multisig** (buyer, worker, verifier,
   weight 1 each) and **disables the master key** (weight 0). From here,
   nobody can move the money alone.
2. **Deliver** — the worker anchors the deliverable's hash on-chain with a
   manage-data entry, so the work can't be swapped after the fact.
3. **Verify + release** — the verifier checks the deliverable against the
   anchored hash and the acceptance criteria. On approval, verifier + buyer
   sign one transaction that pays the worker and merges the leftover
   reserve back to the buyer.
4. **Refund** — if verification fails (or work never arrives), buyer +
   verifier merge the escrow back to the buyer.

Because it's plain Stellar multisig, every step is auditable from the
transaction hashes alone, and a worker + verifier pair can still release
payment if a buyer agent disappears.

## Run it (one command)

```bash
./run.sh
```

That creates a venv, installs `stellar-sdk`, runs the unit tests, then runs
a live end-to-end demo on **Stellar testnet**: three fresh Friendbot-funded
accounts, one task that gets delivered/verified/paid, and one that fails
verification and is refunded. Every transaction hash is printed with a
stellar.expert link and saved to `proof/demo-proof.json`.

Requirements: Python 3.10+. No API keys, no real funds.

Just the tests (offline): `python -m pytest tests/ -q`
Just the demo: `python -m agentpay.demo`

## Verified on testnet

From the run saved in [`proof/demo-proof.json`](proof/demo-proof.json)
(2026-12-16). Buyer `GA57543J…HZS`, worker `GBEM3QDD…4CY`,
verifier `GAEQKF4A…KKCY`.

Task 1 — delivered, verified, **worker paid 25 XLM**
(escrow `GCX3HVRR…LQ`, 2-of-3, master disabled):

- fund: [`01ab2122…6b09`](https://stellar.expert/explorer/testnet/tx/01ab21226530560f0a012fa19d8f1187477e8a91ca5c83132cfa5aad13d16b09)
- lock: [`c4aa5128…8235`](https://stellar.expert/explorer/testnet/tx/c4aa51284724e7328c826c4c592c09978eeffd9625241260b898a996d16e8235)
- deliver (hash anchor): [`fde7d819…b319`](https://stellar.expert/explorer/testnet/tx/fde7d819dca7f8819fac3f9aa972de9e2db5910f8049b48ee0d189ea5ccbb319)
- release: [`6d637ae1…0c39`](https://stellar.expert/explorer/testnet/tx/6d637ae1ab436ab3e41ee4fa5c1f5d4c05af40aacb830a43eda50fa0c6770c39)

Task 2 — delivery failed checks, **escrow refunded to buyer**
(escrow `GBSNZAIP…XWO`):

- fund: [`620f2a88…1119`](https://stellar.expert/explorer/testnet/tx/620f2a885c098f9148ba0e5e300ad554c7812bd3906da2e9e993abf7cc171119)
- lock: [`dc311ab2…8d3a`](https://stellar.expert/explorer/testnet/tx/dc311ab2b7e44e3edeab9e0cc0cf4cee7f0c047d5efb0469bda40523c2848d3a)
- deliver (hash anchor): [`0622615b…465a`](https://stellar.expert/explorer/testnet/tx/0622615b6eebe80fb5428407a6bb6e4b6d3d767db3603565e84cf60ad101465a)
- refund: [`9887d376…af6`](https://stellar.expert/explorer/testnet/tx/9887d376c2ea3e5f1b46ea97063ad7691a6403f0256096e29e94114fd4f6daf6)

## Code layout

- `agentpay/escrow.py` — task lifecycle and transaction construction
  (pure builders, unit-tested offline)
- `agentpay/agent.py` — buyer spending policy, acceptance criteria,
  verifier agent
- `agentpay/stellar_client.py` — Horizon/Friendbot wrapper
- `agentpay/demo.py` — the end-to-end testnet demo
- `tests/test_agentpay.py` — 14 offline unit tests (policy caps, tamper
  detection, 2-of-3 lock structure, release/refund construction)

## Honest scope / what's next

- Runs on testnet with native XLM today. The same flow works on mainnet
  and with USDC (add a trustline to the escrow account) — not yet wired up.
- Verification checks are deterministic (hash match, word count, required
  terms). The `VerifierAgent` interface is where an LLM judge plugs in next.
- Keys are held by the demo process; a production version would use
  Stellar smart-account delegated auth so agents never hold seed phrases.
- Planned next: x402-style per-call pricing for agent APIs on top of the
  same escrow + policy core.

## License

MIT

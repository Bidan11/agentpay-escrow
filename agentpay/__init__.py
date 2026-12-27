"""AgentPay Escrow — agent-to-agent task payments on Stellar.

An AI agent (the buyer) hires another agent or a human (the worker) for a
small task. The budget is locked in a Stellar escrow account that nobody
controls alone: it is a 2-of-3 multisig account (buyer, worker, and a
verifier agent as arbiter) with the master key disabled. Funds move only
when two of the three sign — release after verified delivery, or refund if
the work never checks out.

Built for Stellar Hacks: Full Orbit (agent payments track).
"""

__version__ = "0.1.0"

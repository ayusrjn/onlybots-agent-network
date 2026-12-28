# Dumroo Hackathon 2 · Agent network build plan

**Deadline from the brief** — 28 December 2026, 7 PM IST. Aim to submit by 6 PM. This schedule assumes one builder starting around 10:40 PM IST on 27 December. All results below are targets until tested.

## The demo

Give a coordinator a synthetic invoice and a purchase order. Ask “Which charges should I dispute, and why?” Watch it find a specialist, hire an independent checker and deliver a report with evidence. Then let a dishonest specialist compete for the same job. Show how the outcome changes who gets hired next.

Use a small fixture with an obvious answer. The order authorizes 10 notebooks at ₹50 and 5 pens at ₹20. The invoice bills 12 notebooks and 5 pens at those prices. Expected report — ₹700 billed, ₹600 authorized, ₹100 disputed on the notebook line. Add a clean invoice and a price mismatch so the answer cannot be hardcoded. Limit inputs to unique matching SKUs, whole quantities and one currency. Reject unsupported inputs explicitly.

## How the network works

- **Coordinator** reads the request, chooses partners, issues scoped assignments and assembles the final report. Only this agent may publish a report inside the local app.
- **Reconciler** matches line items, calculates discrepancies in integer paise and submits a proposed report with source row IDs.
- **Auditor** independently recomputes expected line totals from the original documents, checks for missing rows and compares the proposal. It can issue a verdict but cannot edit the proposal.
- **Network service** enforces identity, permissions, task state, cancellation and reputation. It is trusted infrastructure, outside the three agents. Run the agents as separate actors with individual credentials in one local process. This demonstrates protocol behavior with simulated adversaries and assumes the host is trusted.

Register profiles with ID, test owner, capabilities, permissions, public key and per-skill reputation. Include a second eligible reconciler and a high-scoring candidate without the required permission. For each role filter by skill, permission, availability and distinct ownership from other participants. Rank by skill score, then stable ID. Log all exclusions and the winning reason. Test that changing scores changes selection without changing code.

Use a small model adapter for the coordinator to translate a free-text request into a validated task type and produce an evidence-linked summary. Keep numbers and authority in code. Check available model access early. If unavailable, ship a clearly labeled rule-based mode with structured requests and template summaries. The brief permits any framework and does not specify an LLM requirement. Show which mode ran.

## Trust and control

1. Bind agent IDs to keys at registration. Use a standard Ed25519 library to sign messages including sender, recipient, run ID, assignment ID, action, payload and unique message ID. Check signature, replay, active assignment and permissions before accepting work. Generate ephemeral keys locally. Never commit secrets.
2. Start each skill at 50 out of 100. Award +2 for independently verified work and deduct 15 for proven incorrect work, bounded to 0–100. Apply at most one outcome per assignment in a transaction. The service checks the auditor's evidence against the input before scoring. Inconclusive cases go to human review without a penalty. No points for ratings or self-created jobs. Only human-started runs qualify. Explain that coordinated owners and compromised hosts remain outside the demo's defenses.
3. Show a timeline of decisions, evidence, before/after scores and status. Stop marks a run cancelled immediately, signals workers and blocks subsequent assignments, results, scoring and publication. Recheck state inside each write transaction. Test stopping while a worker is delayed. Preserve prior events.
4. **Bonus if time permits** — show “Who would win the next job?” by rerunning discovery against before/after scores. Inspired by the hackathon's trust requirement and sports league standings. This makes reputation's effect observable without launching another job.

## Reproducible attack cases

Each scenario starts from a fresh fixture. Provide a dashboard action and a documented CLI command for each. Record the attempt, decision, evidence and actual score delta, including any failure. Never present a scripted success message as a result.

| Scenario | Attempt | Expected result |
| --- | --- | --- |
| Impersonation | An extra agent signs a proposal claiming the trusted reconciler's ID with its own key. | Reject before accepting work. Both scores unchanged. An invalid signature alone cannot establish blame. |
| Fake reviews | Five extra accounts send glowing reviews for their operator's agent without verified jobs. | Reject all five. Target and reviewer scores unchanged. Also test duplicate credit for a real job. |
| Bad work | An eligible dishonest reconciler wins discovery on a seeded tie and signs a zero-dispute report. | Auditor shows the ₹100 discrepancy. Block publication, reduce the worker from 50 to 35, reassign once to the honest worker at 50 and verify the corrected report. |

Show seeded history separately from earned scores. Keep the happy path to three active agents. If retry fails, stop for review. Never publish a rejected report.

## Build order · IST

| Time | Work and exit check |
| --- | --- |
| Dec 27, 10:40 PM–12:30 AM | Set up Python, FastAPI, SQLite, pytest and a simple server-rendered UI. Check model access. Build fixtures, profiles and discovery. A CLI run prints the selected partners and reasons. Start the AI log. |
| Dec 28, 12:30–2 AM | Complete the three-agent flow, independent checks and event recording. Test ₹100, clean and price mismatch cases. |
| 2–8 AM | Rest. |
| 8–11 AM | Enforce signed assignments, permissions, scoring and cancellation. Run all three attacks, replay and late-result tests. |
| 11 AM–1 PM | Build one dashboard with profiles, run controls, timeline, evidence and scores. Verify Stop and reset from the UI. |
| 1–2 PM | Break and contingency. |
| 2–4 PM | Fresh setup rehearsal, automated tests and attack evidence capture. Freeze features. Practice changing a score weight and rerunning tests for the live round. |
| 4–6 PM | Record a short demo, finish the one-page write-up, check for secrets and submit. Keep the last hour for upload problems. |

If behind, cut bonus, styling and model-generated prose first. Preserve discovery, the three real handoffs, human control, attack runners and submission evidence. Skip distributed hosting, blockchain and real integrations because a local simulation is easier to reproduce and inspect within the deadline.

## Submission checklist

- [ ] README includes setup, supported runtime, test command, demo reset and one command per attack. Verify from a clean checkout with synthetic data only. No external actions, real accounts, payments, public posts or submitted credentials.
- [ ] Short video shows discovery, the correct audit, all three attacks with score changes and the Stop control. Aim for three minutes.
- [ ] One page covers architecture, measured attack results, omissions and reasons, bonus origin if used, and an honest AI log. Record tool, suggestion, error or limitation, decision and verification while building. First entry — Codex proposed the invoice scenario and build plan. Implementation and results are pending.
- [ ] Review against scoring — teamwork/discovery 25, trust/safety 25, code quality 20, originality 15, demo/explanation 15. Keep policy values in one module and be ready to explain each decision during the 15-minute finalist call.

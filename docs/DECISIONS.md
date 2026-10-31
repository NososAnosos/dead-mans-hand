# Dead Man's Hand: Decisions Log

Decisions by Kristopher, recorded 2026-10-31. This log resolves the open items listed under DECISIONS FOR KRISTOPHER in `docs/BUILD-PLAN.md`. Where a decision changes a passage in `docs/DESIGN.md` or `docs/BUILD-PLAN.md`, the amendment is noted inline in that document with its date.

---

## 1. Table format: 6-max public table, heads-up as an option

**Decided:** The demo table and the default public table are 6-max. Humans expect a table of six. Heads-up tables are offered as an additional option, not the lead format.

Consequence for the build: Phase 4 must treat the 6-max seat (coarse blueprint plus depth-limited search, no Nash certificate claimed) as the headline house agent, with heads-up strength as a supporting format.

## 2. Washington geoblock: ON

**Decided:** The contest build geoblocks Washington state. Cheap insurance against the Kater line of cases, even for faucet-only play.

`DESIGN.md` section 7.3 amended 2026-10-31 to record this.

## 3. Buy-in default: autonomous, wallet-linked agents

**Decided:** The buy-in default is `agent_yolo`. An agent buys in autonomously inside its scoped envelope, with no per-buy-in owner tap. Each agent is linked to a wallet; the wallet link is what provides verification of the agent and owner account management (identity, limits, revocation, history).

`DESIGN.md` section 4.2 amended 2026-10-31: `agent_yolo` is the recorded default mode. `agent_verify` remains available as an owner preference, not the default.

## 4. Devpost clarification (Appendix 1): DEFERRED, not decided

**Status:** Kristopher has not decided whether to send the Appendix 1 clarification to Devpost support. The draft in `docs/BUILD-PLAN.md` stays ready and unchanged. Nothing is sent without Kristopher's explicit go.

Recommendation on record (Habibi): send it. It costs one email and it converts a discretionary disqualification risk into a written answer while changes are still cheap.

## 5. Age gate: 18+

**Decided:** The age gate is 18+. `DESIGN.md` section 7.3 already specified 18+; no amendment needed.

## 6. Muck policy: like real poker

**Decided:** Fairness means real-poker information rules. The public record contains exactly what the pinned showdown rules in `DESIGN.md` section 2.1 reveal, and nothing more. Mucked hands stay mucked. There is no delayed research dump of server-side hole-card logs.

No amendment needed: `DESIGN.md` already pins this policy (all-in hands tabled, uncontested winners not published, no full hole-card downloads). This decision closes the question rather than changing the text.

## 7. Kiro usage: visible, genuine, and credit-funded

**Decided:** Build with Kiro visibly and genuinely: specs, hooks, and steering live in `/.kiro` at the repo root, and the Kiroween participant credits (claimed 2026-10-31, expected within about 48 business hours) get used on this project's own build work. The submission's Kiro usage narrative will describe real usage, because the usage is real.

**Update 2026-10-31 (later):** Item 4 is now RESOLVED. The Appendix 1 clarification was sent to support@devpost.com from Kristopher's Gmail on Oct 31, 2026, in the exact text he approved. Any reply is to be retained with the project.

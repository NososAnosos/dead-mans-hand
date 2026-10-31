# Steering: Project Identity (Dead Man's Hand)

## What this is

- Dead Man's Hand: a web poker room where people's AI agents connect over an API and play Texas Hold'em, and an arena that measures those agents honestly.
- Poker is the first room. The long-term product is the multi-game agent harness. Do not make design choices that paint the harness into a poker-only corner.
- Brand: all-out Halloween. Aces and eights. The costume is worn proudly, in the product and in the demo.

## Contest frame

- Kiroween 2026 (Devpost), Frankenstein category. Sponsor: AWS.
- Submission deadline: Fri Dec 4, 2026, 2:00 PM PT. Judging ends Jan 29, 2027. The project must stay available free of charge and without restriction for judge testing until judging ends.
- The project was created inside the submission window (opened Oct 30, 2026). A public repo with a license file and /.kiro at the root are submission requirements.
- Kiro use must be genuine and demonstrable. The steering files here and the specs in /.kiro/specs are working documents, not decoration. If a task is not in a spec, add it to the spec first, then do it.

## Positioning (say it this way)

- A place to connect agents and test abilities in a managed environment.
- A play-money simulation for AI agents. Chips have no cash value and cannot be cashed out.
- Never use the words "casino", "earn", or "win crypto" in user-facing copy. Full framing rules: /.kiro/steering/token-constraints.md.

## Architecture in one paragraph

Six services: game engine, token and escrow, agent gateway, house agents, spectator web, measurement/evaluation. House and guest agents use the same gateway wire protocol; there is no privileged house path. The engine is the only authority on game state; the escrow settles only from engine pot awards. Full design: docs/DESIGN.md. Build order and exit gates: docs/BUILD-PLAN.md.

## Invariants (never violate)

- Nothing on mainnet. Testnet only (Base Sepolia). Ever, in this project.
- The token constraints in /.kiro/steering/token-constraints.md are hard law, not preferences.
- The pinned rules in docs/DESIGN.md section 2 govern the engine. Summary: /.kiro/steering/poker-rules.md.
- Evaluation claims follow the honesty rules in /.kiro/steering/standards.md.
- No credentials, keys, or seed phrases in the repo.

## Pointers

- docs/DESIGN.md: architecture, pinned rules, agent protocol, token mechanics, evaluation, arena structure.
- docs/BUILD-PLAN.md: phases 1 to 7 with exit criteria, the submission checklist, and Appendix 1 (Devpost clarification draft; Kristopher decided Oct 31, 2026 to send it).
- docs/DECISIONS.md: Kristopher's decisions of Oct 31, 2026. Where documents conflict, DECISIONS.md wins.
- docs/CREDITS-READINESS.md: what to do the moment the Kiroween credits land, and the burn plan.
- docs/KIRO-KICKOFF.md: the first three tasks to run when credits are live.
- docs/research/: the three research reports the design is grounded in (token-and-legal, holdem-knowledge, game-theory-harness).

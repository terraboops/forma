# Forma — a personal form-filling AI bot

Initial concept (captured 2026-09-05, WORK IN PROGRESS — not urgent, parked until the in-flight Claude Code work settles). Describe/refine, then build.

## What it is
An AI agent (likely lives inside Hermes) that fills out online forms for you end-to-end:
- **Interviews you** — asks for the information it needs (plain conversation, one focused question at a time), then fills out everything.
- **Fills the form** — drives the actual form (browser) and submits/completes every field accurately.
- **Learns over time** — builds a persistent **answer/library** of standard facts (org info, contact details, common responses) so it gets faster + more accurate at filling forms for you, and reuses what it already knows instead of re-asking.
- Gets better the more forms it fills.

## Why
- **Local nonprofit**: lots of recurring applications/forms (events, grants, permits, sponsorships, City processes).
- **Local municipality is moving to a new event-planning software** — expecting form-filling to be a recurring pain.
- Generic: any org/personal forms filled repeatedly.

## Shape (open to design)
- Hermes-hosted capability (the agent is me) OR a dedicated project in ~/Developer — user asked for "inside you, Hermes" AND "new separate project in developer folder"; reconcile both. Likely: a project (codebase/skill + tooling) driven by Hermes.
- Persistence: a growing "answer library" (facts about the user's org/people/places + past-form learnings) that feeds future fills.
- Interview loop: ask only what's missing → fill → capture learnings.

## Status
- [ ] Refine scope/requirements with the user (interview style, form types, library shape, Hermes vs CC placement).
- [ ] Prototype.

# Files

- [Adaptive Item Selection and LLM Checkpoints](adaptive-item-selection.md) - How Compassio orders the remaining questions, when it consults the model, how the checkpoint schedule is persisted per assessment, and what happens when the model is slow or wrong.
- [Conclusion Generation and Fallbacks](conclusion-generation.md) - How the narrative feedback shown at the end of an assessment is prompted, constrained by deterministic levels, persisted, and replaced with a template when the model is unavailable or unusable.
- [Instrument Catalogue](instruments.md) - Every scale Compassio supports, with audience, length, response format, scoring model, cutoffs, risk rules, licensing and validation limits.
- [Next-Item Prefetch and Perceived Latency](next-item-prefetch.md) - How Compassio computes the next question in the background and serves it from a one-shot cache, how stale entries and misses are classified, and how the UI hides or reveals the wait.
- [Risk Rules and Admin Notifications](risk-and-notifications.md) - How scale-declared risk rules are evaluated on every answer, which severities alert administrators, how teacher self-assessments stay private, and how duplicate notifications are prevented atomically.
- [Deterministic Scoring Engine](scoring-engine.md) - The pure, JSON-driven scoring rules for MHT, MSSMHS and the teacher reference scale, including validity, bands, factor means and reverse scoring, and why the model never computes a score.

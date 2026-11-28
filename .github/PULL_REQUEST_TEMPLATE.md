<!--
Adapted from the obra/superpowers PR template (MIT, https://github.com/obra/superpowers).
AUTT is a personal project, so this is a checklist for the author: one problem,
evidence, no surprises, and the privacy promise kept.
-->

## What problem does this solve?
<!-- A concrete symptom or goal, not "improve X". What did you see? Error text, a latency number, a screenshot. -->

## What changed?
<!-- 1-3 sentences: what, not why. -->

## Alternatives considered
<!-- What else did you try or weigh, and why was it worse? -->

## One change only?
- [ ] This PR does one thing. Unrelated fixes go in their own PR.

## Privacy and offline check
- [ ] No new network call. Or: it is started by the user, named in the UI, and listed below.
- [ ] Default behaviour is still fully offline (Parakeet engine, no API key needed).
- [ ] No remote assets (fonts, scripts, images) added to `src/autt/gui/web/`.

New network call (if any):

## Evidence
<!-- Command + output. For speed changes paste `scripts/bench_latency.py` output before and after. -->

## Environment tested

| Windows version | Python | Engine / model | CPU / RAM |
|---|---|---|---|
|  |  |  |  |

## Docs and skills
- [ ] README, `Docs/` and `AUTT_Change_Log.md` updated where behaviour changed.
- [ ] If skills changed: `.github/skills/` and `Agent/Skills/` are identical (`pytest tests/test_skills_sync.py`).

## Human review
- [ ] I read the complete diff before merging.

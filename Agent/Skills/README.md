# Agent Skills — a learning folder

A **skill** is a folder with a `SKILL.md` that tells an AI coding agent *how to work*
(not what to build). The agent reads the short `description:` at the top, and loads the
full text only when the situation matches. Think of it as a checklist your agent
carries in its pocket.

```
.github/skills/<name>/SKILL.md   <- the LIVE copy: agents (Copilot etc.) discover these
Agent/Skills/<name>/SKILL.md     <- the STUDY copy: identical, here so you can read and learn
```

Both trees are committed to the repo on purpose (neither is gitignored). They must stay
identical — `tests/test_skills_sync.py` fails if they drift (`Agent/Skills/README.md` is the
only study-only file). Run it with `uv run --extra test pytest tests/test_skills_sync.py`.
Licences and exact upstream commits: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Skills in this folder

| Skill | One-line lesson | Where AUTT uses it |
|---|---|---|
| [brainstorming](brainstorming/SKILL.md) | Agree on the design *before* writing code. | Turning "make it like Whispr Flow" into a spec. |
| [writing-plans](writing-plans/SKILL.md) | Break the spec into small tasks with exact files, code and verify commands. | The AUTT implementation plan. |
| [executing-plans](executing-plans/SKILL.md) | Work the plan task by task, running every check. | Building each phase. |
| [subagent-driven-development](subagent-driven-development/SKILL.md) | One fresh agent per task, with a reviewer after each. | Optional faster execution. |
| [using-git-worktrees](using-git-worktrees/SKILL.md) | Develop in an isolated checkout so `main` stays clean. | Feature branches. |
| [test-driven-development](test-driven-development/SKILL.md) | Write a failing test first, then the smallest code to pass. | Engines, session, settings. |
| [systematic-debugging](systematic-debugging/SKILL.md) | Find the root cause before proposing a fix. | Latency and audio bugs. |
| [verification-before-completion](verification-before-completion/SKILL.md) | No "done" without fresh command output proving it. | Every claim in a PR. |
| [requesting-code-review](requesting-code-review/SKILL.md) | Ask for review with the context a reviewer needs. | Before merging. |
| [receiving-code-review](receiving-code-review/SKILL.md) | Verify feedback technically; don't agree blindly. | After review. |
| [finishing-a-development-branch](finishing-a-development-branch/SKILL.md) | Decide merge / PR / keep / discard after tests pass. | End of each phase. |
| [frontend-design](frontend-design/SKILL.md) | Make intentional visual choices, not template defaults. | The pywebview UI and its 3 themes. |
| [autt-docs-writing](autt-docs-writing/SKILL.md) | **AUTT's own skill.** First principles + Feynman + diagrams, with measured numbers only. | Every page of `Docs/` and the README. |
| [autt-project-learnings](autt-project-learnings/SKILL.md) | **AUTT's own skill.** Project decisions and lessons from building and debugging the app. | Audio, privacy, the Windows GUI and builds. |

### How they chain together

```mermaid
flowchart LR
    B[brainstorming] --> P[writing-plans]
    P --> E[executing-plans]
    P -.alternative.-> S[subagent-driven-development]
    E --> T[test-driven-development]
    S --> T
    T --> V[verification-before-completion]
    V --> R[requesting-code-review]
    R --> RR[receiving-code-review]
    RR --> F[finishing-a-development-branch]
    E -.bug?.-> D[systematic-debugging]
    D --> T
    W[using-git-worktrees] -.isolated checkout.-> E
```

## Where they came from

- **[obra/superpowers](https://github.com/obra/superpowers)** (MIT) — 11 skills. Its
  [PR template](https://github.com/obra/superpowers/blob/main/.github/PULL_REQUEST_TEMPLATE.md)
  teaches the habits we adopt: one problem per PR, state the problem first, list
  alternatives you considered, say which environments you tested, show evidence.
- **[anthropics/skills](https://github.com/anthropics/skills)** (Apache-2.0) — `frontend-design`.
- **[skills.sh](https://skills.sh)** is a directory of skills installable with the
  `npx skills` CLI. It is a discovery site, not a source of trust: its popularity
  counts looked inflated, so we chose skills by reading them and checking licences.

## Left out on purpose

- **`brainstorming/scripts/` and `visual-companion.md`** — the helper server fetches a
  remote logo (a network call). Privacy-first project, so we skip it. The "Visual
  Companion" section of `brainstorming/SKILL.md` is optional; ignore it.
- **Link only, no copy (no licence file upstream, so we may not redistribute):**
  [`web-design-guidelines`](https://github.com/vercel-labs/agent-skills) (vercel-labs) and
  [`design-doc-mermaid`](https://github.com/spillwavesolutions/design-doc-mermaid).
  Install them yourself with `npx skills add <repo>` if you want them.
- `using-superpowers`, `dispatching-parallel-agents`, `writing-skills` — not needed here.

## Why are there `.sh` files? (read this if they confuse you)

They are **not part of AUTT** and the app never runs them. They ship with the superpowers
skills as optional bookkeeping helpers for an AI agent: `task-start` / `task-done` (record the
git commit a task started from, extract the task from the plan, run the tests, log the result),
`task-brief` / `sdd-workspace` / `sdd-repo` (shared workspace for sub-agents),
`review-package` (bundle a diff for a reviewer) and `find-polluter.sh` (find which test leaves
junk behind). They are written in bash because upstream targets Linux/macOS. On Windows they
only run under Git Bash or WSL, and every skill still works without them — the agent just does
the same steps by hand. `.gitattributes` forces LF endings so they do not break if you do use them.

## Notes

- Skills refer to each other as `superpowers:<name>`. Read that as "the folder with that
  name next to this one".

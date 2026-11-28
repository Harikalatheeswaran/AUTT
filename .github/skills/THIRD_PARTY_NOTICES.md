# Third-party notices — agent skills

The skills in this folder are **vendored, unmodified copies** of open-source agent skills.
`Agent/Skills/` holds an identical copy for learning (see `Agent/Skills/README.md`).

| Skills | Upstream | Pinned commit | License |
|---|---|---|---|
| `brainstorming`, `writing-plans`, `executing-plans`, `subagent-driven-development`, `using-git-worktrees`, `test-driven-development`, `systematic-debugging`, `verification-before-completion`, `requesting-code-review`, `receiving-code-review`, `finishing-a-development-branch` | [obra/superpowers](https://github.com/obra/superpowers) © 2025 Jesse Vincent | `22f0b463e7a5e579904dd6211a520321035526f7` | MIT — [`LICENSE-superpowers-MIT.txt`](LICENSE-superpowers-MIT.txt) |
| `frontend-design` | [anthropics/skills](https://github.com/anthropics/skills) | `e4bb5d960d87126ff3b3a8af1a104b7db67560ba` | Apache-2.0 — [`frontend-design/LICENSE.txt`](frontend-design/LICENSE.txt) |
| `autt-docs-writing` | Written for AUTT (not third-party) | – | Same as the AUTT repo |

`.github/PULL_REQUEST_TEMPLATE.md` is adapted from the
[obra/superpowers PR template](https://github.com/obra/superpowers/blob/main/.github/PULL_REQUEST_TEMPLATE.md) (MIT).

## Deliberate omissions from upstream

- `brainstorming/scripts/` and `brainstorming/visual-companion.md` are **not** copied.
  The companion's local server (`server.cjs`) loads a logo from a remote host
  (`primeradiant.com`) unless a telemetry-disable variable is set. AUTT is a
  privacy-first project, so we do not ship code that makes unrequested network calls.
  `brainstorming/SKILL.md` still mentions the companion in its "Visual Companion"
  section; that offer is optional and can be ignored — brainstorm in text.
- Not vendored: `using-superpowers` (a harness bootstrap), `dispatching-parallel-agents`, `writing-skills`.

## Audit

Every vendored file was checked for byte-identity against the pinned upstream commit
(`git hash-object --no-filters` equals the upstream blob id), and the scripts were read
for network, `eval`, and pipe-to-shell patterns (none found in the vendored set).

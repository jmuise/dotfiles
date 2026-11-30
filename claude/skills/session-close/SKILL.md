---
name: session-close
description: Use when the Captain signals the end of a working session ("good stopping point", "wrap up", "close out", "summarize this session") — the close-out checklist that sweeps git state and branches, turns loose ends into issues, stores lessons in the right tier (memory, project docs, global skills), and ends with a short handoff summary. Load before declaring a session finished.
---

# Session close

A session ends cleanly when nothing important lives only in the chat transcript. Every loose end lands somewhere durable: a commit, an issue, a doc line, or a memory. The transcript gets summarized or discarded; those don't.

Work through the steps in order. Gather state first (read-only), ask the Captain **once**, batching every decision that's theirs, then act without further prompts.

## 1. Inventory (read-only)

For each repo touched this session (the project, plus dotfiles if edited):

- `git status -sb`, `git stash list`, `git worktree list`: uncommitted work, forgotten stashes, stray worktrees. Don't commit or discard changes you didn't make; name them in the handoff.
- `git branch -a -vv`: unmerged local branches, branches ahead of or behind their upstream, remote branches already merged.
- `gh issue list` / `gh pr list`: what's open, what this session finished, what's stale. Some repos have no issues at all yet, which is fine: this step creates them.
- Commit author emails on unpushed commits (`git log @{u}.. --format='%h %ae'`) match what the repo expects (often the GitHub noreply address, not the global `user.email`).
- Scratch state that must not be lost: a file only in the scratchpad that belongs in the repo, or a published artifact with no link in the docs.

## 2. Decide (ask once)

Use one batched `AskUserQuestion` for every decision that belongs to the Captain, each with a recommended default:

- Merge each finished branch now (fast-forward, PR, or leave open)? Check the repo's branch policy first: some repos only allow tested work on `main`.
- File the open follow-ups as issues, and where (project repo vs dotfiles for dev-environment bugs)?
- Anything destructive: deleting branches (local or remote, including merged ones), dropping stashes, removing worktrees.

Never merge a PR yourself if the merge guards forbid it; hand it over instead.

## 3. Sweep git

- Commit and push finished work, staging only your own files.
- Merge what was approved, subject to the merge guards, then delete the approved branches **locally and on the remote**, and prune (`git fetch --prune`).
- Leave every repo at a clean, pushed `main`, or say exactly why not.
- Dotfiles changes follow `dotfiles-commit-protocol` (feature branch, security-officer review, PR). Create dotfiles worktrees with `git -c core.hooksPath=/dev/null worktree add ...` so the checkout hooks can't run `install.sh` (issue #54).

## 4. File loose ends as issues

Anything deferred, promised, or discovered but out of scope becomes an issue, so the README plan or next session can point at it:

- Each issue gets context a cold reader needs: the current state, the wanted state, the workaround in use, and the check that proves it's done.
- Search for duplicates first (`gh issue list --state all --search ...`).
- File bugs in the repo that owns the fix: a dev-environment or shell-config bug found while working in a project goes to dotfiles, not the project.
- Close or comment on issues this session resolved. Use `Closes #N` only where closing is meant.
- Link the docs (README plan or status) to the issue numbers.

## 5. Store lessons in the right tier

Sort every lesson with `claude-config-scoping`'s transplant and suitcase tests:

| Lesson is about… | Goes to |
|---|---|
| This codebase (invariants, gotchas, commands, pinned versions) | Project `CLAUDE.md` (keep it short) or README |
| Project state and decisions not visible in code (scope, why, what's next) | Project memory (`type: project`) |
| The Captain (preferences, tastes, how they work) | Memory (`type: user` / `feedback`) |
| A procedure that applies in every repo | A global skill in dotfiles |
| A bug in tooling | An issue in the repo that owns the tool |

Only store what's non-obvious: no re-telling git history, no copies of what the repo already says. Update an existing memory rather than adding a near-duplicate, and delete memories that turned out wrong.

## 6. Handoff summary

End with a short message to the Captain:

- What got done, each item with its evidence (commit SHAs, PR and issue links).
- The state each repo was left in (branch, clean or not, pushed).
- Open items, and which need the Captain specifically (a PR to review and merge, a manual step on a machine).
- Where the lessons were stored.

Follow `verification-discipline`: report only what was actually checked.

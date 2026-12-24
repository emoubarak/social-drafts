---
name: social-drafts
description: Draft a week of LinkedIn, X or Farcaster posts from an account's own documents, check and review them, and send the approved ones. Use for "write this week's posts", "draft replies", "what is waiting for approval", "schedule the approved posts", "open the social dashboard".
license: MIT
---

# social-drafts

Run `social-drafts --help` first: it is the reference.

| Need | Command | Effect |
|---|---|---|
| Check the installation | `social-drafts doctor --json` | reads |
| Effective settings | `social-drafts config` | reads |
| Posts and their state | `social-drafts list [account]` | reads |
| One post with its check findings | `social-drafts show <account/week/format>` | reads |
| What a real run would send | `social-drafts schedule <account> --dry-run` | reads |
| Draft a week | `social-drafts generate <account> [--week YYYY-MM-DD]` | writes drafts, calls the model |
| Draft replies | `social-drafts replies <account>` | writes drafts, opens a browser |
| Change or drop a post | `social-drafts edit <post> --file f`, `reject <post>` | cancels an approval |
| Send approved posts | `social-drafts schedule <account>`, `reply-send <account>` | **publishes** |
| Dashboard | `social-drafts serve` | serves 127.0.0.1:8500 |

Rules:

- `review` is the person's: it needs a terminal and the typed word. Never approve for them, never write approvals into
  the data files.
- Ask before `schedule` or `reply-send` without `--dry-run`: they publish, and an X API post costs money.
- A post in `sending` has an unknown outcome. The person checks the platform, then runs `reopen --posted` or
  `--deleted`. Never guess.
- `python3 social.py <verb>` in the clone is the same command.

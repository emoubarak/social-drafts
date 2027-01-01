<div align="center">

# social-drafts

> **Merged into [content-board](https://github.com/mahdidaemon/content-board)** on 2027-01-01, as `content-board posts`. Fixes and new
> features go there.

**Draft a week of social posts (carousels, vertical videos, text) from your own documents with anti-AI copy checks and human approval.**

[![License: MIT](https://img.shields.io/badge/license-MIT-3a9bff)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3a9bff)
![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-30d158)
![Engine](https://img.shields.io/badge/engine-any%20LLM-7c5cff)

<p>
  <a href="#install">Quick Start</a> ·
  <a href="#requirements">Requirements</a>
</p>

<img src="docs/carousel.png" alt="Carousel rendered from the fictional Lanternfish example account" width="90%">

</div>

---

- **Multi-format drafting:** generates carousel PDFs, vertical videos, image posts (real screenshots or a rendered card), memes or image+text posts using any LLM you configure.
- **Varied weeks by design:** an optional account plan draws each week's kinds, pillars and angles from a seeded rotation, avoids recent repeats, tags every post, and can be measured across weeks.
- **Automated copy linting:** flags forbidden words, unsourced numbers, and telltale machine-written phrasing before you read a draft.
- **Metrics that come back:** reads Buffer post metrics, stores 48-hour and 7-day snapshots, and prints a per-kind, per-pillar, per-angle recap.
- **Human-approved publishing:** schedules LinkedIn via Buffer and prepares X/Farcaster drafts in a logged-in browser where you keep the final click.

## Install

```sh
git clone https://github.com/mahdidaemon/social-drafts
mkdir -p ~/.local/bin
ln -s "$PWD/social-drafts/social-drafts" ~/.local/bin/social-drafts
social-drafts install            # writes the commented config and the dashboard's systemd user unit, enables nothing
social-drafts doctor
```

Then try it offline on a fictional account (generation also needs Chrome or Chromium and `pdftoppm`):

```text
$ social-drafts generate lanternfish \
    --week 2030-01-07 \
    --from-file examples/lanternfish.json
lanternfish/2030-01-07/carousel  [pending]  265 characters
lanternfish/2030-01-07/text  [pending]  241 characters
$ social-drafts list
pending    lanternfish/2030-01-07/carousel  Two people answer the same email. A third one gets no answer
pending    lanternfish/2030-01-07/text  Ask your team one question today: who replies to the oldest
$ social-drafts schedule lanternfish \
    --dry-run
Nothing to schedule.
```

There is nothing to build or install with pip. `install --enable` also starts the dashboard. Update with `git pull`.
`uninstall` removes the unit and keeps the config and secrets (`--purge` removes them; accounts and data stay).

### Requirements

- Python 3.11 or later, standard library only. Linux or macOS (file locks use `fcntl`).
- Chrome or Chromium and `pdftoppm` (poppler) to render the media.
- For generation: a model you choose, as a command line agent or an OpenAI-compatible endpoint. There is no default.
- For scheduling: a Buffer account with an API key, and a public place for the media files.
- For videos: `ffmpeg` and `ffprobe`. For X and Farcaster: [browsie](https://github.com/mahdidaemon/browsie).

## Features

- One folder per account: source documents, writing instructions, slots, colours and check rules.
- Generator: per week, one post per format of the account or the posts drawn from its `plan` (carousel PDF, vertical
  video, text with a rendered card, image with a real screenshot, meme), using only the account's documents. X
  accounts: one short post per slot.
- Checks: forbidden words and regexes, sentence and post length, repeated words, hashtag count and allow list, links,
  numbers absent from the sources, conditional mentions, signs of machine-written copy; per-kind rules override the
  account's (`kind_rules`).
- Weekly plan (`plan`): roles draw a kind, a pillar and an angle each week, seeded by the Monday date; kinds and
  angles are distinct in a week, `max_per_week` caps any label, `cooldown_weeks` avoids the same role's recent kinds
  and pillars. Each post keeps its role, pillar and angle in the week file, next to its `buffer_post` id.
- Review on the command line: show, edit, approve, reject.
- Scheduling in Buffer: next free slot, never earlier than planned.
- Metrics: `stats` reads Buffer post metrics (`impressions`, `reach`, `engagementRate`, `reactions`, `comments`,
  `shares`, video `views`…) and stores one snapshot at 48 hours and one at 7 days in `data/<account>/stats.jsonl`;
  `recap` prints medians by kind, role, pillar and angle, marked `n<4: direction only` under four posts.
- Optional modules, off unless configured: X and Farcaster through browsie, the official X API, reply drafts under
  named accounts, approvals in your own review page, web dashboard.

## Use

Try it offline with an example batch instead of a model. Without an instance folder, the example accounts of the clone
are used:

```sh
social-drafts generate lanternfish --week 2030-01-07 --from-file examples/lanternfish.json
social-drafts list
social-drafts show lanternfish/2030-01-07/text
social-drafts review lanternfish/2030-01-07/text      # type "approve"
social-drafts schedule lanternfish --dry-run          # no network, no key
```

With a model (`[engine]` below):

```sh
social-drafts generate jordan-rivera --week 2030-01-07
```

Other verbs (`social-drafts --help`, and `python3 social.py <verb>` does the same):

```sh
social-drafts edit lanternfish/2030-01-07/text        # opens $EDITOR, the post goes back to pending
social-drafts reject lanternfish/2030-01-07/carousel
social-drafts generate lanternfish --week 2030-01-07 --rewrite carousel "cover is too vague"
social-drafts reopen lanternfish/2030-01-07/text      # after it reached Buffer
social-drafts schedule lanternfish                    # real run
social-drafts stats lanternfish --dry-run             # Buffer metrics, nothing stored
social-drafts stats lanternfish                       # store the 48h / 7d snapshots
social-drafts recap lanternfish                       # medians by kind, role, pillar, angle
social-drafts serve                                   # dashboard on http://127.0.0.1:8500
```

Set the Buffer channel before reviewing: it is part of what you approve, so changing it cancels approvals.

`schedule` sends what is approved and exits with code 1 when something needs attention, so it can run from cron or a
systemd timer. It has not been run against the live Buffer API in this repository's form: the tests use a fake.

The dashboard shows every post by project and account, with its state and what waits for you. It has no login: it
listens on 127.0.0.1, and another address is your choice in the config, on a private network only.

### X and Farcaster

An account with `"platform": "x"` (see `accounts/lanternfish-x`) gets one post per slot. Set `[agents] command` to
the `bin/admin` of browsie, and `"browser_profile"` to a profile logged in to the account. Run
`social-drafts schedule <account>` every hour: it types at most one approved post, reads it back, and leaves the
task waiting. **You click Post** (and Cast), unless the account sets `auto_click` (below). It never types a second post
while one waits.

Extra keys: `handle`, `rules`, `plan` (`[{"pillar", "visual"}]`), `visuals` (`{"key": {"file", "shows",
"require_all", "require_any"}}`), `visuals_dir`, `allowed_links`, `allowed_numbers`, `git_sources`
(`[{"repo", "days"}]`: recent commit messages become source material), `farcaster` (`{"handle", "bytes", "link"}`).

#### Posting on approval

`"auto_click": true` (off by default, JSON `true` only) makes your approval the click. The engine types the approved
text, clicks the final button and checks that the composer is empty. If the text is still there after four tries, the
task waits for your click as usual. browsie records the words of that approval in the task: set them with
`auto_click_words`. At the top of `account.json` it covers posts ("Post") and casts ("Cast"); inside `"replies"` it
covers replies ("Reply"). The two are independent. A script that presses the button raises the risk of suspension.

### Replies under named accounts

`"replies": {"accounts": [{"handle", "who"}], "read_profile", "rules", "forbidden", "max_chars", "max_per_day",
"max_age_hours", "drop_after_hours", "auto_click", "auto_click_words"}`

```sh
social-drafts replies myaccount        # reads one search page, drafts replies or none
social-drafts review myaccount/reply/<handle>/<post id>
social-drafts reply-send myaccount     # types one approved reply, you click Reply (see auto_click)
```

X's [developer guidelines](https://docs.x.com/developer-guidelines) (read 2026-12-24) prohibit browser automation
altogether, and allow automated replies only to people who engaged first. This module types in a browser, under posts
of accounts you name, one reply per run, each text approved by you. That limits the volume; it does not make it
allowed. `auto_click` goes further. Replies are not sent through the X API: since 2026-02-23 the self-serve API only
accepts a reply when the author mentioned or quoted you ([changelog](https://docs.x.com/updates/changelog)).

### Add an account

Copy a folder in `accounts/` and edit `account.json`. Every check is optional: an account that declares none has none.

| Key | Meaning |
|---|---|
| `name`, `kind`, `language`, `timezone` | who the posts are for |
| `slots` | `[["wed", "10:00"], ...]`, in the order of `formats` |
| `formats` | `carousel`, `video`, `text`, `image`, `meme` — one post per format each week, unless `plan` is set |
| `plan` | weekly draw: `roles`, `kinds` by role (repeat a kind to weight it), optional `pillars` by role, `angles`, `kind_pillars` / `kind_angles` per kind, `max_per_week`, `cooldown_weeks`; seeded by the Monday date |
| `images` | for `image` posts: `{"key": {"file": "x.png", "shows": "what the screenshot shows"}}`; the model picks a key |
| `kind_rules` | per-kind overrides of the account's check rules, e.g. `{"meme": {"max_chars": 220, "links_allowed": false}}` |
| `clips`, `video_font` | for videos: `{"name": {"file", "shows"}}` |
| `brand`, `pull_sources`, `fonts`, `swipe_label` | repeated brand sentence check, `git pull` of source repositories, font weights, cover label |
| `external_check` | also run `SOCIAL_CHECK_CMD` on each text |
| `buffer_channel` | Buffer channel id, or the `BUFFER_CHANNEL_<ACCOUNT>` variable |
| `sources`, `instructions` | files the model receives, relative to the account folder or absolute |
| `links` | link appended to each format |
| `site`, `colors`, `font`, `logo` | look of the rendered media |
| `forbidden`, `forbidden_patterns` | words, and `[regex, message]` pairs |
| `max_chars`, `max_words_per_sentence`, `max_word_repeats`, `stopwords` | length and repetition |
| `adverb_suffix`, `adverb_exceptions` | for example `ly` |
| `max_hashtags`, `allowed_hashtags`, `links_allowed` | hashtags and links |
| `required` | `{"if": regex, "all": [...], "any": [...]}` |
| `numbers_from_sources`, `ai_tics` | booleans |

## Configuration

The config file is `~/.config/social-drafts/config.toml`. `SOCIAL_DRAFTS_HOME` names your instance folder
(`config.toml`, `secrets.env`, `accounts/`, `data/`, `public/`, `projects.json`), so the clone stays untouched and your
accounts stay private; `SOCIAL_DRAFTS_CONFIG` names one config file. `social-drafts config` shows what applies.

```toml
instance = "~/my-social"              # or SOCIAL_DRAFTS_HOME
hub_command = ["routines"]            # optional approval hub, see "Works with"

[engine]                              # required for generate and replies: no default
type = "command"
command = ["claude", "-p"]            # the prompt goes to stdin, unless an argument is "{prompt}"
# type = "openai"                     # or any OpenAI-compatible endpoint
# base_url = "http://127.0.0.1:8080/v1"
# model = "my-model"
# api_key_env = "MY_API_KEY"

[buffer]
organization_id = ""
media_base_url = ""                   # where Buffer fetches the files of approved posts
media_publish_command = ""            # uploads public/ there, {dir} is replaced
# scheduled_limit = 10

[agents]
command = "~/browsie/bin/admin"

[checks]                              # optional external text check, {file} is replaced
command = ""
clean = ""                            # output that means "nothing found"

[dashboard]
host = "127.0.0.1"
port = 8500
hosts = []                            # other host names accepted
hub_origin = ""                       # a page allowed to embed the dashboard
review_url = ""
agents_url = ""

[paths]
# accounts, data, public, cache
```

Each engine command runs in an empty temporary folder, so no project instructions leak into the drafts. A coding agent
used as an engine may still read your files: restrict it with its own flags (for Claude Code,
`["claude", "-p", "--tools", "", "--setting-sources", ""]`).

Secrets go in `secrets.env` (mode 600) in the instance folder or `~/.config/social-drafts/`, never in the config:
`BUFFER_API_KEY`, `X_CLIENT_ID`, `X_CLIENT_SECRET`. The media upload command may need its own. `SOCIAL_ENV_FILES`
names extra files. Earlier setups keep working: `SOCIAL_HOME`, `instance.env` (`KEY=value` lines, see `.env.example`)
and the `SOCIAL_*` variables. Precedence: environment, `config.toml`, `instance.env`, secrets files.

## Scope

It owns: your account folders, the weekly drafts, approvals given at the terminal, the sending of approved posts and
its dashboard. It does not: schedule itself (use cron, a timer or your scheduler), provide a review web page (that is
the hub's job), run a browser of its own, read analytics, or decide what is true: checks report, you approve.

## Data sources

| Data or action | How | Why |
|---|---|---|
| LinkedIn | Buffer GraphQL API | official, scheduled by Buffer |
| X posts, default | a logged-in browser through browsie | no fee |
| X posts, `"x_publisher": "api"` | [X API](https://docs.x.com/x-api/posts/create-post) | official, paid per post |
| X replies and the posts they answer | browsie | the API refuses unsummoned replies and reading is paid |
| Farcaster | browsie | no documented official endpoint, see below |
| Sources of the drafts | local files, git logs | yours |

### Posting on X: two ways, chosen per account

| | Browser (default) | Official API |
|---|---|---|
| Cost | none | [$0.015 per post, $0.200 per post with a URL](https://docs.x.com/x-api/getting-started/pricing) (read 2026-12-24) |
| X's rules | **prohibited**: ["Non-API automation (scraping, browser automation) results in permanent suspension"](https://docs.x.com/developer-guidelines) | the sanctioned way; automated accounts must carry the "Automated" label |
| Human click | yes, unless `auto_click` | none: your approval publishes |
| Media | image or video | text only here ([X has an upload endpoint](https://docs.x.com/x-api/media/upload-media), not implemented) |

To use the API: create an app in the X developer console, buy credits, enable OAuth 2.0 and add the callback
`http://127.0.0.1:8501/callback` (`X_REDIRECT_URI` to change it). Put `X_CLIENT_ID` (and `X_CLIENT_SECRET` for a
confidential app) in `secrets.env`, run `social-drafts x-login <account>` once per account, then set
`"x_publisher": "api"` in its `account.json`. Tokens are kept in `x-tokens/` in the instance folder, mode 600
([OAuth 2.0 with PKCE](https://docs.x.com/fundamentals/authentication/oauth-2-0/authorization-code)).

The same gate applies: only the approved text, bound to its fingerprint, and only if it was approved while the account
was set to the API. The post is marked `sending` before the request, with an `Idempotency-Key`. A clear refusal (4xx)
is retried at the next runs, three times at most. Anything else is never retried: check X, then
`reopen <post> --posted` or `--deleted`; until then no other post of that account goes out. A post given up after
refusals is `failed`: fix the cause, `reopen` it and approve it again.

### Farcaster

Checked 2026-12-24: the [Farcaster client API](https://docs.farcaster.xyz/reference/farcaster/api) documents no
endpoint to publish a cast. The protocol accepts casts signed with an account key at
[`submitMessage` of a Snapchain node](https://snapchain.farcaster.xyz/reference/httpapi/message), and third parties
such as [Neynar](https://docs.neynar.com/reference/publish-cast) offer a hosted API. Neither is implemented here
(signing needs Ed25519 and BLAKE3, outside the standard library), so casts go through the browser.

## Works with

Each is optional.

**An approval hub**: any program with a review page, for example
[Routines](https://github.com/mahdidaemon/routines). Set `hub_command` and `"approval": "hub"` in an account
(`"routines"` is accepted too). `"tasks": {"drafts", "schedule", "replies", "reply-send"}` names your task ids
(default `social-<account>-<kind>`). Without a hub, everything works and you review at the terminal; posts approved in
a hub that is no longer configured are held, not sent. In this mode the engine trusts the hub's list of approved
drafts.

The contract ("drafts hub"), for any other program that wants to be one:

| Verb, appended to `hub_command` | Output |
|---|---|
| `drafts list [--task TASK] [--state approved\|open\|all] --json` | drafts, newest first. `approved`: approved, not published. `open`: waiting for review or approved. `all` is the default |
| `drafts publish TASK RUN ID [--url URL]` | marks an approved draft as published |
| `drafts reject TASK RUN ID` | rejects a draft |
| `tasks paused --json` | list of the task ids the owner paused |

Exit 0 on success, 1 when refused (reason on stderr), 2 on wrong usage. A draft has `task`, `run`, `id`, `ref`,
`status` (`pending`, `approved`, `rejected`, `published`), `text` (what the person approved), `proposed_text` (what was
deposited), `context` and `link`. Only `approved` counts as approved. A verb that fails or prints something else stops
the run before anything is sent. Nothing is cached between runs, so a withdrawn approval is seen by the next one; the
dashboard keeps its last reading and refreshes it in the background.

Deposit: when the hub runs `generate` or `replies`, it sets `DRAFTS_DIR` to the folder of that run. The tool writes
there `drafts.json` (a list of `title`, `context`, `text`, `platform`, `link`, `ref`, `kind`, `media`), the files in
`media/`, and `result.md`. The hub must ignore any status or id found in that file. Without `DRAFTS_DIR`, nothing is
deposited.

**[browsie](https://github.com/mahdidaemon/browsie)**: X and Farcaster in a logged-in browser. Without it,
those posts are not prepared; an X account on the API needs it only for Farcaster and replies.

**Buffer**: LinkedIn. Without it, LinkedIn drafts can be written and reviewed, not sent.

## Tests

```sh
python3 -m unittest discover -s tests
```

They use a temporary copy of the example accounts and fake Buffer, X, hub, browser and model: nothing is published.
The render test is skipped when Chrome or `pdftoppm` is missing.

## Design choices

- **Approval is bound to content.** It stores a hash of the text, the media bytes and the channel. An edit, a new
  render or a changed file sends the post back to pending.
- **Approval needs a person.** `review` refuses to run without a terminal and accepts only the word `approve`. There is
  no flag to skip it.
- **Upload after approval.** Drafts stay local. Only approved media reach the public folder.
- **No double send.** A post is marked `sending` before the API call (Buffer and X). If the outcome is unknown it is never retried: a
  person checks Buffer. A reopened post replaces its old Buffer entry only once that entry is a draft.
- **Checks report, they do not block.** The model gets one retry with the findings. The reviewer sees what is left.
- **JSON files, no database.** One file per account and week, one lock per account.

## Limits

- The approval gate protects the workflow, not the machine: someone who can write in `data/` or run a pseudo-terminal
  can forge an approval.
- Only the first 50 posts returned by Buffer are read, for taken slots, failures and replaced drafts.
- `numbers_from_sources` checks post bodies only, not slides or image text.
- LinkedIn goes through Buffer only. No analytics.
- X and Farcaster depend on their web pages: a redesign breaks typing, and the task then fails without publishing.
- The dashboard reads the first 50 posts of each Buffer channel and does not approve anything.
- The generic tic checks and the example rules are for English. Rules for another language go in `forbidden_patterns`.
- Carousel slides cannot be edited by hand through the CLI: rewrite the post.
- Long text on a slide is not fitted and can be cut off: look at the PDF before approving.
- The source documents go to whatever `[engine]` points at.
- The X API publisher sends text only: no image, video, thread, poll or reply. A post with a visual is held with an
  alert, never sent without it. `x-login` and the publisher are tested against a fake server, not against X.
- A publisher change does not carry approvals over to the API: review those posts again.

## License

MIT. Some tic patterns follow marketingskills, see `THIRD_PARTY_NOTICES`.

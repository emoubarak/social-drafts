# social-drafts

Drafts a week of social posts per account with a language model, for someone who wants to approve every post before
it goes out: LinkedIn through Buffer, X and Farcaster through a logged-in browser where the final click stays yours
(an account can be set to post on approval).

![A carousel rendered from the fictional Lanternfish example account](docs/carousel.png)

## Features

- One folder per account: source documents, writing instructions, slots, colours and check rules.
- Generator: a carousel PDF, a vertical video and/or a text post with an image per week, using only the account's
  documents. X accounts: one short post per slot.
- Checks: forbidden words and regexes, sentence and post length, repeated words, hashtag count and allow list, links,
  numbers absent from the sources, conditional mentions, signs of machine-written copy.
- Review on the command line: show, edit, approve, reject.
- Scheduling in Buffer: next free slot, never earlier than planned.
- Optional modules, off unless configured: X and Farcaster through browser-agents, reply drafts under named accounts,
  approvals in a Routines review page, web dashboard.

## Requirements

- Python 3.11 or later, standard library only. Linux or macOS (file locks use `fcntl`).
- Chrome or Chromium and `pdftoppm` (poppler) to render the media.
- For generation: a command that reads a prompt on stdin. The default is the Claude Code CLI (`claude -p`).
- For scheduling: a Buffer account with an API key, and a public place for the media files.
- For videos: `ffmpeg` and `ffprobe`. For X and Farcaster: [browser-agents](https://github.com/emoubarak/browser-agents).

## Install

Clone the repository. There is nothing to build or install with pip.

## Usage

Try it offline with an example batch instead of a model:

```sh
python3 social.py generate lanternfish --week 2030-01-07 --from-file examples/lanternfish.json
python3 social.py list
python3 social.py show lanternfish/2030-01-07/text
python3 social.py review lanternfish/2030-01-07/text      # type "approve"
python3 social.py schedule lanternfish --dry-run          # no network, no key
```

With a model:

```sh
python3 social.py generate jordan-rivera --week 2030-01-07
```

Other commands:

```sh
python3 social.py edit lanternfish/2030-01-07/text        # opens $EDITOR, the post goes back to pending
python3 social.py reject lanternfish/2030-01-07/carousel
python3 social.py generate lanternfish --week 2030-01-07 --rewrite carousel "cover is too vague"
python3 social.py reopen lanternfish/2030-01-07/text      # after it reached Buffer
python3 social.py schedule lanternfish                    # real run, see .env.example
```

Set the Buffer channel before reviewing: it is part of what you approve, so changing it cancels approvals.

`schedule` sends what is approved and exits with code 1 when something needs attention, so it can run from cron or a
systemd timer. It has not been run against the live Buffer API in this repository's form: the tests use a fake.

Media: `schedule` copies the files of approved posts to `public/`, then runs `SOCIAL_MEDIA_PUBLISH_CMD` if set (for
example a static hosting CLI, with `{dir}` replaced by the folder). Buffer must be able to fetch them under
`SOCIAL_MEDIA_BASE_URL`.

## Keep your setup outside the clone

Point `SOCIAL_HOME` at a folder of your own. It holds `instance.env`, `accounts/`, `data/`, `public/` and
`projects.json`, so the engine stays untouched and your accounts stay private.

```sh
SOCIAL_HOME=~/my-social python3 social.py list
```

`instance.env` contains `KEY=value` lines (`$VAR` and `~` are expanded, the real environment wins). See
`.env.example`. `SOCIAL_ENV_FILES` names extra files, for secrets kept apart.

## X and Farcaster

An account with `"platform": "x"` (see `accounts/lanternfish-x`) gets one post per slot. Set `SOCIAL_AGENTS_CMD` to
the `bin/admin` of browser-agents, and `"browser_profile"` to a profile logged in to the account. Run
`python3 social.py schedule <account>` every hour: it types at most one approved post, reads it back, and leaves the
task waiting. **You click Post** (and Cast), unless the account sets `auto_click` (below). It never types a second post
while one waits.

Extra keys: `handle`, `rules`, `plan` (`[{"pillar", "visual"}]`), `visuals` (`{"key": {"file", "shows",
"require_all", "require_any"}}`), `visuals_dir`, `allowed_links`, `allowed_numbers`, `git_sources`
(`[{"repo", "days"}]`: recent commit messages become source material), `farcaster` (`{"handle", "bytes", "link"}`).

### Posting on approval

`"auto_click": true` (off by default, JSON `true` only) makes your approval the click. The engine types the approved
text, clicks the final button and checks that the composer is empty. If the text is still there after four tries, the
task waits for your click as usual. browser-agents records the words of that approval in the task: set them with
`auto_click_words`. At the top of `account.json` it covers posts ("Post") and casts ("Cast"); inside `"replies"` it
covers replies ("Reply"). The two are independent. A script that presses the button raises the risk of suspension.

## Replies under named accounts

`"replies": {"accounts": [{"handle", "who"}], "read_profile", "rules", "forbidden", "max_chars", "max_per_day",
"max_age_hours", "drop_after_hours", "auto_click", "auto_click_words"}`

```sh
python3 social.py replies myaccount        # reads one search page, drafts replies or none
python3 social.py review myaccount/reply/<handle>/<post id>
python3 social.py reply-send myaccount     # types one approved reply, you click Reply (see auto_click)
```

X's [automation rules](https://help.x.com/en/rules-and-policies/x-automation) forbid unsolicited automated replies and
replies selected by keyword search, and ask for written approval for AI reply bots. Accounts driven by scripts can be
suspended. This module limits itself to accounts you name, one reply per run, and your approval of each text, which
lowers the risk without removing it. `auto_click` raises it.

## Approvals in Routines

`"approval": "routines"` in an account and `SOCIAL_ROUTINES=/path/to/routines.py`: `generate` and `replies` deposit
drafts in the review page, `schedule` and `reply-send` read back what you approved there. `social.py review` keeps
working. `"tasks": {"drafts", "schedule", "replies", "reply-send"}` names your task ids. In this mode the engine
trusts the hub's list of approved drafts.

## Dashboard

```sh
python3 dashboard/server.py     # http://127.0.0.1:8500
```

Every post by project and account, with its state and what waits for you. Settings: `HOST`, `PORT`, `SOCIAL_HOSTS`,
`SOCIAL_HUB_ORIGIN`, `SOCIAL_REVIEW_URL`, `SOCIAL_AGENTS_URL`. It has no login: expose it only on a private network.

## Add an account

Copy a folder in `accounts/` and edit `account.json`. Every check is optional: an account that declares none has none.

| Key | Meaning |
|---|---|
| `name`, `kind`, `language`, `timezone` | who the posts are for |
| `slots` | `[["wed", "10:00"], ...]`, in the order of `formats` |
| `formats` | `carousel`, `video`, `text` |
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

## Tests

```sh
python3 -m unittest discover -s tests
```

They use a temporary copy of the example accounts, a fake Buffer and a fake model. The render test is skipped when
Chrome or `pdftoppm` is missing.

## Design choices

- **Approval is bound to content.** It stores a hash of the text, the media bytes and the channel. An edit, a new
  render or a changed file sends the post back to pending.
- **Approval needs a person.** `review` refuses to run without a terminal and accepts only the word `approve`. There is
  no flag to skip it.
- **Upload after approval.** Drafts stay local. Only approved media reach the public folder.
- **No double send.** A post is marked `sending` before the API call. If the outcome is unknown it is never retried: a
  person checks Buffer. A reopened post replaces its old Buffer entry only once that entry is a draft.
- **Checks report, they do not block.** The model gets one retry with the findings. The reviewer sees what is left.
- **JSON files, no database.** One file per account and week, one lock per account.

## Known limits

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
- With the default command, the source documents are sent to Anthropic.

## License

MIT. Some tic patterns follow marketingskills, see `THIRD_PARTY_NOTICES`.

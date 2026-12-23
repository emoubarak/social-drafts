# social-drafts

Drafts a week of LinkedIn posts per account with a language model, for someone who runs a company page or a personal
profile and wants to approve every post before Buffer publishes it.

![A carousel rendered from the fictional Lanternfish example account](docs/carousel.png)

## Features

- One folder per account: source documents, writing instructions, slots, colours and check rules.
- Generator: one carousel PDF and/or one text post with an image per week, using only the account's documents.
- Checks: forbidden words and regexes, sentence and post length, repeated words, hashtag count and allow list, links,
  numbers absent from the sources, conditional mentions, signs of machine-written copy.
- Review on the command line: show, edit, approve, reject.
- Scheduling in Buffer: next free slot, never earlier than planned.

## Requirements

- Python 3.11 or later, standard library only. Linux or macOS (file locks use `fcntl`).
- Chrome or Chromium and `pdftoppm` (poppler) to render the media.
- For generation: a command that reads a prompt on stdin. The default is the Claude Code CLI (`claude -p`).
- For scheduling: a Buffer account with an API key, and a public place for the media files.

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

## Add an account

Copy a folder in `accounts/` and edit `account.json`. Every check is optional: an account that declares none has none.

| Key | Meaning |
|---|---|
| `name`, `kind`, `language`, `timezone` | who the posts are for |
| `slots` | `[["wed", "10:00"], ...]`, in the order of `formats` |
| `formats` | `carousel`, `text` |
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
- LinkedIn through Buffer only. No video, no analytics, no web interface.
- The generic tic checks and the example rules are for English. Rules for another language go in `forbidden_patterns`.
- Carousel slides cannot be edited by hand through the CLI: rewrite the post.
- Long text on a slide is not fitted and can be cut off: look at the PDF before approving.
- With the default command, the source documents are sent to Anthropic.

## License

MIT. Some tic patterns follow marketingskills, see `THIRD_PARTY_NOTICES`.

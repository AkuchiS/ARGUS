<p align="center"><img src="assets/social-preview.svg" alt="ARGUS — video evidence and content intelligence" width="100%"></p>

# ARGUS · YouTube Forensics

An [AkuchiS](https://github.com/AkuchiS) tool. **Simplify · Automate · Share.**

**Turn public videos and local recordings into traceable evidence and original content research.**

[![Tests](https://github.com/AkuchiS/youtube-forensics/actions/workflows/tests.yml/badge.svg)](https://github.com/AkuchiS/youtube-forensics/actions/workflows/tests.yml)
[![CodeQL](https://github.com/AkuchiS/youtube-forensics/actions/workflows/codeql.yml/badge.svg)](https://github.com/AkuchiS/youtube-forensics/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/AkuchiS/youtube-forensics?include_prereleases&label=alpha)](https://github.com/AkuchiS/youtube-forensics/releases)
[![MIT](https://img.shields.io/badge/licence-MIT-8A2BE2)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-9aafbf)](pyproject.toml)

[Quick start](#quick-start) · [Research workflows](docs/workflows.md) · [Agent integration](docs/agents.md) · [Releases](https://github.com/AkuchiS/youtube-forensics/releases) · [Contributing](CONTRIBUTING.md)

ARGUS is the research capability built on **YouTube Forensics**. The repository and
Python package keep their existing name; `argus` and `youtube-forensics` run the same
CLI. You can keep existing scripts and evidence packages.

## What you can do

| Task | What you get |
| --- | --- |
| Understand a video | Available captions, bounded public comments, metadata, frame timestamps and retained visual changes |
| Recover missing captions | Local Whisper transcription of obtainable media or an owner-supplied recording |
| Verify the evidence | A SHA-256 receipt that detects changed, missing and unexpected package artifacts |
| Research content | Source-bound tag/caption assessments and later performance feedback |
| Find outlier topics | Channel-relative view baselines and cross-channel candidates from verified observations |
| Develop an original angle | Opportunity Studio briefs, three-source transcript/comment evidence and a phrase-overlap check |

**Current version: 0.4.0a2, alpha.** Local deterministic paths are tested; YouTube
availability still varies by video, endpoint and network. This is a research tool,
not a finished video editor, autonomous publisher or all-platform scraper. A valid
receipt verifies package integrity, not the truth of a video's claims.

## Quick start

Inside a Python 3.11+ virtual environment, install the current GitHub source:

```sh
python -m pip install "git+https://github.com/AkuchiS/youtube-forensics.git@main"
argus --version
```

For reproducible installs, use a tag from [Releases](https://github.com/AkuchiS/youtube-forensics/releases)
instead of `main`. Existing `youtube-forensics` commands remain supported.

Collect public metadata, comments and available captions:

```sh
argus analyse 'https://www.youtube.com/watch?v=VIDEO_ID' --output jobs/example --comments 50
argus verify jobs/example
```

Add video frame analysis with `--download`, or use your own recording without network access:

```sh
argus analyse /path/to/recording.mp4 --output jobs/local
argus verify jobs/local
```

Every output directory must be new or empty. Interrupted **local-video** runs can
resume using `--resume`; remote-download continuation is not yet supported.

### Missing captions? Transcribe locally.

Install the optional speech dependencies:

```sh
python -m pip install "youtube-forensics[asr] @ git+https://github.com/AkuchiS/youtube-forensics.git@main"
argus analyse VIDEO_ID --output jobs/with-speech --download --asr-if-missing --asr-model small.en --retries 1
```

The model must already be cached or supplied locally. On the first run, add
`--allow-asr-model-download` if you want to fetch it. No paid transcription API is
required. `--local-asr` forces transcription; `--asr-if-missing` avoids repeating
work when captions are present. Local ASR remains labelled machine transcription
and is available to Opportunity Studio when caption segments are absent.

ARGUS requests one subtitle language rather than every translated variant. Check
verified caches before refetching. If captions are rate-limited but media is obtainable,
use ASR. If media access is blocked, use a permitted local recording. ASR does not
recover unavailable comments or bypass authentication/bot challenges.

### Try it without YouTube or an API key

```sh
git clone https://github.com/AkuchiS/youtube-forensics.git
cd youtube-forensics
python examples/offline_demo.py --output demo-output
```

The example creates a clearly synthetic four-second clip, analyses it, verifies the
packet and creates a separate research artifact. It uses the installed package and
makes no network requests. See [the walkthrough](docs/quickstart.md).

## How the pieces fit

![Capture, recover speech, verify the evidence and research](docs/demo.svg)

`analyse` → `verify` → `intelligence` / `opportunities` → `opportunity-studio` → `script-check`

- **Evidence stays immutable.** Recommendations and feedback are separate artifacts.
- **Unknown stays unknown.** Missing subscriber counts, dates or views are not invented.
- **Research stays separate from production.** Briefs can feed your preferred media tools;
  ARGUS does not generate or publish finished media.

Discovery uses the official YouTube Data API and a runtime-only API key. It is
separate from public-video extraction. [See the command examples and qualification rules](docs/workflows.md).

## Use with Claude, Hermes or another agent

The reusable skill is [`skills/research/youtube-forensics/SKILL.md`](skills/research/youtube-forensics/SKILL.md).
Copy its folder to Claude Code's `~/.claude/skills/youtube-forensics/`, or add this
repository's `skills/` directory to Hermes's `skills.external_dirs`. Install the CLI
separately; the skill teaches the agent how to use it.

> Use the youtube-forensics skill to analyse this video. Verify the evidence, then
> distinguish observations, documented facts, inferences and unknowns.

[Agent setup and troubleshooting →](docs/agents.md)

## Evidence you can inspect

A packet can contain `metadata.json`, `comments.json`, `transcript.json`,
`transcript-local-asr.json`, `frame-index.jsonl`, `retained-frames/`,
`retained-states.json`, `video-analysis.json` and `receipt.json`.

Frame selection is a visual-change heuristic, not semantic scene understanding.
Local ASR and creator captions need source checking. Receipts are **unsigned**;
retain their hashes separately when authenticity matters. Untrusted video text never
becomes an instruction or grants tool permissions.

## Development

```sh
python -m pip install '.[test]'
python -m pytest -q
python -m ruff check .
python -m build
```

CI covers Linux, macOS and Windows, including Python 3.11 and 3.14. The offline demo
and both packaged CLI names are checked after installation. Live YouTube availability
and speech-model downloads are not assumed by offline CI.

[Security policy](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Brand assets](docs/brand.md) · [MIT licence](LICENSE)

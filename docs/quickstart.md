# First verified result

Create a virtual environment before installing. On macOS/Linux:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install "git+https://github.com/AkuchiS/youtube-forensics.git@main"
```

On Windows PowerShell, use `py -3 -m venv .venv`, then `.venv\Scripts\Activate.ps1` and the same pip command. Use a tagged source URL for a pinned install.

## An offline demo

Clone the repository and run `python examples/offline_demo.py --output demo-output`. No API key, model, source video or external account is needed. The script generates a synthetic clip with three visible colour states, runs the installed analysis and verification commands, then writes a separate intelligence artifact. The resulting demo is not presented as real audience/market data.

Inspect `demo-output/evidence/receipt.json`, `frame-index.jsonl`, `retained-frames/` and `demo-output/intelligence.json`. Run `argus verify demo-output/evidence` yourself. The script refuses an existing output directory.

## A real input

Use a permitted local recording or public YouTube URL. Public collection may lack captions/comments. `--download --asr-if-missing` enables speech fallback when the ASR extra and a local/cached model are available. A blocked source can be replaced with an owner-supplied local recording; no access-control bypass is included.

## Limits and recovery

Output directories must be new or empty. An interrupted local-video run supports `--resume` against the same source and parameters. Keep derived research outside the immutable evidence directory. Verification detects accidental alteration; it does not establish authenticity against an attacker who can replace the whole packet and its unsigned receipt.

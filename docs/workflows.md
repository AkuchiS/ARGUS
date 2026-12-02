# Research workflows

These examples operate on verified evidence. Keep derived outputs outside the immutable input packages.

## Content intelligence and feedback

The evidence package remains immutable. Build a separate intelligence artifact from
one or more verified packages:

```bash
youtube-forensics intelligence \
  --evidence jobs/example \
  --platform youtube \
  --caption 'Build private local AI tools and follow for more.' \
  --hashtag localai --hashtag privacy --hashtag opensource \
  --output intelligence.json
```

After publication metrics are observed, bind them to the exact recommendation without
altering its source evidence:

```bash
youtube-forensics feedback intelligence.json \
  --views 2000 --likes 150 --comments 30 \
  --output performance-feedback.json
```

These artifacts implement ARGUS's Amplify-compatible outcome contract. They are
recommendations and observations, not authority to spend money or publish content.

## ARGUS Opportunity Radar

Build a NexLev-style outlier and niche-research artifact from a corpus of verified
ARGUS evidence packages:

```bash
youtube-forensics opportunities \
  --evidence jobs/channel-a-video-1 \
  --evidence jobs/channel-a-video-2 \
  --evidence jobs/channel-a-video-3 \
  --evidence jobs/channel-b-video-1 \
  --evidence jobs/channel-b-video-2 \
  --evidence jobs/channel-b-video-3 \
  --output opportunity-radar.json
```

The radar uses a leave-one-out median of observed views from the same channel, so
one viral video does not define its own baseline. It requires at least three videos
per channel before assigning an outlier multiplier and at least two independent
channels before surfacing a topic candidate. Subscriber-normalized reach is reported
when the source exposed a follower count; missing fields remain explicitly unknown.

This is the deterministic ARGUS analysis layer. It does not bundle API credentials,
scrape behind logins, or claim that an observed topic is profitable. Optional collectors
and dashboards can consume the artifact without changing its evidence or formula.

## ARGUS Opportunity Studio

Create a quota-bounded metadata corpus with the official YouTube Data API. The key
is read from the environment and never written to the corpus:

```bash
export YOUTUBE_API_KEY='set-this-outside-the-repository'
youtube-forensics discover \
  --query 'local AI agents' \
  --query 'private AI workflow' \
  --as-of '2026-11-17T00:00:00Z' \
  --output discovery-2026-11-17
```

Discovery expands admitted channels through their uploads playlists so each candidate
can be compared with its own channel baseline. It creates metadata-only verified
evidence packages; collect transcripts and bounded comments for the selected videos
with `analyse` before original synthesis.

Build a production-research package after collecting a representative corpus. The
default contract implements the requested gates: published within 30 days, fewer
than 50,000 visible subscribers and at least 10× the video's leave-one-out channel
baseline. It selects up to eight observed-growing and eight observed-declining
topics, then opens the best three transcripts and liked comments for one topic:

```bash
youtube-forensics opportunity-studio \
  --as-of '2026-11-17T00:00:00Z' \
  --evidence jobs/channel-a-1 \
  --evidence jobs/channel-a-2 \
  --evidence jobs/channel-a-3 \
  --evidence jobs/channel-b-1 \
  --evidence jobs/channel-b-2 \
  --evidence jobs/channel-b-3 \
  --output opportunity-studio.json
```

The artifact records openings, durations, transcript text, liked public comments,
the evidence-based trend verdict and the production requirements for an original
script, voiceover, AI/stock/screen-recorded visuals, captions, timestamped edit
notes, thumbnail, title and on-screen text. ARGUS prepares and verifies that brief;
your media-production system performs generation after review.

Before production, check a model- or human-written draft for long exact source
phrases. This is a useful copy guard, not a legal fair-use or originality ruling:

```bash
youtube-forensics script-check \
  --studio opportunity-studio.json \
  --script original-script.txt \
  --output original-script-check.json
```

Trend labels are deliberately narrow. They compare recent-half and older-half
signals inside the supplied corpus using current public views divided by video age.
They are observations, not forecasts; incomplete discovery coverage can never prove
that a niche is dead. For stronger trend confidence, collect scheduled snapshots
instead of treating one current view count as historical analytics.


# ARGUS Opportunity Studio — public-source research

Research date: 17 November 2026. This is provenance for an independent ARGUS
implementation, not imported source code.

## Public implementations reviewed

- [`pandich93/youtube-niche-finder`](https://github.com/pandich93/youtube-niche-finder),
  MIT, reviewed main `bde0dc52916d32ad0f7411b745e00e3dd411e03a`. Useful observed
  behaviours: scheduled channel snapshots, small-channel outliers, keyword momentum,
  one shared calculation across HTTP/MCP/dashboard, local storage and quota awareness.
- [`theograe/open-outlier`](https://github.com/theograe/open-outlier), MIT, reviewed
  main `84e4e1fdfe5a9b15009a958cb99d8bfecfc696ce`. Useful observed
  behaviours: narrow local-first outlier browsing, tracked channels, saved references,
  related-topic discovery and agent-facing REST/MCP/CLI surfaces.
- [`kirbah/mcp-youtube`](https://github.com/kirbah/mcp-youtube), MIT, reviewed main
  `51cec2d7aa953bbf6878c6e64356ac34714a7907`. Useful observed behaviours:
  token-bounded YouTube metadata tools, comments/transcripts and explicit API quota notes.

No implementation file from these repositories was copied. ARGUS keeps its existing
hash-bound evidence model, leave-one-out baseline and missing-data rules, then adds the
requested discovery and production-brief contract independently.

## Primary platform references

- [YouTube `search.list`](https://developers.google.com/youtube/data/reference/rest/v3/search/list):
  `publishedAfter`/`publishedBefore`, bounded pages and incomplete-results warning when
  combining date filters with non-relevance ordering.
- [YouTube `videos.list`](https://developers.google.com/youtube/data/reference/rest/v3/videos/list):
  public video snippet/statistics/content details and batched IDs.
- [YouTube channel resource](https://developers.google.com/youtube/data/reference/rest/v3/channels):
  rounded public subscriber count, hidden-subscriber flag and uploads playlist.
- [YouTube quota calculator](https://developers.google.com/youtube/data/determine_quota_cost):
  every request consumes quota and each additional page is another request.
- [YouTube comments guide](https://developers.google.com/youtube/v3/guides/implementation/comments):
  top-level comment threads can omit replies, so bounded comments are not complete polling.

## Design consequences

- ARGUS reads only an environment-provided API key and stores no credential.
- Discovery is metadata-only and non-exhaustive; selected transcripts/comments are hydrated
  separately and remain untrusted evidence.
- Channel baselines use recent uploads, not views/subscribers alone.
- Growth/decline is labelled as an observed corpus signal. Scheduled snapshots are required
  before claiming historical view acceleration.
- ARGUS prepares the evidence and original-production brief. the selected media-production system performs
  media generation only after originality and human review.

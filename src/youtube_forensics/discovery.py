from __future__ import annotations

import contextlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import timedelta
from pathlib import Path
from typing import Any

from .core import atomic_json, build_receipt, ensure_new_output, sha256_file
from .opportunity_studio import _utc

DISCOVERY_SCHEMA = "argus.youtube-discovery/v1"
API_ROOT = "https://www.googleapis.com/youtube/v3/"
VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?P<seconds>\d+)S$"
)
Fetch = Callable[[str, dict[str, str]], dict[str, Any]]


def _integer(value: Any) -> int | None:
    try:
        result = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if result >= 0 else None


def _duration(value: Any) -> int | None:
    match = DURATION_RE.fullmatch(str(value or ""))
    if not match:
        return None
    parts = {key: int(number or 0) for key, number in match.groupdict().items()}
    return (
        parts["days"] * 86_400 + parts["hours"] * 3_600 + parts["minutes"] * 60 + parts["seconds"]
    )


def _batches(values: Iterable[str], size: int = 50) -> Iterable[list[str]]:
    batch = []
    for value in values:
        if value not in batch:
            batch.append(value)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def _client(api_key: str, *, timeout: float = 20.0) -> Fetch:
    if not api_key.strip():
        raise ValueError("A YouTube Data API key is required")
    if not 1 <= timeout <= 120:
        raise ValueError("timeout must be between 1 and 120 seconds")

    def fetch(resource: str, params: dict[str, str]) -> dict[str, Any]:
        query = urllib.parse.urlencode({**params, "key": api_key})
        request = urllib.request.Request(
            f"{API_ROOT}{resource}?{query}",
            headers={"Accept": "application/json", "User-Agent": "ARGUS/0.4"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    raise RuntimeError(f"YouTube API returned HTTP {response.status}")
                payload = response.read(10 * 1024 * 1024 + 1)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"YouTube API returned HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError("YouTube API request failed") from exc
        if len(payload) > 10 * 1024 * 1024:
            raise RuntimeError("YouTube API response exceeded 10 MiB")
        value = json.loads(payload)
        if not isinstance(value, dict):
            raise RuntimeError("YouTube API returned an invalid response")
        return value

    return fetch


def _items(fetch: Fetch, resource: str, params: dict[str, str]) -> list[dict[str, Any]]:
    value = fetch(resource, params)
    rows = value.get("items") or []
    if not isinstance(rows, list):
        raise RuntimeError(f"YouTube API {resource} response has invalid items")
    return [row for row in rows if isinstance(row, dict)]


def _video_rows(fetch: Fetch, video_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    result = {}
    for batch in _batches(sorted(set(video_ids))):
        for row in _items(
            fetch,
            "videos",
            {
                "part": "snippet,statistics,contentDetails",
                "id": ",".join(batch),
                "maxResults": "50",
            },
        ):
            video_id = str(row.get("id") or "")
            if VIDEO_ID_RE.fullmatch(video_id):
                result[video_id] = row
    return result


def _channel_rows(fetch: Fetch, channel_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    result = {}
    for batch in _batches(sorted(set(channel_ids))):
        for row in _items(
            fetch,
            "channels",
            {
                "part": "snippet,statistics,contentDetails",
                "id": ",".join(batch),
                "maxResults": "50",
            },
        ):
            channel_id = str(row.get("id") or "")
            if channel_id:
                result[channel_id] = row
    return result


def _metadata(
    video_id: str,
    video: dict[str, Any],
    channel: dict[str, Any],
    queries: list[str],
) -> dict[str, Any]:
    snippet = video.get("snippet") or {}
    statistics = video.get("statistics") or {}
    content = video.get("contentDetails") or {}
    channel_statistics = channel.get("statistics") or {}
    channel_snippet = channel.get("snippet") or {}
    published = str(snippet.get("publishedAt") or "")
    timestamp = None
    if published:
        with contextlib.suppress(ValueError):
            timestamp = _utc(published).timestamp()
    value = {
        "id": video_id,
        "title": str(snippet.get("title") or "")[:2_000],
        "description": str(snippet.get("description") or "")[:20_000],
        "timestamp": timestamp,
        "channel": str(channel_snippet.get("title") or snippet.get("channelTitle") or "")[:2_000],
        "channel_id": str(snippet.get("channelId") or channel.get("id") or "")[:2_000],
        "view_count": _integer(statistics.get("viewCount")),
        "like_count": _integer(statistics.get("likeCount")),
        "comment_count": _integer(statistics.get("commentCount")),
        "channel_follower_count": _integer(channel_statistics.get("subscriberCount")),
        "duration": _duration(content.get("duration")),
        "tags": [str(tag)[:500] for tag in (snippet.get("tags") or [])[:500]],
        "categories": sorted(set(queries)),
        "webpage_url": f"https://www.youtube.com/watch?v={video_id}",
    }
    return {key: item for key, item in value.items() if item is not None}


def discover_youtube_metadata(
    queries: Iterable[str],
    output: Path,
    *,
    api_key: str,
    as_of: str,
    window_days: int = 30,
    max_subscribers: int = 50_000,
    max_results_per_query: int = 50,
    baseline_videos: int = 12,
    timeout: float = 20.0,
    fetch_json: Fetch | None = None,
) -> dict[str, Any]:
    clean_queries = sorted({str(query).strip().lower() for query in queries if str(query).strip()})
    if not clean_queries or len(clean_queries) > 20:
        raise ValueError("Provide between 1 and 20 non-empty discovery queries")
    if not 7 <= window_days <= 365:
        raise ValueError("window_days must be between 7 and 365")
    if not 1 <= max_subscribers <= 100_000_000:
        raise ValueError("max_subscribers must be between 1 and 100000000")
    if not 1 <= max_results_per_query <= 50:
        raise ValueError("max_results_per_query must be between 1 and 50")
    if not 3 <= baseline_videos <= 50:
        raise ValueError("baseline_videos must be between 3 and 50")
    as_of_time = _utc(as_of)
    output = ensure_new_output(Path(output))
    fetch = fetch_json or _client(api_key, timeout=timeout)
    call_counts: dict[str, int] = defaultdict(int)

    def counted(resource: str, params: dict[str, str]) -> dict[str, Any]:
        call_counts[resource] += 1
        return fetch(resource, params)

    candidate_queries: dict[str, set[str]] = defaultdict(set)
    after = (as_of_time - timedelta(days=window_days)).isoformat().replace("+00:00", "Z")
    before = as_of_time.isoformat().replace("+00:00", "Z")
    for query in clean_queries:
        rows = _items(
            counted,
            "search",
            {
                "part": "snippet",
                "type": "video",
                "q": query,
                "publishedAfter": after,
                "publishedBefore": before,
                "order": "date",
                "maxResults": str(max_results_per_query),
            },
        )
        for row in rows:
            identifier = row.get("id") or {}
            video_id = str(identifier.get("videoId") or "") if isinstance(identifier, dict) else ""
            if VIDEO_ID_RE.fullmatch(video_id):
                candidate_queries[video_id].add(query)
    candidates = _video_rows(counted, candidate_queries)
    channel_ids = {
        str((row.get("snippet") or {}).get("channelId") or "") for row in candidates.values()
    }
    channels = _channel_rows(counted, channel_ids)
    admitted_channels = {}
    excluded_channels = defaultdict(int)
    for channel_id, channel in channels.items():
        statistics = channel.get("statistics") or {}
        if statistics.get("hiddenSubscriberCount") is True:
            excluded_channels["hidden_subscribers"] += 1
            continue
        subscribers = _integer(statistics.get("subscriberCount"))
        if subscribers is None:
            excluded_channels["missing_subscribers"] += 1
        elif subscribers >= max_subscribers:
            excluded_channels["channel_too_large"] += 1
        else:
            admitted_channels[channel_id] = channel
    baseline_ids: set[str] = set()
    for _channel_id, channel in sorted(admitted_channels.items()):
        uploads = str(
            (((channel.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads"))
            or ""
        )
        if not uploads:
            excluded_channels["missing_uploads_playlist"] += 1
            continue
        for row in _items(
            counted,
            "playlistItems",
            {
                "part": "contentDetails",
                "playlistId": uploads,
                "maxResults": str(baseline_videos),
            },
        ):
            video_id = str((row.get("contentDetails") or {}).get("videoId") or "")
            if VIDEO_ID_RE.fullmatch(video_id):
                baseline_ids.add(video_id)
    videos = _video_rows(counted, set(candidates) | baseline_ids)
    jobs = []
    for video_id, video in sorted(videos.items()):
        channel_id = str((video.get("snippet") or {}).get("channelId") or "")
        channel = admitted_channels.get(channel_id)
        if channel is None:
            continue
        queries_for_video = sorted(candidate_queries.get(video_id, set()))
        job = output / "evidence" / video_id
        job.mkdir(parents=True, mode=0o700)
        atomic_json(
            job / "metadata.json",
            {
                "schema": "youtube-forensics.youtube-metadata/v1",
                "metadata": _metadata(video_id, video, channel, queries_for_video),
                "classification": "PUBLIC_METADATA_UNVERIFIED",
            },
        )
        atomic_json(
            job / "comments.json",
            {
                "schema": "youtube-forensics.youtube-comments/v1",
                "video_id": video_id,
                "comments": [],
                "classification": "NOT_COLLECTED_DISCOVERY_METADATA_ONLY",
            },
        )
        atomic_json(
            job / "transcript.json",
            {
                "schema": "youtube-forensics.transcript/v1",
                "video_id": video_id,
                "segments": [],
                "classification": "NOT_COLLECTED_DISCOVERY_METADATA_ONLY",
            },
        )
        receipt = build_receipt(
            job,
            input_value=f"https://www.youtube.com/watch?v={video_id}",
            network_used=True,
            acquisition={
                "source": "youtube-data-api-v3",
                "discovery_queries": queries_for_video,
                "credential_stored": False,
            },
            video=None,
        )
        jobs.append(
            {
                "video_id": video_id,
                "path": job.relative_to(output).as_posix(),
                "receipt_sha256": receipt["receipt_sha256"],
                "candidate": bool(queries_for_video),
            }
        )
    manifest = {
        "schema": DISCOVERY_SCHEMA,
        "status": "DISCOVERY_METADATA_READY_FOR_ARGUS_REVIEW",
        "parameters": {
            "queries": clean_queries,
            "as_of": before,
            "published_after": after,
            "window_days": window_days,
            "maximum_channel_subscribers_exclusive": max_subscribers,
            "max_results_per_query": max_results_per_query,
            "baseline_videos": baseline_videos,
        },
        "coverage": {
            "candidate_videos": len(candidate_queries),
            "admitted_channels": len(admitted_channels),
            "evidence_packages": len(jobs),
            "excluded_channels": dict(sorted(excluded_channels.items())),
            "api_calls_by_resource": dict(sorted(call_counts.items())),
        },
        "jobs": jobs,
        "limitations": [
            "YouTube search results are bounded and not guaranteed exhaustive.",
            (
                "Discovery packages contain metadata only; hydrate selected videos for "
                "transcripts/comments."
            ),
            "The API key is read at runtime and is never stored in an artifact.",
            "No result authorizes copying, generation, publication or account mutation.",
        ],
    }
    atomic_json(output / "discovery-manifest.json", manifest)
    return {
        "manifest": str(output / "discovery-manifest.json"),
        "manifest_sha256": sha256_file(output / "discovery-manifest.json"),
        "evidence_packages": len(jobs),
    }


__all__ = ["DISCOVERY_SCHEMA", "discover_youtube_metadata"]

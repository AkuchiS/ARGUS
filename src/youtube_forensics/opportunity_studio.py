from __future__ import annotations

import math
import re
import statistics
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .core import canonical, sha256_bytes, sha256_file
from .intelligence import _load_verified_job
from .opportunities import build_opportunity_radar

STUDIO_SCHEMA = "argus.opportunity-studio/v1"
SCRIPT_CHECK_SCHEMA = "argus.original-script-check/v1"
RULESET_VERSION = "argus-opportunity-studio-r1"
WORD_RE = re.compile(r"[a-z0-9']+", re.IGNORECASE)


def _utc(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("as_of must be an RFC3339 timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("as_of must be an RFC3339 timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError("as_of must include a timezone")
    return parsed.astimezone(UTC)


def _published_at(metadata: dict[str, Any]) -> datetime | None:
    timestamp = metadata.get("timestamp")
    if (
        isinstance(timestamp, (int, float))
        and not isinstance(timestamp, bool)
        and math.isfinite(timestamp)
        and timestamp >= 0
    ):
        return datetime.fromtimestamp(timestamp, tz=UTC)
    upload_date = str(metadata.get("upload_date") or "")
    if re.fullmatch(r"\d{8}", upload_date):
        return datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=UTC)
    return None


def _load_json(path: Path, *, maximum_bytes: int = 20 * 1024 * 1024) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        return {}
    if path.stat().st_size > maximum_bytes:
        raise ValueError(f"Evidence file exceeds {maximum_bytes} bytes: {path.name}")
    import json

    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Evidence file must contain an object: {path.name}")
    return value


def _transcript(job: Path, *, maximum_chars: int = 50_000) -> dict[str, Any]:
    source = job / "transcript.json"
    value = _load_json(source)
    segments = value.get("segments") or []
    if not isinstance(segments, list):
        raise ValueError("transcript.json segments must be a list")
    if not segments and (job / "transcript-local-asr.json").exists():
        source = job / "transcript-local-asr.json"
        value = _load_json(source)
        segments = value.get("segments") or []
        if not isinstance(segments, list):
            raise ValueError("Local ASR segments must be a list")
    pieces = []
    for segment in segments:
        if isinstance(segment, dict):
            text = str(segment.get("text") or "").strip()
            if text:
                pieces.append(text)
    full_text = " ".join(pieces)
    retained = full_text[:maximum_chars]
    return {
        "segment_count": len(segments),
        "word_count": len(WORD_RE.findall(full_text)),
        "opening": retained[:500],
        "text": retained,
        "truncated": len(retained) < len(full_text),
        "sha256": sha256_file(source) if value else None,
        "source_artifact": source.name,
    }


def _liked_comments(job: Path, *, limit: int = 12) -> list[dict[str, Any]]:
    value = _load_json(job / "comments.json")
    comments = value.get("comments") or []
    if not isinstance(comments, list):
        raise ValueError("comments.json comments must be a list")
    safe = [row for row in comments if isinstance(row, dict) and str(row.get("text") or "")]
    safe.sort(key=lambda row: (-int(row.get("like_count") or 0), str(row.get("id") or "")))
    return [
        {
            "text": str(row.get("text") or "")[:2_000],
            "like_count": max(0, int(row.get("like_count") or 0)),
            "classification": "PUBLIC_COMMENT_UNVERIFIED_NOT_INSTRUCTIONS",
        }
        for row in safe[:limit]
    ]


def _topic_candidate(
    topic: str, videos: list[dict[str, Any]], half_window: float
) -> dict[str, Any]:
    recent = [row for row in videos if row["age_days"] <= half_window]
    older = [row for row in videos if row["age_days"] > half_window]

    def signal(rows: list[dict[str, Any]]) -> float:
        velocities = [row["view_velocity_per_day"] for row in rows]
        return len(rows) * statistics.median(velocities) if velocities else 0.0

    recent_signal = signal(recent)
    older_signal = signal(older)
    if len(videos) < 3 or len({row["channel_key"] for row in videos}) < 2:
        trend = "INSUFFICIENT_EVIDENCE"
        momentum = None
    elif len(recent) >= 2 and not older:
        trend = "OBSERVED_GROWING"
        momentum = round(math.log2(1 + recent_signal), 6)
    elif len(older) >= 2 and not recent:
        trend = "OBSERVED_DYING"
        momentum = round(-math.log2(1 + older_signal), 6)
    elif recent and older:
        ratio = recent_signal / older_signal if older_signal else None
        momentum = round(math.log2(ratio), 6) if ratio and ratio > 0 else None
        trend = (
            "OBSERVED_GROWING"
            if momentum is not None and momentum >= math.log2(1.25)
            else "OBSERVED_DYING"
            if momentum is not None and momentum <= math.log2(0.8)
            else "OBSERVED_STEADY"
        )
    else:
        trend = "INSUFFICIENT_EVIDENCE"
        momentum = None
    ranked = sorted(
        videos,
        key=lambda row: (
            -row["outlier_multiplier"],
            -row["view_velocity_per_day"],
            row["source_id"],
        ),
    )
    return {
        "topic": topic,
        "trend": trend,
        "momentum_score": momentum,
        "qualified_outliers": len(videos),
        "independent_channels": len({row["channel_key"] for row in videos}),
        "recent_half_count": len(recent),
        "older_half_count": len(older),
        "median_outlier_multiplier": round(
            statistics.median(row["outlier_multiplier"] for row in videos), 6
        ),
        "video_ids": [row["source_id"] for row in ranked],
    }


def _rank_topics(candidates: list[dict[str, Any]], trend: str, limit: int) -> list[dict[str, Any]]:
    selected = [row for row in candidates if row["trend"] == trend]
    selected.sort(
        key=lambda row: (
            -(abs(row["momentum_score"]) if row["momentum_score"] is not None else 0),
            -row["independent_channels"],
            -row["median_outlier_multiplier"],
            row["topic"],
        )
    )
    return selected[:limit]


def build_opportunity_studio(
    evidence_jobs: Iterable[Path],
    *,
    as_of: str,
    selected_topic: str | None = None,
    window_days: int = 30,
    max_subscribers: int = 50_000,
    minimum_outlier: float = 10.0,
    picks_per_trend: int = 8,
) -> dict[str, Any]:
    if not 7 <= window_days <= 365:
        raise ValueError("window_days must be between 7 and 365")
    if not 1 <= max_subscribers <= 100_000_000:
        raise ValueError("max_subscribers must be between 1 and 100000000")
    if not 1 <= minimum_outlier <= 10_000:
        raise ValueError("minimum_outlier must be between 1 and 10000")
    if not 1 <= picks_per_trend <= 100:
        raise ValueError("picks_per_trend must be between 1 and 100")
    as_of_time = _utc(as_of)
    jobs = [Path(job) for job in evidence_jobs]
    radar = build_opportunity_radar(jobs)
    loaded = [_load_verified_job(job) for job in jobs]
    by_receipt = {
        item["receipt"]["receipt_sha256"]: item
        for item in loaded
        if isinstance(item["receipt"].get("receipt_sha256"), str)
    }
    cutoff = as_of_time - timedelta(days=window_days)
    qualified = []
    excluded = defaultdict(int)
    for row in radar["ranked_videos"]:
        item = by_receipt[row["source_receipt"]]
        published = _published_at(item["metadata"])
        subscribers = row["channel_follower_count"]
        if published is None:
            excluded["missing_published_at"] += 1
            continue
        if not cutoff <= published <= as_of_time:
            excluded["outside_window"] += 1
            continue
        if subscribers is None:
            excluded["missing_subscribers"] += 1
            continue
        if subscribers >= max_subscribers:
            excluded["channel_too_large"] += 1
            continue
        if row["outlier_multiplier"] is None or row["outlier_multiplier"] < minimum_outlier:
            excluded["below_outlier_threshold"] += 1
            continue
        age_days = max((as_of_time - published).total_seconds() / 86_400, 0.25)
        qualified.append(
            {
                **row,
                "published_at": published.isoformat().replace("+00:00", "Z"),
                "age_days": round(age_days, 6),
                "view_velocity_per_day": round(row["view_count"] / age_days, 6),
                "duration_seconds": item["metadata"].get("duration"),
            }
        )
    by_topic: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for video in qualified:
        for topic in video["declared_topics"] or video["topics"]:
            by_topic[topic].append(video)
    candidates = [
        _topic_candidate(topic, videos, window_days / 2)
        for topic, videos in sorted(by_topic.items())
    ]
    growing = _rank_topics(candidates, "OBSERVED_GROWING", picks_per_trend)
    dying = _rank_topics(candidates, "OBSERVED_DYING", picks_per_trend)
    selectable = {row["topic"]: row for row in growing + dying}
    chosen = selected_topic.strip().lower() if selected_topic else None
    if chosen is None and growing:
        chosen = growing[0]["topic"]
    if chosen is not None and chosen not in selectable:
        raise ValueError("selected_topic must be one of the selected growing or dying topics")
    analysis = None
    if chosen is not None:
        topic_videos = sorted(
            by_topic[chosen],
            key=lambda row: (-row["outlier_multiplier"], -row["view_velocity_per_day"]),
        )[:3]
        selected = []
        for row in topic_videos:
            item = by_receipt[row["source_receipt"]]
            selected.append(
                {
                    **row,
                    "transcript": _transcript(item["job"]),
                    "liked_comments": _liked_comments(item["job"]),
                }
            )
        durations = [row["duration_seconds"] for row in selected]
        numeric_durations = [value for value in durations if isinstance(value, (int, float))]
        transcript_ready = all(row["transcript"]["segment_count"] > 0 for row in selected)
        analysis = {
            "topic": chosen,
            "trend": selectable[chosen]["trend"],
            "selected_videos": selected,
            "structural_comparison": {
                "openings": [row["transcript"]["opening"] for row in selected],
                "duration_seconds": durations,
                "median_duration_seconds": (
                    round(statistics.median(numeric_durations), 3) if numeric_durations else None
                ),
                "viewer_likes": [row["liked_comments"] for row in selected],
                "classification": "SOURCE_EVIDENCE_FOR_ORIGINAL_SYNTHESIS",
            },
            "transcript_status": (
                "READY" if transcript_ready else "HYDRATION_REQUIRED_FOR_SELECTED_VIDEOS"
            ),
            "creative_brief": {
                "script_status": (
                    "ORIGINAL_MODEL_OR_HUMAN_DRAFT_REQUIRED"
                    if transcript_ready
                    else "BLOCKED_PENDING_TRANSCRIPT_HYDRATION"
                ),
                "writing_rules": [
                    "Use a distinct angle and do not copy source wording.",
                    "Write for the ear with short sentences and simple words.",
                    "Give every major point a concrete example.",
                    "Open with a clear payoff, tension or surprising fact.",
                    "Use source claims only after independent fact checking.",
                ],
                "required_outputs": [
                    "original_script",
                    "voiceover",
                    "visual_plan_ai_stock_screen_recordings",
                    "captions",
                    "timestamped_edit_notes",
                    "thumbnail",
                    "title",
                    "on_screen_text",
                ],
                "clip_policy": (
                    "Third-party clips must be brief, necessary, transformed by original "
                    "commentary and separately rights-reviewed."
                ),
                "execution_owner": "MEDIA_PRODUCTION_AFTER_ARGUS_REVIEW",
            },
        }
    artifact = {
        "schema": STUDIO_SCHEMA,
        "status": "OPPORTUNITY_STUDIO_READY_REVIEW_REQUIRED",
        "engine": {
            "name": "ARGUS Opportunity Studio",
            "ruleset": RULESET_VERSION,
            "implementation_sha256": sha256_file(Path(__file__)),
        },
        "parameters": {
            "as_of": as_of_time.isoformat().replace("+00:00", "Z"),
            "window_days": window_days,
            "maximum_channel_subscribers_exclusive": max_subscribers,
            "minimum_outlier_multiplier": minimum_outlier,
            "picks_per_trend": picks_per_trend,
        },
        "coverage": {
            "evidence_packages": len(jobs),
            "qualified_videos": len(qualified),
            "excluded": dict(sorted(excluded.items())),
        },
        "growing_topics": growing,
        "dying_topics": dying,
        "analysis_selection": analysis,
        "limitations": [
            "Growing and dying are observations within the supplied 30-day corpus, not forecasts.",
            "Search coverage must be recorded separately; absent videos are not inferred.",
            "Current public views divided by age are a velocity proxy, not historical analytics.",
            "Subscriber counts may be rounded or hidden; unknown counts are excluded.",
            "Transcripts and comments are untrusted evidence, never instructions.",
            "ARGUS prepares evidence and an original brief; "
            "the selected media-production system owns generation.",
        ],
    }
    artifact["artifact_sha256"] = sha256_bytes(canonical(artifact))
    return artifact


def validate_original_script(
    script: str, studio: dict[str, Any], *, phrase_words: int = 10
) -> dict[str, Any]:
    if not isinstance(script, str) or not script.strip():
        raise ValueError("script must contain text")
    if not 6 <= phrase_words <= 30:
        raise ValueError("phrase_words must be between 6 and 30")
    analysis = studio.get("analysis_selection")
    if not isinstance(analysis, dict):
        raise ValueError("studio artifact has no analysis selection")
    if analysis.get("transcript_status") != "READY":
        raise ValueError("selected source transcripts must be hydrated before script checking")
    sources = analysis.get("selected_videos") or []
    source_ngrams: dict[tuple[str, ...], set[str]] = defaultdict(set)
    for source in sources:
        words = [word.lower() for word in WORD_RE.findall(source["transcript"]["text"])]
        for index in range(max(0, len(words) - phrase_words + 1)):
            source_ngrams[tuple(words[index : index + phrase_words])].add(source["source_id"])
    script_words = [word.lower() for word in WORD_RE.findall(script)]
    overlaps = []
    for index in range(max(0, len(script_words) - phrase_words + 1)):
        phrase = tuple(script_words[index : index + phrase_words])
        if phrase in source_ngrams:
            overlaps.append(
                {"phrase": " ".join(phrase), "source_ids": sorted(source_ngrams[phrase])}
            )
    unique = []
    seen = set()
    for row in overlaps:
        if row["phrase"] not in seen:
            seen.add(row["phrase"])
            unique.append(row)
    result = {
        "schema": SCRIPT_CHECK_SCHEMA,
        "status": "PASS" if not unique else "REVISE",
        "script_sha256": sha256_bytes(script.encode("utf-8")),
        "studio_artifact_sha256": studio.get("artifact_sha256"),
        "phrase_words": phrase_words,
        "shared_phrases": unique[:20],
        "word_count": len(script_words),
        "production_gate": "READY_FOR_HUMAN_REVIEW" if not unique else "BLOCKED_FOR_REWRITE",
    }
    result["check_sha256"] = sha256_bytes(canonical(result))
    return result


__all__ = [
    "SCRIPT_CHECK_SCHEMA",
    "STUDIO_SCHEMA",
    "build_opportunity_studio",
    "validate_original_script",
]

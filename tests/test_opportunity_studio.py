from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from youtube_forensics.core import atomic_json, build_receipt
from youtube_forensics.opportunity_studio import (
    _transcript,
    build_opportunity_studio,
    validate_original_script,
)

AS_OF = datetime(2026, 11, 17, 0, 0, tzinfo=UTC)


def test_studio_reads_recovered_asr_and_binds_its_actual_hash(tmp_path):
    from youtube_forensics.core import sha256_file

    atomic_json(tmp_path / "transcript.json", {"segments": []})
    source = tmp_path / "transcript-local-asr.json"
    atomic_json(source, {"segments": [{"text": "Recovered original speech"}]})
    result = _transcript(tmp_path)
    assert result["text"] == "Recovered original speech"
    assert result["source_artifact"] == source.name
    assert result["sha256"] == sha256_file(source)


def test_studio_prefers_existing_captions_over_local_asr(tmp_path):
    atomic_json(tmp_path / "transcript.json", {"segments": [{"text": "Caption"}]})
    atomic_json(tmp_path / "transcript-local-asr.json", {"segments": [{"text": "ASR"}]})
    assert _transcript(tmp_path)["text"] == "Caption"


def evidence(
    root: Path,
    *,
    video_id: str,
    channel: str,
    views: int,
    age_days: int,
    topic: str,
    subscribers: int = 1_000,
    transcript: str = "",
) -> Path:
    root.mkdir()
    metadata = {
        "id": video_id,
        "channel_id": channel,
        "channel": channel,
        "title": f"{topic} practical example {video_id}",
        "tags": [topic],
        "view_count": views,
        "channel_follower_count": subscribers,
        "duration": 480 + age_days,
        "timestamp": (AS_OF - timedelta(days=age_days)).timestamp(),
    }
    atomic_json(
        root / "metadata.json",
        {
            "schema": "youtube-forensics.youtube-metadata/v1",
            "metadata": metadata,
            "classification": "PUBLIC_METADATA_UNVERIFIED",
        },
    )
    atomic_json(
        root / "transcript.json",
        {
            "schema": "youtube-forensics.transcript/v1",
            "segments": [{"start": 0, "duration": 10, "text": transcript}],
        },
    )
    atomic_json(
        root / "comments.json",
        {
            "schema": "youtube-forensics.youtube-comments/v1",
            "comments": [
                {"id": f"{video_id}-2", "text": "The practical example helped", "like_count": 4},
                {"id": f"{video_id}-1", "text": "Strong opening", "like_count": 12},
            ],
        },
    )
    build_receipt(
        root,
        input_value=f"https://www.youtube.com/watch?v={video_id}",
        network_used=True,
        acquisition={"source": "youtube"},
        video=None,
    )
    return root


def corpus(tmp_path: Path) -> list[Path]:
    jobs = []
    transcript = (
        "Most people miss the first small signal because they wait for a perfect answer. "
        "Here is a concrete example that shows the mechanism in plain language."
    )
    for group, topic, ages in (
        ("g", "growing-topic", (2, 4, 6)),
        ("d", "dying-topic", (20, 23, 27)),
    ):
        for number, age in enumerate(ages, start=1):
            channel = f"{group}-channel-{number}"
            jobs.append(
                evidence(
                    tmp_path / f"{group}{number}-outlier",
                    video_id=f"{group}{number}-outlier",
                    channel=channel,
                    views=1_500 + number * 100,
                    age_days=age,
                    topic=topic,
                    transcript=transcript,
                )
            )
            for peer, views in ((1, 100), (2, 110)):
                jobs.append(
                    evidence(
                        tmp_path / f"{group}{number}-peer-{peer}",
                        video_id=f"{group}{number}-peer-{peer}",
                        channel=channel,
                        views=views,
                        age_days=50 + peer,
                        topic="channel-baseline",
                    )
                )
    return jobs


def test_studio_selects_small_channel_ten_x_topics_and_three_sources(tmp_path: Path) -> None:
    result = build_opportunity_studio(corpus(tmp_path), as_of="2026-11-17T00:00:00Z")
    assert result["schema"] == "argus.opportunity-studio/v1"
    assert result["coverage"]["qualified_videos"] == 6
    assert result["growing_topics"][0]["topic"] == "growing-topic"
    assert result["growing_topics"][0]["trend"] == "OBSERVED_GROWING"
    assert result["dying_topics"][0]["topic"] == "dying-topic"
    assert result["dying_topics"][0]["trend"] == "OBSERVED_DYING"
    analysis = result["analysis_selection"]
    assert analysis["topic"] == "growing-topic"
    assert len(analysis["selected_videos"]) == 3
    assert all(row["transcript"]["word_count"] > 10 for row in analysis["selected_videos"])
    assert analysis["structural_comparison"]["viewer_likes"][0][0]["like_count"] == 12
    assert "voiceover" in analysis["creative_brief"]["required_outputs"]
    assert analysis["creative_brief"]["execution_owner"] == "MEDIA_PRODUCTION_AFTER_ARGUS_REVIEW"


def test_studio_is_deterministic_and_topic_must_be_selected_candidate(tmp_path: Path) -> None:
    jobs = corpus(tmp_path)
    first = build_opportunity_studio(jobs, as_of="2026-11-17T00:00:00+00:00")
    second = build_opportunity_studio(reversed(jobs), as_of="2026-11-17T00:00:00Z")
    assert first == second
    with pytest.raises(ValueError, match="selected_topic"):
        build_opportunity_studio(jobs, as_of="2026-11-17T00:00:00Z", selected_topic="other")


def test_filters_large_channels_and_non_outliers(tmp_path: Path) -> None:
    jobs = corpus(tmp_path)
    jobs.append(
        evidence(
            tmp_path / "large",
            video_id="large",
            channel="large-channel",
            views=1_000_000,
            age_days=1,
            topic="growing-topic",
            subscribers=50_000,
        )
    )
    result = build_opportunity_studio(jobs, as_of="2026-11-17T00:00:00Z")
    assert result["coverage"]["excluded"]["channel_too_large"] == 1
    assert result["coverage"]["excluded"].get("below_outlier_threshold", 0) == 0


def test_originality_gate_blocks_shared_ten_word_phrase(tmp_path: Path) -> None:
    studio = build_opportunity_studio(corpus(tmp_path), as_of="2026-11-17T00:00:00Z")
    copied = (
        "Most people miss the first small signal because they wait for a perfect answer. "
        "Then we add a new ending."
    )
    blocked = validate_original_script(copied, studio)
    assert blocked["status"] == "REVISE"
    assert blocked["production_gate"] == "BLOCKED_FOR_REWRITE"
    original = (
        "A quiet pattern is changing how small teams work. Start with a notebook. "
        "Measure one result each day. For example, record the time saved after every task."
    )
    passed = validate_original_script(original, studio)
    assert passed["status"] == "PASS"
    assert passed["production_gate"] == "READY_FOR_HUMAN_REVIEW"


@pytest.mark.parametrize("as_of", ["", "2026-11-17", "not-a-date"])
def test_requires_timezone_bound_as_of(tmp_path: Path, as_of: str) -> None:
    with pytest.raises(ValueError, match="as_of"):
        build_opportunity_studio(corpus(tmp_path), as_of=as_of)

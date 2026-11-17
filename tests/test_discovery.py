from __future__ import annotations

import json
from pathlib import Path

from youtube_forensics.core import verify_job
from youtube_forensics.discovery import discover_youtube_metadata
from youtube_forensics.opportunity_studio import build_opportunity_studio, validate_original_script

CANDIDATES = ["00000000001", "00000000002", "00000000003"]
CHANNELS = ["channel-1", "channel-2", "channel-3"]
BASELINES = {
    "upl-channel-1": ["00000000101", "00000000102"],
    "upl-channel-2": ["00000000201", "00000000202"],
    "upl-channel-3": ["00000000301", "00000000302"],
}


def fake_fetch(resource: str, params: dict[str, str]) -> dict:
    if resource == "search":
        return {
            "items": [
                {"id": {"videoId": video_id}, "snippet": {"channelId": channel}}
                for video_id, channel in zip(CANDIDATES, CHANNELS, strict=True)
            ]
        }
    if resource == "channels":
        return {
            "items": [
                {
                    "id": channel,
                    "snippet": {"title": channel},
                    "statistics": {
                        "subscriberCount": "1200",
                        "hiddenSubscriberCount": False,
                    },
                    "contentDetails": {"relatedPlaylists": {"uploads": f"upl-{channel}"}},
                }
                for channel in params["id"].split(",")
            ]
        }
    if resource == "playlistItems":
        return {
            "items": [
                {"contentDetails": {"videoId": video_id}}
                for video_id in BASELINES[params["playlistId"]]
            ]
        }
    if resource == "videos":
        rows = []
        all_baselines = [video_id for values in BASELINES.values() for video_id in values]
        for video_id in params["id"].split(","):
            if video_id in CANDIDATES:
                index = CANDIDATES.index(video_id)
                channel = CHANNELS[index]
                views = 2_000 + index * 100
                published = f"2026-11-{15 - index:02d}T00:00:00Z"
                title = f"Local agents opportunity {index}"
            else:
                index = all_baselines.index(video_id)
                channel = CHANNELS[index // 2]
                views = 100 + index % 2
                published = "2026-09-01T00:00:00Z"
                title = "Channel baseline"
            rows.append(
                {
                    "id": video_id,
                    "snippet": {
                        "channelId": channel,
                        "channelTitle": channel,
                        "title": title,
                        "description": "public description",
                        "publishedAt": published,
                        "tags": ["local-agents"] if video_id in CANDIDATES else [],
                    },
                    "statistics": {
                        "viewCount": str(views),
                        "likeCount": "10",
                        "commentCount": "3",
                    },
                    "contentDetails": {"duration": "PT8M30S"},
                }
            )
        return {"items": rows}
    raise AssertionError(resource)


def test_discovery_builds_verified_key_free_corpus_and_studio_input(tmp_path: Path) -> None:
    output = tmp_path / "discovery"
    result = discover_youtube_metadata(
        ["local agents"],
        output,
        api_key="test-secret-key",
        as_of="2026-11-17T00:00:00Z",
        fetch_json=fake_fetch,
    )
    assert result["evidence_packages"] == 9
    manifest = json.loads((output / "discovery-manifest.json").read_text())
    assert manifest["schema"] == "argus.youtube-discovery/v1"
    assert manifest["coverage"]["candidate_videos"] == 3
    assert manifest["coverage"]["api_calls_by_resource"]["playlistItems"] == 3
    jobs = [output / row["path"] for row in manifest["jobs"]]
    assert all(verify_job(job)["verified"] for job in jobs)
    assert "test-secret-key" not in "".join(
        path.read_text(encoding="utf-8") for path in output.rglob("*") if path.is_file()
    )

    studio = build_opportunity_studio(jobs, as_of="2026-11-17T00:00:00Z")
    assert studio["growing_topics"][0]["topic"] == "local agents"
    assert studio["analysis_selection"]["transcript_status"].startswith("HYDRATION_REQUIRED")
    assert studio["analysis_selection"]["creative_brief"]["script_status"].startswith("BLOCKED")
    try:
        validate_original_script("This script cannot be accepted yet.", studio)
    except ValueError as exc:
        assert "hydrated" in str(exc)
    else:
        raise AssertionError("metadata-only discovery must not pass script checking")

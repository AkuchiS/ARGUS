from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .core import analyse_local_video, atomic_json, build_receipt, prepare_output, verify_job
from .discovery import discover_youtube_metadata
from .intelligence import build_feedback, build_intelligence
from .opportunities import build_opportunity_radar
from .opportunity_studio import build_opportunity_studio, validate_original_script
from .youtube import canonical_youtube_url, collect_youtube, transcribe_local


def _require_free_space(path: Path, minimum_gib: float) -> None:
    free_gib = shutil.disk_usage(path).free / 1024**3
    if free_gib < minimum_gib:
        raise RuntimeError(f"Only {free_gib:.2f} GiB free; {minimum_gib:.2f} GiB is required")


def _failure_details(exc: BaseException, input_value: str, output: Path) -> tuple[str, str]:
    """Return useful failure text without disclosing owner filesystem paths."""
    source = Path(input_value).expanduser()
    safe_input = input_value
    with contextlib.suppress(ValueError):
        safe_input = canonical_youtube_url(input_value)
    if safe_input == input_value:
        safe_input = source.name or "local-input"

    error = str(exc)
    replacements = {
        str(output.resolve()): "<output>",
        str(output): "<output>",
        str(source.resolve()): source.name or "<local-input>",
        str(source): source.name or "<local-input>",
        input_value: safe_input,
    }
    for original, replacement in sorted(replacements.items(), key=lambda item: -len(item[0])):
        if original:
            error = error.replace(original, replacement)
    return safe_input, error


def analyse(args: argparse.Namespace) -> int:
    output = prepare_output(Path(args.output), resume=args.resume)
    try:
        acquisition = None
        media = None
        network_used = False
        local_candidate = Path(args.input).expanduser()
        youtube_input: str | None = None
        if not local_candidate.is_file():
            with contextlib.suppress(ValueError):
                youtube_input = canonical_youtube_url(args.input)

        if args.resume and youtube_input:
            raise ValueError("--resume currently accepts owner-supplied local video only")
        if args.asr_if_missing and youtube_input and not args.download:
            raise ValueError(
                "--asr-if-missing requires --download for a YouTube URL, or a local file"
            )
        initial_free_gib = args.min_free_gib + (
            args.max_source_gib if youtube_input and args.download else 0
        )
        _require_free_space(output, initial_free_gib)
        if youtube_input:
            acquisition = collect_youtube(
                youtube_input,
                output,
                download=args.download,
                max_comments=args.comments,
                language=args.language,
                socket_timeout=args.network_timeout,
                retries=args.retries,
                max_download_gib=args.max_source_gib,
                max_duration_seconds=args.max_duration,
            )
            network_used = True
            if acquisition.get("media_path"):
                relative_media = Path(acquisition["media_path"])
                if relative_media.is_absolute() or ".." in relative_media.parts:
                    raise ValueError("Acquisition returned an unsafe media path")
                media = output / relative_media
        else:
            if local_candidate.is_symlink():
                raise ValueError("Local source must not be a symlink")
            media = local_candidate.resolve()
            if not media.is_file():
                raise ValueError(f"Input is neither a URL nor a file: {args.input}")
            if media.stat().st_size > args.max_source_gib * 1024**3:
                raise ValueError(f"Local source exceeds {args.max_source_gib} GiB limit")

        # A fragmented remote download can consume the reserve after admission.
        _require_free_space(output, args.min_free_gib)

        video = None
        if media:
            video = analyse_local_video(
                media,
                output,
                threshold=args.threshold,
                minimum_gap_seconds=args.minimum_gap,
                resume=args.resume,
                checkpoint_interval=args.checkpoint_interval,
                min_free_bytes=int(args.min_free_gib * 1024**3),
            )
            captions_available = bool(acquisition and acquisition.get("transcript_segment_count"))
            if args.local_asr or (args.asr_if_missing and not captions_available):
                asr = transcribe_local(
                    media,
                    output,
                    args.asr_model,
                    allow_model_download=args.allow_asr_model_download,
                )
                video["local_asr"] = asr
                network_used = network_used or args.allow_asr_model_download
                _require_free_space(output, args.min_free_gib)
        elif args.download:
            raise RuntimeError("Download was requested but no media file was produced")

        # A prior interrupted-run marker is not part of successful evidence.
        (output / "failure.json").unlink(missing_ok=True)
        receipt = build_receipt(
            output,
            input_value=youtube_input or media.name,
            network_used=network_used,
            acquisition=acquisition,
            video=video,
        )
        print(
            json.dumps(
                {"output": str(output), "receipt": receipt}, ensure_ascii=False, sort_keys=True
            )
        )
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        safe_input, safe_error = _failure_details(exc, args.input, output)
        atomic_json(
            output / "failure.json",
            {
                "schema": "youtube-forensics.failure/v1",
                "status": "FAILED",
                "input": safe_input,
                "error_type": type(exc).__name__,
                "error": safe_error,
                "recorded_at": datetime.now(UTC).isoformat(),
                "resumable": (
                    (output / ".frame-index.partial.jsonl").is_file()
                    and (output / ".frame-checkpoint.json").is_file()
                ),
            },
        )
        raise


def verify(args: argparse.Namespace) -> int:
    result = verify_job(Path(args.output))
    print(json.dumps(result, sort_keys=True))
    return 0 if result["verified"] else 2


def intelligence(args: argparse.Namespace) -> int:
    result = build_intelligence(
        [Path(path) for path in args.evidence],
        platform=args.platform,
        proposed_caption=args.caption,
        proposed_tags=args.hashtag,
    )
    output = Path(args.output).expanduser()
    if output.exists() or output.is_symlink():
        raise ValueError("Intelligence output must not already exist")
    atomic_json(output, result)
    print(json.dumps({"output": args.output, "artifact_sha256": result["artifact_sha256"]}))
    return 0


def feedback(args: argparse.Namespace) -> int:
    source = Path(args.intelligence).expanduser()
    if not source.is_file() or source.is_symlink():
        raise ValueError("Intelligence input must be a regular non-symlink file")
    if source.stat().st_size > 5 * 1024 * 1024:
        raise ValueError("Intelligence input exceeds 5 MiB")
    value = json.loads(source.read_text(encoding="utf-8"))
    metrics = {
        key: value
        for key, value in {
            "view_count": args.views,
            "like_count": args.likes,
            "comment_count": args.comments,
            "share_count": args.shares,
            "repost_count": args.reposts,
        }.items()
        if value is not None
    }
    result = build_feedback(value, metrics=metrics)
    output = Path(args.output).expanduser()
    if output.exists() or output.is_symlink():
        raise ValueError("Feedback output must not already exist")
    atomic_json(output, result)
    print(json.dumps({"output": args.output, "feedback_sha256": result["feedback_sha256"]}))
    return 0


def opportunities(args: argparse.Namespace) -> int:
    result = build_opportunity_radar(
        [Path(path) for path in args.evidence],
        minimum_channel_samples=args.minimum_channel_samples,
        minimum_topic_channels=args.minimum_topic_channels,
    )
    output = Path(args.output).expanduser()
    if output.exists() or output.is_symlink():
        raise ValueError("Opportunity output must not already exist")
    atomic_json(output, result)
    print(json.dumps({"output": args.output, "artifact_sha256": result["artifact_sha256"]}))
    return 0


def opportunity_studio(args: argparse.Namespace) -> int:
    result = build_opportunity_studio(
        [Path(path) for path in args.evidence],
        as_of=args.as_of,
        selected_topic=args.topic,
        window_days=args.window_days,
        max_subscribers=args.max_subscribers,
        minimum_outlier=args.minimum_outlier,
        picks_per_trend=args.picks_per_trend,
    )
    output = Path(args.output).expanduser()
    if output.exists() or output.is_symlink():
        raise ValueError("Opportunity Studio output must not already exist")
    atomic_json(output, result)
    print(json.dumps({"output": args.output, "artifact_sha256": result["artifact_sha256"]}))
    return 0


def discover(args: argparse.Namespace) -> int:
    result = discover_youtube_metadata(
        args.query,
        Path(args.output),
        api_key=os.environ.get(args.api_key_env, ""),
        as_of=args.as_of,
        window_days=args.window_days,
        max_subscribers=args.max_subscribers,
        max_results_per_query=args.max_results_per_query,
        baseline_videos=args.baseline_videos,
        timeout=args.network_timeout,
    )
    print(json.dumps(result, sort_keys=True))
    return 0


def script_check(args: argparse.Namespace) -> int:
    studio_path = Path(args.studio).expanduser()
    script_path = Path(args.script).expanduser()
    for path, label, maximum in (
        (studio_path, "Studio artifact", 25 * 1024 * 1024),
        (script_path, "Script", 2 * 1024 * 1024),
    ):
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"{label} must be a regular non-symlink file")
        if path.stat().st_size > maximum:
            raise ValueError(f"{label} is too large")
    studio = json.loads(studio_path.read_text(encoding="utf-8"))
    result = validate_original_script(
        script_path.read_text(encoding="utf-8"), studio, phrase_words=args.phrase_words
    )
    output = Path(args.output).expanduser()
    if output.exists() or output.is_symlink():
        raise ValueError("Script-check output must not already exist")
    atomic_json(output, result)
    print(json.dumps({"output": args.output, "status": result["status"]}))
    return 0 if result["status"] == "PASS" else 2


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="youtube-forensics")
    root.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = root.add_subparsers(dest="command", required=True)
    run = commands.add_parser(
        "analyse", aliases=["analyze"], help="Collect and hash-bound video evidence"
    )
    run.add_argument("input", help="YouTube URL/video ID or local video path")
    run.add_argument("--output", required=True, help="New or empty evidence directory")
    run.add_argument(
        "--download", action="store_true", help="Download URL media for every-frame analysis"
    )
    run.add_argument(
        "--comments", type=int, default=200, help="Maximum public comments to retain (0-2000)"
    )
    run.add_argument("--language", default="en", help="Preferred caption language")
    run.add_argument(
        "--threshold", type=float, default=0.18, help="Perceptual-hash change threshold"
    )
    run.add_argument(
        "--minimum-gap", type=float, default=0.35, help="Minimum seconds between retained states"
    )
    run.add_argument(
        "--local-asr", action="store_true", help="Run optional local faster-whisper transcription"
    )
    run.add_argument(
        "--asr-if-missing",
        action="store_true",
        help="Use cached/local Whisper when captions are missing (URL requires --download)",
    )
    run.add_argument(
        "--asr-model", default="small.en", help="faster-whisper model used with --local-asr"
    )
    run.add_argument(
        "--allow-asr-model-download",
        action="store_true",
        help="Allow faster-whisper to fetch a missing model; otherwise ASR is cache/local-only",
    )
    run.add_argument(
        "--resume", action="store_true", help="Resume a checkpointed owner-supplied local-video job"
    )
    run.add_argument(
        "--checkpoint-interval",
        type=int,
        default=250,
        help="Frames between durable local-analysis checkpoints",
    )
    run.add_argument(
        "--network-timeout", type=float, default=20.0, help="Per-request network timeout in seconds"
    )
    run.add_argument("--retries", type=int, default=3, help="Bounded network/extractor retry count")
    run.add_argument(
        "--max-source-gib", type=float, default=20.0, help="Maximum local or downloaded source size"
    )
    run.add_argument(
        "--max-duration",
        type=float,
        default=21600.0,
        help="Maximum remote video duration in seconds",
    )
    run.add_argument(
        "--min-free-gib", type=float, default=2.0, help="Minimum free space required at job start"
    )
    run.set_defaults(func=analyse)
    check = commands.add_parser("verify", help="Recompute all receipt hashes")
    check.add_argument("output", help="Evidence directory containing receipt.json")
    check.set_defaults(func=verify)
    intel = commands.add_parser(
        "intelligence", help="Create an ARGUS Amplify intelligence artifact"
    )
    intel.add_argument(
        "--evidence",
        action="append",
        required=True,
        help="Verified evidence package; repeat to build a corpus",
    )
    intel.add_argument("--platform", required=True, help="Target social platform")
    intel.add_argument("--caption", default="", help="Proposed caption to assess")
    intel.add_argument(
        "--hashtag", action="append", default=[], help="Proposed hashtag; repeat as needed"
    )
    intel.add_argument("--output", required=True, help="New intelligence JSON artifact")
    intel.set_defaults(func=intelligence)
    learn = commands.add_parser(
        "feedback", help="Bind observed performance to an ARGUS intelligence artifact"
    )
    learn.add_argument("intelligence", help="Existing ARGUS intelligence JSON")
    learn.add_argument("--views", type=int)
    learn.add_argument("--likes", type=int)
    learn.add_argument("--comments", type=int)
    learn.add_argument("--shares", type=int)
    learn.add_argument("--reposts", type=int)
    learn.add_argument("--output", required=True, help="New append-only feedback JSON artifact")
    learn.set_defaults(func=feedback)
    radar = commands.add_parser(
        "opportunities", help="Rank channel-relative outliers and cross-channel topics"
    )
    radar.add_argument(
        "--evidence",
        action="append",
        required=True,
        help="Verified evidence package; repeat to build a comparison corpus",
    )
    radar.add_argument(
        "--minimum-channel-samples",
        type=int,
        default=3,
        help="Minimum videos from one channel before outlier scoring",
    )
    radar.add_argument(
        "--minimum-topic-channels",
        type=int,
        default=2,
        help="Minimum independent channels before surfacing a topic candidate",
    )
    radar.add_argument("--output", required=True, help="New opportunity-radar JSON artifact")
    radar.set_defaults(func=opportunities)
    discovery = commands.add_parser(
        "discover", help="Build a verified small-channel YouTube metadata corpus"
    )
    discovery.add_argument("--query", action="append", required=True, help="Niche query")
    discovery.add_argument("--as-of", required=True, help="RFC3339 upper bound")
    discovery.add_argument("--window-days", type=int, default=30)
    discovery.add_argument("--max-subscribers", type=int, default=50_000)
    discovery.add_argument("--max-results-per-query", type=int, default=50)
    discovery.add_argument("--baseline-videos", type=int, default=12)
    discovery.add_argument("--network-timeout", type=float, default=20.0)
    discovery.add_argument(
        "--api-key-env",
        default="YOUTUBE_API_KEY",
        help="Environment variable containing the API key; its value is never persisted",
    )
    discovery.add_argument("--output", required=True, help="New discovery corpus directory")
    discovery.set_defaults(func=discover)
    studio = commands.add_parser(
        "opportunity-studio",
        help="Select growing/declining outlier topics and build an original-production brief",
    )
    studio.add_argument(
        "--evidence",
        action="append",
        required=True,
        help="Verified evidence package; repeat to build the 30-day corpus",
    )
    studio.add_argument("--as-of", required=True, help="RFC3339 upper bound for the 30-day window")
    studio.add_argument("--topic", help="Selected growing/declining topic; default is top growing")
    studio.add_argument("--window-days", type=int, default=30)
    studio.add_argument("--max-subscribers", type=int, default=50_000)
    studio.add_argument("--minimum-outlier", type=float, default=10.0)
    studio.add_argument("--picks-per-trend", type=int, default=8)
    studio.add_argument("--output", required=True, help="New Opportunity Studio JSON artifact")
    studio.set_defaults(func=opportunity_studio)
    original = commands.add_parser(
        "script-check", help="Block source-like scripts before production handoff"
    )
    original.add_argument("--studio", required=True, help="Opportunity Studio JSON artifact")
    original.add_argument("--script", required=True, help="Original script text file")
    original.add_argument("--phrase-words", type=int, default=10)
    original.add_argument("--output", required=True, help="New script-check JSON artifact")
    original.set_defaults(func=script_check)
    return root


def main() -> None:
    try:
        args = parser().parse_args()
        raise SystemExit(args.func(args))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"youtube-forensics: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()

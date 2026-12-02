"""Create and verify a synthetic ARGUS job, without a network or model download."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import av


def command(*arguments: str) -> dict:
    result = subprocess.run(
        [sys.executable, "-m", "youtube_forensics.cli", *arguments],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="A new demo directory")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    source = args.output / "synthetic-demo.mp4"
    with av.open(str(source), "w") as container:
        stream = container.add_stream("mpeg4", rate=6)
        stream.width, stream.height = 320, 180
        stream.pix_fmt = "yuv420p"
        for index in range(24):
            frame = av.VideoFrame(320, 180, "rgb24")
            colour = [(16, 25, 35), (231, 189, 115), (237, 242, 245)][index // 8]
            row = bytes(colour) * 320
            row += bytes(frame.planes[0].line_size - len(row))
            frame.planes[0].update(row * 180)
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    evidence = args.output / "evidence"
    command("analyse", str(source), "--output", str(evidence))
    verification = command("verify", str(evidence))
    if verification.get("verified") is not True:
        raise RuntimeError("Synthetic evidence did not verify")
    command(
        "intelligence",
        "--evidence",
        str(evidence),
        "--platform",
        "youtube",
        "--caption",
        "A synthetic demonstration of traceable local video evidence.",
        "--output",
        str(args.output / "intelligence.json"),
    )
    print(
        json.dumps(
            {
                "synthetic": True,
                "network_used": False,
                "verified": True,
                "frames_created": 24,
                "evidence": str(evidence),
                "intelligence": str(args.output / "intelligence.json"),
                "note": "No real audience or market metrics are supplied.",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

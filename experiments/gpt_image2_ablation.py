#!/usr/bin/env python3
"""Run text-only vs reference-image ablations with GPT Image 2 high.

The script downloads reference images from the manifest and then generates
paired outputs for each case:
  1. text_only: prompt only
  2. reference_aided: prompt plus one or more reference images
"""

from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "experiments" / "ablation_cases.json"
DEFAULT_REFERENCE_DIR = ROOT / "data" / "reference_images"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "gpt_image2_ablation"
DEFAULT_REFERENCE_INSTRUCTION = (
    "Use the attached image as a visual reference for structure, layout, "
    "proportions, material appearance, and domain-specific visual details "
    "while following the prompt. Do not copy any visible watermark, caption, "
    "logo, or readable source text."
)


@dataclass(frozen=True)
class ReferenceImage:
    case_id: str
    index: int
    commons_file: str
    url_override: str | None = None

    @property
    def download_url(self) -> str:
        if self.url_override:
            return self.url_override
        filename = quote(self.commons_file, safe="")
        return f"https://commons.wikimedia.org/wiki/Special:Redirect/file/{filename}"

    @property
    def local_name(self) -> str:
        suffix = Path(self.commons_file).suffix.lower() or ".img"
        return f"{self.case_id}_ref{self.index:02d}{suffix}"


def load_manifest(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def selected_cases(manifest: dict[str, Any], case_ids: set[str], limit: int | None) -> list[dict[str, Any]]:
    cases = manifest["cases"]
    if case_ids:
        cases = [case for case in cases if case["id"] in case_ids]

    if limit is not None:
        cases = cases[:limit]

    if not cases:
        raise SystemExit("No matching cases selected.")

    return cases


def reference_path(reference_dir: Path, reference: ReferenceImage) -> Path:
    return reference_dir / reference.local_name


def download_url(
    url: str,
    dest: Path,
    overwrite: bool = False,
    retries: int = 4,
    retry_delay: float = 2.0,
) -> None:
    if dest.exists() and not overwrite:
        return

    dest.parent.mkdir(parents=True, exist_ok=True)
    request = Request(
        url,
        headers={
            "User-Agent": "VisualContextGeneration-ablation/0.1 (research script)",
        },
    )

    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with urlopen(request, timeout=60) as response:
                content_type = response.headers.get("Content-Type", "")
                data = response.read()
            break
        except HTTPError as exc:
            last_error = exc
            if exc.code not in {429, 500, 502, 503, 504} or attempt == retries:
                raise RuntimeError(f"Failed to download {url}: {exc}") from exc
            retry_after = exc.headers.get("Retry-After")
            sleep_seconds = float(retry_after) if retry_after and retry_after.isdigit() else retry_delay * attempt
            print(f"Download throttled ({exc.code}); retrying in {sleep_seconds:.1f}s", flush=True)
            time.sleep(sleep_seconds)
        except (URLError, TimeoutError) as exc:
            last_error = exc
            if attempt == retries:
                raise RuntimeError(f"Failed to download {url}: {exc}") from exc
            sleep_seconds = retry_delay * attempt
            print(f"Download failed; retrying in {sleep_seconds:.1f}s", flush=True)
            time.sleep(sleep_seconds)
    else:
        raise RuntimeError(f"Failed to download {url}: {last_error}")

    if "image" not in content_type.lower():
        raise RuntimeError(f"Expected image content from {url}, got {content_type!r}")

    dest.write_bytes(data)


def download_references(
    cases: list[dict[str, Any]],
    reference_dir: Path,
    overwrite: bool,
    download_delay: float,
) -> dict[str, list[Path]]:
    paths_by_case: dict[str, list[Path]] = {}

    for case in cases:
        paths: list[Path] = []
        for index, ref in enumerate(case.get("reference_images", []), start=1):
            local_file = ref.get("local_file")
            if local_file:
                path = (ROOT / local_file).resolve()
                if not path.exists():
                    raise RuntimeError(f"Local reference does not exist: {path}")
                print(f"Using local reference for {case['id']}: {path}", flush=True)
                paths.append(path)
                continue

            reference = ReferenceImage(
                case_id=case["id"],
                index=index,
                commons_file=ref["commons_file"],
                url_override=ref.get("download_url"),
            )
            path = reference_path(reference_dir, reference)
            print(f"Downloading reference for {case['id']}: {reference.commons_file}", flush=True)
            download_url(reference.download_url, path, overwrite=overwrite)
            paths.append(path)
            if download_delay > 0:
                time.sleep(download_delay)
        paths_by_case[case["id"]] = paths

    return paths_by_case


def require_openai_client():
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("OPENAI_API_KEY is not set.")

    try:
        from openai import OpenAI
    except ImportError as exc:
        raise SystemExit("Missing dependency: run `python -m pip install -r requirements.txt`.") from exc

    return OpenAI()


def save_image_response(response: Any, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = response.data[0]

    b64_json = getattr(data, "b64_json", None)
    if b64_json is None and isinstance(data, dict):
        b64_json = data.get("b64_json")

    if b64_json:
        dest.write_bytes(base64.b64decode(b64_json))
        return

    image_url = getattr(data, "url", None)
    if image_url is None and isinstance(data, dict):
        image_url = data.get("url")

    if image_url:
        download_url(image_url, dest, overwrite=True)
        return

    raise RuntimeError("OpenAI image response did not contain b64_json or url data.")


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")


def reference_prompt(text_prompt: str, reference_instruction: str) -> str:
    return f"{text_prompt}\n\n{reference_instruction}"


def generate_text_only(
    client: Any,
    prompt: str,
    out_path: Path,
    model: str,
    quality: str,
    size: str,
) -> None:
    response = client.images.generate(
        model=model,
        prompt=prompt,
        quality=quality,
        size=size,
    )
    save_image_response(response, out_path)


def generate_reference_aided(
    client: Any,
    case_id: str,
    prompt: str,
    reference_paths: list[Path],
    out_path: Path,
    model: str,
    quality: str,
    size: str,
) -> None:
    if not reference_paths:
        raise RuntimeError(f"{case_id} has no reference images.")

    with ExitStack() as stack:
        image_files = [stack.enter_context(path.open("rb")) for path in reference_paths]
        response = client.images.edit(
            model=model,
            image=image_files,
            prompt=prompt,
            quality=quality,
            size=size,
        )
    save_image_response(response, out_path)


def run_generation(
    cases: list[dict[str, Any]],
    references_by_case: dict[str, list[Path]],
    output_dir: Path,
    model: str,
    quality: str,
    size: str,
    mode: str,
    samples_per_condition: int,
    reference_instruction: str,
    dry_run: bool,
) -> None:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = output_dir / run_id

    summary = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "quality": quality,
        "size": size,
        "mode": mode,
        "samples_per_condition": samples_per_condition,
        "reference_instruction": reference_instruction,
        "dry_run": dry_run,
        "cases": cases,
    }
    write_json(run_dir / "run_manifest.json", summary)

    if dry_run:
        print(f"Dry run only. Planned outputs under {run_dir}", flush=True)
        return

    client = require_openai_client()

    for case in cases:
        case_id = case["id"]
        case_dir = run_dir / case_id
        references = references_by_case[case_id]
        text_prompt = case["text_prompt"]
        reference_aided_prompt = reference_prompt(text_prompt, reference_instruction)

        write_json(
            case_dir / "case_metadata.json",
            {
                "case": case,
                "reference_paths": [str(path) for path in references],
                "text_only_prompt": text_prompt,
                "reference_aided_prompt": reference_aided_prompt,
            },
        )

        for sample_index in range(1, samples_per_condition + 1):
            if mode in {"both", "text"}:
                out_path = case_dir / "text_only" / f"sample_{sample_index:02d}.png"
                print(f"Generating text-only {case_id} sample {sample_index}", flush=True)
                generate_text_only(client, text_prompt, out_path, model, quality, size)

            if mode in {"both", "reference"}:
                out_path = case_dir / "reference_aided" / f"sample_{sample_index:02d}.png"
                print(f"Generating reference-aided {case_id} sample {sample_index}", flush=True)
                generate_reference_aided(
                    client,
                    case_id,
                    reference_aided_prompt,
                    references,
                    out_path,
                    model,
                    quality,
                    size,
                )

    print(f"Done. Outputs: {run_dir}", flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--reference-dir", type=Path, default=DEFAULT_REFERENCE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--model", default=None, help="Defaults to the manifest model.")
    parser.add_argument("--quality", default=None, help="Defaults to the manifest quality.")
    parser.add_argument("--size", default=None, help="Defaults to the manifest size.")
    parser.add_argument(
        "--mode",
        choices=["download", "text", "reference", "both"],
        default="both",
        help="download only gets reference images; other modes call the OpenAI API.",
    )
    parser.add_argument("--case", action="append", default=[], help="Case id to run; repeat for multiple cases.")
    parser.add_argument("--limit", type=int, default=None, help="Run only the first N selected cases.")
    parser.add_argument("--samples-per-condition", type=int, default=1)
    parser.add_argument("--overwrite-references", action="store_true")
    parser.add_argument("--skip-download", action="store_true")
    parser.add_argument("--download-delay", type=float, default=1.0)
    parser.add_argument(
        "--reference-instruction",
        default=None,
        help="Shared instruction appended to every reference-aided prompt.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Do not call OpenAI; write run metadata only.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    manifest = load_manifest(args.manifest)
    cases = selected_cases(manifest, set(args.case), args.limit)

    model = args.model or manifest.get("model", "gpt-image-2")
    quality = args.quality or manifest.get("quality", "high")
    size = args.size or manifest.get("size", "1024x1024")
    reference_instruction = (
        args.reference_instruction
        or manifest.get("reference_instruction")
        or DEFAULT_REFERENCE_INSTRUCTION
    )

    if args.skip_download:
        references_by_case = {}
        for case in cases:
            paths: list[Path] = []
            for index, ref in enumerate(case.get("reference_images", []), start=1):
                local_file = ref.get("local_file")
                if local_file:
                    paths.append((ROOT / local_file).resolve())
                else:
                    paths.append(
                        reference_path(
                            args.reference_dir,
                            ReferenceImage(case["id"], index, ref["commons_file"], ref.get("download_url")),
                        )
                    )
            references_by_case[case["id"]] = paths
    else:
        references_by_case = download_references(
            cases,
            args.reference_dir,
            args.overwrite_references,
            args.download_delay,
        )

    if args.mode == "download":
        print(f"Downloaded references to {args.reference_dir}", flush=True)
        return 0

    missing = [
        str(path)
        for paths in references_by_case.values()
        for path in paths
        if not path.exists()
    ]
    if missing:
        print("Missing reference files:", file=sys.stderr)
        for path in missing:
            print(f"  {path}", file=sys.stderr)
        return 1

    run_generation(
        cases=cases,
        references_by_case=references_by_case,
        output_dir=args.output_dir,
        model=model,
        quality=quality,
        size=size,
        mode=args.mode,
        samples_per_condition=args.samples_per_condition,
        reference_instruction=reference_instruction,
        dry_run=args.dry_run,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

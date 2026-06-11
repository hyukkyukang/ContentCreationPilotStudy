#!/usr/bin/env python3
"""Run text-only vs image+text video ablations with BytePlus Seedance 2.0.

By default this script is non-destructive and does not call the API. Pass
`--execute` to submit generation tasks that spend credits.

Official task flow:
  POST /api/v3/contents/generations/tasks
  GET  /api/v3/contents/generations/tasks/{id}
"""

from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import mimetypes
import os
from pathlib import Path
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "experiments" / "seedance2_cases.json"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "seedance2_video_ablation"
DEFAULT_BASE_URL = "https://ark.ap-southeast.bytepluses.com/api/v3"
TERMINAL_STATUSES = {"succeeded", "failed", "expired", "cancelled"}
TRANSIENT_HTTP_CODES = {429, 500, 502, 503, 504}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")


def selected_cases(manifest: dict[str, Any], case_ids: set[str], limit: int | None) -> list[dict[str, Any]]:
    cases = manifest["cases"]
    if case_ids:
        cases = [case for case in cases if case["id"] in case_ids]
    if limit is not None:
        cases = cases[:limit]
    if not cases:
        raise SystemExit("No matching cases selected.")
    return cases


def data_url_for_image(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(path)

    mime_type, _ = mimetypes.guess_type(path.name)
    if mime_type is None or not mime_type.startswith("image/"):
        suffix = path.suffix.lower().lstrip(".")
        if suffix in {"jpg", "jpeg"}:
            mime_type = "image/jpeg"
        elif suffix == "png":
            mime_type = "image/png"
        elif suffix == "webp":
            mime_type = "image/webp"
        else:
            raise ValueError(f"Cannot infer image MIME type for {path}")

    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type.lower()};base64,{encoded}"


def make_content(case: dict[str, Any], condition: str) -> list[dict[str, Any]]:
    prompt = case["text_prompt"]
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]

    if condition == "image_text":
        anchor = case.get("image_anchor_instruction", "").strip()
        if anchor:
            content[0]["text"] = f"{prompt}\n\n{anchor}"

        for ref in case.get("reference_images", []):
            ref_path = ROOT / ref["path"]
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": data_url_for_image(ref_path)},
                    "role": ref.get("role", "reference_image"),
                }
            )

    return content


def request_payload(
    case: dict[str, Any],
    condition: str,
    model: str,
    resolution: str,
    ratio: str,
    duration: int,
    seed: int,
    generate_audio: bool,
    watermark: bool,
    return_last_frame: bool,
    safety_identifier: str | None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "content": make_content(case, condition),
        "resolution": resolution,
        "ratio": ratio,
        "duration": duration,
        "seed": seed,
        "generate_audio": generate_audio,
        "watermark": watermark,
        "return_last_frame": return_last_frame,
    }
    if safety_identifier:
        payload["safety_identifier"] = safety_identifier
    return payload


def redact_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep request metadata readable without dumping base64 image bodies."""
    redacted = json.loads(json.dumps(payload))
    for item in redacted.get("content", []):
        image_url = item.get("image_url")
        if isinstance(image_url, dict) and isinstance(image_url.get("url"), str):
            url = image_url["url"]
            if url.startswith("data:image/"):
                image_url["url"] = f"{url.split(';', 1)[0]};base64,<redacted>"
    return redacted


def http_json(
    method: str,
    url: str,
    api_key: str,
    payload: dict[str, Any] | None = None,
    retries: int = 4,
) -> dict[str, Any]:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    raw = ""
    for attempt in range(1, retries + 1):
        request = Request(
            url,
            data=body,
            method=method,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "VisualContextGeneration-seedance2-ablation/0.1",
            },
        )
        try:
            with urlopen(request, timeout=120) as response:
                raw = response.read().decode("utf-8")
            break
        except HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            message = f"{method} {url} failed with HTTP {exc.code}: {error_body}"
            if exc.code not in TRANSIENT_HTTP_CODES or attempt == retries:
                raise RuntimeError(message) from exc
            print(f"{message}; retrying attempt {attempt + 1}/{retries}", file=sys.stderr, flush=True)
        except URLError as exc:
            message = f"{method} {url} failed: {exc}"
            if attempt == retries:
                raise RuntimeError(message) from exc
            print(f"{message}; retrying attempt {attempt + 1}/{retries}", file=sys.stderr, flush=True)

        time.sleep(2 * attempt)

    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{method} {url} returned non-JSON response: {raw[:500]}") from exc


def create_task(base_url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
    return http_json("POST", f"{base_url.rstrip('/')}/contents/generations/tasks", api_key, payload)


def get_task(base_url: str, api_key: str, task_id: str) -> dict[str, Any]:
    task_id_escaped = quote(task_id, safe="")
    return http_json("GET", f"{base_url.rstrip('/')}/contents/generations/tasks/{task_id_escaped}", api_key)


def task_status(task: dict[str, Any]) -> str:
    status = task.get("status")
    if not isinstance(status, str):
        raise RuntimeError(f"Task response does not contain a string status: {task}")
    return status


def task_id_from_create(response: dict[str, Any]) -> str:
    task_id = response.get("id")
    if not isinstance(task_id, str):
        raise RuntimeError(f"Create response does not contain a string id: {response}")
    return task_id


def download_url(url: str, dest: Path, retries: int = 4) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            request = Request(url, headers={"User-Agent": "VisualContextGeneration-seedance2-ablation/0.1"})
            with urlopen(request, timeout=180) as response:
                dest.write_bytes(response.read())
            return
        except (HTTPError, URLError, TimeoutError) as exc:
            last_error = exc
            if attempt == retries:
                break
            time.sleep(2 * attempt)
    raise RuntimeError(f"Failed to download {url}: {last_error}")


def save_outputs(task: dict[str, Any], sample_dir: Path, download: bool) -> None:
    content = task.get("content")
    if not isinstance(content, dict):
        return

    video_url = content.get("video_url")
    if download and isinstance(video_url, str) and video_url:
        download_url(video_url, sample_dir / "video.mp4")

    last_frame_url = content.get("last_frame_url")
    if download and isinstance(last_frame_url, str) and last_frame_url:
        download_url(last_frame_url, sample_dir / "last_frame.png")


def poll_task(
    base_url: str,
    api_key: str,
    task_id: str,
    sample_dir: Path,
    poll_interval: float,
    timeout_seconds: float,
    download: bool,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    last_task: dict[str, Any] | None = None

    while True:
        task = get_task(base_url, api_key, task_id)
        last_task = task
        write_json(sample_dir / "latest_task.json", task)
        status = task_status(task)
        print(f"  task {task_id}: {status}", flush=True)

        if status in TERMINAL_STATUSES:
            write_json(sample_dir / "result.json", task)
            if status == "succeeded":
                save_outputs(task, sample_dir, download=download)
            return task

        if time.monotonic() >= deadline:
            write_json(sample_dir / "timeout_latest_task.json", task)
            raise TimeoutError(f"Timed out waiting for task {task_id}; last status={status}")

        time.sleep(poll_interval)

    return last_task or {}


def seed_for(base_seed: int, case_index: int, sample_index: int) -> int:
    if base_seed < 0:
        return -1
    return base_seed + case_index * 1000 + sample_index


def iter_jobs(
    cases: list[dict[str, Any]],
    conditions: list[str],
    samples_per_condition: int,
    base_seed: int,
) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for case_index, case in enumerate(cases, start=1):
        for sample_index in range(1, samples_per_condition + 1):
            seed = seed_for(base_seed, case_index, sample_index)
            for condition in conditions:
                jobs.append(
                    {
                        "case_index": case_index,
                        "case": case,
                        "sample_index": sample_index,
                        "seed": seed,
                        "condition": condition,
                    }
                )
    return jobs


def conditions_from_arg(value: str) -> list[str]:
    if value == "both":
        return ["text_only", "image_text"]
    return [value]


def build_run_manifest(
    manifest: dict[str, Any],
    cases: list[dict[str, Any]],
    args: argparse.Namespace,
    model: str,
    resolution: str,
    ratio: str,
    duration: int,
    generate_audio: bool,
    watermark: bool,
    return_last_frame: bool,
) -> dict[str, Any]:
    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "experiment": manifest.get("experiment"),
        "model": model,
        "resolution": resolution,
        "ratio": ratio,
        "duration": duration,
        "generate_audio": generate_audio,
        "watermark": watermark,
        "return_last_frame": return_last_frame,
        "base_seed": args.seed,
        "samples_per_condition": args.samples_per_condition,
        "condition": args.condition,
        "execute": args.execute,
        "submit_only": args.submit_only,
        "download": not args.no_download,
        "parallelism": args.parallelism,
        "cases": cases,
    }


def run_execution_job(
    args: argparse.Namespace,
    case: dict[str, Any],
    condition: str,
    sample_index: int,
    seed: int,
    run_dir: Path,
    model: str,
    resolution: str,
    ratio: str,
    duration: int,
    generate_audio: bool,
    watermark: bool,
    return_last_frame: bool,
    api_key: str,
) -> dict[str, Any]:
    sample_dir = run_dir / case["id"] / condition / f"sample_{sample_index:02d}"
    try:
        payload = request_payload(
            case,
            condition,
            model,
            resolution,
            ratio,
            duration,
            seed,
            generate_audio,
            watermark,
            return_last_frame,
            args.safety_identifier,
        )
        write_json(sample_dir / "request.json", redact_payload(payload))
        print(f"Submitting {case['id']} {condition} sample {sample_index} seed={seed}", flush=True)
        create_response = create_task(args.base_url, api_key, payload)
        write_json(sample_dir / "create_response.json", create_response)
        task_id = task_id_from_create(create_response)
        write_json(sample_dir / "task.json", {"id": task_id, "create_response": create_response})

        status = "submitted"
        if not args.submit_only:
            final_task = poll_task(
                args.base_url,
                api_key,
                task_id,
                sample_dir,
                poll_interval=args.poll_interval,
                timeout_seconds=args.timeout_seconds,
                download=not args.no_download,
            )
            status = task_status(final_task)

        return {
            "case_id": case["id"],
            "condition": condition,
            "sample_index": sample_index,
            "seed": seed,
            "task_id": task_id,
            "status": status,
        }
    except Exception as exc:
        write_json(
            sample_dir / "error.json",
            {
                "case_id": case["id"],
                "condition": condition,
                "sample_index": sample_index,
                "seed": seed,
                "error": str(exc),
            },
        )
        raise


def run_new(args: argparse.Namespace) -> int:
    manifest = load_json(args.manifest)
    cases = selected_cases(manifest, set(args.case), args.limit)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.output_dir / run_id

    model = args.model or manifest.get("model", "dreamina-seedance-2-0-260128")
    resolution = args.resolution or manifest.get("resolution", "720p")
    ratio = args.ratio or manifest.get("ratio", "adaptive")
    duration = args.duration if args.duration is not None else int(manifest.get("duration", 5))
    generate_audio = args.generate_audio if args.generate_audio is not None else bool(manifest.get("generate_audio", False))
    watermark = args.watermark if args.watermark is not None else bool(manifest.get("watermark", False))
    return_last_frame = args.return_last_frame if args.return_last_frame is not None else bool(manifest.get("return_last_frame", False))
    base_seed = args.seed if args.seed is not None else int(manifest.get("base_seed", -1))
    args.seed = base_seed

    run_manifest = build_run_manifest(
        manifest,
        cases,
        args,
        model,
        resolution,
        ratio,
        duration,
        generate_audio,
        watermark,
        return_last_frame,
    )
    write_json(run_dir / "run_manifest.json", run_manifest)

    conditions = conditions_from_arg(args.condition)
    jobs = iter_jobs(cases, conditions, args.samples_per_condition, base_seed)

    if not args.execute:
        planned: list[dict[str, Any]] = []
        for job in jobs:
            payload = request_payload(
                job["case"],
                job["condition"],
                model,
                resolution,
                ratio,
                duration,
                job["seed"],
                generate_audio,
                watermark,
                return_last_frame,
                args.safety_identifier,
            )
            planned.append(
                {
                    "case_id": job["case"]["id"],
                    "condition": job["condition"],
                    "sample_index": job["sample_index"],
                    "seed": job["seed"],
                    "payload": redact_payload(payload),
                }
            )
        write_json(run_dir / "planned_requests.json", {"requests": planned})
        print(f"Plan written without API calls: {run_dir}", flush=True)
        print("Pass --execute to submit tasks and spend credits.", flush=True)
        return 0

    api_key = os.environ.get("ARK_API_KEY")
    if not api_key:
        raise SystemExit("ARK_API_KEY is not set.")

    if args.parallelism < 1:
        raise SystemExit("--parallelism must be >= 1")

    results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    parallelism = min(args.parallelism, len(jobs))
    print(f"Executing {len(jobs)} job(s) with parallelism={parallelism}", flush=True)

    if parallelism == 1:
        for job in jobs:
            result = run_execution_job(
                args,
                job["case"],
                job["condition"],
                job["sample_index"],
                job["seed"],
                run_dir,
                model,
                resolution,
                ratio,
                duration,
                generate_audio,
                watermark,
                return_last_frame,
                api_key,
            )
            results.append(result)
            print(
                f"Finished {result['case_id']} {result['condition']} "
                f"sample {result['sample_index']} status={result['status']}",
                flush=True,
            )
    else:
        with ThreadPoolExecutor(max_workers=parallelism) as executor:
            future_to_job = {
                executor.submit(
                    run_execution_job,
                    args,
                    job["case"],
                    job["condition"],
                    job["sample_index"],
                    job["seed"],
                    run_dir,
                    model,
                    resolution,
                    ratio,
                    duration,
                    generate_audio,
                    watermark,
                    return_last_frame,
                    api_key,
                ): job
                for job in jobs
            }
            for future in as_completed(future_to_job):
                job = future_to_job[future]
                try:
                    result = future.result()
                except Exception as exc:
                    failure = {
                        "case_id": job["case"]["id"],
                        "condition": job["condition"],
                        "sample_index": job["sample_index"],
                        "seed": job["seed"],
                        "error": str(exc),
                    }
                    failures.append(failure)
                    print(
                        f"FAILED {failure['case_id']} {failure['condition']} "
                        f"sample {failure['sample_index']}: {failure['error']}",
                        file=sys.stderr,
                        flush=True,
                    )
                    continue

                results.append(result)
                print(
                    f"Finished {result['case_id']} {result['condition']} "
                    f"sample {result['sample_index']} status={result['status']}",
                    flush=True,
                )

    write_json(run_dir / "run_summary.json", {"results": results, "failures": failures})
    if failures:
        print(f"Completed with {len(failures)} failure(s). Outputs: {run_dir}", file=sys.stderr, flush=True)
        return 1

    print(f"Done. Outputs: {run_dir}", flush=True)
    return 0


def resume_run(args: argparse.Namespace) -> int:
    api_key = os.environ.get("ARK_API_KEY")
    if not api_key:
        raise SystemExit("ARK_API_KEY is not set.")

    run_dir = args.resume_run
    if not run_dir.exists():
        raise SystemExit(f"Run directory does not exist: {run_dir}")

    task_files = sorted(run_dir.glob("**/task.json"))
    if not task_files:
        raise SystemExit(f"No task.json files found under {run_dir}")

    for task_file in task_files:
        sample_dir = task_file.parent
        task_data = load_json(task_file)
        task_id = task_data.get("id")
        if not isinstance(task_id, str):
            print(f"Skipping malformed task file: {task_file}", file=sys.stderr)
            continue

        result_path = sample_dir / "result.json"
        if result_path.exists():
            existing = load_json(result_path)
            if task_status(existing) in TERMINAL_STATUSES and (sample_dir / "video.mp4").exists():
                continue

        print(f"Resuming {task_id} from {sample_dir}", flush=True)
        poll_task(
            args.base_url,
            api_key,
            task_id,
            sample_dir,
            poll_interval=args.poll_interval,
            timeout_seconds=args.timeout_seconds,
            download=not args.no_download,
        )

    print(f"Resume complete: {run_dir}", flush=True)
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=None, help="Defaults to manifest model.")
    parser.add_argument("--resolution", default=None, choices=["480p", "720p", "1080p"])
    parser.add_argument("--ratio", default=None, choices=["adaptive", "16:9", "4:3", "1:1", "3:4", "9:16", "21:9"])
    parser.add_argument("--duration", type=int, default=None, help="Seedance 2.0 supports 4-15 seconds or -1.")
    parser.add_argument("--seed", type=int, default=None, help="Base seed. Use -1 for random seeds.")
    parser.add_argument("--generate-audio", dest="generate_audio", action="store_true", default=None)
    parser.add_argument("--no-generate-audio", dest="generate_audio", action="store_false")
    parser.add_argument("--watermark", dest="watermark", action="store_true", default=None)
    parser.add_argument("--no-watermark", dest="watermark", action="store_false")
    parser.add_argument("--return-last-frame", dest="return_last_frame", action="store_true", default=None)
    parser.add_argument("--no-return-last-frame", dest="return_last_frame", action="store_false")
    parser.add_argument("--safety-identifier", default=None)
    parser.add_argument("--condition", choices=["text_only", "image_text", "both"], default="both")
    parser.add_argument("--case", action="append", default=[], help="Case id to run; repeat for multiple cases.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--samples-per-condition", type=int, default=1)
    parser.add_argument("--execute", action="store_true", help="Submit tasks to BytePlus and spend credits.")
    parser.add_argument("--submit-only", action="store_true", help="Submit tasks but do not poll or download outputs.")
    parser.add_argument("--parallelism", type=int, default=1, help="Maximum concurrent submissions/pollers during --execute.")
    parser.add_argument("--resume-run", type=Path, default=None, help="Poll/download existing tasks under a run directory.")
    parser.add_argument("--poll-interval", type=float, default=30.0)
    parser.add_argument("--timeout-seconds", type=float, default=3600.0)
    parser.add_argument("--no-download", action="store_true", help="Do not download video/last-frame outputs.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.resume_run:
        return resume_run(args)
    return run_new(args)


if __name__ == "__main__":
    raise SystemExit(main())

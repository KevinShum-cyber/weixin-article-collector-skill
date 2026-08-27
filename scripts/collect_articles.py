#!/usr/bin/env python3
"""Cautiously discover and collect public WeChat Official Account articles."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
)
BLOCK_MARKERS = (
    "验证码",
    "安全验证",
    "请完成验证",
    "环境异常",
    "访问过于频繁",
    "操作频繁",
    "请求频繁",
    "请稍后再试",
    "访问被拒绝",
    "captcha",
    "security verification",
    "too many requests",
    "rate limit",
    "access denied",
)
DELETED_MARKERS = (
    "内容已删除",
    "文章已删除",
    "该内容已被发布者删除",
    "页面不存在",
    "not found",
)


class BlockedError(RuntimeError):
    pass


class CollectionError(RuntimeError):
    pass


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return now_utc().isoformat(timespec="seconds")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(path)


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


@contextmanager
def exclusive_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as error:
        raise CollectionError(
            f"另一个采集任务可能仍在运行；确认后删除锁文件：{path}"
        ) from error
    try:
        os.write(descriptor, f"pid={os.getpid()} started={iso_now()}\n".encode())
        os.close(descriptor)
        yield
    finally:
        path.unlink(missing_ok=True)


class Pacer:
    def __init__(self, delay_seconds: float, dry_run: bool = False) -> None:
        self.delay_seconds = delay_seconds
        self.dry_run = dry_run
        self.last_operation = time.monotonic() - delay_seconds

    def wait(self) -> None:
        if self.dry_run:
            return
        remaining = self.delay_seconds - (time.monotonic() - self.last_operation)
        if remaining > 0:
            time.sleep(remaining)
        self.last_operation = time.monotonic()


def resolve_command(value: str) -> str:
    expanded = os.path.expanduser(value)
    if os.path.sep in expanded and Path(expanded).exists():
        return str(Path(expanded).resolve())
    return shutil.which(value) or ""


def parse_json_output(text: str) -> Any:
    stripped = text.strip()
    if not stripped:
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for index, character in enumerate(stripped):
        if character not in "[{":
            continue
        try:
            payload, _ = decoder.raw_decode(stripped[index:])
            return payload
        except json.JSONDecodeError:
            continue
    return None


def extract_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("items", "results", "data", "articles"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = extract_items(value)
            if nested:
                return nested
    return [payload] if any(key in payload for key in ("url", "title", "saved")) else []


def detect_block(text: str, status_code: int | None = None) -> str:
    lowered = text.lower()
    if status_code in (403, 429):
        return f"HTTP {status_code}"
    for marker in BLOCK_MARKERS:
        if marker.lower() in lowered:
            return marker
    if re.search(r"(?:^|\s)(403|429)(?:\s|$)", lowered):
        return "HTTP 403/429"
    return ""


def detect_deleted(text: str) -> str:
    lowered = text.lower()
    for marker in DELETED_MARKERS:
        if marker.lower() in lowered:
            return marker
    return ""


def canonical_weixin_url(value: str) -> str:
    candidate = html.unescape(value.strip()).replace("\\/", "/")
    try:
        parsed = urllib.parse.urlsplit(candidate)
    except ValueError:
        return ""
    if parsed.hostname not in {"mp.weixin.qq.com", "weixin.qq.com"}:
        return ""
    if not parsed.path.startswith("/s"):
        return ""
    host = "mp.weixin.qq.com"
    if parsed.path.startswith("/s/"):
        return urllib.parse.urlunsplit(("https", host, parsed.path, "", ""))
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    essential = []
    for key in ("__biz", "mid", "idx", "sn"):
        for item in query.get(key, []):
            essential.append((key, item))
    if not essential:
        return ""
    return urllib.parse.urlunsplit(
        ("https", host, parsed.path, urllib.parse.urlencode(essential), "")
    )


def is_sogou_url(value: str) -> bool:
    try:
        return urllib.parse.urlsplit(value).hostname == "weixin.sogou.com"
    except ValueError:
        return False


def resolve_sogou_url(url: str, timeout: int = 20) -> tuple[str, str]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            body = response.read(250_000).decode("utf-8", errors="ignore")
            reason = detect_block(body, status)
            if reason:
                raise BlockedError(f"搜狗要求验证或限制访问：{reason}")
            direct = canonical_weixin_url(response.geturl())
            if direct:
                return direct, "redirect"
            unescaped = html.unescape(body).replace("\\/", "/")
            match = re.search(
                r"https?://mp\.weixin\.qq\.com/s(?:/[^\s\"'<>]+|\?[^\s\"'<>]+)",
                unescaped,
            )
            return (canonical_weixin_url(match.group(0)), "html") if match else ("", "")
    except urllib.error.HTTPError as error:
        reason = detect_block("", error.code)
        if reason:
            raise BlockedError(f"搜狗要求验证或限制访问：{reason}") from error
        return "", ""
    except (urllib.error.URLError, TimeoutError, OSError):
        return "", ""


def run_command(command: list[str], timeout: int) -> tuple[int, str, str]:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired as error:
        return 124, error.stdout or "", f"timeout after {timeout}s"
    except OSError as error:
        return 127, "", str(error)


def opencli_command(opencli: str, parts: list[str]) -> list[str]:
    return [
        opencli,
        "weixin",
        *parts,
        "--window",
        "background",
        "--site-session",
        "persistent",
        "--keep-tab",
        "false",
    ]


def run_opencli(
    opencli: str,
    parts: list[str],
    pacer: Pacer,
    timeout: int,
) -> tuple[Any, str]:
    pacer.wait()
    command = opencli_command(opencli, parts)
    code, stdout, stderr = run_command(command, timeout)
    combined = f"{stdout}\n{stderr}".strip()
    reason = detect_block(combined)
    if reason:
        raise BlockedError(f"浏览器或微信要求验证：{reason}")
    if code != 0:
        raise CollectionError(stderr.strip() or stdout.strip() or f"OpenCLI exit {code}")
    return parse_json_output(stdout), combined


def run_with_one_retry(operation: Any, retry_wait: int = 30) -> Any:
    try:
        return operation()
    except BlockedError:
        raise
    except CollectionError:
        time.sleep(retry_wait)
        return operation()


def candidate_from_item(item: dict[str, Any], query: str, page: int) -> dict[str, Any]:
    return {
        "title": str(item.get("title") or "").strip(),
        "publisher": str(item.get("account") or item.get("author") or "").strip(),
        "published_at": str(item.get("publish_time") or item.get("published_at") or "").strip(),
        "summary": str(item.get("summary") or item.get("snippet") or "").strip(),
        "source_url": str(item.get("url") or "").strip(),
        "query": query,
        "page": page,
    }


def newest_article_file(directory: Path, started_at: float) -> Path | None:
    candidates = [
        path
        for path in directory.rglob("*.md")
        if path.is_file() and path.stat().st_mtime >= started_at - 2
    ]
    return max(candidates, key=lambda path: path.stat().st_mtime, default=None)


def saved_path_from_payload(payload: Any, output_dir: Path) -> Path | None:
    items = extract_items(payload)
    for item in items:
        for key in ("saved", "path", "file"):
            value = item.get(key)
            if not value:
                continue
            path = Path(str(value)).expanduser()
            if not path.is_absolute():
                direct = output_dir / path
                path = direct if direct.exists() else path.resolve()
            if path.is_dir():
                files = list(path.rglob("*.md"))
                if files:
                    return max(files, key=lambda candidate: candidate.stat().st_mtime)
            if path.exists():
                return path.resolve()
    return None


def validate_article_file(path: Path) -> tuple[bool, str]:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError as error:
        return False, str(error)
    blocked = detect_block(text)
    if blocked:
        raise BlockedError(f"保存的页面仍是验证页：{blocked}")
    deleted = detect_deleted(text)
    if deleted:
        return False, f"文章不可用：{deleted}"
    if len(re.sub(r"\s+", "", text)) < 120:
        return False, "保存内容过短，不能确认是完整文章"
    return True, ""


def manifest_path(output_dir: Path, started: datetime) -> Path:
    stamp = started.astimezone().strftime("%Y%m%d_%H%M%S")
    return output_dir / "manifests" / f"collection_{stamp}.json"


def summary_from_results(results: list[dict[str, Any]]) -> dict[str, int]:
    counts = {
        "success": 0,
        "skipped_cached": 0,
        "needs_manual": 0,
        "deferred": 0,
        "failed": 0,
        "blocked": 0,
    }
    for item in results:
        status = str(item.get("status") or "failed")
        counts[status] = counts.get(status, 0) + 1
    return counts


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", action="append", default=[], help="Search query; repeatable")
    parser.add_argument("--url", action="append", default=[], help="Direct WeChat or Sogou URL; repeatable")
    parser.add_argument("--output", default="./weixin-collection", help="Output directory")
    parser.add_argument("--pages", type=int, default=1, choices=(1, 2))
    parser.add_argument("--limit", type=int, default=10, choices=range(1, 11))
    parser.add_argument("--max-articles", type=int, default=20, choices=range(1, 21))
    parser.add_argument("--delay-seconds", type=float, default=15.0)
    parser.add_argument("--cooldown-minutes", type=int, default=120)
    parser.add_argument("--opencli-bin", default=os.environ.get("OPENCLI_BIN", "opencli"))
    parser.add_argument("--download-images", choices=("true", "false"), default="true")
    parser.add_argument("--clear-cooldown", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if not args.query and not args.url:
        print("至少提供一个 --query 或 --url", file=sys.stderr)
        return 2
    if len(args.query) > 8 or len(args.url) > 20:
        print("单轮最多8个关键词和20个直接链接", file=sys.stderr)
        return 2
    if args.delay_seconds < 10 and not args.dry_run:
        print("为减少访问压力，--delay-seconds 不能低于10秒", file=sys.stderr)
        return 2
    if args.cooldown_minutes < 60:
        print("触发限制后的暂停时间不能少于60分钟", file=sys.stderr)
        return 2

    output_dir = Path(args.output).expanduser().resolve()
    articles_dir = output_dir / "articles"
    state_path = output_dir / "state.json"
    lock_path = output_dir / "collector.lock"
    started = now_utc()
    output_dir.mkdir(parents=True, exist_ok=True)
    articles_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        report = {
            "dry_run": True,
            "queries": args.query,
            "urls": args.url,
            "pages": args.pages,
            "limit": args.limit,
            "max_articles": args.max_articles,
            "delay_seconds": args.delay_seconds,
            "output": str(output_dir),
            "network_requests_made": 0,
        }
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else report)
        return 0

    opencli = resolve_command(args.opencli_bin)
    if not opencli:
        print("未找到 OpenCLI；先运行环境检查程序", file=sys.stderr)
        return 2

    state = load_json(
        state_path,
        {"version": 1, "blocked_until": None, "block_reason": "", "items": {}},
    )
    if args.clear_cooldown:
        state["blocked_until"] = None
        state["block_reason"] = ""
        atomic_write_json(state_path, state)
    blocked_until = parse_iso(state.get("blocked_until"))
    if blocked_until and blocked_until > now_utc():
        message = {
            "status": "blocked",
            "reason": state.get("block_reason") or "上一次运行遇到访问限制",
            "blocked_until": blocked_until.isoformat(timespec="seconds"),
            "action": "在 Chrome 完成验证后，使用 --clear-cooldown 重试一个微信直链",
        }
        print(json.dumps(message, ensure_ascii=False, indent=2) if args.json else message)
        return 3

    pacer = Pacer(args.delay_seconds)
    results: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = [
        {
            "title": "",
            "publisher": "",
            "published_at": "",
            "summary": "",
            "source_url": value,
            "query": "user_url",
            "page": 0,
        }
        for value in args.url
    ]
    manifest = {
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": None,
        "queries": args.query,
        "results": results,
        "summary": {},
        "human_action_required": False,
        "stop_reason": "",
    }
    final_manifest_path = manifest_path(output_dir, started)

    try:
        with exclusive_lock(lock_path):
            for query in args.query:
                for page in range(1, args.pages + 1):
                    def search_operation() -> Any:
                        payload, _ = run_opencli(
                            opencli,
                            [
                                "search",
                                query,
                                "--page",
                                str(page),
                                "--limit",
                                str(args.limit),
                                "-f",
                                "json",
                            ],
                            pacer,
                            180,
                        )
                        return payload

                    payload = run_with_one_retry(search_operation)
                    candidates.extend(
                        candidate_from_item(item, query, page)
                        for item in extract_items(payload)
                    )

            seen_sources: set[str] = set()
            downloads_attempted = 0
            consecutive_failures = 0
            for candidate in candidates:
                source_url = str(candidate.get("source_url") or "").strip()
                if not source_url or source_url in seen_sources:
                    continue
                seen_sources.add(source_url)
                direct = canonical_weixin_url(source_url)
                resolution = "direct" if direct else ""
                if not direct and is_sogou_url(source_url):
                    pacer.wait()
                    direct, resolution = resolve_sogou_url(source_url)
                if not direct:
                    results.append(
                        {
                            **candidate,
                            "status": "needs_manual",
                            "reason": "未获得可验证的微信文章直链",
                        }
                    )
                    continue

                cached = state.get("items", {}).get(direct, {})
                if cached.get("status") == "success":
                    results.append(
                        {
                            **candidate,
                            "direct_url": direct,
                            "status": "skipped_cached",
                            "saved": cached.get("saved", ""),
                        }
                    )
                    continue
                if downloads_attempted >= args.max_articles:
                    results.append(
                        {
                            **candidate,
                            "direct_url": direct,
                            "status": "deferred",
                            "reason": "达到本轮最多下载数量，留到下一轮",
                        }
                    )
                    continue

                downloads_attempted += 1
                command_started = time.time()

                def download_operation() -> tuple[Any, str]:
                    return run_opencli(
                        opencli,
                        [
                            "download",
                            "--url",
                            direct,
                            "--output",
                            str(articles_dir),
                            "--download-images",
                            args.download_images,
                            "-f",
                            "json",
                        ],
                        pacer,
                        300,
                    )

                try:
                    payload, combined = run_with_one_retry(download_operation)
                    deleted = detect_deleted(combined)
                    if deleted:
                        raise CollectionError(f"文章不可用：{deleted}")
                    saved = saved_path_from_payload(payload, articles_dir)
                    if not saved:
                        saved = newest_article_file(articles_dir, command_started)
                    if not saved:
                        raise CollectionError("OpenCLI 没有生成可核验的文章文件")
                    valid, reason = validate_article_file(saved)
                    if not valid:
                        raise CollectionError(reason)
                    item = {
                        **candidate,
                        "direct_url": direct,
                        "resolution": resolution,
                        "status": "success",
                        "saved": str(saved),
                    }
                    results.append(item)
                    state.setdefault("items", {})[direct] = {
                        "status": "success",
                        "saved": str(saved),
                        "title": candidate.get("title", ""),
                        "last_attempt": iso_now(),
                    }
                    consecutive_failures = 0
                    atomic_write_json(state_path, state)
                except BlockedError:
                    raise
                except CollectionError as error:
                    consecutive_failures += 1
                    results.append(
                        {
                            **candidate,
                            "direct_url": direct,
                            "status": "failed",
                            "reason": str(error),
                        }
                    )
                    state.setdefault("items", {})[direct] = {
                        "status": "failed",
                        "reason": str(error),
                        "last_attempt": iso_now(),
                    }
                    atomic_write_json(state_path, state)
                    if consecutive_failures >= 2:
                        raise BlockedError("连续两篇抓取失败，任务已暂停检查")
    except BlockedError as error:
        blocked_until = now_utc() + timedelta(minutes=args.cooldown_minutes)
        state["blocked_until"] = blocked_until.isoformat(timespec="seconds")
        state["block_reason"] = str(error)
        atomic_write_json(state_path, state)
        results.append({"status": "blocked", "reason": str(error)})
        manifest["human_action_required"] = True
        manifest["stop_reason"] = str(error)
        exit_code = 3
    except CollectionError as error:
        manifest["human_action_required"] = True
        manifest["stop_reason"] = str(error)
        results.append({"status": "failed", "reason": str(error)})
        exit_code = 2
    else:
        state["blocked_until"] = None
        state["block_reason"] = ""
        atomic_write_json(state_path, state)
        exit_code = 0

    manifest["finished_at"] = iso_now()
    manifest["summary"] = summary_from_results(results)
    if manifest["summary"].get("needs_manual", 0) > 0:
        manifest["human_action_required"] = True
    atomic_write_json(final_manifest_path, manifest)
    output = {
        "status": "blocked" if exit_code == 3 else "completed" if exit_code == 0 else "failed",
        "summary": manifest["summary"],
        "human_action_required": manifest["human_action_required"],
        "stop_reason": manifest["stop_reason"],
        "manifest": str(final_manifest_path),
        "articles_dir": str(articles_dir),
    }
    print(json.dumps(output, ensure_ascii=False, indent=2) if args.json else output)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())

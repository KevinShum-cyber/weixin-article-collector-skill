#!/usr/bin/env python3
"""Check local prerequisites for the Weixin article collector."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def run(command: list[str], timeout: int = 20) -> tuple[int, str]:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return result.returncode, f"{result.stdout}\n{result.stderr}".strip()
    except (OSError, subprocess.TimeoutExpired) as error:
        return 127, str(error)


def resolve_command(value: str) -> str:
    expanded = os.path.expanduser(value)
    if os.path.sep in expanded and Path(expanded).exists():
        return str(Path(expanded).resolve())
    return shutil.which(value) or ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--opencli-bin",
        default=os.environ.get("OPENCLI_BIN", "opencli"),
        help="OpenCLI executable name or path",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON")
    args = parser.parse_args()

    report: dict[str, Any] = {
        "ready": False,
        "python": {
            "ok": sys.version_info >= (3, 9),
            "version": ".".join(map(str, sys.version_info[:3])),
        },
        "opencli": {"ok": False, "path": "", "version": ""},
        "weixin_adapter": {"ok": False},
        "browser_bridge": {"ok": False, "details": ""},
        "actions": [],
    }

    opencli = resolve_command(args.opencli_bin)
    if not opencli:
        report["actions"].append("安装 OpenCLI：npm install -g @jackwener/opencli")
    else:
        version_code, version_text = run([opencli, "--version"])
        report["opencli"] = {
            "ok": version_code == 0,
            "path": opencli,
            "version": version_text.splitlines()[0] if version_text else "",
        }
        help_code, help_text = run([opencli, "weixin", "--help"])
        report["weixin_adapter"] = {
            "ok": help_code == 0 and "search" in help_text and "download" in help_text,
        }
        doctor_code, doctor_text = run([opencli, "doctor"], timeout=30)
        bridge_ok = (
            doctor_code == 0
            and "[OK]" in doctor_text
            and "Extension: not connected" not in doctor_text
            and "Connectivity: failed" not in doctor_text
        )
        report["browser_bridge"] = {
            "ok": bridge_ok,
            "details": doctor_text,
        }
        if not bridge_ok:
            report["actions"].append(
                "连接 OpenCLI Chrome 扩展，然后重新运行 opencli doctor"
            )

    if not report["python"]["ok"]:
        report["actions"].append("安装 Python 3.9 或更高版本")
    if opencli and not report["weixin_adapter"]["ok"]:
        report["actions"].append("升级 OpenCLI，并确认 weixin search/download 可用")

    report["ready"] = bool(
        report["python"]["ok"]
        and report["opencli"]["ok"]
        and report["weixin_adapter"]["ok"]
        and report["browser_bridge"]["ok"]
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("可开始采集" if report["ready"] else "暂时不能开始采集")
        for action in report["actions"]:
            print(f"- {action}")
        if report["ready"]:
            print(f"- OpenCLI：{report['opencli']['path']}")
            print(f"- 版本：{report['opencli']['version']}")
    return 0 if report["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

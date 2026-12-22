"""用公开 OSV API（无需 Key）审计 package-lock.json 中全部 npm 包版本。

npm official audit 在本机不可达、npmmirror 未实现 advisories bulk；该脚本作为补充的
devDependencies 漏洞核对。结果只写包名/版本/OSV ID，不发送任何源码或密钥。
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
OSV_BATCH = "https://api.osv.dev/v1/querybatch"


def _packages(lock: dict[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for key, value in (lock.get("packages") or {}).items():
        if not key.startswith("node_modules/") or not isinstance(value, dict) or value.get("link"):
            continue
        version = value.get("version")
        if not version:
            continue
        name = key.rsplit("node_modules/", 1)[-1]
        out.append((name, str(version)))
    return out


def audit_npm_lock(lock_path: Path, *, timeout: float = 60.0) -> dict[str, Any]:
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    packages = _packages(lock)
    vulnerabilities: list[dict[str, str]] = []
    for start in range(0, len(packages), 500):
        batch = packages[start:start + 500]
        payload = {"queries": [
            {"package": {"ecosystem": "npm", "name": name}, "version": version}
            for name, version in batch
        ]}
        response = httpx.post(OSV_BATCH, json=payload, timeout=timeout)
        response.raise_for_status()
        results = response.json().get("results") or []
        for (name, version), result in zip(batch, results, strict=False):
            for vuln in result.get("vulns") or []:
                vulnerabilities.append({"name": name, "version": version, "id": str(vuln.get("id") or "")})
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": "OSV public querybatch API (https://osv.dev)",
        "lock": lock_path.name,
        "scanned_packages": len(packages),
        "vulnerabilities": sorted(vulnerabilities, key=lambda x: (x["name"], x["id"])),
        "vulnerability_count": len(vulnerabilities),
        "note": "补充 npm official audit 不可用时的 devDependencies 核对；不是完整供应链审计/SBOM 签发。",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OSV querybatch audit package-lock.json")
    parser.add_argument("--lock", default=str(ROOT / "package-lock.json"))
    parser.add_argument("--out", default=str(ROOT / "evaluation" / "results" / "npm-osv-scan.json"))
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args(argv)
    report = audit_npm_lock(Path(args.lock), timeout=args.timeout)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"OSV npm audit: {report['scanned_packages']} packages, {report['vulnerability_count']} vulnerability(ies)")
    return 1 if report["vulnerabilities"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

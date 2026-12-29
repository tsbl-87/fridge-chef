"""下载服务器离线语音识别模型（sherpa-onnx Paraformer 中文小模型）。

模型来自 csukuangfj/sherpa-onnx-paraformer-zh-small-2024-03-09，镜像地址可覆盖。
默认下载到 app/models/ 下，运行时由 app/services/local_speech.py 加载。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL_NAME = "sherpa-onnx-paraformer-zh-small-2024-03-09"
DEFAULT_TARGET = ROOT / "app" / "models" / MODEL_NAME
MIRROR_BASE = "https://hf-mirror.com/csukuangfj/" + MODEL_NAME + "/resolve/main"
UPSTREAM_BASE = "https://huggingface.co/csukuangfj/" + MODEL_NAME + "/resolve/main"
FILES = {
    "model.int8.onnx": (
        81_828_675,
        "3ef6c19369b912f7caf3cef8e545c5ccd1a33d9d7ec792a46668dc41c4b229ec",
    ),
    "tokens.txt": (
        75_352,
        "4b2d964e18b9cf139b473003b6698fb2ed9a2a5ec55b93daa677b28f578897aa",
    ),
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _valid(path: Path, size: int, sha256: str) -> bool:
    return path.is_file() and path.stat().st_size == size and _sha256(path) == sha256


def _download(url: str, target: Path, size: int, sha256: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "FridgeChef-Model-Downloader/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as handle:
            shutil.copyfileobj(response, handle, length=1024 * 1024)
        if partial.stat().st_size != size:
            raise RuntimeError(f"文件大小不符：{partial.stat().st_size} != {size}")
        if _sha256(partial) != sha256:
            raise RuntimeError("文件 SHA-256 校验失败")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default=str(DEFAULT_TARGET), help="模型保存目录")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("SHERPA_MODEL_BASE_URL", MIRROR_BASE),
        help="模型下载地址（默认 Hugging Face 镜像）",
    )
    args = parser.parse_args()
    target = Path(args.target).expanduser().resolve()
    bases = [args.base_url.rstrip("/"), UPSTREAM_BASE]
    for name, (size, sha256) in FILES.items():
        destination = target / name
        if _valid(destination, size, sha256):
            print(f"已存在且校验通过：{destination}")
            continue
        errors: list[str] = []
        for base in dict.fromkeys(bases):
            try:
                print(f"下载 {name} ← {base}")
                _download(f"{base}/{name}", destination, size, sha256)
                break
            except Exception as exc:  # noqa: BLE001 - 逐一尝试镜像源
                errors.append(f"{base}: {exc}")
        else:
            print(f"下载 {name} 失败：", file=sys.stderr)
            print("\n".join(errors), file=sys.stderr)
            return 1
        print(f"已校验：{destination}")
    print(f"离线语音模型已就绪：{target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

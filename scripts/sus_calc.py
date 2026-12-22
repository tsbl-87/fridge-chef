"""SUS（System Usability Scale）计算：10 道题，1=非常不同意，5=非常同意。

用法：python scripts/sus_calc.py 4 2 5 1 4 1 5 2 4 1
奇数题（1,3,5,7,9）计 (score-1)，偶数题（2,4,6,8,10）计 (5-score)，
总分乘 2.5 → 0–100。仅记录真实用户评分，不把示例值当结果。
"""

from __future__ import annotations

import sys


def sus_score(scores: list[int]) -> float:
    if len(scores) != 10:
        raise ValueError("SUS 需要正好 10 个 1–5 的整数")
    if any((not isinstance(s, int)) or s < 1 or s > 5 for s in scores):
        raise ValueError("SUS 每个评分必须是 1–5 的整数")
    total = 0
    for index, score in enumerate(scores):
        total += (score - 1) if index % 2 == 0 else (5 - score)
    return round(total * 2.5, 1)


def main(argv: list[str]) -> int:
    if len(argv) != 10:
        print("用法：python scripts/sus_calc.py <1-5 的 10 个整数>", file=sys.stderr)
        return 2
    try:
        print(sus_score([int(item) for item in argv]))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

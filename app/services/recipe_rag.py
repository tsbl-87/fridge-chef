"""T-167 菜谱检索问答（规则版 RAG）：字词向量、余弦检索、带出处回答。

不调用外部 embedding/LLM，保证离线可跑；向量以中文字符二元组 + 英文数字 token 的 TF-IDF 表示。
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from app.models import Recipe

_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+")


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for part in _TOKEN_RE.findall(text or ""):
        if part[0].isascii():
            tokens.append(part.lower())
        elif len(part) == 1:
            tokens.append(part)
        else:
            tokens.extend(part[index : index + 2] for index in range(len(part) - 1))
    return tokens


def _ingredient_names(recipe: Recipe) -> list[str]:
    names: list[str] = []
    for raw in recipe.ingredients or []:
        if isinstance(raw, dict):
            name = raw.get("name")
        else:
            name = getattr(raw, "name", None)
        if name and str(name).strip():
            names.append(str(name).strip())
    return names


def build_chunks(recipes: list[Recipe]) -> list[dict[str, Any]]:
    """把每道菜切成 overview / ingredient / 每步一个小块。"""
    chunks: list[dict[str, Any]] = []
    for recipe in recipes:
        prefix = f"《{recipe.title}》"
        overview = " ".join(
            part for part in (prefix, recipe.description or "", recipe.cuisine or "") if part
        )
        chunks.append(
            {"recipe_id": recipe.id, "title": recipe.title, "kind": "overview", "text": overview}
        )
        names = _ingredient_names(recipe)
        if names:
            chunks.append(
                {
                    "recipe_id": recipe.id,
                    "title": recipe.title,
                    "kind": "ingredients",
                    "text": prefix + " 用料：" + "、".join(names),
                }
            )
        for index, step in enumerate(recipe.steps or [], start=1):
            chunks.append(
                {
                    "recipe_id": recipe.id,
                    "title": recipe.title,
                    "kind": "step",
                    "step_index": index,
                    "text": prefix + f" 第{index}步：" + str(step),
                }
            )
    return chunks


def _cosine(a: Counter[str], b: Counter[str]) -> float:
    common = set(a) & set(b)
    if not common:
        return 0.0
    dot = sum(a[token] * b[token] for token in common)
    norm_a = math.sqrt(sum(value * value for value in a.values()))
    norm_b = math.sqrt(sum(value * value for value in b.values()))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0


def retrieve(question: str, recipes: list[Recipe], top_k: int = 3) -> list[dict[str, Any]]:
    """按 TF-IDF 余弦相似度返回最相关的菜谱块（带分数、小节与原句）。"""
    if top_k < 1 or not question.strip():
        return []
    chunks = build_chunks(recipes)
    if not chunks:
        return []
    counts = [Counter(tokenize(chunk["text"])) for chunk in chunks]
    df: Counter[str] = Counter()
    for count in counts:
        df.update(count.keys())
    total = len(counts)

    def weigh(count: Counter[str]) -> Counter[str]:
        return Counter(
            {
                token: (1 + math.log(value)) * (math.log((total + 1) / (df[token] + 1)) + 1)
                for token, value in count.items()
            }
        )

    weighted_docs = [weigh(count) for count in counts]
    query = Counter(tokenize(question))
    weighted_query = Counter(
        {
            token: (1 + math.log(value)) * (math.log((total + 1) / (df.get(token, 0) + 1)) + 1)
            for token, value in query.items()
        }
    )
    scored: list[tuple[float, dict[str, Any]]] = []
    for weight, chunk in zip(weighted_docs, chunks, strict=True):
        score = _cosine(weighted_query, weight)
        if score > 0:
            scored.append((round(score, 4), chunk))
    scored.sort(key=lambda pair: pair[0], reverse=True)

    results: list[dict[str, Any]] = []
    seen_recipe: set[int] = set()
    for score, chunk in scored:
        recipe_id = chunk["recipe_id"]
        if recipe_id in seen_recipe:
            continue
        seen_recipe.add(int(recipe_id or 0))
        results.append({**chunk, "score": score})
        if len(results) >= top_k:
            break
    return results


def answer_recipe_question(
    question: str, recipes: list[Recipe], top_k: int = 3
) -> dict[str, Any]:
    """先检索、再按引用菜谱的步骤拼回答；没有命中就明确说没找到。"""
    text = (question or "").strip()
    if not text:
        return {"matched": False, "answer": "请先输入想查的菜谱或做法。", "sources": [], "mode": "tfidf-bigram"}
    sources = retrieve(text, recipes, top_k=top_k)
    if not sources:
        return {
            "matched": False,
            "answer": "菜谱库里没有找到相关做法。可以换一个菜名或关键词再试。",
            "sources": [],
            "mode": "tfidf-bigram",
        }
    by_id = {recipe.id: recipe for recipe in recipes}
    top = by_id[sources[0]["recipe_id"]]
    lines = [f"《{top.title}》"]
    if top.description:
        lines.append(top.description)
    steps = list(top.steps or [])
    if steps:
        lines.append("做法：")
        lines.extend(f"{index}. {step}" for index, step in enumerate(steps, start=1))
    else:
        lines.append("这道菜暂时没有记录步骤。")
    return {
        "matched": True,
        "answer": "\n".join(lines),
        "sources": [
            {
                "recipe_id": item["recipe_id"],
                "title": item["title"],
                "kind": item["kind"],
                "score": item["score"],
                "excerpt": item["text"][:240],
                "url": f"/ui/recipe/{item['recipe_id']}",
            }
            for item in sources
        ],
        "mode": "tfidf-bigram",
    }

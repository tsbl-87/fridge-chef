"""T-167 菜谱 RAG：字词向量检索、引用菜谱步骤、无命中明说、用户可见性隔离。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.models import Recipe
from app.services.recipe_rag import answer_recipe_question, tokenize


@pytest.fixture()
def api() -> Generator:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def test_tokenize_uses_chinese_bigrams() -> None:
    tokens = tokenize("番茄炒蛋怎么做")
    assert "番茄" in tokens and "炒蛋" in tokens
    assert "egg" in tokenize("EGG 炒蛋")


def test_rag_returns_recipe_with_cited_steps(api) -> None:
    client, engine = api
    headers_a, _user_a = _register(client, "检索甲")
    headers_b, user_b = _register(client, "检索乙")
    with Session(engine) as session:
        tomato = Recipe(
            title="番茄炒蛋",
            description="家常快手菜",
            ingredients=[{"name": "番茄"}, {"name": "鸡蛋"}],
            steps=["番茄切块，鸡蛋打散", "先炒鸡蛋盛出", "炒番茄后合炒调味"],
            owner_id=None,
        )
        pork = Recipe(
            title="红烧肉",
            description="慢炖硬菜",
            ingredients=[{"name": "五花肉"}],
            steps=["五花肉焯水", "炒糖色后小火炖"],
            owner_id=None,
        )
        secret = Recipe(title="秘密菜", steps=["只有乙能看到"], owner_id=user_b)
        session.add_all([tomato, pork, secret])
        session.commit()
        session.refresh(tomato)
        session.refresh(pork)
        tomato_id = tomato.id

    assert client.post("/api/recipe-rag/ask", json={"question": "番茄炒蛋怎么做"}).status_code == 401
    response = client.post(
        "/api/recipe-rag/ask", headers=headers_a, json={"question": "番茄炒蛋怎么做"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["matched"] is True and body["mode"] == "tfidf-bigram"
    assert body["sources"][0]["title"] == "番茄炒蛋"
    assert body["sources"][0]["url"] == f"/ui/recipe/{tomato_id}"
    assert "番茄切块" in body["answer"] and "做法" in body["answer"]
    assert all(item["score"] > 0 for item in body["sources"])

    limited = client.post(
        "/api/recipe-rag/ask", headers=headers_a, json={"question": "番茄炒蛋怎么做", "top_k": 1}
    ).json()
    assert len(limited["sources"]) == 1

    unknown = client.post(
        "/api/recipe-rag/ask", headers=headers_a, json={"question": "宇宙飞船怎么开"}
    ).json()
    assert unknown["matched"] is False and unknown["sources"] == []
    # 别人的自建菜谱不可检索（只有拥有者乙能看到）
    assert "秘密菜" not in str(
        client.post("/api/recipe-rag/ask", headers=headers_a, json={"question": "秘密菜"}).json()
    )
    found_b = client.post("/api/recipe-rag/ask", headers=headers_b, json={"question": "秘密菜"}).json()
    assert found_b["matched"] is True and found_b["sources"][0]["title"] == "秘密菜"

    assert client.post("/api/recipe-rag/ask", headers=headers_a, json={"question": "", "top_k": 0}).status_code == 422
    assert answer_recipe_question("   ", [])["matched"] is False

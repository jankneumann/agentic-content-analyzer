"""The theme list migration keeps existing topics, also those that share a name."""

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from src.models.topic import TopicStatus, theme_name_key

PATH = Path(__file__).resolve().parents[2] / (
    "alembic/versions/e4b7c2d9a6f1_add_managed_theme_list.py"
)


@pytest.fixture
def migration():
    spec = importlib.util.spec_from_file_location("managed_theme_list", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_same_name_key_as_the_model(migration):
    for name in ("AI Agents", "RAG_Systems", "C++", "C#", " Über-sicht! ", "!!"):
        assert migration._name_key(name) == theme_name_key(name)


def test_all_statuses_exist(test_engine):
    with test_engine.connect() as connection:
        labels = connection.execute(
            text(
                "SELECT enumlabel FROM pg_enum JOIN pg_type ON pg_type.oid = enumtypid "
                "WHERE typname = 'topicstatus'"
            )
        ).scalars()
        assert {s.value for s in TopicStatus} <= set(labels)


def test_down_and_up_with_topics(test_engine, migration, monkeypatch):
    insert = text(
        "INSERT INTO topics (slug, name, category, status, article_version, relevance_score, "
        "novelty_score, mention_count, source_content_ids, source_summary_ids, source_theme_ids, "
        "related_topic_ids, created_at, updated_at) VALUES (:slug, :name, 'other', "
        "CAST(:status AS topicstatus), 1, 0, 0, 0, '[]', '[]', '[]', '[]', now(), now())"
    )
    with test_engine.connect() as connection:
        transaction = connection.begin()
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        for slug, name, status in [
            ("a", "AI Agents", "active"),
            ("b", "ai-agents", "draft"),
            ("c", "Gone", "archived"),
            ("d", "Waiting", "proposed"),
        ]:
            connection.execute(insert, {"slug": slug, "name": name, "status": status})
        migration.downgrade()
        assert connection.scalar(text("SELECT status::text FROM topics WHERE slug = 'd'")) == (
            "archived"
        )
        migration.upgrade()
        rows = connection.execute(
            text("SELECT name_key, slug FROM topic_aliases JOIN topics ON topics.id = topic_id")
        ).all()
        assert [tuple(r) for r in rows] == [("ai agents", "a")]
        assert connection.scalar(text("SELECT count(*) FROM topics")) == 4
        transaction.rollback()

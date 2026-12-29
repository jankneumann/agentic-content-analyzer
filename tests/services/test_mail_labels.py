"""Mail labels: noted on emails, and what follows from them, on real PostgreSQL."""

import json
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.config.models import Provider
from src.config.sources import (
    GmailSource,
    SourcesConfig,
    load_sources_directory,
    use_sources_config,
)
from src.ingestion import gmail
from src.ingestion.gmail import ContentData
from src.models.article_type import ArticleType
from src.models.content import ContentSource, ContentStatus
from src.models.topic import TopicStatus
from src.services import relevance as rel
from src.services.article_types import ArticleTypeService
from src.services.decisions import Decisions
from src.services.mail_labels import MailLabels, labels_of
from src.services.relevance import PublicationRule
from src.services.theme_areas import AREAS, propose_areas
from src.services.theme_candidates import MAX_CANDIDATES, ThemeIndex
from src.services.theme_list import ThemeListService
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

DAY = datetime(2026, 12, 12)
PERIOD = datetime(2026, 12, 10), datetime(2026, 12, 26)


def source(label, **settings):
    return GmailSource(query=f"label:{label}", name=label.title(), **settings)


@pytest.fixture
def db(db_session, monkeypatch):
    db_session.autoflush = False  # as in production

    @contextmanager
    def get_db():
        yield db_session

    monkeypatch.setattr(rel, "get_db", get_db)
    monkeypatch.setattr(gmail, "get_db", get_db)
    monkeypatch.setattr("src.services.indexing.index_content", lambda *_: None)
    config = SourcesConfig(
        sources=[
            source("ai"),
            source("finance", only_fitting=True),
            source("tech", areas=["Tech  industry"]),
            source("grok", article_type="aggregator", enabled=False),
        ]
    )
    with use_sources_config(config):
        yield db_session


def email(*labels, title="0.9", message="m1", **content):
    values = {
        "source_type": ContentSource.GMAIL,
        "status": ContentStatus.PARSED,
        "publication": "Daily",
        "published_date": DAY,
        "markdown_content": "The text of an article that is in English. " * 10,
        "metadata_json": {"gmail_message_id": message, "mail_labels": list(labels)},
    }
    return ContentFactory(title=title, **values | content)


# -- Settings ------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("query", "label"),
    [
        ("label:newsletters-AI", "newsletters-ai"),
        ("label:a label:b", None),
        ("label:a -from:b", None),
        ("{label:a}", None),
        ("subject:x", None),
    ],
)
def test_label_of_a_query(query, label):
    assert GmailSource(query=query).label == label


def test_shipped_labels():
    labels = MailLabels(
        {s.label: s for s in load_sources_directory(Path("sources.d")).sources if s.type == "gmail"}
    )
    enabled = {label for label, s in labels.sources.items() if s.enabled}
    assert enabled == {
        f"newsletters-{x}"
        for x in ("ai", "sw", "leadership", "tech", "media", "finance", "ai-grok")
    }
    proposed = set(AREAS)
    assert all(set(s.areas) <= proposed for s in labels.sources.values())


def test_a_rule_needs_all_labels_to_ask_for_it(db):
    labels = MailLabels.load()
    assert labels.only_fitting({"mail_labels": ["finance"]})
    assert not labels.only_fitting({"mail_labels": ["finance", "ai"]})
    assert not labels.only_fitting({"mail_labels": ["gone"]})
    assert not labels.only_fitting(None)


# -- Import --------------------------------------------------------------- #


def fetched(message, title="New"):
    return ContentData(
        source_type=ContentSource.GMAIL,
        source_id=message,
        title=title,
        markdown_content=f"Text of {message}",
        content_hash=message,
        metadata_json={"gmail_message_id": message},
        parser_used="plaintext",
    )


def service(contents, recent):
    made = gmail.GmailContentIngestionService.__new__(gmail.GmailContentIngestionService)
    made.client = MagicMock()
    made.client.fetch_content.return_value = contents
    made.client.recent_message_ids = recent
    return made


def test_import_notes_the_label_on_new_and_stored_emails(db):
    feed = ContentFactory(source_type=ContentSource.RSS, metadata_json=None)
    stored = email("ai", message="old", canonical_id=feed.id)
    other = email("ai", message="other")
    result = service([fetched("new")], lambda _query: ["new", "old"]).ingest_content(
        query="label:finance", label="finance"
    )
    assert result.items_ingested == 1
    new = db.query(type(stored)).filter_by(source_id="new").one()
    assert labels_of(new.metadata_json) == ["finance"]
    assert labels_of(stored.metadata_json) == ["ai", "finance"]
    assert stored.metadata_json["gmail_message_id"] == "old"
    assert labels_of(feed.metadata_json) == ["finance"]  # The article the email is a copy of
    assert labels_of(other.metadata_json) == ["ai"]


def test_labels_survive_a_forced_import(db):
    stored = email("ai", message="again", source_id="again")
    service([fetched("again")], lambda _query: []).ingest_content(
        query="label:tech", label="tech", force_reprocess=True
    )
    assert set(labels_of(stored.metadata_json)) == {"ai", "tech"}


def test_emails_are_stored_even_if_the_lookup_fails(db):
    def down(_query):
        raise OSError("no connection")

    result = service([fetched("new")], down).ingest_content(query="label:ai", label="ai")
    assert (result.status, result.items_ingested) == ("ok", 1)


# -- What follows --------------------------------------------------------- #


class Router:
    """The title is the answer for every area."""

    async def decide(self, model, text, questions):
        said = dict.fromkeys(questions, float(json.loads(text)["title"]))
        return Decisions(said, frozenset(), model, Provider.OPENAI, 1, 0, 0.0)


@pytest.mark.asyncio
async def test_only_fitting_articles_of_a_label_stay(db):
    themes = ThemeListService(db)
    area = themes.create_group("AI")
    themes.create_theme("Agents", group_id=themes.create_group("Uses", area.id).id)
    fits, doubtful = email("finance"), email("finance", title="0.4")
    both, plain = email("finance", "ai", title="0.1"), email("ai", title="0.1")
    kept = email("finance", title="0.1", publication="Kept")
    relevance = rel.RelevanceService(db)
    ids = [c.id for c in (fits, doubtful, both, plain, kept)]
    await rel.check_articles(ids, Router())
    out = [c.status == ContentStatus.FILTERED_OUT for c in (fits, doubtful, both, plain, kept)]
    assert out == [False, True, False, False, True]
    relevance.set_rule("Kept", PublicationRule.KEEP)
    assert kept.status == ContentStatus.PARSED
    rows = {p["publication"]: p for p in relevance.read(*PERIOD)["publications"]}
    assert set(rows["Daily"]["labels"]) == {"Finance", "Ai"}


def test_a_label_sets_the_article_type(db):
    grok, corrected, plain = email("grok"), email("grok"), email("ai")
    for content in (grok, corrected, plain):
        SummaryFactory(content=content)
    types = ArticleTypeService(db)
    types.set_type(corrected.id, ArticleType.SINGLE)
    found = types.types([grok, corrected, plain])
    assert list(found.values()) == [ArticleType.AGGREGATOR, ArticleType.SINGLE, None]
    assert [c.id for c in types.waiting(*PERIOD)] == [plain.id]


@pytest.mark.asyncio
async def test_themes_of_the_areas_are_always_candidates(db, monkeypatch):
    async def embed(texts):
        """The number in a text is how far it is from the article."""
        rows = []
        for text in texts:
            angle = int("".join(c for c in text.split(":")[0] if c.isdigit()) or 0) / 100
            rows.append([1 - angle, angle])
        return rows

    monkeypatch.setattr(
        "src.services.embedding.get_embedding_provider", lambda: MagicMock(embed_batch=embed)
    )
    themes = ThemeListService(db)
    groups = {
        name: themes.create_group("Group", themes.create_group(name).id).id
        for name in ("AI", "Tech Industry")
    }
    for i in range(30):
        themes.create_theme(f"Near {i}", group_id=groups["AI"])
    far = {
        themes.create_theme(f"Far {i}", group_id=groups["Tech Industry"]).id for i in range(80, 88)
    }
    summary = SummaryFactory(
        content=email("tech"), key_themes=[f"Name {i}" for i in range(0, 30, 3)]
    )
    index = await ThemeIndex.build(db)
    without = [c.topic_id for c in await index.candidates(summary)]
    areas = MailLabels.load().areas({"mail_labels": ["tech"]})
    found = await index.candidates(summary, areas)
    ids = [c.topic_id for c in found]
    assert not far & set(without)
    assert len(far & set(ids)) == 5
    assert len(ids) == len(set(ids)) == MAX_CANDIDATES
    assert ids[:3] == without[:3]
    assert found == sorted(found, key=lambda c: (-c.similarity, c.topic_id))


def test_proposed_areas_fill_gaps_only(db):
    themes = ThemeListService(db)
    mine = themes.create_group("data & knowledge")
    storage = themes.create_group("Storage", mine.id)
    known = themes.create_theme("Databases", group_id=storage.id)
    retired = themes.create_theme("Data quality", group_id=storage.id)
    themes.retire(retired)
    added = propose_areas(db)
    assert set(added.known) == {"Databases", "Data quality"}
    assert (known.group_id, known.status) == (storage.id, TopicStatus.ACTIVE)
    names = [area["name"] for area in themes.read()["areas"]]
    assert names == ["data & knowledge", "Tech Industry", "Media & Telecom"]
    assert themes.read()["proposed_count"] == len(added.themes)
    assert propose_areas(db).themes == []

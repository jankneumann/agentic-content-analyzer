"""Recognizing article types, on real PostgreSQL with a stubbed model."""

import json
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import MagicMock

import pytest

from src.config.models import MODEL_REGISTRY, ModelStep, Provider, get_model_config
from src.models.article_type import ArticleType, ContentType
from src.models.content import ContentSource
from src.services import article_types as at
from src.services.decisions import Decisions, check_questions
from src.services.theme_list import ThemeNotFoundError
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

PERIOD = datetime(2026, 12, 10), datetime(2026, 12, 26)
SINGLE, AGGREGATOR, MIXED = ArticleType


class Router:
    """Answers by title: "news", "both", "down" (fails), "half" (refuses one), or an article."""

    def __init__(self):
        self.asked = []

    async def decide(self, model, text, questions):
        article = json.loads(text)
        self.asked.append(article)
        title = article["title"]
        if title == "down":
            raise RuntimeError("no reply")
        said = {
            "collects": 0.9 if title in ("news", "both") else 0.2,
            "own_article": 0.1 if title == "news" else 0.8,
        }
        if title == "half":
            del said["own_article"]
        refused = frozenset(questions) - said.keys()
        return Decisions(said, refused, model, Provider.OPENAI, 1, 0, 0.0)


@pytest.fixture
def db(db_session, monkeypatch):
    db_session.autoflush = False  # as in production

    @contextmanager
    def get_db():
        yield db_session

    monkeypatch.setattr(at, "get_db", get_db)
    return db_session


def article(title, publication="Daily", source_type=ContentSource.GMAIL, **content):
    content = ContentFactory(
        title=title,
        publication=publication,
        source_type=source_type,
        published_date=datetime(2026, 12, 12),
        **content,
    )
    SummaryFactory(content=content)
    return content


def types(db, *contents):
    return [at.ArticleTypeService(db).types(contents)[c.id] for c in contents]


def test_the_configured_model_and_the_questions_are_valid():
    model = get_model_config().get_model_for_step(ModelStep.ARTICLE_TYPE)
    assert MODEL_REGISTRY[model].decision_api
    check_questions(at.QUESTIONS)


@pytest.mark.parametrize(
    ("collects", "own", "kind"),
    [(0.49, 0.1, SINGLE), (0.49, 0.9, SINGLE), (0.5, 0.49, AGGREGATOR), (0.5, 0.5, MIXED)],
)
def test_type_from_the_answers(collects, own, kind):
    assert at.model_type(collects, own) is kind


@pytest.mark.asyncio
async def test_recognize(db):
    news, both, essay = article("news"), article("both"), article("essay")
    video = article("video", source_type=ContentSource.YOUTUBE)
    router = Router()
    result = await at.recognize_types(*PERIOD, router)
    assert (result.recognized, result.failed, result.open) == (3, 0, 0)
    assert types(db, news, both, essay, video) == [AGGREGATOR, MIXED, SINGLE, SINGLE]
    assert "video" not in {a["title"] for a in router.asked}

    assert (await at.recognize_types(*PERIOD, router)).recognized == 0
    assert len(router.asked) == 3


@pytest.mark.asyncio
async def test_failures_stay_open_and_apart(db):
    news, down, half = article("news"), article("down"), article("half")
    result = await at.recognize_types(*PERIOD, Router())
    assert (result.recognized, result.failed, result.open) == (1, 2, 2)
    assert result.error
    assert types(db, news, down, half) == [AGGREGATOR, None, None]


@pytest.mark.asyncio
async def test_a_request_is_limited(db, monkeypatch):
    monkeypatch.setattr(at, "BATCH", 2)
    for _ in range(3):
        article("news")
    router = Router()
    assert (await at.recognize_types(*PERIOD, router)).open == 1
    assert (await at.recognize_types(*PERIOD, router)).open == 0


def test_what_the_model_reads(db):
    text = "# One\n\n[a](https://a.example/x?y=1) [b](https://b.example) https://a.example/x?y=1"
    said = json.loads(at.type_input(article("t", markdown_content=text)))
    assert (
        said["text"] == "# One\n\n[a](https://a.example) [b](https://b.example) https://a.example"
    )
    assert said["number_of_links"] == 2
    long = json.loads(at.type_input(article("t", markdown_content="word " * 50_000)))
    assert (len(long["text"]), long["number_of_words"]) == (at._MAX_CHARACTERS, 50_000)


@pytest.mark.asyncio
async def test_the_reader_wins(db):
    service = at.ArticleTypeService(db)
    first, second = article("news"), article("news")
    service.set_type(first.id, SINGLE)  # Before any model said something
    assert types(db, first, second) == [SINGLE, None]
    assert service.read(*PERIOD)["sure"]["checked"] == 0  # There is no answer to check yet

    service.set_publication("Daily", MIXED)
    router = Router()
    assert (await at.recognize_types(*PERIOD, router)).open == 0
    assert router.asked == []  # Nothing left to ask
    assert types(db, first, second) == [SINGLE, MIXED]

    service.set_publication("Daily", None)
    service.set_type(first.id, None)
    await at.recognize_types(*PERIOD, router)
    assert types(db, first, second) == [AGGREGATOR, AGGREGATOR]
    service.set_type(first.id, MIXED)
    row = db.get(ContentType, first.id)
    assert (row.reader_type, row.model is None) == ("mixed", False)

    with pytest.raises(ThemeNotFoundError):
        service.set_type(999_999, SINGLE)
    with pytest.raises(ThemeNotFoundError):
        service.set_publication("Unknown", SINGLE)


def test_a_new_answer_keeps_the_readers_type(db):
    content = article("news")
    service = at.ArticleTypeService(db)
    service.set_type(content.id, SINGLE)
    answer = {"content_id": content.id, "collects": 0.9, "own_article": 0.1, "model": "m"}
    at._store(db, [answer, {**answer, "content_id": 999_999}])  # The second was deleted
    assert types(db, content) == [SINGLE]
    assert service.read(*PERIOD)["sure"] == {"checked": 1, "wrong": 1}


@pytest.mark.asyncio
async def test_errors_are_counted_by_publication(db):
    daily = [article("news") for _ in range(3)]
    article("essay", publication="Weekly")
    article("essay", publication=None)
    article("talk", publication="Channel", source_type=ContentSource.YOUTUBE)
    await at.recognize_types(*PERIOD, Router())
    service = at.ArticleTypeService(db)
    service.set_type(daily[0].id, AGGREGATOR)
    service.set_type(daily[1].id, MIXED)

    read = service.read(*PERIOD)
    assert (read["articles"], read["open"]) == (6, 0)
    assert read["sure"] == {"checked": 2, "wrong": 1}
    assert read["model_types"] == {"aggregator": 3, "single": 2}
    assert len(read["to_check"]) == 5
    first, second = read["publications"]  # Videos need no decision
    assert (first["publication"], first["checked"], first["wrong"]) == ("Daily", 2, 1)
    assert first["types"] == {"aggregator": 2, "mixed": 1}
    assert second["publication"] == "Weekly"


def rate(db, collects, own_article=0.1):
    content = article("t")
    db.add(
        ContentType(content_id=content.id, collects=collects, own_article=own_article, model="m")
    )
    db.flush()
    return content.id


@pytest.mark.parametrize(
    ("collects", "own", "doubt"),
    [(0.5, 0.0, 1), (0.1, 0.5, 0.2), (0.9, 0.5, 1), (0.9, 0.0, 0.2), (1.0, 1.0, 0)],
)
def test_doubt_counts_only_the_deciding_answers(collects, own, doubt):
    assert at.doubt(collects, own) == pytest.approx(doubt)


def test_the_reader_mostly_checks_unclear_articles(db):
    unclear = {rate(db, 0.55) for _ in range(20)}
    collections = {rate(db, 0.99) for _ in range(8)}
    clear = {rate(db, 0.01) for _ in range(80)}
    shown = [a["content_id"] for a in at.ArticleTypeService(db).read(*PERIOD)["to_check"]]
    assert len(set(shown)) == len(shown) == at.UNCLEAR + at.OTHERS
    assert unclear <= set(shown)
    # The rest covers every type the model saw, however rare
    assert collections & set(shown) and clear & set(shown)
    assert len(unclear & set(shown[:12])) >= 8  # Early ones matter most


def test_checking_does_not_change_which_articles_are_shown(db, monkeypatch):
    monkeypatch.setattr(at, "UNCLEAR", 4)
    monkeypatch.setattr(at, "OTHERS", 2)
    everything = {rate(db, i / 20) for i in range(20)}
    service = at.ArticleTypeService(db)
    before = [a["content_id"] for a in service.read(*PERIOD)["to_check"]]
    assert len(before) == 6
    service.set_type(before[1], MIXED)
    assert [a["content_id"] for a in service.read(*PERIOD)["to_check"]] == before

    other = min(everything - set(before))
    service.set_type(other, MIXED)  # Checked in an earlier selection
    read = service.read(*PERIOD)
    assert [a["content_id"] for a in read["to_check"]] == [*before, other]
    assert read["sure"]["checked"] + read["unsure"]["checked"] == 2


@pytest.mark.asyncio
async def test_recognizing_again_keeps_the_readers_types(db):
    first, second = article("news"), article("news")
    router = Router()
    await at.recognize_types(*PERIOD, router)
    service = at.ArticleTypeService(db)
    service.set_type(first.id, SINGLE)
    first.title = second.title = "essay"
    db.flush()

    result = await at.recognize_types(*PERIOD, router, again=True)
    assert (result.recognized, result.open, len(router.asked)) == (2, 0, 4)
    assert types(db, first, second) == [SINGLE, SINGLE]
    assert service.read(*PERIOD)["sure"] == {"checked": 1, "wrong": 0}
    assert Counter(service.read(*PERIOD)["model_types"]) == {"single": 2}


@pytest.mark.asyncio
async def test_types_are_known_before_there_is_a_summary(db):
    news, down = (
        ContentFactory(title=title, source_type=ContentSource.GMAIL) for title in ("news", "down")
    )
    video = ContentFactory(title="video", source_type=ContentSource.YOUTUBE)
    router = Router()

    await at.recognize_before_summary([news.id, down.id, video.id], router)
    assert types(db, news, down, video) == [AGGREGATOR, None, SINGLE]
    assert {a["title"] for a in router.asked} == {"news", "down"}  # Asked at the same time

    await at.recognize_before_summary([news.id], router)
    assert len(router.asked) == 2


@pytest.mark.asyncio
async def test_a_failing_check_does_not_stop_the_summaries(monkeypatch):
    monkeypatch.setattr(at, "get_db", MagicMock(side_effect=RuntimeError("no database")))
    await at.recognize_before_summary([1])

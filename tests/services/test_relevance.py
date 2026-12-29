"""Leaving out publications and articles, on real PostgreSQL with a stubbed model."""

import json
from contextlib import contextmanager
from datetime import datetime

import pytest

from src.config.models import MODEL_REGISTRY, ModelStep, Provider, get_model_config
from src.models.content import ContentSource, ContentStatus
from src.models.relevance import ContentRelevance, PublicationRule, RejectReason
from src.services import relevance as rel
from src.services.article_types import summarized_articles
from src.services.decisions import Decisions, check_questions
from src.services.theme_list import ThemeListService, ThemeNotFoundError
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

PERIOD = datetime(2026, 12, 10), datetime(2026, 12, 26)
KEEP, CHECK, REJECT = PublicationRule
OUT = ContentStatus.FILTERED_OUT
GERMAN = (
    "Die Modelle sind neu und der Einsatz ist nicht einfach, das ist für viele ein Problem. " * 5
)


class Router:
    """Answers with the number in the title for the first area, and 1% for the others."""

    def __init__(self):
        self.asked = []

    async def decide(self, model, text, questions):
        check_questions(questions)
        title = json.loads(text)["title"]
        self.asked.append(title)
        if title == "down":
            raise RuntimeError("no reply")
        said = dict.fromkeys(questions, 0.01)
        said[next(iter(questions))] = float(title)
        return Decisions(said, frozenset(), model, Provider.OPENAI, 1, 0, 0.0)


@pytest.fixture
def db(db_session, monkeypatch):
    db_session.autoflush = False  # as in production

    @contextmanager
    def get_db():
        yield db_session

    monkeypatch.setattr(rel, "get_db", get_db)
    themes = ThemeListService(db_session)
    for area, group, theme in (("AI", "Models", "Small models"), ("People", "Teams", "Hiring")):
        in_area = themes.create_group(area)
        in_group = themes.create_group(group, area_id=in_area.id)
        themes.create_theme(theme, group_id=in_group.id)
    themes.create_group("Empty")
    db_session.flush()
    return db_session


def article(title, publication="Daily", summary=False, **content):
    values = {
        "source_type": ContentSource.GMAIL,
        "status": ContentStatus.COMPLETED if summary else ContentStatus.PARSED,
        "published_date": datetime(2026, 12, 12),
        "markdown_content": "The text of an article that is in English. " * 10,
    }
    content = ContentFactory(title=str(title), publication=publication, **values | content)
    if summary:
        SummaryFactory(content=content)
    return content


def test_step_uses_a_decision_model():
    model = get_model_config().get_model_for_step(ModelStep.RELEVANCE)
    assert MODEL_REGISTRY[model].decision_api


def test_questions_name_the_approved_themes(db):
    questions = rel.area_questions(db)
    assert [name for name, _ in questions.values()] == ["AI", "People"]
    assert "Models (Small models)" in next(iter(questions.values()))[1]


@pytest.mark.asyncio
async def test_nothing_is_left_out_for_its_subject_without_a_decision(db):
    off, on = article(0.02), article(0.9)
    router = Router()
    assert await rel.without_rejected([on.id, off.id]) == [on.id, off.id]  # Nobody answered
    result = await rel.check_articles([off.id, on.id], router)
    assert (result.recognized, result.failed, result.open) == (2, 0, 0)
    assert (off.status, on.status) == (ContentStatus.PARSED, ContentStatus.PARSED)
    [row] = rel.RelevanceService(db).read(*PERIOD)["publications"]
    assert (row["articles"], row["judged"], row["relevant"]) == (2, 2, 1)
    assert {e["area"] for e in row["examples"]} == {"AI", None}
    await rel.check_articles([off.id, on.id], router)
    assert len(router.asked) == 2  # Asked once only


@pytest.mark.asyncio
async def test_check_each_article_leaves_out_only_clear_cases(db):
    off, unsure, on = article(0.02), article(0.3), article(0.9)
    service = rel.RelevanceService(db)
    service.set_rule("Daily", CHECK)
    await rel.check_articles([off.id, unsure.id, on.id], Router())
    assert [c.status for c in (off, unsure, on)] == [
        OUT,
        ContentStatus.PARSED,
        ContentStatus.PARSED,
    ]
    assert off.filter_reason == "Not about any area of the theme list"
    service.set_rule("Daily", None)
    assert (off.status, off.filter_reason) == (ContentStatus.PARSED, None)


@pytest.mark.asyncio
async def test_reject_and_take_it_back(db):
    waiting, done = article(0.9), article(0.9, summary=True)
    other = article(0.9, "Other", summary=True)
    service = rel.RelevanceService(db)
    service.set_rule("Daily", REJECT, RejectReason.MARKETING)
    assert (waiting.status, done.status, other.status) == (OUT, OUT, ContentStatus.COMPLETED)
    assert done.filter_reason == "Publication rejected: mostly advertising"
    assert [c.id for _, c in summarized_articles(db, *PERIOD)] == [other.id]

    new = article(0.9)
    router = Router()
    await rel.check_articles([new.id], router)
    assert (new.status, router.asked) == (OUT, [])
    assert await rel.without_rejected([new.id, other.id]) == [other.id]
    row = next(p for p in service.read(*PERIOD)["publications"] if p["publication"] == "Daily")
    assert (row["rule"], row["reason"], row["articles"]) == (REJECT, RejectReason.MARKETING, 3)

    service.set_rule("Daily", None)
    assert (waiting.status, done.status) == (ContentStatus.PARSED, ContentStatus.COMPLETED)


@pytest.mark.asyncio
async def test_other_languages_are_left_out_unless_kept(db):
    german = article(0.9, markdown_content=GERMAN)
    router = Router()
    await rel.check_articles([german.id], router)
    assert (german.status, german.filter_reason, router.asked) == (OUT, "Not in English", [])
    [row] = rel.RelevanceService(db).read(*PERIOD)["publications"]
    assert (row["not_english"], row["suggestion"]) == (1, None)
    rel.RelevanceService(db).set_rule("Daily", KEEP)
    assert german.status == ContentStatus.PARSED


@pytest.mark.asyncio
async def test_untouched(db):
    """What the reader saved, what is being processed, and the ingestion filter's own."""
    saved = article(0.9, source_type=ContentSource.WEBPAGE, markdown_content=GERMAN)
    busy = article(0.9, status=ContentStatus.PROCESSING)
    filtered = article(0.9, status=OUT, filter_tier="heuristic")
    service = rel.RelevanceService(db)
    service.set_rule("Daily", REJECT)
    await rel.check_articles([saved.id, busy.id, filtered.id], Router())
    service.set_rule("Daily", None)
    assert saved.status == ContentStatus.PARSED
    assert busy.status == ContentStatus.PROCESSING
    assert (filtered.status, filtered.filter_tier) == (OUT, "heuristic")


@pytest.mark.asyncio
async def test_failures_keep_articles_in(db, monkeypatch):
    down, fine = article("down"), article(0.02)
    rel.RelevanceService(db).set_rule("Daily", CHECK)
    result = await rel.check_articles([down.id, fine.id], Router())
    assert (result.recognized, result.failed, result.open) == (1, 1, 1)
    assert "no reply" in result.error
    assert (down.status, fine.status) == (ContentStatus.PARSED, OUT)

    async def broken(*args, **kwargs):
        raise RuntimeError("broken")

    monkeypatch.setattr(rel, "check_articles", broken)
    assert await rel.without_rejected([down.id, fine.id]) == [down.id]


@pytest.mark.asyncio
async def test_limit_and_again(db, monkeypatch):
    ids = [article(0.9).id for _ in range(3)]
    monkeypatch.setattr(rel, "BATCH", 2)
    router = Router()
    monkeypatch.setattr("src.services.article_decisions.LLMRouter", lambda config: router)
    assert (await rel.check_period(*PERIOD)).open == 1
    assert (await rel.check_period(*PERIOD)).open == 0
    result = await rel.check_period(*PERIOD, again=True)
    assert (result.recognized, result.open, len(router.asked)) == (2, 1, 5)
    assert db.query(ContentRelevance).count() == len(ids)


@pytest.mark.asyncio
async def test_without_a_theme_list(db_session, monkeypatch):
    @contextmanager
    def get_db():
        yield db_session

    monkeypatch.setattr(rel, "get_db", get_db)
    german, english = article(0.9, markdown_content=GERMAN), article(0.9)
    result = await rel.check_articles([german.id, english.id], Router())
    assert (result.recognized, result.open) == (0, 1)
    assert "no approved themes" in result.error
    assert (german.status, english.status) == (OUT, ContentStatus.PARSED)


@pytest.mark.parametrize(
    ("judged", "relevant", "suggestion"),
    [(0, 0, None), (5, 4, KEEP), (5, 1, REJECT), (2, 0, CHECK), (4, 2, CHECK), (1, 1, KEEP)],
)
def test_suggestion(judged, relevant, suggestion):
    assert rel._suggestion(judged, relevant) == suggestion


def test_unknown_publication(db):
    with pytest.raises(ThemeNotFoundError):
        rel.RelevanceService(db).set_rule("Nobody", REJECT)

"""Questions about links between articles and the comparison, on real PostgreSQL."""

import importlib.util
import json
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from src.models.article_link import LinkKind, LinkQuestion
from src.models.article_type import ContentType
from src.models.content import ContentStatus
from src.services import link_comparison as lc, link_questions as lq
from src.services.decisions import Decisions
from src.services.theme_comparison import ThemeComparisonError
from src.services.theme_list import ThemeConflictError, ThemeListError
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

START = datetime(2026, 12, 1)
PERIOD = (START, START + timedelta(days=90))


@pytest.fixture
def article(db_session):
    def make(day, kind="single", title=None):
        content = ContentFactory(
            title=title or f"Article {day}",
            published_date=START + timedelta(hours=day),
            status=ContentStatus.COMPLETED,
        )
        SummaryFactory(content=content, executive_summary=f"Summary {day}")
        db_session.add(ContentType(content_id=content.id, reader_type=kind))
        db_session.flush()
        return content

    return make


@pytest.fixture
def embedded(monkeypatch):
    async def embed(texts):
        vectors = np.random.default_rng(0).random((len(texts), 8))
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    monkeypatch.setattr(lq, "embed_texts", embed)


def test_each_article_is_compared_with_the_closest_older_ones():
    vectors = np.eye(5)
    vectors[4] = [0.1, 0.9, 0.3, 0.2, 0]
    found = lq.nearest_older([10, 11, 12, 13, 14], vectors)
    assert all(older < newer for older, newer, _ in found)
    assert [older for older, newer, _ in found if newer == 14] == [11, 12, 13]
    assert len([1 for _, newer, _ in found if newer == 11]) == 1


def test_half_of_the_questions_are_about_the_closest_pairs():
    candidates = [(i, 1000 + i, i / 400) for i in range(400)]
    drawn = lq._draw(candidates)
    close = [q for q in drawn if q.similarity >= 0.75]
    assert len(drawn) == lq.PAIRS and len(close) == lq.PAIRS // 2
    assert {q.stands_for for q in close} == {100 / 30}  # 100 pairs, 30 questions
    assert {q.stands_for for q in drawn if q not in close} == {10}
    assert [q.similarity for q in drawn] != sorted((q.similarity for q in drawn), reverse=True)


def test_the_questions_stand_for_all_pairs():
    drawn = lq._draw([(i, 1000 + i, i / 180) for i in range(180)])
    assert {q.stands_for for q in drawn} == {1.5, 4.5}  # 45 and 135 pairs, 30 questions each
    assert sum(q.stands_for for q in drawn) == 180


def test_few_candidates_are_all_drawn():
    drawn = lq._draw([(i, 100 + i, 0.5) for i in range(35)])
    assert len(drawn) == 35 and {q.stands_for for q in drawn} == {1}


@pytest.mark.asyncio
async def test_only_single_articles_are_drawn(db_session, article, embedded):
    roundup = article(0, kind="aggregator")
    single = {article(day).id for day in range(1, 9)}
    service = lq.LinkQuestionService(db_session)
    count = await service.prepare(*PERIOD)
    questions = db_session.query(LinkQuestion).all()
    assert len(questions) == count == 1 + 2 + 5 * 3
    used = {i for q in questions for i in (q.older_id, q.newer_id)}
    assert used == single and roundup.id not in used

    await service.prepare(*PERIOD)  # Nothing is answered yet
    service.answer(db_session.query(LinkQuestion).first().id, [])
    with pytest.raises(ThemeConflictError):
        await service.prepare(*PERIOD)


@pytest.mark.asyncio
async def test_too_few_articles(db_session, article, embedded):
    article(1)
    with pytest.raises(ThemeListError, match="too few"):
        await lq.LinkQuestionService(db_session).prepare(*PERIOD)


def test_answers(db_session, article):
    question = LinkQuestion(
        older_id=article(1).id, newer_id=article(2).id, similarity=0.5, stands_for=1
    )
    db_session.add(question)
    db_session.flush()
    service = lq.LinkQuestionService(db_session)
    assert service.read()["answered"] == 0

    for links in (["same_news", "contradicts"], [], None):
        service.answer(question.id, links)
        db_session.expire_all()
        [pair] = service.read()["pairs"]
        assert pair["answered"] and pair["links"] == links
    assert pair["older"]["title"] == "Article 1" and pair["newer"]["title"] == "Article 2"


# --- Comparison ---


@pytest.fixture
def judged(db_session, article, monkeypatch):
    """40 pairs: the first 15 are the same news, one contradicts, and one is unclear."""
    for number in range(40):
        older, newer = article(2 * number), article(2 * number + 1)
        links = ["same_news"] if number < 15 else ["contradicts"] if number == 20 else []
        db_session.add(
            LinkQuestion(
                older_id=older.id,
                newer_id=newer.id,
                similarity=0.5,
                stands_for=1,
                links=None if number == 30 else links,
                answered_at=START,
            )
        )
    db_session.flush()

    @contextmanager
    def same_session():
        yield db_session

    monkeypatch.setattr(lc, "get_db", same_session)
    return db_session.query(LinkQuestion).order_by(LinkQuestion.id).all()


class Router:
    """Knows the same news, from the titles in the text."""

    def __init__(self):
        self.texts = []

    async def decide(self, model, text, questions, allow_fallback):
        self.texts.append(text)
        number = int(json.loads(text)["newer_article"]["title"].split()[1]) // 2
        said = {key: 0.9 if key.endswith("same_news") and number < 15 else 0.1 for key in questions}
        return Decisions(said, frozenset(), model, None, 1, 1, 0.001)


@pytest.mark.asyncio
async def test_models_are_measured_for_each_kind(judged):
    router = Router()
    weave = {
        "model": "weave-8b-v0.1",
        "articles": 80,
        "seconds": 8.0,
        "shortened": 0,
        "probabilities": {f"{q.id}-same_news": 0.5 for q in judged[1:]} | {"999999-same_news": 1},
    }
    result = await lc.compare_link_models(["m"], weave, router)

    assert result["pairs"] == 40 and result["judged"] == 39
    assert set(json.loads(router.texts[0])) == {"older_article", "newer_article"}
    same = result["kinds"]["same_news"]
    assert same["links"] == 15 and same["pick"] == "m"
    reports = {r["model"]: r for r in same["models"]}
    assert reports["m"]["wrong"] == reports["m"]["loss"] == 0
    assert reports["weave-8b-v0.1"]["seconds_per_article"] == pytest.approx(0.2)
    assert reports["weave-8b-v0.1"]["unanswered"] == 3 * 40 - 39
    assert result["kinds"]["contradicts"]["pick"] is None
    assert "Too few" in result["kinds"]["contradicts"]["reason"]

    text = "\n".join(lc.link_report_lines(result))
    assert "Weave compared 80 articles in 8 seconds." in text
    assert "Same news: 15 pairs" in text and "Pick: m." in text


@pytest.mark.asyncio
async def test_weave_only_wins_if_it_is_clearly_better(judged):
    good = {f"{q.id}-same_news": 0.9 if i < 15 else 0.1 for i, q in enumerate(judged)}
    weave = {"model": "w", "articles": 80, "seconds": 1, "shortened": 0, "probabilities": good}
    result = await lc.compare_link_models(["m"], weave, Router())
    assert result["kinds"]["same_news"]["pick"] == "m"

    class Clueless(Router):
        async def decide(self, model, text, questions, allow_fallback):
            return Decisions(dict.fromkeys(questions, 0.5), frozenset(), model, None, 1, 1, 0.0)

    result = await lc.compare_link_models(["m"], weave, Clueless())
    assert result["kinds"]["same_news"]["pick"] == "w"


@pytest.mark.asyncio
async def test_open_pairs_stop_the_comparison(db_session, judged):
    judged[0].answered_at = None
    with pytest.raises(ThemeComparisonError, match="1 pairs"):
        await lc.compare_link_models(["m"], None, Router())


def test_weave_script_answers_the_export(db_session, judged):
    """With a stand-in for Weave; its real interface needs a GPU and the model."""
    path = Path(__file__).parents[2] / "scripts" / "weave_links.py"
    spec = importlib.util.spec_from_file_location("weave_links", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    exported = json.loads(json.dumps(lc.weave_input(db_session)))
    assert len(exported["articles"]) == 80 and len(exported["pairs"]) == 40
    assert "links" not in exported["pairs"][0]

    asked = []

    def relation(value):
        def ask(articles, criterion, *, on, id, strategy):
            assert {on, id} == set(articles[0])

            def at(a, b):
                asked.append((a, b))
                return value

            return SimpleNamespace(at=at, truncated=2)

        return ask

    weave = SimpleNamespace(
        same=relation(0.7), edge=relation(None), stance=relation({"p_oppose": 0.2})
    )
    answers = script.answer(weave, exported)
    first = exported["pairs"][0]
    assert set(asked[:3]) == {(first["newer"], first["older"])}
    assert answers["shortened"] == 2 and answers["articles"] == 80
    assert answers["probabilities"][f"{first['id']}-same_news"] == 0.7
    assert answers["probabilities"][f"{first['id']}-contradicts"] == 0.2
    assert f"{first['id']}-builds_on" not in answers["probabilities"]
    assert {key.split("-", 1)[1] for key in answers["probabilities"]} < set(LinkKind)

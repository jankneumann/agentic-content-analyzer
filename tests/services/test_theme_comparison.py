"""Comparing theme matching models with the reader's answers."""

import json
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import MagicMock

import pytest

from src.config.models import Provider
from src.models.article_type import ArticleType
from src.models.content import Content
from src.models.settings_override import SettingsOverride
from src.models.theme_label import ThemeQuestion
from src.models.topic import TopicStatus
from src.services import theme_comparison as tc
from src.services.article_types import ArticleTypeService
from src.services.decisions import MAX_QUESTIONS, Decisions
from src.services.theme_labels import ThemeLabelService
from src.services.theme_list import ThemeListService
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory


def pairs(*rows, weight=1):
    """Rows of (probability, fits), one article each."""
    made = [tc.Pair(i, str(i), fits, weight) for i, (_, fits) in enumerate(rows)]
    return made, {str(i): p for i, (p, _) in enumerate(rows) if p is not None}


def dataset(made, names=()):
    return tc.Dataset([tc.Article("", {})] * len(made), made, list(names), {})


# --- Thresholds ---


def test_thresholds_separate_what_can_be_separated():
    made, said = pairs(*[(0.1, False)] * 10, *[(0.9, True)] * 10)
    found = tc.find_thresholds(made, said)
    assert (found.review, found.attach) == (0.5, 0.5)


def test_unclear_pairs_are_left_to_the_reader():
    mixed = [(0.4, False), (0.5, True), (0.6, False), (0.65, True)] * 5
    made, said = pairs(*[(0.1, False)] * 10, *mixed, *[(0.9, True)] * 10)
    found = tc.find_thresholds(made, said)
    assert 0.1 < found.review <= 0.5 < found.attach
    assert found.attach == pytest.approx(0.625)


def test_a_model_that_is_always_wrong_attaches_nothing():
    made, said = pairs(*[(0.9, False)] * 5, *[(0.1, True)] * 5)
    assert tc.find_thresholds(made, said).attach == tc.NEVER


def test_weights_count():
    # One wrong pair in 21 is within the aim, unless it stands for ten.
    rows = [(0.9, True)] * 20
    made, said = pairs(*rows, (0.9, False), (0.1, False))
    assert tc.find_thresholds(made, said).attach == pytest.approx(0.5)
    heavy = [p if p.fits else tc.Pair(p.content_id, p.question, False, 10) for p in made]
    assert tc.find_thresholds(heavy, said).attach == tc.NEVER


def test_thresholds_keep_a_margin_to_the_limit():
    # 2 wrong of 22 would pass the limit of 10%, but leave no room for new articles.
    made, said = pairs(*[(0.9, True)] * 20, *[(0.5, False)] * 2, *[(0.1, False)] * 20)
    assert tc.find_thresholds(made, said).attach == pytest.approx(0.7)


# --- Measures ---


def test_a_good_model():
    made, said = pairs(*[(0.05, False)] * 20, *[(0.95, True)] * 10)
    report = tc.measure("m", tc.Answers(said), dataset(made))
    assert (report["wrong"], report["missed"], report["review"], report["loss"]) == (0, 0, 0, 0)
    assert [row["pairs"] for row in report["calibration"]] == [20, 10]
    assert report["calibration"][1]["fit"] == 1


def test_unanswered_pairs_are_review_and_never_a_no():
    made, said = pairs(*[(0.05, False)] * 20, *[(0.95, True)] * 10, (None, True), (None, False))
    report = tc.measure("m", tc.Answers(said), dataset(made))
    assert report["missed"] == 0
    assert report["review"] == pytest.approx(2 / 32)


def test_thresholds_are_judged_on_other_articles(monkeypatch):
    made, said = pairs(*[(i / 100, i % 3 == 0) for i in range(100)])
    seen = []
    real = tc.find_thresholds
    monkeypatch.setattr(
        tc, "find_thresholds", lambda p, s: seen.append({x.content_id for x in p}) or real(p, s)
    )
    tc.measure("m", tc.Answers(said), dataset(made))
    *folds, final = seen
    assert [len(f) for f in folds] == [80] * 5 and len(final) == 100
    assert set.intersection(*folds) == set()


def test_names():
    names = [
        tc.NameLabel({"a": 1, "b": 2}, 2, True),
        tc.NameLabel({"c": 1}, None, False),
        tc.NameLabel({"d": 1}, None, False),
        tc.NameLabel({"e": 1}, None, False),  # Nobody answered
    ]
    made, said = pairs((0.1, False), (0.9, True))
    said |= {"a": 0.6, "b": 0.8, "c": 0.2, "d": 0.7}
    report = tc.measure("m", tc.Answers(said), dataset(made, names))
    assert report["names_right"] == 1
    assert report["none_right"] == pytest.approx(1 / 3)


# --- The rule ---


def row(model, loss, wrong=0.05, provider="openai"):
    return {"model": model, "loss": loss, "wrong": wrong, "provider": provider}


@pytest.mark.parametrize(
    ("rows", "pick"),
    [
        ([row(tc.SIMILARITY, 0.5), row(tc.TEXT_MODEL, 0.3), row("new", 0.1)], "new"),
        ([row(tc.SIMILARITY, 0.5), row(tc.TEXT_MODEL, 0.15), row("new", 0.1)], tc.TEXT_MODEL),
        ([row("jev", 0.1, provider="typesafe"), row("luna", 0.15)], "luna"),
        ([row(tc.SIMILARITY, 0.15), row(tc.TEXT_MODEL, 0.1)], tc.SIMILARITY),
        ([row("a", 0.0, wrong=0.2), row("b", 0.6)], "b"),
        ([row("a", 0.0, wrong=0.2), row("b", 0.0, wrong=None)], None),
    ],
)
def test_the_fixed_rule(rows, pick):
    assert tc.choose(rows)[0] == pick


# --- From the reader's answers to a pick ---


class Router:
    """Knows the truth, except for the models that fail."""

    def __init__(self):
        self.asked = []

    async def decide(self, model, text, questions, allow_fallback):
        assert not allow_fallback and len(questions) <= MAX_QUESTIONS
        self.asked.append((model, text, questions))
        if model == "no-key":
            raise RuntimeError("SOME_API_KEY environment variable not set")
        subject = json.loads(text)["title"]
        said = {key: 0.95 if f'"{subject}"' in q else 0.05 for key, q in questions.items()}
        return Decisions(said, frozenset(), model, Provider.OPENAI, 100, 0, 0.001)


@pytest.fixture
def db(db_session, monkeypatch):
    db_session.autoflush = False  # as in production

    @contextmanager
    def get_db():
        yield db_session

    async def embed(texts):  # Says nothing, so similarity alone can't win
        return [[1.0, 0.0] for _ in texts]

    provider = MagicMock(embed_batch=embed)
    monkeypatch.setattr("src.services.embedding.get_embedding_provider", lambda: provider)
    monkeypatch.setattr(tc, "get_db", get_db)
    return db_session


@pytest.fixture
def answered(db):
    themes = [
        ThemeListService(db).create_theme(name, status=TopicStatus.ACTIVE)
        for name in ("Agents", "Chips", "Robots")
    ]
    db.flush()
    for i in range(30):
        theme = themes[i % 3]
        content = ContentFactory(title=theme.name, published_date=datetime(2026, 12, 12))
        SummaryFactory(content=content, key_themes=[f"Name {i}"])
        other = themes[(i + 1) % 3]
        db.add_all(
            [
                ThemeQuestion(
                    content_id=content.id, topic_id=t.id, similarity=0.5, stands_for=3, answer=a
                )
                for t, a in ((theme, "yes"), (other, "unsure" if i == 0 else "no"))
            ]
        )
        db.add(ThemeQuestion(content_id=content.id, name=f"Name {i}", answer="none"))
    db.flush()
    return themes


@pytest.mark.asyncio
async def test_comparison(db, answered):
    router = Router()
    result = await tc.compare_models(["good", "no-key"], router=router)
    assert (result["pairs"], result["fitting_pairs"], result["names"]) == (59, 30, 30)
    assert result["skipped"] == {
        "no-key": "RuntimeError: SOME_API_KEY environment variable not set"
    }
    assert result["pick"] == "good"
    good = result["models"][1]
    assert (good["wrong"], good["loss"]) == (0, 0)
    assert good["cost_per_article"] == pytest.approx(0.001)
    assert not result["applied"] and db.query(SettingsOverride).count() == 0
    # 3 themes for the article, and the same 3 for its name
    assert all(len(questions) == 6 for _, _, questions in router.asked)

    text = "\n".join(tc.report_lines(result))
    assert "Pick: good." in text and "no-key: skipped" in text and "--apply" in text


@pytest.mark.asyncio
async def test_apply_stores_model_and_thresholds(db, answered):
    result = await tc.compare_models(["good"], apply=True, router=Router())
    stored = {row.key: row.value for row in db.query(SettingsOverride)}
    assert stored["model.theme_matching"] == "good"
    assert json.loads(stored[tc.THRESHOLDS_KEY])["good"] == {"review": 0.5, "attach": 0.5}
    assert result["applied"]


@pytest.mark.asyncio
async def test_unfinished_answers_are_refused(db, answered):
    db.query(ThemeQuestion).first().answer = None
    db.flush()
    with pytest.raises(tc.ThemeComparisonError, match="1 questions"):
        await tc.compare_models(["good"], router=Router())


@pytest.mark.asyncio
async def test_nothing_prepared(db):
    with pytest.raises(tc.ThemeComparisonError, match="Prepare"):
        await tc.compare_models(["good"], router=Router())


@pytest.mark.asyncio
async def test_prepared_questions_can_be_compared(db, answered):
    """The page's own questions, not hand-made ones."""
    db.query(ThemeQuestion).delete()
    types = ArticleTypeService(db)
    for (content_id,) in db.query(Content.id).all():
        types.set_type(content_id, ArticleType.SINGLE)
    service = ThemeLabelService(db)
    await service.prepare(datetime(2026, 12, 10), datetime(2026, 12, 26))
    slugs = {t.name: t.slug for t in answered}
    for article in service.read()["articles"]:
        for q in article["questions"]:
            if q["theme"]:
                service.answer(q["id"], "yes" if q["theme"]["name"] == article["title"] else "no")
            else:
                service.answer(q["id"], "theme", slugs[article["title"]])
    result = await tc.compare_models(["good"], router=Router())
    assert result["search"] == {"near_the_name": 1, "near_the_article": 1}
    assert result["models"][1]["loss"] == 0


@pytest.mark.asyncio
async def test_other_themes_count_once_all_are_judged(db, answered):
    """Whoever ticks only what fits must not make it look as if nearly everything did."""
    agents, chips, robots = answered
    first = db.query(ThemeQuestion).filter_by(topic_id=agents.id, answer="yes").first()
    labels = ThemeLabelService(db)
    await labels.suggest_all()
    extra = db.query(ThemeQuestion).filter_by(content_id=first.content_id, topic_id=robots.id).one()
    db.expire_all()
    labels.answer(extra.id, "yes")
    before = await tc.load_dataset(db)
    assert len(before.pairs) == 59 + 1  # Complete: its three themes are all answered
    assert [p.weight for p in before.pairs if p.content_id == first.content_id] == [1, 1]

    db.query(ThemeQuestion).filter_by(content_id=first.content_id, topic_id=chips.id).update(
        {"answer": "yes"}
    )
    db.expire_all()
    other = (
        db.query(ThemeQuestion)
        .filter(ThemeQuestion.stands_for.is_(None), ThemeQuestion.topic_id.isnot(None))
        .filter(ThemeQuestion.answer.is_(None))
        .count()
    )
    assert other == 29  # Still open, and no reason to refuse the comparison
    data = await tc.load_dataset(db)
    assert {p.weight for p in data.pairs if p.content_id != first.content_id} == {3}
    assert data.found == [True] * 3


@pytest.mark.asyncio
async def test_a_theme_only_the_reader_found_is_a_miss_of_the_search(db, answered, monkeypatch):
    agents, *_ = answered
    row = db.query(ThemeQuestion).filter_by(topic_id=agents.id, answer="yes").first()
    labels = ThemeLabelService(db)
    await labels.suggest_all()
    missed = ThemeListService(db).create_theme("Missed", status=TopicStatus.ACTIVE)
    db.flush()
    labels.add_theme(row.content_id, missed.slug)
    labels.reject_remaining(row.content_id)

    real = tc.ThemeIndex.search

    async def search(self, *args):
        found = await real(self, *args)
        found.candidates[:] = [c for c in found.candidates if c.topic_id != missed.id]
        return found

    monkeypatch.setattr(tc.ThemeIndex, "search", search)
    router = Router()
    result = await tc.compare_models(["good"], router=router)
    assert (result["fitting_themes"], result["fitting_themes_found"]) == (2, 0.5)
    fit = [q for _, _, asked in router.asked for q in asked.values() if "substantial part" in q]
    assert fit and not any("Missed" in question for question in fit)
    assert "it found 50% of the 2 themes" in "\n".join(tc.report_lines(result))


def test_order():
    said = {"a": 0.9, "b": 0.5, "c": 0.7}
    assert tc._order_right(said, [["a", "b", "c"], ["c", "unknown"]]) == pytest.approx(2 / 3)
    assert tc._order_right(said, [["a"], []]) is None


def test_models_read_the_points_of_an_article(db_session):
    summary = SummaryFactory(
        content=ContentFactory(),
        points=[{"title": "Voice wins", "detail": "It is faster.", "who": "Ada", "themes": []}],
    )
    read = json.loads(tc.article_text("Ideas for 2027", summary))
    assert read["points"] == ["**Voice wins** (Ada) - It is faster."]

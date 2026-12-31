"""Candidate search and the reader's questions, on real PostgreSQL with stubbed embeddings."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest

from src.models.article_type import ContentType
from src.models.content import ContentSource
from src.models.summary import Summary
from src.models.theme_label import ThemeQuestion
from src.models.topic import TopicStatus
from src.services.theme_candidates import MAX_CANDIDATES, NEAREST, ThemeIndex
from src.services.theme_labels import ThemeLabelService
from src.services.theme_list import ThemeConflictError, ThemeListError, ThemeListService
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

AFTER, BEFORE = datetime(2026, 12, 10), datetime(2026, 12, 26)
SIZE = 40


@pytest.fixture(autouse=True)
def embeddings(db_session, monkeypatch):
    """A text containing "n12" points at 12; near numbers are similar."""
    db_session.autoflush = False  # as in production
    provider = MagicMock()

    async def embed(texts):
        rows = []
        for text in texts:
            digits = "".join(c for c in text.split(":")[0] if c.isdigit())
            centre = int(digits or 0) % SIZE
            rows.append([1 / (1 + abs(i - centre)) ** 2 for i in range(SIZE)])
        return rows

    provider.embed_batch = embed
    monkeypatch.setattr("src.services.embedding.get_embedding_provider", lambda: provider)


@pytest.fixture
def themes(db_session):
    service = ThemeListService(db_session)
    made = [
        service.create_theme(f"Theme n{i}", definition="d", status=TopicStatus.ACTIVE)
        for i in range(30)
    ]
    db_session.flush()
    return made


def article(names, text="About n0", day=12, source_type=ContentSource.PODCAST, **content):
    """An article that is single because of its source, unless told otherwise."""
    content = ContentFactory(
        published_date=datetime(2026, 12, day), source_type=source_type, **content
    )
    return SummaryFactory(content=content, key_themes=names, executive_summary=text)


@pytest.mark.asyncio
async def test_candidates_are_the_nearest_themes(db_session, themes):
    index = await ThemeIndex.build(db_session)
    found = await index.candidates(article(["Subject n20"], "About n3"))
    ids = [c.topic_id for c in found]
    assert len(ids) == 2 * NEAREST == len(set(ids))
    assert {themes[3].id, themes[20].id} == set(ids[:2])

    many = await index.candidates(article([f"Subject n{i}" for i in range(0, 30, 3)]))
    assert len(many) == MAX_CANDIDATES


@pytest.mark.asyncio
async def test_a_known_name_is_always_a_candidate(db_session, themes):
    ThemeListService(db_session).update_theme(themes[25], other_names=["Odd one n1"])
    index = await ThemeIndex.build(db_session)
    found = await index.candidates(article(["ODD-ONE n1", 7]))
    assert (found[0].topic_id, found[0].similarity) == (themes[25].id, 1.0)


@pytest.mark.asyncio
async def test_removed_and_proposed_themes(db_session, themes):
    ThemeListService(db_session).retire(themes[20])
    themes[21].status = TopicStatus.PROPOSED
    db_session.flush()
    summary = article(["Subject n20"])
    found = await (await ThemeIndex.build(db_session)).candidates(summary)
    approved = await (await ThemeIndex.build(db_session, include_proposed=False)).candidates(
        summary
    )
    assert themes[20].id not in {c.topic_id for c in found}
    assert themes[21].id in {c.topic_id for c in found}
    assert themes[21].id not in {c.topic_id for c in approved}


@pytest.mark.asyncio
async def test_no_themes_no_candidates(db_session):
    index = await ThemeIndex.build(db_session)
    assert await index.candidates(article(["Anything"])) == []


@pytest.mark.asyncio
async def test_questions_are_drawn_from_the_period(db_session, themes):
    for i in range(6):
        article([f"Subject n{i * 4 + k * 7}" for k in range(4)] + [f"Theme n{i}"], day=11 + i)
    outside = article(["Subject n1"], day=28)
    service = ThemeLabelService(db_session)
    count = await service.prepare(AFTER, BEFORE)

    rows = db_session.query(ThemeQuestion).all()
    pairs = [r for r in rows if r.stands_for]
    names = [r.name for r in rows if r.name]
    assert (len(pairs) + len(names), len(pairs)) == (count, 12)
    assert all(r.similarity is not None for r in rows if r.topic_id)
    assert outside.content_id not in {r.content_id for r in rows}
    # Names that are on the list already need no question
    assert names and not any(name.startswith("Theme") for name in names)

    # Nothing shown may hint at what the search or a model thinks
    read = service.read()
    assert read["total"] == count and read["answered"] == 0
    assert set(read["articles"][0]["questions"][0]) == {
        "id", "theme", "name", "drawn", "answer", "answer_theme",
    }  # fmt: skip
    for shown in read["articles"]:
        others = [q["theme"]["name"] for q in shown["questions"] if not q["drawn"]]
        assert others and others == sorted(others)

    assert await service.prepare(AFTER, BEFORE) == count  # Replaces the open ones
    assert db_session.query(ThemeQuestion).count() == len(rows)


@pytest.mark.asyncio
async def test_only_the_latest_summary_of_an_article_counts(db_session, themes):
    old = article(["Old n5"])
    SummaryFactory(content=old.content, key_themes=["New n9"], executive_summary="Newer")
    service = ThemeLabelService(db_session)
    await service.prepare(AFTER, BEFORE)
    read = service.read()
    assert [a["executive_summary"] for a in read["articles"]] == ["Newer"]
    assert db_session.query(Summary).count() == 2


@pytest.mark.asyncio
async def test_answers(db_session, themes):
    article(["Subject n5"])
    service = ThemeLabelService(db_session)
    await service.prepare(AFTER, BEFORE)
    pair = db_session.query(ThemeQuestion).filter(ThemeQuestion.topic_id.isnot(None)).first()
    name = db_session.query(ThemeQuestion).filter(ThemeQuestion.name.isnot(None)).one()

    service.answer(pair.id, "no")
    service.answer(pair.id, "yes")
    service.answer(name.id, "theme", themes[5].slug)
    assert service.read()["answered"] == 2
    for refused in [
        (pair.id, "none"),
        (name.id, "yes"),
        (name.id, "theme"),
        (pair.id, "yes", "theme-n5"),
    ]:
        with pytest.raises(ThemeListError):
            service.answer(*refused)
    with pytest.raises(ThemeConflictError):
        await service.prepare(AFTER, BEFORE)


@pytest.mark.asyncio
async def test_merging_a_theme(db_session, themes):
    article(["Subject n5"])
    service = ThemeLabelService(db_session)
    await service.prepare(AFTER, BEFORE)
    name = db_session.query(ThemeQuestion).filter(ThemeQuestion.name.isnot(None)).one()
    pair = db_session.query(ThemeQuestion).filter(ThemeQuestion.topic_id.isnot(None)).first()
    asked = next(t for t in themes if t.id == pair.topic_id)
    remaining = next(t for t in themes if t.id != pair.topic_id)
    service.answer(name.id, "theme", asked.slug)
    total = service.read()["total"]

    ThemeListService(db_session).merge(asked, remaining)
    db_session.expire_all()
    read = service.read()
    # The question was about the old definition; the answered name follows the merge.
    assert read["total"] == total - 1
    answers = [q["answer_theme"] for a in read["articles"] for q in a["questions"] if q["name"]]
    assert answers == [remaining.slug]


@pytest.mark.asyncio
async def test_an_approved_list_and_summaries_are_needed(db_session):
    service = ThemeLabelService(db_session)
    with pytest.raises(ThemeConflictError, match="Approve"):
        await service.prepare(AFTER, BEFORE)
    ThemeListService(db_session).create_theme("Theme n1", status=TopicStatus.ACTIVE)
    db_session.flush()
    with pytest.raises(ThemeListError, match="no summaries"):
        await service.prepare(AFTER, BEFORE)


@pytest.mark.asyncio
async def test_only_single_articles_get_questions(db_session, themes):
    letters = [article([f"Subject n{i}"], source_type=ContentSource.GMAIL) for i in range(3)]
    service = ThemeLabelService(db_session)
    with pytest.raises(ThemeConflictError, match="3 of 3 are open"):
        await service.prepare(AFTER, BEFORE)

    said = [(0.1, 0.9), (0.9, 0.1), (0.9, 0.9)]  # Single, aggregator, mixed
    db_session.add_all(
        ContentType(content_id=s.content_id, collects=c, own_article=o, model="m")
        for s, (c, o) in zip(letters, said, strict=True)
    )
    db_session.flush()
    await service.prepare(AFTER, BEFORE)
    assert {q.content_id for q in db_session.query(ThemeQuestion)} == {letters[0].content_id}

    db_session.query(ContentType).filter_by(content_id=letters[0].content_id).update(
        {"reader_type": "aggregator"}
    )
    db_session.expire_all()
    with pytest.raises(ThemeListError, match="no single articles"):
        await service.prepare(AFTER, BEFORE)


# --- All themes of an article ---


async def prepared(db_session, *names):
    """One article with its questions: the service, the article, and its themes."""
    content_id = article(list(names)).content_id
    service = ThemeLabelService(db_session)
    await service.prepare(AFTER, BEFORE)
    return service, content_id


def shown(service):
    (only,) = service.read()["articles"]
    return only


@pytest.mark.asyncio
async def test_all_suggested_themes_are_shown(db_session, themes):
    service, _ = await prepared(db_session, "Subject n20")
    found = await (await ThemeIndex.build(db_session)).candidates(db_session.query(Summary).one())
    about = [q for q in shown(service)["questions"] if q["theme"]]
    ids = {t.slug: t.id for t in themes}
    assert {ids[q["theme"]["slug"]] for q in about} == {c.topic_id for c in found}
    assert sum(q["drawn"] for q in about) == 1  # The first article skips the likely band


@pytest.mark.asyncio
async def test_a_set_from_before_gets_all_themes_and_keeps_its_answers(db_session, themes):
    service, _ = await prepared(db_session, "Subject n20")
    complete = shown(service)["questions"]
    db_session.query(ThemeQuestion).filter(
        ThemeQuestion.topic_id.isnot(None), ThemeQuestion.stands_for.is_(None)
    ).delete()
    drawn = next(q for q in shown(service)["questions"] if q["theme"])
    service.answer(drawn["id"], "yes")
    before = service.read()
    assert not before["all_suggested"]

    assert await service.suggest_all() == len(complete) - len(before["articles"][0]["questions"])
    after = service.read()
    assert after["all_suggested"]
    assert (after["total"], after["answered"]) == (before["total"], 1)
    assert after["articles"][0]["fitting"] == [drawn["id"]]
    assert len(after["articles"][0]["questions"]) == len(complete)
    assert await service.suggest_all() == 0


@pytest.mark.asyncio
async def test_without_questions_there_is_nothing_to_suggest(db_session, themes, monkeypatch):
    unavailable = MagicMock(side_effect=ModuleNotFoundError)
    monkeypatch.setattr("src.services.embedding.get_embedding_provider", unavailable)
    assert await ThemeLabelService(db_session).suggest_all() == 0


@pytest.mark.asyncio
async def test_fitting_themes_can_be_ordered(db_session, themes):
    service, content_id = await prepared(db_session, "Subject n20")
    a, b, c, *_ = [q["id"] for q in shown(service)["questions"] if q["theme"]]
    for question_id in (b, a, c):
        service.answer(question_id, "yes")
    assert shown(service)["fitting"] == [b, a, c]  # As answered

    service.order(content_id, [c, b, a])
    service.answer(b, "yes")  # Said again: keeps its place
    assert shown(service)["fitting"] == [c, b, a]
    with pytest.raises(ThemeConflictError, match="changed"):
        service.order(content_id, [c, b])

    service.answer(c, "no")
    service.answer(c, "yes")
    assert shown(service)["fitting"] == [b, a, c]


@pytest.mark.asyncio
async def test_a_theme_that_was_not_suggested_can_be_added(db_session, themes):
    service, content_id = await prepared(db_session, "Subject n20")
    suggested = {q["theme"]["slug"] for q in shown(service)["questions"] if q["theme"]}
    assert "theme-n10" not in suggested
    service.add_theme(content_id, "theme-n10")
    service.add_theme(content_id, sorted(suggested)[0])
    questions = {q["id"]: q for q in shown(service)["questions"]}
    fitting = [questions[i]["theme"]["slug"] for i in shown(service)["fitting"]]
    assert fitting == ["theme-n10", sorted(suggested)[0]]
    with pytest.raises(ThemeListError, match="no questions"):
        service.add_theme(999_999, "theme-n10")


@pytest.mark.asyncio
async def test_rejecting_the_remaining_themes(db_session, themes):
    service, content_id = await prepared(db_session, "Subject n20")
    yes, unsure, *_ = [q["id"] for q in shown(service)["questions"] if q["theme"]]
    service.answer(yes, "yes")
    service.answer(unsure, "unsure")
    service.reject_remaining(content_id)
    for question in shown(service)["questions"]:
        expected = {yes: "yes", unsure: "unsure"}.get(question["id"], "no")
        assert question["answer"] == (expected if question["theme"] else None)

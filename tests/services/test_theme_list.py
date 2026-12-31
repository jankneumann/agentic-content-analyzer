"""The managed theme list, on real PostgreSQL."""

import pytest

from src.models.theme import ThemeAnalysis
from src.models.theme_match import ThemeJudgment, ThemeMatchRun
from src.models.topic import Topic, TopicAlias, TopicNote, TopicStatus, theme_name_key
from src.services.theme_list import (
    ThemeConflictError,
    ThemeListError,
    ThemeListService,
    ThemeNotFoundError,
    resolve_topic,
)
from tests.factories.content import ContentFactory


@pytest.fixture
def themes(db_session):
    db_session.autoflush = False  # as in production
    return ThemeListService(db_session)


@pytest.fixture
def group(themes):
    return themes.create_group("Agents", themes.create_group("AI engineering").id)


def old_topic(db, name, **values):
    topic = Topic(slug=theme_name_key(name).replace(" ", "-"), name=name, category="ml_ai")
    topic.status = TopicStatus.ACTIVE
    for key, value in values.items():
        setattr(topic, key, value)
    db.add(topic)
    db.flush()
    return topic


@pytest.mark.parametrize(
    ("left", "right", "same"),
    [
        ("AI Agents", " ai-agents ", True),
        ("RAG_Systems", "rag systems", True),
        ("C++", "C", False),
        ("C#", "C", False),
        ("Übersicht", "übersicht", True),
        ("!!!", "", True),
    ],
)
def test_name_key(left, right, same):
    assert (theme_name_key(left) == theme_name_key(right)) is same


class TestNames:
    def test_rename_keeps_address_and_old_name(self, themes):
        theme = themes.create_theme("LLM Agents")
        themes.rename(theme, "AI Agents")
        assert theme.slug == "llm-agents"
        assert themes.owner_of("llm agents").id == theme.id
        assert themes.owner_of("ai-agents").id == theme.id
        assert themes.theme_dict(theme)["other_names"] == ["LLM Agents"]

    def test_taken_name_is_refused_and_nothing_changes(self, themes):
        themes.create_theme("AI Agents")
        other = themes.create_theme("Evaluation")
        with pytest.raises(ThemeConflictError, match="AI Agents"):
            themes.rename(other, "ai agents")
        assert other.name == "Evaluation"

    def test_name_without_letters_is_refused(self, themes):
        with pytest.raises(ThemeListError):
            themes.create_theme("!!!")

    def test_other_names_are_replaced_but_own_name_stays(self, themes):
        theme = themes.create_theme("AI Agents", other_names=["Agentic AI", "LLM agents"])
        themes.update_theme(theme, other_names=["Agentic AI", "Agent systems"])
        assert themes.theme_dict(theme)["other_names"] == ["Agentic AI", "Agent systems"]
        assert themes.owner_of("LLM agents") is None
        assert themes.owner_of("AI Agents").id == theme.id

    def test_retired_name_is_free_and_restoring_needs_it(self, themes):
        theme = themes.create_theme("AI Agents")
        themes.retire(theme)
        themes.create_theme("AI Agents")
        with pytest.raises(ThemeConflictError):
            themes.restore(theme, TopicStatus.ACTIVE)
        assert theme.status == TopicStatus.ARCHIVED

    def test_restored_theme_is_on_the_list_again(self, themes):
        theme = themes.create_theme("AI Agents")
        themes.retire(theme)
        themes.restore(theme, TopicStatus.ACTIVE)
        assert theme.on_theme_list
        assert themes.owner_of("AI Agents").id == theme.id


class TestMerge:
    def test_everything_moves_and_old_address_leads_to_the_new(self, themes, db_session, group):
        source = themes.create_theme("LLM Agents", group_id=group.id, definition="d")
        target = themes.create_theme("AI Agents")
        source.source_content_ids, target.source_content_ids = [1, 2], [2, 3]
        db_session.add(TopicNote(topic_id=source.id, content="keep me"))
        earlier = themes.create_theme("Bots")
        themes.merge(earlier, source)
        themes.merge(source, target)
        db_session.expire_all()

        assert target.source_content_ids == [1, 2, 3]
        assert [n.content for n in target.notes] == ["keep me"]
        assert (target.definition, target.group_id) == ("d", group.id)
        assert {themes.owner_of(n).id for n in ("LLM Agents", "Bots")} == {target.id}
        assert resolve_topic(db_session, "bots").id == target.id
        assert resolve_topic(db_session, "llm-agents").id == target.id

    def test_judgments_move_and_the_higher_probability_stays(self, themes, db_session):
        source, target = themes.create_theme("LLM Agents"), themes.create_theme("AI Agents")
        judged = [
            {source: (0.9, "rejected"), target: (0.2, "accepted")},
            {source: (0.4, "rejected")},
            {source: (None, "rejected"), target: (0.6, None)},
        ]
        contents = [ContentFactory() for _ in judged]
        for content, themes_of_it in zip(contents, judged, strict=True):
            db_session.add(ThemeMatchRun(content_id=content.id, model="m"))
            db_session.flush()
            for theme, (probability, decision) in themes_of_it.items():
                row = {"content_id": content.id, "topic_id": theme.id, "decision": decision}
                db_session.add(ThemeJudgment(**row, probability=probability))
        themes.merge(source, target)
        db_session.expire_all()
        rows = db_session.query(ThemeJudgment).order_by(ThemeJudgment.content_id)
        assert [(r.topic_id, r.probability, r.decision) for r in rows] == [
            (target.id, 0.9, "accepted"),
            (target.id, 0.4, "rejected"),
            (target.id, 0.6, "rejected"),
        ]

    def test_article_and_references_follow(self, themes, db_session):
        source = old_topic(db_session, "Bots", article_md="text", summary="s")
        target = themes.create_theme("AI Agents")
        other = old_topic(db_session, "Databases", related_topic_ids=[source.id, target.id])
        themes.merge(source, target)
        db_session.expire_all()
        assert (target.article_md, target.summary) == ("text", "s")
        assert other.related_topic_ids == [target.id]

    def test_merges_at_the_same_time_keep_all_evidence(self, test_engine):
        from sqlalchemy.orm import Session

        def session():
            return Session(test_engine, autoflush=False)

        with session() as setup:
            for name, ids in (("Race T", []), ("Race A", [1]), ("Race B", [2])):
                ThemeListService(setup).create_theme(name).source_content_ids = ids
            setup.commit()
        try:
            with session() as one, session() as two:
                first, second = ThemeListService(one), ThemeListService(two)
                late = (second.get_theme("race-b"), second.get_theme("race-t"))
                two.commit()  # ends the transaction; reload gives what was read before
                _ = [t.source_content_ids for t in late]
                first.merge(first.get_theme("race-a"), first.get_theme("race-t"))
                one.commit()
                second.merge(*late)
                two.commit()
                assert late[1].source_content_ids == [1, 2]
        finally:
            with session() as cleanup:
                cleanup.query(Topic).filter(Topic.slug.like("race-%")).delete()
                cleanup.commit()

    def test_not_into_itself(self, themes):
        theme = themes.create_theme("AI Agents")
        with pytest.raises(ThemeListError):
            themes.merge(theme, theme)

    def test_active_theme_does_not_disappear_in_a_proposed_one(self, themes):
        active = themes.create_theme("AI Agents")
        proposed = themes.create_theme("Bots", status=TopicStatus.PROPOSED)
        with pytest.raises(ThemeConflictError):
            themes.merge(active, proposed)


class TestLevels:
    def test_theme_needs_a_group_not_an_area(self, themes, group):
        with pytest.raises(ThemeListError, match="area"):
            themes.create_theme("AI Agents", group_id=group.area_id)

    def test_group_needs_an_area_not_a_group(self, themes, group):
        with pytest.raises(ThemeListError):
            themes.create_group("Nested", group.id)
        with pytest.raises(ThemeListError):
            themes.update_group(group.id, area_id=group.id)

    def test_area_can_not_move_into_an_area(self, themes, group):
        other = themes.create_group("Security")
        with pytest.raises(ThemeListError):
            themes.update_group(group.area_id, area_id=other.id)

    def test_only_empty_groups_can_be_deleted(self, themes, group):
        theme = themes.create_theme("AI Agents", group_id=group.id)
        area_id = group.area_id
        with pytest.raises(ThemeConflictError):
            themes.delete_group(group.id)
        with pytest.raises(ThemeConflictError):
            themes.delete_group(area_id)
        themes.update_theme(theme, group_id=None)
        themes.delete_group(group.id)
        themes.delete_group(area_id)
        assert [t["name"] for t in themes.read()["ungrouped"]] == ["AI Agents"]

    def test_unknown_group(self, themes):
        with pytest.raises(ThemeNotFoundError):
            themes.create_theme("AI Agents", group_id=999999)

    def test_moving_a_group_takes_its_themes_along(self, themes, group):
        themes.create_theme("AI Agents", group_id=group.id)
        other = themes.create_group("Software")
        themes.update_group(group.id, area_id=other.id)
        areas = {a["name"]: a["groups"] for a in themes.read()["areas"]}
        assert areas["AI engineering"] == []
        assert areas["Software"][0]["themes"][0]["name"] == "AI Agents"


class TestApproval:
    def test_existing_topic_takes_over_the_place(self, themes, db_session, group):
        existing = old_topic(db_session, "AI Agents", article_md="text")
        proposed = themes.create_theme(
            "AI agents",
            group_id=group.id,
            other_names=["Agentic AI"],
            status=TopicStatus.PROPOSED,
        )
        other = themes.create_theme("Evaluation", status=TopicStatus.PROPOSED)
        assert not themes.has_approved_themes()
        themes.approve()
        assert existing.group_id == group.id
        assert existing.on_theme_list
        assert proposed.status == TopicStatus.MERGED
        assert other.status == TopicStatus.ACTIVE
        assert themes.owner_of("Agentic AI").id == existing.id
        assert themes.has_approved_themes()

    def test_earlier_name_of_an_existing_topic_counts(self, themes, db_session):
        existing = old_topic(db_session, "AI Agents")
        themes.claim_name(existing, "AI Agents")
        themes.rename(existing, "Bots")
        themes.create_theme("AI Agents", status=TopicStatus.PROPOSED, skip_taken_names=True)
        themes.approve()
        active = db_session.query(Topic).filter_by(status=TopicStatus.ACTIVE).all()
        assert [t.id for t in active] == [existing.id]

    def test_discard_leaves_other_topics(self, themes, db_session, group):
        existing = old_topic(db_session, "Databases")
        a = themes.create_theme("A theme", group_id=group.id, status=TopicStatus.PROPOSED)
        b = themes.create_theme("B theme", group_id=group.id, status=TopicStatus.PROPOSED)
        themes.merge(a, b)
        themes.discard_proposal()
        db_session.expire_all()
        assert [t.id for t in db_session.query(Topic).all()] == [existing.id]
        assert themes.is_empty()
        assert db_session.query(TopicAlias).count() == 0

    def test_approved_list_is_never_discarded(self, themes):
        themes.create_theme("AI Agents")
        with pytest.raises(ThemeConflictError):
            themes.discard_proposal()

    def test_theme_added_to_a_waiting_list_waits_too(self, themes):
        assert themes.status_for_new_theme() == TopicStatus.ACTIVE
        themes.create_theme("AI Agents", status=TopicStatus.PROPOSED)
        assert themes.status_for_new_theme() == TopicStatus.PROPOSED
        themes.approve()
        assert themes.status_for_new_theme() == TopicStatus.ACTIVE


class TestExistingCode:
    """Compiling and clean-up respect the list."""

    @pytest.fixture
    def kb(self, db_session):
        from unittest.mock import AsyncMock, MagicMock

        from src.services.knowledge_base import KnowledgeBaseService

        router = MagicMock()
        router.generate = AsyncMock(
            return_value=MagicMock(text="article", input_tokens=1, output_tokens=1)
        )
        kb = KnowledgeBaseService(db_session, llm_router=router)
        kb._generate_embedding = AsyncMock(return_value=None)
        return kb

    def analysis(self, db, name):
        from datetime import datetime

        db.add(
            ThemeAnalysis(
                start_date=datetime(2026, 4, 1),
                end_date=datetime(2026, 4, 2),
                content_count=1,
                themes=[{"name": name, "category": "ml_ai", "content_ids": [7]}],
            )
        )
        db.flush()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("how", ["rename", "merge"])
    async def test_old_name_finds_the_theme(self, kb, themes, db_session, how):
        theme = themes.create_theme("AI Agents")
        if how == "rename":
            themes.rename(theme, "Agents")
        else:
            themes.merge(theme, theme := themes.create_theme("Agents"))
        self.analysis(db_session, "AI Agents")
        await kb.compile()
        assert theme.source_content_ids == [7]
        visible = db_session.query(Topic).filter(Topic.status == TopicStatus.ACTIVE).all()
        assert [t.id for t in visible] == [theme.id]

    @pytest.mark.asyncio
    async def test_proposed_theme_is_not_used(self, kb, themes, db_session):
        proposed = themes.create_theme("AI Agents", status=TopicStatus.PROPOSED)
        self.analysis(db_session, "AI Agents")
        await kb.compile()
        assert proposed.status == TopicStatus.PROPOSED
        assert proposed.article_md is None
        assert db_session.query(Topic).filter_by(name="AI Agents").count() == 2

    @pytest.mark.asyncio
    async def test_nothing_is_written_about_an_empty_theme(self, kb, themes, db_session):
        themes.create_theme("AI Agents")
        old_topic(db_session, "Databases")
        themes.create_theme("Evidence").source_content_ids = [1]
        db_session.flush()
        summary = await kb.compile_full()
        assert {t.slug for t in summary.per_topic} == {"databases", "evidence"}

    def test_health_leaves_listed_themes_alone(self, themes, db_session):
        from datetime import datetime

        from src.services.kb_health import KBHealthService

        long_ago = datetime(2020, 1, 1)
        listed = themes.create_theme("AI Agents")
        listed.article_md, listed.last_evidence_at = "text", long_ago
        other = old_topic(db_session, "Databases", article_md="text", last_evidence_at=long_ago)
        db_session.flush()
        KBHealthService(db_session).lint_fix()
        assert listed.status == TopicStatus.ACTIVE
        assert other.status == TopicStatus.STALE

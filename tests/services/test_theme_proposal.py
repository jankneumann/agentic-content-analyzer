"""Proposing the starting theme list, on real PostgreSQL with a stubbed model."""

import json
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.models.topic import Topic, TopicStatus
from src.services import theme_proposal
from src.services.theme_list import ThemeListService
from src.services.theme_proposal import ThemeProposalError, propose_theme_list
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

AFTER, BEFORE = datetime(2026, 12, 10), datetime(2026, 12, 26)
VECTORS = {"AI Agents": [1, 0, 0], "Agentic AI": [0.99, 0.05, 0], "RAG": [0, 1, 0]}


def reply(*themes, area="AI engineering", group="Agents"):
    items = [{"name": n, "definition": f"About {n}", "clusters": c} for n, c in themes]
    return json.dumps({"areas": [{"name": area, "groups": [{"name": group, "themes": items}]}]})


@pytest.fixture
def propose(db_session, monkeypatch):
    db_session.autoflush = False  # as in production

    @contextmanager
    def get_db():
        yield db_session

    provider = MagicMock()

    async def embed(names):
        return [VECTORS.get(n, [0, 0, 1]) for n in names]

    provider.embed_batch = embed
    monkeypatch.setattr(theme_proposal, "get_db", get_db)
    monkeypatch.setattr("src.services.embedding.get_embedding_provider", lambda: provider)

    async def run(*texts, **options):
        router = MagicMock()
        router.generate = AsyncMock(side_effect=[MagicMock(text=t) for t in texts])
        run.router = router
        return await propose_theme_list(AFTER, BEFORE, router=router, **options)

    return run


@pytest.fixture
def summaries():
    for day, publication, names in [
        (11, "A", ["AI Agents", "ai agents", "RAG"]),
        (12, "B", ["Agentic AI", 5, "!!"]),
        (13, "B", ["AI Agents"]),
        (28, "C", ["Too late"]),
    ]:
        content = ContentFactory(publication=publication, published_date=datetime(2026, 12, day))
        SummaryFactory(content=content, key_themes=names)


@pytest.mark.asyncio
async def test_list_is_proposed_from_summaries(propose, summaries, db_session):
    result = await propose(reply(("Agents", [1]), ("Retrieval", [2, 99])))
    prompt = propose.router.generate.call_args.kwargs["user_prompt"]
    assert "1 | AI Agents; ai agents; Agentic AI | 3 | 2" in prompt
    assert "Too late" not in prompt
    assert (result["themes"], result["groups"], result["areas"]) == (2, 1, 1)
    assert result["clusters_left_out"] == 0

    read = ThemeListService(db_session).read()
    agents = read["areas"][0]["groups"][0]["themes"][0]
    assert agents["other_names"] == ["AI Agents", "Agentic AI"]
    assert (agents["status"], agents["mention_count"]) == ("proposed", 3)


@pytest.mark.asyncio
async def test_double_names_and_clusters_are_used_once(propose, summaries, db_session):
    result = await propose(reply(("Agents", [1]), ("agents", [2]), ("Retrieval", [1, 2])))
    assert result["themes"] == 2
    owner = ThemeListService(db_session).owner_of("AI Agents")
    assert owner.name == "Agents"


@pytest.mark.asyncio
async def test_own_name_beats_other_name(propose, summaries, db_session):
    await propose(reply(("Agents", [1]), ("Agentic AI", [])))
    assert ThemeListService(db_session).owner_of("Agentic AI").name == "Agentic AI"


@pytest.mark.asyncio
async def test_failed_reply_is_repeated_with_the_reason(propose, summaries):
    result = await propose("Sorry", reply(("Agents", [1])))
    assert result["themes"] == 1
    second = propose.router.generate.call_args.kwargs["user_prompt"]
    assert "no JSON object" in second


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["{", '{"areas": []}', reply(), '{"areas": 3}'])
async def test_unusable_replies_store_nothing(propose, summaries, db_session, bad):
    with pytest.raises(ThemeProposalError):
        await propose(bad, bad)
    assert db_session.query(Topic).count() == 0


@pytest.mark.asyncio
async def test_existing_list_is_kept_unless_replaced(propose, summaries, db_session):
    await propose(reply(("Agents", [1])))
    with pytest.raises(ThemeProposalError, match="--replace"):
        await propose(reply(("Other", [1])))
    await propose(reply(("Other", [1])), replace=True)
    assert [t.name for t in db_session.query(Topic).all()] == ["Other"]


@pytest.mark.asyncio
async def test_approved_list_is_never_replaced(propose, summaries, db_session):
    await propose(reply(("Agents", [1])))
    ThemeListService(db_session).approve()
    with pytest.raises(ThemeProposalError, match="approved"):
        await propose(reply(("Other", [1])), replace=True)
    assert db_session.query(Topic).one().status == TopicStatus.ACTIVE


@pytest.mark.asyncio
async def test_no_summaries(propose):
    with pytest.raises(ThemeProposalError, match="No summaries"):
        await propose()

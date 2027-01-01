"""Pairs of articles, judged by the reader to compare models that find links."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response
from pydantic import BaseModel, Field

from src.api.dependencies import verify_admin_key
from src.api.kb_routes import theme_list_errors
from src.models.article_link import LinkKind
from src.models.summary import SummaryPoint, SummaryStructure
from src.services.link_questions import LinkQuestionService
from src.storage.database import get_db

router = APIRouter(
    prefix="/api/v1/kb/link-questions",
    tags=["link-questions"],
    dependencies=[Depends(verify_admin_key)],
)


class LinkedArticle(BaseModel):
    content_id: int
    title: str
    publication: str | None
    published_on: date
    executive_summary: str
    structure: SummaryStructure | None
    points: list[SummaryPoint]


class LinkPair(BaseModel):
    id: int
    older: LinkedArticle
    newer: LinkedArticle
    links: list[LinkKind] | None  # Empty for no link, nothing if the reader isn't sure
    answered: bool


class LinkPairs(BaseModel):
    pairs: list[LinkPair]
    total: int
    answered: int


class LinkPrepareIn(BaseModel):
    days: int = Field(default=30, ge=1, le=90)  # Up to today


class LinkPrepareOut(BaseModel):
    pairs: int


class LinkAnswerIn(BaseModel):
    links: list[LinkKind] | None  # Nothing if the reader isn't sure


@router.get("", response_model=LinkPairs)
def read_pairs() -> LinkPairs:
    with get_db() as db:
        return LinkPairs.model_validate(LinkQuestionService(db).read())


@router.post("/prepare", response_model=LinkPrepareOut)
async def prepare_pairs(body: LinkPrepareIn) -> LinkPrepareOut:
    """Draw new pairs from recent articles. Refused once any is answered."""
    now = datetime.now(UTC).replace(tzinfo=None)
    with get_db() as db, theme_list_errors():
        count = await LinkQuestionService(db).prepare(now - timedelta(days=body.days), now)
        db.commit()
        return LinkPrepareOut(pairs=count)


@router.put("/{question_id}", status_code=204)
def answer_pair(
    question_id: Annotated[int, Path(ge=1, le=2_147_483_647)], body: LinkAnswerIn
) -> Response:
    with get_db() as db, theme_list_errors():
        LinkQuestionService(db).answer(question_id, body.links)
        db.commit()
    return Response(status_code=204)

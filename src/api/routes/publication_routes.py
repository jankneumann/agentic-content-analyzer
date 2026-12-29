"""Publications: which ones belong to the reader's themes, and which are left out."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from src.api.dependencies import verify_admin_key
from src.api.kb_routes import theme_list_errors
from src.api.routes.article_type_routes import RecognizeIn, RecognizeOut, _period
from src.models.relevance import PublicationRule, RejectReason
from src.services.relevance import RelevanceService, check_period
from src.storage.database import get_db

router = APIRouter(
    prefix="/api/v1/kb/publications",
    tags=["publications"],
    dependencies=[Depends(verify_admin_key)],
)


class ExampleArticle(BaseModel):
    content_id: int
    title: str
    english: bool | None  # None: not checked yet
    relevance: float | None
    area: str | None  # The area it belongs to, if any


class PublicationOut(BaseModel):
    publication: str
    rule: PublicationRule | None  # The reader's decision
    reason: RejectReason | None
    suggestion: PublicationRule | None
    articles: int
    judged: int
    relevant: int  # Of the judged ones
    not_english: int
    examples: list[ExampleArticle]


class PublicationsOut(BaseModel):
    open: int  # Articles the model hasn't judged yet
    has_themes: bool  # Without approved themes there is nothing to compare with
    publications: list[PublicationOut]


class RuleIn(BaseModel):
    publication: str = Field(min_length=1, max_length=500, pattern=r"^[^\x00]+$")
    rule: PublicationRule | None  # None takes the decision back
    reason: RejectReason | None = None  # Only for "reject"


@router.get("", response_model=PublicationsOut)
def read_publications(days: Annotated[int, Query(ge=1, le=90)] = 21) -> PublicationsOut:
    with get_db() as db:
        return PublicationsOut.model_validate(RelevanceService(db).read(*_period(days)))


@router.post("/check", response_model=RecognizeOut)
async def check(body: RecognizeIn) -> RecognizeOut:
    """Judge the next articles. Repeat, without ``again``, while some are open."""
    return RecognizeOut.model_validate(
        await check_period(*_period(body.days), again=body.again), from_attributes=True
    )


@router.put("/rule", status_code=204)
def set_rule(body: RuleIn) -> Response:
    with get_db() as db, theme_list_errors():
        RelevanceService(db).set_rule(body.publication, body.rule, body.reason)
        db.commit()
    return Response(status_code=204)

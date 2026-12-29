"""Publications: which ones belong to the reader's themes, and which are left out."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from src.api.dependencies import verify_admin_key
from src.api.kb_routes import theme_list_errors
from src.api.routes.article_type_routes import RecognizeIn, RecognizeOut, _period
from src.models.article_type import ArticleType
from src.models.relevance import PublicationRule, RejectReason
from src.services.mail_labels import LABEL_DAYS, MailLabels, change_label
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
    labels: list[str]  # Mail labels its articles came with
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


class MailLabelOut(BaseModel):
    label: str  # As Gmail searches it
    name: str
    enabled: bool  # Whether its emails are imported
    areas: list[str]
    only_fitting: bool
    article_type: ArticleType | None


class MailLabelIn(BaseModel):
    enabled: bool
    areas: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(max_length=50)
    only_fitting: bool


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


@router.get("/mail-labels", response_model=list[MailLabelOut])
def read_mail_labels() -> list[MailLabelOut]:
    """The Gmail labels that can be imported, and what each says about its emails."""
    return [
        MailLabelOut(
            label=label,
            name=source.name or label,
            enabled=source.enabled,
            areas=source.areas,
            only_fitting=source.only_fitting,
            article_type=ArticleType(source.article_type) if source.article_type else None,
        )
        for label, source in MailLabels.load().sources.items()
    ]


@router.put("/mail-labels/{label}", status_code=204)
def set_mail_label(label: str, body: MailLabelIn) -> Response:
    with get_db() as db, theme_list_errors():
        change_label(
            db, label, enabled=body.enabled, areas=body.areas, only_fitting=body.only_fitting
        )
        db.commit()
        # The rule counts for stored articles too
        relevance = RelevanceService(db)
        relevance.apply(relevance.period(*_period(LABEL_DAYS)))
        db.commit()
    return Response(status_code=204)

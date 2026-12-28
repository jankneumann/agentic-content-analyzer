"""Article types: one subject, or a collection of separate items."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel, Field

from src.api.dependencies import verify_admin_key
from src.api.kb_routes import theme_list_errors
from src.models.article_type import ArticleType
from src.services.article_types import ArticleTypeService, recognize_types
from src.storage.database import get_db

router = APIRouter(
    prefix="/api/v1/kb/article-types",
    tags=["article-types"],
    dependencies=[Depends(verify_admin_key)],
)


class TypedArticle(BaseModel):
    content_id: int
    title: str
    publication: str | None
    executive_summary: str
    model_type: ArticleType
    reader_type: ArticleType | None


class PublicationOut(BaseModel):
    publication: str
    always: ArticleType | None  # Set by the reader for all issues
    articles: int
    types: dict[ArticleType, int]
    checked: int
    wrong: int  # Of the checked ones, where the model was wrong


class Errors(BaseModel):
    checked: int
    wrong: int


class ArticleTypesOut(BaseModel):
    articles: int
    open: int  # The model hasn't answered yet
    model_types: dict[ArticleType, int]
    # Unclear articles are checked more often than they occur, so they count apart
    sure: Errors
    unsure: Errors
    to_check: list[TypedArticle]
    publications: list[PublicationOut]


class RecognizeIn(BaseModel):
    days: int = Field(default=21, ge=1, le=90)  # Up to today
    again: bool = False  # Also articles that were recognized before


class RecognizeOut(BaseModel):
    recognized: int
    failed: int
    open: int
    error: str | None


class TypeIn(BaseModel):
    type: ArticleType | None  # None takes the reader's decision back


class PublicationIn(TypeIn):
    publication: str = Field(min_length=1, max_length=500, pattern=r"^[^\x00]+$")


def _period(days: int) -> tuple[datetime, datetime]:
    now = datetime.now(UTC).replace(tzinfo=None)
    return now - timedelta(days=days), now


@router.get("", response_model=ArticleTypesOut)
def read_types(days: Annotated[int, Query(ge=1, le=90)] = 21) -> ArticleTypesOut:
    with get_db() as db:
        return ArticleTypesOut.model_validate(ArticleTypeService(db).read(*_period(days)))


@router.post("/recognize", response_model=RecognizeOut)
async def recognize(body: RecognizeIn) -> RecognizeOut:
    """Recognize the next articles. Repeat, without ``again``, while some are open."""
    return RecognizeOut.model_validate(
        await recognize_types(*_period(body.days), again=body.again), from_attributes=True
    )


@router.put("/publication", status_code=204)
def set_publication(body: PublicationIn) -> Response:
    with get_db() as db, theme_list_errors():
        ArticleTypeService(db).set_publication(body.publication, body.type)
        db.commit()
    return Response(status_code=204)


@router.put("/{content_id}", status_code=204)
def set_type(content_id: Annotated[int, Path(ge=1, le=2_147_483_647)], body: TypeIn) -> Response:
    with get_db() as db, theme_list_errors():
        ArticleTypeService(db).set_type(content_id, body.type)
        db.commit()
    return Response(status_code=204)

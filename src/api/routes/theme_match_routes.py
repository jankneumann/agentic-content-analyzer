"""Which themes articles have, and the reader's decisions about them."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from src.api.dependencies import verify_admin_key
from src.api.kb_routes import theme_list_errors
from src.api.routes.article_type_routes import _period
from src.api.routes.theme_label_routes import Id, Slug
from src.services.theme_matching import MatchState, article_themes, decide, overview
from src.storage.database import get_db

router = APIRouter(
    prefix="/api/v1/kb/theme-matches",
    tags=["theme-matches"],
    dependencies=[Depends(verify_admin_key)],
)


class MatchedTheme(BaseModel):
    slug: str
    name: str
    probability: float | None  # None: no model judged it
    state: MatchState


class ArticleThemes(BaseModel):
    state: Literal["matched", "open", "hidden"]  # Hidden: has open theme questions
    themes: list[MatchedTheme]  # The most probable first


class MatchedArticle(ArticleThemes):
    content_id: int
    title: str
    publication: str | None
    summary: str
    mentioned_by: list[str]  # Publications whose roundups mention it


class Website(BaseModel):
    website: str
    read: int
    not_read: int
    left_out: int


class MatchesOut(BaseModel):
    articles: list[MatchedArticle]
    websites: list[Website]  # What became of the originals behind roundup news
    compared: bool  # Before the model comparison, the reader decides on every theme


class DecisionIn(BaseModel):
    themes: list[Slug] = Field(min_length=1, max_length=100)
    decision: Literal["accepted", "rejected"]


@router.get("", response_model=MatchesOut)
def read_matches(days: Annotated[int, Query(ge=1, le=30)] = 3) -> MatchesOut:
    """The single articles summarized in the last days."""
    with get_db() as db:
        return MatchesOut.model_validate(overview(db, *_period(days)))


@router.get("/{content_id}", response_model=ArticleThemes | None)
def read_article(content_id: Id) -> ArticleThemes | None:
    """The themes of one article. Null if it has no summary or isn't a single article."""
    with get_db() as db:
        found = article_themes(db, content_id)
        return ArticleThemes.model_validate(found) if found else None


@router.put("/{content_id}", status_code=204)
def decide_on_themes(content_id: Id, body: DecisionIn) -> Response:
    """Say whether themes fit an article. Themes that weren't suggested can be added."""
    with get_db() as db, theme_list_errors():
        decide(db, content_id, body.themes, MatchState(body.decision))
        db.commit()
    return Response(status_code=204)

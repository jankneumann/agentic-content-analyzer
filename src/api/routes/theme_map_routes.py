"""The map of the reader's themes."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from src.api.dependencies import verify_admin_key
from src.services.theme_map import theme_map
from src.storage.database import get_db

router = APIRouter(
    prefix="/api/v1/kb/theme-map", tags=["theme-map"], dependencies=[Depends(verify_admin_key)]
)


class MapTheme(BaseModel):
    slug: str
    name: str
    area: str | None


class MapArticle(BaseModel):
    content_id: int
    title: str
    publication: str | None
    published_on: date
    mentioned_by: list[str]  # Publications whose roundups mention it
    themes: list[str]  # Slugs of those the reader accepted or the model attached
    suggested: list[str]  # Slugs of likely ones that the reader hasn't decided on


class ThemeMapOut(BaseModel):
    start: date  # A Monday
    weeks: int
    themes: list[MapTheme]  # The approved list, in its order
    articles: list[MapArticle]  # Only those with a theme
    single_articles: int  # All of the period, with or without a theme
    not_matched: int
    hidden: int  # They have open theme questions
    compared: bool  # Before the model comparison, the model only suggests themes


@router.get("", response_model=ThemeMapOut)
def read_map(weeks: Annotated[int, Query(ge=1, le=52)] = 12) -> ThemeMapOut:
    """The themes of the single articles published in the last weeks."""
    with get_db() as db:
        return ThemeMapOut.model_validate(theme_map(db, weeks))

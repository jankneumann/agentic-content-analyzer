"""Questions about themes, answered by the reader to compare matching models."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Response
from pydantic import BaseModel, Field

from src.api.dependencies import verify_admin_key
from src.api.kb_routes import theme_list_errors
from src.models.summary import SummaryPoint, SummaryStructure
from src.services.theme_labels import ThemeLabelService
from src.storage.database import get_db

router = APIRouter(
    prefix="/api/v1/kb/theme-questions",
    tags=["theme-questions"],
    dependencies=[Depends(verify_admin_key)],
)

Id = Annotated[int, Path(ge=1, le=2_147_483_647)]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=255)]


class QuestionTheme(BaseModel):
    slug: str
    name: str
    definition: str | None


class QuestionOut(BaseModel):
    """About a theme (does it fit?) or a name (which theme does it mean?)."""

    id: int
    theme: QuestionTheme | None
    name: str | None
    drawn: bool  # The comparison needs an answer; the others are up to the reader
    answer: str | None
    answer_theme: str | None  # Address of the chosen theme


class QuestionArticle(BaseModel):
    content_id: int
    title: str
    publication: str | None
    executive_summary: str
    structure: SummaryStructure | None  # Empty for summaries from before points existed
    points: list[SummaryPoint]
    insights: list[str]
    questions: list[QuestionOut]
    fitting: list[int]  # Questions answered with yes, the most important theme first


class QuestionsOut(BaseModel):
    articles: list[QuestionArticle]
    total: int  # Drawn questions only, like the next
    answered: int
    all_suggested: bool  # Whether the themes that weren't drawn are included


class PrepareIn(BaseModel):
    days: int = Field(default=14, ge=1, le=90)  # Up to today


class PrepareOut(BaseModel):
    questions: int


class AnswerIn(BaseModel):
    answer: Literal["yes", "no", "theme", "none", "unsure"]
    theme: Slug | None = None


class ThemeIn(BaseModel):
    theme: Slug


class OrderIn(BaseModel):
    questions: list[int] = Field(max_length=500)


@router.get("", response_model=QuestionsOut)
def read_questions() -> QuestionsOut:
    with get_db() as db:
        return QuestionsOut.model_validate(ThemeLabelService(db).read())


@router.post("/prepare", response_model=PrepareOut)
async def prepare_questions(body: PrepareIn) -> PrepareOut:
    """Draw new questions from recent articles. Refused once any is answered."""
    now = datetime.now(UTC).replace(tzinfo=None)
    with get_db() as db, theme_list_errors():
        count = await ThemeLabelService(db).prepare(now - timedelta(days=body.days), now)
        db.commit()
        return PrepareOut(questions=count)


@router.post("/suggest-all", status_code=204)
async def suggest_all_themes() -> Response:
    """Add the themes that weren't drawn to a set from before they were included."""
    with get_db() as db, theme_list_errors():
        await ThemeLabelService(db).suggest_all()
        db.commit()
    return Response(status_code=204)


@router.post("/articles/{content_id}/themes", status_code=204)
def add_theme(content_id: Id, body: ThemeIn) -> Response:
    """Say that a theme fits the article, whether it was suggested or not."""
    with get_db() as db, theme_list_errors():
        ThemeLabelService(db).add_theme(content_id, body.theme)
        db.commit()
    return Response(status_code=204)


@router.post("/articles/{content_id}/reject-remaining", status_code=204)
def reject_remaining_themes(content_id: Id) -> Response:
    """Answer no to all themes of the article that are still open."""
    with get_db() as db, theme_list_errors():
        ThemeLabelService(db).reject_remaining(content_id)
        db.commit()
    return Response(status_code=204)


@router.put("/articles/{content_id}/order", status_code=204)
def order_themes(content_id: Id, body: OrderIn) -> Response:
    """Order the themes that fit the article, the most important first."""
    with get_db() as db, theme_list_errors():
        ThemeLabelService(db).order(content_id, body.questions)
        db.commit()
    return Response(status_code=204)


@router.put("/{question_id}", status_code=204)
def answer_question(question_id: Id, body: AnswerIn) -> Response:
    with get_db() as db, theme_list_errors():
        ThemeLabelService(db).answer(question_id, body.answer, body.theme)
        db.commit()
    return Response(status_code=204)

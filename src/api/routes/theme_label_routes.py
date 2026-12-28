"""Questions about themes, answered by the reader to compare matching models."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Response
from pydantic import BaseModel, Field

from src.api.dependencies import verify_admin_key
from src.api.kb_routes import theme_list_errors
from src.services.theme_labels import ThemeLabelService
from src.storage.database import get_db

router = APIRouter(
    prefix="/api/v1/kb/theme-questions",
    tags=["theme-questions"],
    dependencies=[Depends(verify_admin_key)],
)


class QuestionTheme(BaseModel):
    name: str
    definition: str | None


class QuestionOut(BaseModel):
    """About a theme (does it fit?) or a name (which theme does it mean?)."""

    id: int
    theme: QuestionTheme | None
    name: str | None
    answer: str | None
    answer_theme: str | None  # Address of the chosen theme


class QuestionArticle(BaseModel):
    content_id: int
    title: str
    publication: str | None
    executive_summary: str
    insights: list[str]
    questions: list[QuestionOut]


class QuestionsOut(BaseModel):
    articles: list[QuestionArticle]
    total: int
    answered: int


class PrepareIn(BaseModel):
    days: int = Field(default=14, ge=1, le=90)  # Up to today


class PrepareOut(BaseModel):
    questions: int


class AnswerIn(BaseModel):
    answer: Literal["yes", "no", "theme", "none", "unsure"]
    theme: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=255)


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


@router.put("/{question_id}", status_code=204)
def answer_question(
    question_id: Annotated[int, Path(ge=1, le=2_147_483_647)], body: AnswerIn
) -> Response:
    with get_db() as db, theme_list_errors():
        ThemeLabelService(db).answer(question_id, body.answer, body.theme)
        db.commit()
    return Response(status_code=204)

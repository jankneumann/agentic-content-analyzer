"""The managed theme list: read it, edit it and approve the proposed one."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, StringConstraints

from src.api.dependencies import verify_admin_key
from src.api.kb_routes import TopicSlug, theme_list_errors
from src.api.middleware.audit import audited
from src.services.theme_list import ThemeListService
from src.storage.database import get_db

router = APIRouter(
    prefix="/api/v1/kb/theme-list",
    tags=["theme-list"],
    dependencies=[Depends(verify_admin_key)],
)

# PostgreSQL text can't hold NUL.
_TEXT = r"^[^\x00]*$"
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=_TEXT)
]
Definition = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=_TEXT)
]
# PostgreSQL integer
Id = Annotated[int, Field(ge=1, le=2_147_483_647)]


class ThemeOut(BaseModel):
    slug: str
    name: str
    definition: str | None
    status: str
    group_id: int | None
    other_names: list[str]
    mention_count: int


class GroupOut(BaseModel):
    id: int
    name: str
    themes: list[ThemeOut]


class AreaOut(BaseModel):
    id: int
    name: str
    groups: list[GroupOut]


class ThemeListOut(BaseModel):
    areas: list[AreaOut]
    ungrouped: list[ThemeOut]
    proposed_count: int


class ApproveOut(BaseModel):
    approved: int


class GroupRef(BaseModel):
    id: int
    name: str
    area_id: int | None


class ThemeCreate(BaseModel):
    name: Name
    definition: Definition | None = None
    group_id: Id | None = None
    other_names: list[Name] = Field(default_factory=list, max_length=100)


class ThemeUpdate(BaseModel):
    """Fields that are left out stay unchanged. ``group_id: null`` removes the group."""

    name: Name | None = None
    definition: Definition | None = None
    group_id: Id | None = None
    other_names: list[Name] | None = Field(default=None, max_length=100)


class ThemeMerge(BaseModel):
    into: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=255)


class GroupCreate(BaseModel):
    """A group in an area, or an area when ``area_id`` is left out."""

    name: Name
    area_id: Id | None = None


class GroupUpdate(BaseModel):
    name: Name | None = None
    area_id: Id | None = None


@router.get("", response_model=ThemeListOut)
def read_theme_list() -> ThemeListOut:
    with get_db() as db:
        return ThemeListOut.model_validate(ThemeListService(db).read())


@router.post("/approve", response_model=ApproveOut)
@audited(operation="themes.approve")
def approve_theme_list() -> ApproveOut:
    """Put all proposed themes on the list."""
    with get_db() as db, theme_list_errors():
        approved = ThemeListService(db).approve()
        db.commit()
        return ApproveOut(approved=approved)


@router.post("/themes", response_model=ThemeOut, status_code=201)
def create_theme(body: ThemeCreate) -> ThemeOut:
    with get_db() as db, theme_list_errors():
        service = ThemeListService(db)
        theme = service.create_theme(**body.model_dump(), status=service.status_for_new_theme())
        db.commit()
        return ThemeOut.model_validate(service.theme_dict(theme))


@router.patch("/themes/{slug}", response_model=ThemeOut)
def update_theme(slug: TopicSlug, body: ThemeUpdate) -> ThemeOut:
    with get_db() as db, theme_list_errors():
        service = ThemeListService(db)
        theme = service.update_theme(service.get_theme(slug), **body.model_dump(exclude_unset=True))
        db.commit()
        return ThemeOut.model_validate(service.theme_dict(theme))


@router.post("/themes/{slug}/merge", response_model=ThemeOut)
@audited(operation="themes.merge")
def merge_theme(slug: TopicSlug, body: ThemeMerge) -> ThemeOut:
    """Merge this theme into another one and return the remaining theme."""
    with get_db() as db, theme_list_errors():
        service = ThemeListService(db)
        theme = service.merge(service.get_theme(slug), service.get_theme(body.into))
        db.commit()
        return ThemeOut.model_validate(service.theme_dict(theme))


@router.delete("/themes/{slug}", status_code=204)
@audited(operation="themes.retire")
def retire_theme(slug: TopicSlug) -> Response:
    """Take a theme off the list. Its data stays, its names become free."""
    with get_db() as db, theme_list_errors():
        service = ThemeListService(db)
        service.retire(service.get_theme(slug))
        db.commit()
    return Response(status_code=204)


@router.post("/groups", response_model=GroupRef, status_code=201)
def create_group(body: GroupCreate) -> GroupRef:
    with get_db() as db, theme_list_errors():
        group = ThemeListService(db).create_group(body.name, body.area_id)
        db.commit()
        return GroupRef(id=group.id, name=group.name, area_id=group.area_id)


@router.patch("/groups/{group_id}", response_model=GroupRef)
def update_group(group_id: Id, body: GroupUpdate) -> GroupRef:
    with get_db() as db, theme_list_errors():
        group = ThemeListService(db).update_group(group_id, name=body.name, area_id=body.area_id)
        db.commit()
        return GroupRef(id=group.id, name=group.name, area_id=group.area_id)


@router.delete("/groups/{group_id}", status_code=204)
def delete_group(group_id: Id) -> Response:
    """Delete an empty area or group."""
    with get_db() as db, theme_list_errors():
        ThemeListService(db).delete_group(group_id)
        db.commit()
    return Response(status_code=204)

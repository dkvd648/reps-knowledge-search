"""Load companies, users, and the server-side scope from Postgres."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Company, Play, PlayAssignment, Rep, User
from app.scope import (
    AssignmentView,
    CompanyView,
    PlayView,
    RepView,
    UserScope,
    UserView,
    play_view_from_row,
    resolve_scope,
)


def _user_view(row: User) -> UserView:
    return UserView(
        id=row.id,
        username=row.username,
        display_name=row.display_name,
        role=row.role,
        segment=row.segment,
        company_id=row.company_id,
        is_active=row.is_active,
    )


def _play_view(row: Play) -> PlayView:
    return play_view_from_row(row.id, row.title, row.description or "", row.company_id, row.is_active)


async def list_companies(session: AsyncSession) -> list[dict]:
    counts = dict(
        (
            await session.execute(
                select(User.company_id, func.count()).group_by(User.company_id)
            )
        ).all()
    )
    companies = (await session.execute(select(Company).order_by(Company.name))).scalars().all()
    return [
        {
            "id": company.id,
            "name": company.name,
            "description": company.description,
            "user_count": int(counts.get(company.id, 0)),
        }
        for company in companies
    ]


async def list_users(session: AsyncSession, company_id: str) -> list[dict]:
    users = (
        await session.execute(
            select(User).where(User.company_id == company_id).order_by(User.display_name)
        )
    ).scalars().all()
    if not users:
        return []
    user_ids = [user.id for user in users]
    assignments = (
        await session.execute(select(PlayAssignment).where(PlayAssignment.user_id.in_(user_ids)))
    ).scalars().all()
    play_ids = {row.play_id for row in assignments}
    plays = {}
    if play_ids:
        play_rows = (await session.execute(select(Play).where(Play.id.in_(play_ids)))).scalars().all()
        plays = {row.id: row for row in play_rows}
    by_user: dict[str, list[dict]] = {user.id: [] for user in users}
    for row in assignments:
        play = plays.get(row.play_id)
        if play is None or play.company_id != company_id:
            continue
        by_user[row.user_id].append({"id": play.id, "title": play.title, "status": row.status})
    return [
        {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "role": user.role,
            "segment": user.segment,
            "is_active": user.is_active,
            "plays": by_user[user.id],
        }
        for user in users
    ]


async def load_scope(session: AsyncSession, user_id: str) -> UserScope:
    user = await session.get(User, user_id)
    company = await session.get(Company, user.company_id) if user else None
    assignments: list[PlayAssignment] = []
    plays: list[Play] = []
    reps: list[Rep] = []
    if user is not None:
        assignments = (
            await session.execute(select(PlayAssignment).where(PlayAssignment.user_id == user.id))
        ).scalars().all()
        plays = (
            await session.execute(select(Play).where(Play.company_id == user.company_id))
        ).scalars().all()
        reps = (
            await session.execute(select(Rep).where(Rep.company_id == user.company_id))
        ).scalars().all()
    play_views = [_play_view(row) for row in plays]
    titles = {play.id: play.title for play in play_views}
    return resolve_scope(
        _user_view(user) if user else None,
        CompanyView(company.id, company.name, company.description or "") if company else None,
        [AssignmentView(row.play_id) for row in assignments],
        play_views,
        [
            RepView(
                id=row.id,
                prompt_title=row.prompt_title,
                prompt_type=row.prompt_type,
                prompt_text=row.prompt_text or "",
                play_id=row.play_id,
                play_title=titles.get(row.play_id, ""),
            )
            for row in reps
        ],
    )


async def load_scope_by_username(session: AsyncSession, username: str) -> UserScope:
    user = (await session.execute(select(User).where(User.username == username))).scalar_one_or_none()
    if user is None:
        return await load_scope(session, "")
    return await load_scope(session, user.id)

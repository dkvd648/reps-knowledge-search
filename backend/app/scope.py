"""Server-side scope. Client-supplied company or play ids are never an input."""

from dataclasses import dataclass, field

from app.catalog import products_for_play


class ScopeError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass
class PlayView:
    id: str
    title: str
    description: str
    company_id: str
    is_active: bool
    products: list[str]


@dataclass
class RepView:
    id: str
    prompt_title: str
    prompt_type: str
    prompt_text: str
    play_id: str
    play_title: str


@dataclass
class AssignmentView:
    play_id: str


@dataclass
class UserView:
    id: str
    username: str
    display_name: str
    role: str
    segment: str
    company_id: str
    is_active: bool


@dataclass
class CompanyView:
    id: str
    name: str
    description: str


@dataclass
class UserScope:
    user_id: str
    username: str
    display_name: str
    role: str
    segment: str
    company_id: str
    company_name: str
    company_description: str
    play_ids: list[str]
    assigned_plays: list[PlayView]
    unassigned_plays: list[PlayView]
    reps: list[RepView]
    dropped_play_ids: list[str] = field(default_factory=list)


def resolve_scope(
    user: UserView | None,
    company: CompanyView | None,
    assignments: list[AssignmentView],
    plays: list[PlayView],
    reps: list[RepView],
) -> UserScope:
    """Derive the only scope a search is allowed to use.

    Cross-company assignments are dropped even if the assignment row exists.
    Inactive users cannot search. Missing users are not found.
    """
    if user is None:
        raise ScopeError(404, "User not found")
    if not user.is_active:
        raise ScopeError(403, "User is inactive")
    if company is None or company.id != user.company_id:
        raise ScopeError(409, "User company is missing")

    plays_by_id = {play.id: play for play in plays}
    assigned: list[PlayView] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for assignment in assignments:
        play = plays_by_id.get(assignment.play_id)
        if play is None or not play.is_active or play.company_id != user.company_id:
            dropped.append(assignment.play_id)
            continue
        if play.id in seen:
            continue
        seen.add(play.id)
        assigned.append(play)

    assigned_ids = {play.id for play in assigned}
    unassigned = [
        play
        for play in plays
        if play.company_id == user.company_id and play.is_active and play.id not in assigned_ids
    ]
    allowed_reps = [rep for rep in reps if rep.play_id in assigned_ids]
    return UserScope(
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        segment=user.segment,
        company_id=company.id,
        company_name=company.name,
        company_description=company.description,
        play_ids=[play.id for play in assigned],
        assigned_plays=assigned,
        unassigned_plays=unassigned,
        reps=allowed_reps,
        dropped_play_ids=dropped,
    )


def scope_to_dict(scope: UserScope) -> dict:
    return {
        "user_id": scope.user_id,
        "username": scope.username,
        "display_name": scope.display_name,
        "role": scope.role,
        "segment": scope.segment,
        "company_id": scope.company_id,
        "company_name": scope.company_name,
        "company_description": scope.company_description,
        "play_ids": list(scope.play_ids),
        "assigned_plays": [play.__dict__.copy() for play in scope.assigned_plays],
        "unassigned_plays": [play.__dict__.copy() for play in scope.unassigned_plays],
        "reps": [rep.__dict__.copy() for rep in scope.reps],
        "dropped_play_ids": list(scope.dropped_play_ids),
    }


def scope_from_dict(payload: dict) -> UserScope:
    return UserScope(
        user_id=payload["user_id"],
        username=payload["username"],
        display_name=payload["display_name"],
        role=payload.get("role") or "",
        segment=payload.get("segment") or "",
        company_id=payload["company_id"],
        company_name=payload.get("company_name") or "",
        company_description=payload.get("company_description") or "",
        play_ids=list(payload.get("play_ids") or []),
        assigned_plays=[PlayView(**play) for play in payload.get("assigned_plays") or []],
        unassigned_plays=[PlayView(**play) for play in payload.get("unassigned_plays") or []],
        reps=[RepView(**rep) for rep in payload.get("reps") or []],
        dropped_play_ids=list(payload.get("dropped_play_ids") or []),
    )


def require_company(scope: UserScope, company_id: str) -> None:
    """The client may name a company. It must be the user's company from the database."""
    if company_id != scope.company_id:
        raise ScopeError(403, "User is not in this company")


def play_view_from_row(play_id: str, title: str, description: str, company_id: str, is_active: bool) -> PlayView:
    return PlayView(
        id=play_id,
        title=title,
        description=description,
        company_id=company_id,
        is_active=is_active,
        products=products_for_play(play_id),
    )

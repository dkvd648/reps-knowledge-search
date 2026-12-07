"""Read-only desk for one rep: assigned plays, their assets, and that rep's own practice history.

Callers must already limit rows to the company. This function drops anything that
still belongs to another user, company, or unassigned play.
"""

from app.catalog import thumbnail_path
from app.textutil import snippet


def assemble_desk(
    user,
    company_id: str,
    assignments,
    plays,
    reps,
    assets,
    submissions,
    feedback_rows,
) -> dict | None:
    if user is None or user.company_id != company_id:
        return None
    play_by_id = {play.id: play for play in plays if play.company_id == company_id}
    assigned = []
    seen: set[str] = set()
    for row in assignments:
        if row.user_id != user.id:
            continue
        play = play_by_id.get(row.play_id)
        if play is None or play.id in seen:
            continue
        seen.add(play.id)
        assigned.append((play, row.status or ""))
    asset_by_id = {asset.id: asset for asset in assets if asset.company_id == company_id}
    reps_by_play: dict[str, list] = {}
    rep_by_id = {}
    for rep in reps:
        if rep.company_id != company_id:
            continue
        rep_by_id[rep.id] = rep
        if rep.play_id in seen:
            reps_by_play.setdefault(rep.play_id, []).append(rep)
    play_cards = []
    for play, status in sorted(assigned, key=lambda item: item[0].title):
        documents = []
        used: set[str] = set()
        for rep in reps_by_play.get(play.id, []):
            if not rep.asset_id or rep.asset_id in used:
                continue
            asset = asset_by_id.get(rep.asset_id)
            if asset is None:
                continue
            used.add(asset.id)
            title = (rep.prompt_title or "").strip() or asset.file_name
            documents.append(
                {
                    "id": asset.id,
                    "title": title,
                    "asset_type": asset.type,
                    "file_name": asset.file_name,
                    "thumbnail_url": thumbnail_path(asset.file_name),
                }
            )
        play_cards.append(
            {
                "id": play.id,
                "title": play.title,
                "status": status,
                "assets": documents,
            }
        )
    feedback_by_sub = {}
    for row in feedback_rows:
        if row.company_id != company_id:
            continue
        feedback_by_sub.setdefault(row.submission_id, row)
    history = []
    for sub in submissions:
        if sub.user_id != user.id or sub.company_id != company_id:
            continue
        rep = rep_by_id.get(sub.rep_id) or rep_by_id.get(sub.source_rep_id)
        if rep is not None and (rep.prompt_title or "").strip():
            title = rep.prompt_title.strip()
        elif (sub.submission_type or "").strip():
            title = sub.submission_type.strip()
        else:
            title = "Submission"
        coach = feedback_by_sub.get(sub.id)
        submitted = sub.submitted_at.isoformat() if sub.submitted_at is not None else None
        history.append(
            {
                "id": sub.id,
                "title": title,
                "submitted_at": submitted,
                "submission_type": sub.submission_type or "",
                "score": None if coach is None else coach.score,
                "feedback": snippet(coach.text or "", 180) if coach is not None else "",
            }
        )
    history.sort(key=lambda item: item["submitted_at"] or "", reverse=True)
    return {
        "user_id": user.id,
        "display_name": user.display_name,
        "role": user.role or "",
        "segment": user.segment or "",
        "play_count": len(play_cards),
        "submission_count": len(history),
        "plays": play_cards,
        "submissions": history,
    }

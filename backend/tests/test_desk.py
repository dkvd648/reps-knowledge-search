"""Desk assembly stays inside one company and one rep."""

from datetime import datetime, timezone
from types import SimpleNamespace

from app.desk import assemble_desk


def _user():
    return SimpleNamespace(
        id="user-1",
        company_id="comp-a",
        display_name="Clara Oswald",
        role="Sales Representative",
        segment="Brain Function",
    )


def test_desk_keeps_assigned_assets_and_own_feedback():
    when = datetime(2024, 5, 2, tzinfo=timezone.utc)
    desk = assemble_desk(
        _user(),
        "comp-a",
        [
            SimpleNamespace(user_id="user-1", play_id="play-1", status="assigned"),
            SimpleNamespace(user_id="user-1", play_id="play-other", status="assigned"),
            SimpleNamespace(user_id="someone-else", play_id="play-1", status="assigned"),
        ],
        [
            SimpleNamespace(id="play-1", company_id="comp-a", title="Nuvia: Peace of Mind"),
            SimpleNamespace(id="play-other", company_id="comp-b", title="Other company play"),
        ],
        [
            SimpleNamespace(
                id="rep-1",
                company_id="comp-a",
                play_id="play-1",
                asset_id="asset-1",
                prompt_title="Nuvia low dose",
                source_rep_id="",
            ),
            SimpleNamespace(
                id="rep-foreign",
                company_id="comp-b",
                play_id="play-1",
                asset_id="asset-foreign",
                prompt_title="Leaked",
            ),
        ],
        [
            SimpleNamespace(id="asset-1", company_id="comp-a", type="pdf", file_name="nuvia_lowdose.pdf"),
            SimpleNamespace(id="asset-foreign", company_id="comp-b", type="pdf", file_name="secret.pdf"),
        ],
        [
            SimpleNamespace(
                id="sub-1",
                user_id="user-1",
                company_id="comp-a",
                rep_id="rep-1",
                source_rep_id="rep-1",
                submission_type="audio",
                submitted_at=when,
            ),
            SimpleNamespace(
                id="sub-other",
                user_id="someone-else",
                company_id="comp-a",
                rep_id="rep-1",
                source_rep_id="rep-1",
                submission_type="audio",
                submitted_at=when,
            ),
        ],
        [
            SimpleNamespace(
                id="fb-1",
                submission_id="sub-1",
                company_id="comp-a",
                score=88,
                text="Clear explanation of the low-dose positioning.",
            ),
            SimpleNamespace(
                id="fb-other",
                submission_id="sub-other",
                company_id="comp-a",
                score=10,
                text="This belongs to another rep.",
            ),
        ],
    )
    assert desk["play_count"] == 1
    assert desk["plays"][0]["title"] == "Nuvia: Peace of Mind"
    assert desk["plays"][0]["assets"] == [
        {
            "id": "asset-1",
            "title": "Nuvia low dose",
            "asset_type": "pdf",
            "file_name": "nuvia_lowdose.pdf",
            "thumbnail_url": None,
        }
    ]
    assert desk["submission_count"] == 1
    assert desk["submissions"][0]["title"] == "Nuvia low dose"
    assert desk["submissions"][0]["score"] == 88
    assert "low-dose" in desk["submissions"][0]["feedback"]
    assert desk["submissions"][0]["submitted_at"].startswith("2024-05-02")


def test_desk_rejects_a_user_from_another_company():
    assert assemble_desk(_user(), "comp-b", [], [], [], [], [], []) is None

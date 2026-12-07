"""Scope resolution and the hard filter. Cross-tenant rows cannot match."""

from qdrant_client.http import models

from app.filters import build_search_filter
from app.guardrails import BRAND_UNSPECIFIED, INTENT_BOTH, INTENT_HISTORY, INTENT_KNOWLEDGE
from app.schemas import SearchIn
from app.scope import (
    AssignmentView,
    CompanyView,
    PlayView,
    RepView,
    ScopeError,
    UserView,
    resolve_scope,
)


def _user(company="comp-veldra-001", active=True):
    return UserView("user-1", "aaron-veldra", "Aaron Montgomery", "Sales Representative", "NA", company, active)


def _company(company_id="comp-veldra-001"):
    return CompanyView(company_id, "Veldra", "Wellness")


def _play(play_id, company_id, title="Play"):
    return PlayView(play_id, title, "", company_id, True, ["Amproxin"])


def test_missing_and_inactive_users():
    try:
        resolve_scope(None, _company(), [], [], [])
        raise AssertionError("expected missing user")
    except ScopeError as exc:
        assert exc.status_code == 404
    try:
        resolve_scope(_user(active=False), _company(), [], [], [])
        raise AssertionError("expected inactive user")
    except ScopeError as exc:
        assert exc.status_code == 403


def test_cross_company_assignment_is_dropped():
    user = _user("comp-sentivue-004")
    company = _company("comp-sentivue-004")
    plays = [
        _play("play-sen-002", "comp-sentivue-004", "Sentilink"),
        _play("play-hex-001", "comp-hexaloom-005", "Hexenon"),
    ]
    assignments = [AssignmentView("play-sen-002"), AssignmentView("play-hex-001")]
    reps = [
        RepView("rep-sen", "Sentilink", "watch", "", "play-sen-002", "Sentilink"),
        RepView("rep-hex", "Hexenon", "watch", "", "play-hex-001", "Hexenon"),
    ]
    scope = resolve_scope(user, company, assignments, plays, reps)
    assert scope.play_ids == ["play-sen-002"]
    assert "play-hex-001" in scope.dropped_play_ids
    assert [rep.id for rep in scope.reps] == ["rep-sen"]


def test_client_cannot_send_scope():
    parsed = SearchIn.model_validate(
        {
            "user_id": "user-1",
            "company_id": "comp-veldra-001",
            "query": "dosage",
            "play_ids": ["play-other"],
            "owner_user_id": "someone-else",
        }
    )
    assert parsed.user_id == "user-1"
    assert parsed.company_id == "comp-veldra-001"
    assert not hasattr(parsed, "play_ids")
    assert not hasattr(parsed, "owner_user_id")


def _matches(condition, payload) -> bool:
    if isinstance(condition, models.Filter):
        if condition.must and not all(_matches(item, payload) for item in condition.must):
            return False
        if condition.min_should is not None:
            matched = sum(1 for item in condition.min_should.conditions if _matches(item, payload))
            if matched < condition.min_should.min_count:
                return False
        elif condition.should and not any(_matches(item, payload) for item in condition.should):
            return False
        if condition.must_not and any(_matches(item, payload) for item in condition.must_not):
            return False
        return True
    if isinstance(condition, models.IsEmptyCondition):
        value = payload.get(condition.is_empty.key, "missing")
        return value in ([], "", {})
    if isinstance(condition, models.IsNullCondition):
        return condition.is_null.key not in payload or payload.get(condition.is_null.key) is None
    match = condition.match
    value = payload.get(condition.key)
    if isinstance(match, models.MatchValue):
        return value == match.value
    if isinstance(match, models.MatchAny):
        if isinstance(value, list):
            return any(item in match.any for item in value)
        return value in match.any
    return False


def _scope():
    user = _user()
    plays = [_play("play-vel-001", "comp-veldra-001"), _play("play-vel-002", "comp-veldra-001", "Zaloric")]
    return resolve_scope(
        user,
        _company(),
        [AssignmentView("play-vel-001")],
        plays,
        [],
    )


def test_filter_blocks_other_company_and_other_owner():
    scope = _scope()
    query_filter = build_search_filter(scope, brand=None, intent=INTENT_BOTH)
    assert _matches(
        query_filter,
        {"company_id": "comp-veldra-001", "visibility": "shared", "play_ids": ["play-vel-001"]},
    )
    assert not _matches(
        query_filter,
        {"company_id": "comp-kyberon-003", "visibility": "shared", "play_ids": ["play-vel-001"]},
    )
    assert not _matches(
        query_filter,
        {
            "company_id": "comp-veldra-001",
            "visibility": "private",
            "play_ids": ["play-vel-001"],
            "owner_user_id": "someone-else",
        },
    )
    assert _matches(
        query_filter,
        {"company_id": "comp-veldra-001", "visibility": "private", "play_ids": [], "owner_user_id": "user-1"},
    )
    assert not _matches(
        query_filter,
        {"company_id": "comp-veldra-001", "visibility": "shared", "play_ids": ["play-vel-002"]},
    )


def test_intent_and_brand_filters():
    scope = _scope()
    history = build_search_filter(scope, brand="Amproxin", intent=INTENT_HISTORY)
    assert _matches(
        history,
        {
            "company_id": "comp-veldra-001",
            "visibility": "private",
            "owner_user_id": "user-1",
            "products": ["Amproxin"],
        },
    )
    assert _matches(
        history,
        {
            "company_id": "comp-veldra-001",
            "visibility": "shared",
            "play_ids": ["play-vel-001"],
            "products": ["Amproxin"],
        },
    )
    assert not _matches(
        history,
        {
            "company_id": "comp-veldra-001",
            "visibility": "private",
            "owner_user_id": "user-1",
            "products": ["Zaloric"],
        },
    )
    knowledge = build_search_filter(scope, brand="Amproxin", intent=INTENT_KNOWLEDGE)
    assert _matches(
        knowledge,
        {
            "company_id": "comp-veldra-001",
            "visibility": "shared",
            "play_ids": ["play-vel-001"],
            "products": ["Amproxin"],
        },
    )
    assert not _matches(
        knowledge,
        {
            "company_id": "comp-veldra-001",
            "visibility": "shared",
            "play_ids": ["play-vel-001"],
            "products": ["Zaloric"],
        },
    )
    unspecified = build_search_filter(scope, brand=BRAND_UNSPECIFIED, intent=INTENT_KNOWLEDGE)
    assert _matches(
        unspecified,
        {"company_id": "comp-veldra-001", "visibility": "shared", "play_ids": ["play-vel-001"]},
    )


def test_comparison_keeps_the_rep_submission_when_a_brand_is_set():
    scope = _scope()
    compared = build_search_filter(scope, brand="GridMaster", intent=INTENT_BOTH)
    assert _matches(
        compared,
        {
            "company_id": "comp-veldra-001",
            "visibility": "private",
            "owner_user_id": "user-1",
            "products": ["GridMaster"],
        },
    )
    assert not _matches(
        compared,
        {
            "company_id": "comp-veldra-001",
            "visibility": "private",
            "owner_user_id": "user-1",
            "products": ["K-Stream"],
        },
    )
    assert not _matches(
        compared,
        {
            "company_id": "comp-veldra-001",
            "visibility": "shared",
            "play_ids": ["play-vel-001"],
            "products": ["K-Stream"],
        },
    )
    assert _matches(
        compared,
        {
            "company_id": "comp-veldra-001",
            "visibility": "shared",
            "play_ids": ["play-vel-001"],
            "products": ["GridMaster"],
        },
    )


def test_category_question_keeps_own_submissions_without_a_product_filter():
    """Smoke 3 / eval 2.3: antibiotics is a category, so Aaron's pitch is not product-filtered."""
    scope = _scope()
    query_filter = build_search_filter(
        scope, brand="Amproxin", intent=INTENT_HISTORY, explicit_product=False
    )
    own = {
        "company_id": "comp-veldra-001",
        "visibility": "private",
        "owner_user_id": "user-1",
    }
    assert _matches(query_filter, {**own, "products": []})
    assert _matches(query_filter, own)
    assert _matches(query_filter, {**own, "products": ["Zaloric"]})
    assert not _matches(
        query_filter,
        {**own, "owner_user_id": "someone-else", "products": []},
    )


def test_named_product_keeps_untagged_submissions_and_drops_a_different_product():
    """K-Stream still excludes a GridMaster pitch, and a submission with no product tag stays."""
    scope = _scope()
    query_filter = build_search_filter(
        scope, brand="K-Stream", intent=INTENT_HISTORY, explicit_product=True
    )
    own = {
        "company_id": "comp-veldra-001",
        "visibility": "private",
        "owner_user_id": "user-1",
    }
    assert _matches(query_filter, {**own, "products": ["K-Stream"]})
    assert _matches(query_filter, {**own, "products": []})
    assert _matches(query_filter, own)
    assert not _matches(query_filter, {**own, "products": ["GridMaster"]})


def test_filter_always_carries_company():
    scope = _scope()
    query_filter = build_search_filter(scope, brand=None, intent=INTENT_BOTH)
    keys = []

    def walk(condition):
        if isinstance(condition, models.Filter):
            for item in condition.must or []:
                walk(item)
            for item in condition.should or []:
                walk(item)
            return
        keys.append(condition.key)

    walk(query_filter)
    assert "company_id" in keys
    try:
        scope.company_id = ""
        build_search_filter(scope, brand=None, intent=INTENT_BOTH)
        raise AssertionError("empty company must fail")
    except ValueError:
        pass

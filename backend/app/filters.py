"""Hard Qdrant filters. Every search is company-scoped before any vector comparison.

Access rule:
  company_id = the user's company
  AND (
    visibility = shared AND play_ids intersects the user's assigned plays
    OR visibility = private AND owner_user_id = the user
  )

The visibility split is stricter than a bare play-or-owner OR: a private submission
cannot leak to a teammate just because it also carries a play id. Shared knowledge
still matches on play intersection. Own submissions still match on owner.

Brand isolation adds a products filter only when the decision model selected a brand.
Intent adds a visibility filter so history queries do not answer from shared PDFs
and knowledge queries do not answer from private transcripts.
"""

from qdrant_client.http import models

from app.guardrails import BRAND_UNSPECIFIED, INTENT_HISTORY, INTENT_KNOWLEDGE
from app.scope import UserScope


def build_search_filter(
    scope: UserScope,
    *,
    brand: str | None,
    intent: str,
) -> models.Filter:
    if not scope.company_id:
        raise ValueError("Refusing to build a filter without a company_id")
    if not scope.user_id:
        raise ValueError("Refusing to build a filter without a user_id")

    shared_must: list[models.FieldCondition | models.Filter] = [
        models.FieldCondition(key="visibility", match=models.MatchValue(value="shared")),
    ]
    if scope.play_ids:
        shared_must.append(
            models.FieldCondition(key="play_ids", match=models.MatchAny(any=list(scope.play_ids)))
        )
    else:
        # No assigned plays: the shared branch must match nothing.
        shared_must.append(
            models.FieldCondition(key="play_ids", match=models.MatchValue(value="__no_assigned_play__"))
        )
    # A product filter belongs on shared documents. The rep's own submission may
    # not carry that product tag, and a comparison still needs it.
    if brand and brand != BRAND_UNSPECIFIED and intent != INTENT_KNOWLEDGE:
        shared_must.append(
            models.FieldCondition(key="products", match=models.MatchAny(any=[brand]))
        )

    private_must: list[models.FieldCondition | models.Filter] = [
        models.FieldCondition(key="visibility", match=models.MatchValue(value="private")),
        models.FieldCondition(key="owner_user_id", match=models.MatchValue(value=scope.user_id)),
    ]
    # Own submissions are tagged with the play's product. A K-Stream question
    # must not be answered from a GridMaster pitch the same person recorded.
    if brand and brand != BRAND_UNSPECIFIED and intent != INTENT_KNOWLEDGE:
        private_must.append(
            models.FieldCondition(key="products", match=models.MatchAny(any=[brand]))
        )
    private_branch = models.Filter(must=private_must)
    access = models.Filter(should=[models.Filter(must=shared_must), private_branch])

    must: list[models.Condition] = [
        models.FieldCondition(key="company_id", match=models.MatchValue(value=scope.company_id)),
        access,
    ]
    if brand and brand != BRAND_UNSPECIFIED and intent == INTENT_KNOWLEDGE:
        must.append(models.FieldCondition(key="products", match=models.MatchAny(any=[brand])))
    # History keeps the rep's own submission for that product and, when a product
    # was named, the assigned shared transcript of that same product.
    if intent == INTENT_KNOWLEDGE:
        must.append(models.FieldCondition(key="visibility", match=models.MatchValue(value="shared")))
    return models.Filter(must=must)


def filter_summary(scope: UserScope, *, brand: str | None, intent: str) -> dict:
    visibility = "any"
    if intent == INTENT_HISTORY:
        visibility = "private"
    elif intent == INTENT_KNOWLEDGE:
        visibility = "shared"
    return {
        "company_id": scope.company_id,
        "play_ids": list(scope.play_ids),
        "owner_user_id": scope.user_id,
        "brand": brand or BRAND_UNSPECIFIED,
        "intent": intent,
        "visibility": visibility,
    }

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


def _own_submission_filter(
    scope: UserScope,
    *,
    brand: str | None,
    explicit_product: bool,
) -> models.Filter:
    """Own submissions stay visible when the question names no product or the chunk has no product tag.

    A named product still excludes a submission tagged with a different product, so a K-Stream
    question does not answer from a GridMaster pitch.
    """
    must: list[models.FieldCondition | models.Filter] = [
        models.FieldCondition(key="visibility", match=models.MatchValue(value="private")),
        models.FieldCondition(key="owner_user_id", match=models.MatchValue(value=scope.user_id)),
    ]
    if not explicit_product or not brand or brand == BRAND_UNSPECIFIED:
        return models.Filter(must=must)
    return models.Filter(
        must=must,
        min_should=models.MinShould(
            min_count=1,
            conditions=[
                models.FieldCondition(key="products", match=models.MatchAny(any=[brand])),
                models.IsEmptyCondition(is_empty=models.PayloadField(key="products")),
                models.IsNullCondition(is_null=models.PayloadField(key="products")),
            ],
        ),
    )


def build_search_filter(
    scope: UserScope,
    *,
    brand: str | None,
    intent: str,
    explicit_product: bool = True,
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

    private_branch = _own_submission_filter(
        scope,
        brand=None if intent == INTENT_KNOWLEDGE else brand,
        explicit_product=explicit_product,
    )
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


def filter_summary(
    scope: UserScope,
    *,
    brand: str | None,
    intent: str,
    explicit_product: bool = True,
) -> dict:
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
        "explicit_product": explicit_product,
        "visibility": visibility,
    }

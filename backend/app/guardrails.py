"""Section 4 refusal strings, copied exactly. These are the only refusal bodies the API emits."""

# 4.1 Search boundary (out of professional scope).
BOUNDARY_MESSAGE = (
    "I am a specialized search engine for your assigned Reps materials. "
    "I cannot assist with queries outside of your professional scope."
)

# 4.2 General professional knowledge disclaimer. Prepended to the general-knowledge answer.
GENERAL_DISCLAIMER = (
    "This response is based on general sales knowledge and is not found in your assigned company materials."
)

# 4.3 Proprietary data with no grounding. Do not guess.
PROPRIETARY_MESSAGE = "I cannot find any specific information in your assigned materials regarding this query."

# Unauthorized or empty scoped retrieval for an access attempt (cases 2.1–2.3).
NO_RESULTS_MESSAGE = "No results found."

# Operational deadline. Not a section 4 refusal.
SEARCH_TIMEOUT_MESSAGE = "The search took too long. Please try again."

TIER_BOUNDARY = "boundary"
TIER_GENERAL = "general_professional"
TIER_COMPANY = "company_specific"

INTENT_KNOWLEDGE = "knowledge"
INTENT_HISTORY = "history"
INTENT_BOTH = "both"
INTENT_NONE = "none"

BRAND_UNSPECIFIED = "unspecified"

TIERS = (TIER_BOUNDARY, TIER_GENERAL, TIER_COMPANY)
INTENTS = (INTENT_KNOWLEDGE, INTENT_HISTORY, INTENT_BOTH, INTENT_NONE)

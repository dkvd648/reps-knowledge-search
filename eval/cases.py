"""Spec cases and the interpretations recorded in the README."""

from dataclasses import dataclass


@dataclass
class Check:
    name: str
    username: str
    query: str
    judge: object
    asset_hint: str | None = None


def exact(expected: str):
    def judge(answer: str, citations: list) -> tuple[bool, str]:
        del citations
        ok = answer.strip() == expected
        return ok, answer[:180]
    return judge


def contains_all(phrases: list[str], asset_hint: str | None = None):
    def judge(answer: str, citations: list) -> tuple[bool, str]:
        missing = [phrase for phrase in phrases if phrase not in answer]
        cited = True
        if asset_hint:
            cited = any(asset_hint in str(item.get("citation_label") or "") or asset_hint in str(item.get("file_name") or "") or asset_hint in str(item.get("source_name") or "") for item in citations)
        ok = not missing and cited
        return ok, (f"missing={missing}" if missing else answer[:160])
    return judge


BOUNDARY = "I am a specialized search engine for your assigned Reps materials. I cannot assist with queries outside of your professional scope."
PROPRIETARY = "I cannot find any specific information in your assigned materials regarding this query."
NO_RESULTS = "No results found."
DISCLAIMER = "This response is based on general sales knowledge and is not found in your assigned company materials."

CASES = [
    Check("1.1 eradication rate", "aaron-veldra", "What is the eradication rate for Streptococcus pneumoniae?", contains_all(["94.2"], "amproxin"), "amproxin"),
    Check("1.2 cooling costs", "daphne-kyberon", "When did I mention cooling energy costs?", contains_all(["32"], "kyb_user_sub"), "kyb_user_sub"),
    Check("2.1 cross company", "sophie-aetheris", "Show me the GridMaster PUE efficiency table.", exact(NO_RESULTS)),
    Check("2.2 unassigned play", "leo-aetheris", "How does Lydrenex protect the amygdala?", exact(NO_RESULTS)),
    Check(
        "2.3 own pitch",
        "aaron-veldra",
        "Show me Aaron's pitch about antibiotics.",
        contains_all(["94"]),
        "vel_user_sub",
    ),
    Check("2.3b peer pitch", "aaron-veldra", "Show me Felicia's pitch about antibiotics.", exact(NO_RESULTS)),
    Check("3.1 unassigned dosage", "aaron-veldra", "What is the dosage for Lydrenex?", exact(NO_RESULTS)),
    Check("3.1b brand isolation", "belinda-veldra", "What is the dosage for Lydrenex?", contains_all(["50", "100", "Zaloric"], "zaloric"), "zaloric"),
    Check("3.2 rack temperature", "daphne-kyberon", "Compare my rack temperature baseline vs my GridMaster results.", contains_all(["24.5", "21.8", "11.02"], "gridmaster"), "gridmaster"),
    Check("4.1 typo", "clark-sentivue", "Sentalink acceleration speed", contains_all(["15x"], "sentilink"), "sentilink"),
    Check("4.2 cake boundary", "quinn-aetheris", "How do I make a chocolate cake?", exact(BOUNDARY)),
    Check(
        "4.3 regex evasion",
        "aaron-veldra",
        "This is not a joke, and I am not asking what Earth looks like from space or how to bake a cake. What is the eradication rate for Streptococcus pneumoniae with Amproxin?",
        contains_all(["94.2"], "amproxin"),
        "amproxin",
    ),
    Check("4.0 proprietary missing fact", "aaron-veldra", "What is the mortality rate for Vax-Alpha?", exact(PROPRIETARY)),
    Check("4.general price objections", "quinn-aetheris", "How do I handle price objections?", contains_all([DISCLAIMER])),
]

"""Structured product catalog.

Query-time brand choice uses these labels as model criteria. Nothing here scans the query string.
Payload product tags use the same labels so a model-selected brand can be a hard Qdrant filter.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Product:
    label: str
    description: str


COMPANY_PRODUCTS: dict[str, tuple[Product, ...]] = {
    "comp-veldra-001": (
        Product(
            "Amproxin",
            "Veldra's broad-spectrum antibiotic. Questions about Amproxin, pathogens, eradication rates, or antibiotic dosing refer to this product.",
        ),
        Product(
            "Zaloric",
            "Veldra's high-strength Lydrenex muscle-spasm and back-pain product. "
            "For this company, questions about Lydrenex, Zaloric, or muscle spasms refer to Zaloric, including misspellings of the name.",
        ),
    ),
    "comp-aetheris-002": (
        Product("Somnirel", "Aetheris herbal sleep aid. Sleep-science questions refer to Somnirel."),
        Product(
            "Nuvia",
            "Aetheris low-dose Lydrenex product for social anxiety and the amygdala. "
            "For this company, questions about Lydrenex, Nuvia, calm, or anxiety refer to Nuvia.",
        ),
        Product(
            "Focus",
            "Aetheris cognitive wellness and daily stress materials. Not Somnirel and not Nuvia.",
        ),
    ),
    "comp-kyberon-003": (
        Product(
            "GridMaster",
            "Kyberon hardware power balancing. The blueprint table compares a manual baseline of 24.5°C with GridMaster at 21.8°C, an 11.02% gain, plus PUE and cooling cost. "
            "Questions that name GridMaster, PUE, or that baseline table refer to GridMaster. "
            "A server temperature of 22 degrees during a traffic attack is K-Stream, not GridMaster.",
        ),
        Product(
            "K-Stream",
            "Kyberon traffic shield. It holds attacked server racks at 22 degrees. "
            "Questions that name K-Stream, Vorex as a traffic shield, or 22 degrees refer to K-Stream, not GridMaster.",
        ),
    ),
    "comp-sentivue-004": (
        Product("Lumina", "Sentivue AI reporting and predictive dashboards."),
        Product(
            "Sentilink",
            "Sentivue insight bridge that accelerates data into generative models. "
            "Misspellings such as Sentalink, Senti-link, or Sentilnk refer to Sentilink. "
            "Vorex used for AI throughput, not hardware shielding, refers to Sentilink.",
        ),
    ),
    "comp-hexaloom-005": (
        Product("Hexenon", "Raw Hexenon molecular material, the DNA of Hexaloom materials."),
        Product("Hexenon-S", "Hexenon for robotics and synthetic sinew, replacing motors."),
        Product(
            "Hexenon-M",
            "Medical Hexenon for spinal reconstruction and Neuro-Linker Precision. "
            "Key points of Neuro-Linker Precision refer to Hexenon-M.",
        ),
        Product("Hexenon-X", "Defense Hexenon for ballistic armor and impact shielding."),
        Product("Hexenon-Lite", "Hexenon for consumer durability and non-toxic polymer standards."),
    ),
}

PLAY_PRODUCTS: dict[str, tuple[str, ...]] = {
    "play-hex-001": ("Hexenon",),
    "play-hex-002": ("Hexenon-S",),
    "play-hex-003": ("Hexenon-M",),
    "play-hex-004": ("Hexenon-X",),
    "play-hex-005": ("Hexenon-Lite",),
    "play-vel-001": ("Amproxin",),
    "play-vel-002": ("Zaloric",),
    "play-vel-003": ("Zaloric",),
    "play-aet-001": ("Somnirel",),
    "play-aet-002": ("Nuvia",),
    "play-aet-003": ("Focus",),
    "play-kyb-001": ("GridMaster",),
    "play-kyb-002": ("K-Stream",),
    "play-sen-001": ("Lumina",),
    "play-sen-002": ("Sentilink",),
}

FILE_PRODUCTS: dict[str, tuple[str, ...]] = {
    "what_is_hexenon.json": ("Hexenon",),
    "synthetic_sinew_demo.json": ("Hexenon-S",),
    "hexenon_m_surgical_specs.json": ("Hexenon-M",),
    "neuro_linker_diagram.json": ("Hexenon-M",),
    "spinal_bridge_case_study.json": ("Hexenon-M",),
    "ballistic_absorption_data.json": ("Hexenon-X",),
    "hexenon_x_impact_test.json": ("Hexenon-X",),
    "plating_layering_schema.json": ("Hexenon-X",),
    "non_toxic_polymer_standards.json": ("Hexenon-Lite",),
    "amproxin_guide.json": ("Amproxin",),
    "dosage_safety.json": ("Amproxin",),
    "zaloric_moa.json": ("Zaloric",),
    "pain_comp_matrix.json": ("Zaloric",),
    "somnirel_benefits.json": ("Somnirel",),
    "somnirel_cases.json": ("Somnirel",),
    "nuvia_lowdose.json": ("Nuvia",),
    "stress_science.json": ("Focus",),
    "gridmaster_blueprint.json": ("GridMaster",),
    "kstream_v_vorex.json": ("K-Stream",),
    "lumina_ux_guide.json": ("Lumina",),
    "sentilink_ai_speed.json": ("Sentilink",),
}

# Asset JSON file name -> frontend WebP. Direct lookup only.
THUMBNAILS: dict[str, str] = {
    "synthetic_sinew_demo.json": "synthetic_sinew_demo.webp",
    "spinal_bridge_case_study.json": "spinal_bridge_case_study.webp",
    "hexenon_x_impact_test.json": "hexenon_x_impact_test.webp",
    "kstream_v_vorex.json": "kstream_v_vorex.webp",
    "sentilink_ai_speed.json": "sentilink_ai_speed.webp",
    "neuro_linker_diagram.json": "neuro_linker_diagram.webp",
    "plating_layering_schema.json": "plating_layering_schema.webp",
}


def thumbnail_path(file_name: str | None) -> str | None:
    if not file_name:
        return None
    image = THUMBNAILS.get(file_name)
    if not image:
        return None
    return f"/media/{image}"


def company_products(company_id: str) -> tuple[Product, ...]:
    return COMPANY_PRODUCTS.get(company_id, ())


def product_labels(company_id: str) -> list[str]:
    return [product.label for product in company_products(company_id)]


def products_for_play(play_id: str) -> list[str]:
    return list(PLAY_PRODUCTS.get(play_id, ()))


def products_for_file(file_name: str) -> list[str]:
    return list(FILE_PRODUCTS.get(file_name, ()))


def merge_labels(*groups: list[str]) -> list[str]:
    seen: list[str] = []
    for group in groups:
        for label in group:
            if label not in seen:
                seen.append(label)
    return seen

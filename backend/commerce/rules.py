"""Safety rules use structured fields only, never restaurant descriptions."""

from collections.abc import Iterable

from ..mcp.contracts import Diet

_ALLERGEN_ALIASES = {
    "peanuts": "peanut", "tree nuts": "tree_nut", "tree nut": "tree_nut",
    "tree_nuts": "tree_nut", "tree-nut": "tree_nut", "tree-nuts": "tree_nut",
    "milk": "dairy", "eggs": "egg",
    "soybeans": "soy", "soya": "soy", "sesame seeds": "sesame",
    "prawn": "shellfish", "prawns": "shellfish", "shrimp": "shellfish",
}


def normalize_allergens(values: Iterable[str]) -> list[str]:
    normalized = set()
    for value in values:
        name = value.strip().casefold()
        if name in {"nut", "nuts"}:
            # Treat a broad nut restriction (including legacy cart tags) as both categories.
            normalized.update(("peanut", "tree_nut"))
        elif name:
            normalized.add(_ALLERGEN_ALIASES.get(name, name))
    return sorted(normalized)


def matching_allergens(
    dish_allergens: Iterable[str] | None,
    saved_allergens: Iterable[str] = (),
    excluded_allergens: Iterable[str] = (),
) -> list[str]:
    """Combine saved and request restrictions; missing dish data is unknown."""
    if dish_allergens is None:
        raise ValueError("Dish allergen data is missing")
    restrictions = set(normalize_allergens(saved_allergens)) | set(normalize_allergens(excluded_allergens))
    return sorted(set(normalize_allergens(dish_allergens)) & restrictions)


def diet_compatible(veg_type: str | None, jain_friendly: bool | None, diet: Diet | str | None) -> bool:
    if veg_type not in {"veg", "egg", "nonveg"}:
        return False
    if diet is None or diet == Diet.NONVEG:
        return True
    if diet == Diet.VEG:
        return veg_type == "veg"
    if diet == Diet.JAIN:
        return veg_type == "veg" and jain_friendly is True
    if diet == Diet.EGGETARIAN:
        return veg_type in {"veg", "egg"}
    return False

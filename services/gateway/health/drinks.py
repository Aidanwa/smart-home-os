"""Each person's drinks list for one-tap logging (health_profiles.drinks; null = DEFAULTS).

A drink is {"id", "kind", "name", "amount", "serving", "default"}: amount is caffeine in mg per
serving, standard drinks (14 g of alcohol) per serving, glasses of water (8 fl oz) per serving, or
grams of creatine or of protein (protein_intake) per serving (not drinks, but logged the same way).
Logging one saves a sample of amount × servings, labelled with the drink's name.
"""
import re

KINDS = {"caffeine": (1, 1000), "alcohol": (0.1, 10), "water": (0.1, 10), "creatine": (0.5, 30), "protein_intake": (1, 150)}
MAX_DRINKS = 40

DEFAULTS = [
    {"id": "espresso", "kind": "caffeine", "name": "Espresso", "amount": 64, "serving": "shot", "default": True},
    {"id": "drip-coffee", "kind": "caffeine", "name": "Drip coffee", "amount": 95, "serving": "cup", "default": False},
    {"id": "tea", "kind": "caffeine", "name": "Tea", "amount": 47, "serving": "cup", "default": False},
    {"id": "monster", "kind": "caffeine", "name": "Monster", "amount": 150, "serving": "can", "default": False},
    {"id": "celsius", "kind": "caffeine", "name": "Celsius", "amount": 200, "serving": "can", "default": False},
    {"id": "red-bull", "kind": "caffeine", "name": "Red Bull", "amount": 80, "serving": "can", "default": False},
    {"id": "diet-coke", "kind": "caffeine", "name": "Diet Coke", "amount": 46, "serving": "can", "default": False},
    {"id": "beer", "kind": "alcohol", "name": "Beer", "amount": 1, "serving": "can", "default": True},
    {"id": "wine", "kind": "alcohol", "name": "Wine", "amount": 1, "serving": "glass", "default": False},
    {"id": "cocktail", "kind": "alcohol", "name": "Cocktail", "amount": 1.5, "serving": "glass", "default": False},
    {"id": "shot", "kind": "alcohol", "name": "Shot", "amount": 1, "serving": "shot", "default": False},
    {"id": "water-glass", "kind": "water", "name": "Glass", "amount": 1, "serving": "glass", "default": True},
    {"id": "water-bottle", "kind": "water", "name": "Bottle", "amount": 2, "serving": "bottle", "default": False},
    {"id": "creatine-scoop", "kind": "creatine", "name": "Scoop", "amount": 5, "serving": "scoop", "default": True},
    {"id": "protein-shake", "kind": "protein_intake", "name": "Shake", "amount": 25, "serving": "scoop", "default": True},
    {"id": "protein-bar", "kind": "protein_intake", "name": "Protein bar", "amount": 20, "serving": "bar", "default": False},
    {"id": "eggs", "kind": "protein_intake", "name": "Eggs", "amount": 12, "serving": "2 eggs", "default": False},
    {"id": "chicken-breast", "kind": "protein_intake", "name": "Chicken breast", "amount": 30, "serving": "100 g", "default": False},
]
ADDED_LATER = ("water", "creatine", "protein_intake")  # kinds a list saved before they existed gets the defaults of


def of(profile) -> list[dict]:
    if profile is None or profile.drinks is None:
        return [dict(d) for d in DEFAULTS]
    out = [dict(d) for d in profile.drinks]
    for kind in ADDED_LATER:  # also brings them back if every one was removed, which leaves the button useless anyway
        if not any(d.get("kind") == kind for d in out):
            out += [dict(d) for d in DEFAULTS if d["kind"] == kind]
    return out


def check(drinks: list[dict]) -> list[dict]:
    """A cleaned copy, or ValueError saying what's wrong. Each kind ends up with exactly one default
    (the first, if none or several are marked)."""
    if len(drinks) > MAX_DRINKS:
        raise ValueError(f"at most {MAX_DRINKS} drinks")
    out, ids, names = [], set(), set()
    for d in drinks:
        kind = d.get("kind")
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}")
        name = str(d.get("name") or "").strip()
        if not 1 <= len(name) <= 40:
            raise ValueError("a drink needs a name (up to 40 characters)")
        if (kind, name.lower()) in names:
            raise ValueError(f"{name!r} is in the list twice")
        lo, hi = KINDS[kind]
        try:
            amount = float(d.get("amount"))
        except (TypeError, ValueError):
            raise ValueError(f"{name}: the amount must be a number")
        if not lo <= amount <= hi:
            raise ValueError(f"{name}: the amount must be between {lo:g} and {hi:g}")
        did = str(d.get("id") or "").strip() or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "drink"
        if not re.fullmatch(r"[a-z0-9-]{1,40}", did):
            raise ValueError(f"{name}: bad id")
        base, n = did, 2
        while did in ids:
            did, n = f"{base}-{n}", n + 1
        serving = str(d.get("serving") or "").strip()[:20] or None
        ids.add(did)
        names.add((kind, name.lower()))
        out.append({"id": did, "kind": kind, "name": name, "amount": round(amount, 2), "serving": serving,
                    "default": d.get("default") is True})
    for kind in KINDS:
        mine = [d for d in out if d["kind"] == kind]
        marked = [d for d in mine if d["default"]]
        for d in mine:
            d["default"] = False
        if mine:
            (marked[0] if marked else mine[0])["default"] = True
    return out

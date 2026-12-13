"""LARS v12 aim search and date/category applicability, independent of a database."""
from __future__ import annotations

import csv
import gzip
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data"
VALIDITY_CATEGORY = {
    "11": "TAILORED_LEARNING", "25": "1619_EFA", "35": "ADULT_SKILLS",
    "36": "APPRENTICESHIPS", "38": "ADULT_SKILLS", "39": "GROWTH_SKILLS_SHORT_COURSES",
}


@dataclass(frozen=True, slots=True)
class Aim:
    code: str
    title: str
    type_code: str
    effective_from: str
    effective_to: str
    prescribed_he: str


@lru_cache(maxsize=1)
def aims() -> dict[str, Aim]:
    with gzip.open(DATA / "lars_aims_v12.csv.gz", "rt", encoding="utf-8", newline="") as file:
        return {row["LearnAimRef"]: Aim(row["LearnAimRef"], row["LearnAimRefTitle"],
                row["LearnAimRefType"], row["EffectiveFrom"], row["EffectiveTo"], row["EnglPrscID"])
                for row in csv.DictReader(file)}


@lru_cache(maxsize=8)
def validity(category: str) -> dict[str, list[tuple[str, str, str]]]:
    records: dict[str, list[tuple[str, str, str]]] = {}
    with gzip.open(DATA / "lars_validity_v12.csv.gz", "rt", encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            if row["ValidityCategory"] == category:
                records.setdefault(row["LearnAimRef"], []).append((
                    row["StartDate"], row["LastNewStartDate"], row["EndDate"]))
    return records


@lru_cache(maxsize=1)
def standard_aims() -> dict[tuple[str, str], list[tuple[str, str]]]:
    records: dict[tuple[str, str], list[tuple[str, str]]] = {}
    with gzip.open(DATA / "lars_standard_aims_v12.csv.gz", "rt", encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            records.setdefault((row["StandardCode"], row["LearnAimRef"]), []).append(
                (row["EffectiveFrom"], row["EffectiveTo"]))
    return records


@lru_cache(maxsize=1)
def standards() -> dict[str, tuple[str, str, str, str]]:
    with gzip.open(DATA / "lars_standards_v12.csv.gz", "rt", encoding="utf-8", newline="") as file:
        return {row["StandardCode"]: (row["StandardName"], row["EffectiveFrom"],
                row["LastDateStarts"], row["EffectiveTo"]) for row in csv.DictReader(file)}


def _within(value: str, first: str, last: str) -> bool:
    return (not first or value >= first) and (not last or value <= last)


def standard_status(code: str, *, start_date: str, previously_reported: bool = False) -> dict:
    date.fromisoformat(start_date)
    item = standards().get(code)
    if not item:
        return {"valid": False, "reason": "Apprenticeship standard is not in pinned LARS v12"}
    title, first, last_new, last = item
    valid = _within(start_date, first, last) and (previously_reported or not last_new or start_date <= last_new)
    return {"valid": valid, "reason": None if valid else "Standard is outside its LARS start-date validity",
            "title": title}


def aim_status(code: str, *, funding_model: str, start_date: str, previously_reported: bool = False,
               standard_code: str | None = None) -> dict:
    date.fromisoformat(start_date)
    aim = aims().get(code)
    if aim is None:
        return {"valid": False, "reason": "Learning aim reference is not in pinned LARS v12"}
    if not _within(start_date, aim.effective_from, aim.effective_to):
        return {"valid": False, "reason": "Learning aim is outside its LARS effective dates", "aim": aim}
    category = VALIDITY_CATEGORY.get(funding_model)
    if category is None:
        return {"valid": False, "reason": "Funding-model LARS validity is not implemented", "aim": aim}
    periods = validity(category).get(code, [])
    for first, last_new, last in periods:
        if _within(start_date, first, last) and (previously_reported or not last_new or start_date <= last_new):
            return {"valid": True, "reason": None, "aim": aim, "category": category}
    any_periods = validity("ANY").get(code, []) if funding_model == "36" and standard_code else []
    any_valid = any(
        _within(start_date, first, last) and (previously_reported or not last_new or start_date <= last_new)
        for first, last_new, last in any_periods
    )
    if funding_model == "36" and standard_code and any_valid:
        standard = standards().get(standard_code)
        if standard and _within(start_date, standard[1], standard[3]) and (
            previously_reported or not standard[2] or start_date <= standard[2]
        ):
            for first, last in standard_aims().get((standard_code, code), []):
                if _within(start_date, first, last):
                    return {"valid": True, "reason": None, "aim": aim,
                            "category": "STANDARD_AIMS", "standard_code": standard_code}
    return {"valid": False, "reason": f"Learning aim is not valid for {category} on its start date", "aim": aim}


def search(query: str, *, funding_model: str, start_date: str, standard_code: str | None = None,
           limit: int = 30) -> list[dict]:
    query = query.strip().casefold()
    if len(query) < 2:
        return []
    matches = []
    for aim in aims().values():
        if query not in aim.code.casefold() and query not in aim.title.casefold():
            continue
        result = aim_status(aim.code, funding_model=funding_model, start_date=start_date,
                            standard_code=standard_code)
        if result["valid"]:
            matches.append({"code": aim.code, "label": aim.title, "type_code": aim.type_code,
                            "prescribed_he": aim.prescribed_he, "source": "LARS v12"})
            if len(matches) >= limit:
                break
    return matches


def search_standards(query: str, *, start_date: str, limit: int = 30) -> list[dict]:
    """Search the pinned standard table without introducing programme defaults."""
    date.fromisoformat(start_date)
    query = query.strip().casefold()
    exact = standards().get(query) if query.isdecimal() else None
    results = ([{"code": query, "label": exact[0], "source": "LARS v12"}]
               if exact and standard_status(query, start_date=start_date)["valid"] else [])
    if len(query) < 2:
        return results
    for code, (title, _first, _last_new, _last) in standards().items():
        if code == query:
            continue
        if query not in code.casefold() and query not in title.casefold():
            continue
        if standard_status(code, start_date=start_date)["valid"]:
            results.append({"code": code, "label": title, "source": "LARS v12"})
            if len(results) >= limit:
                break
    return results

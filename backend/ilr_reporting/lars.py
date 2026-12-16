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
               standard_code: str | None = None, programme_type: str | None = None,
               restart: bool = False, actual_end_date: str | None = None) -> dict:
    date.fromisoformat(start_date)
    aim = aims().get(code)
    if aim is None:
        return {"valid": False, "reason": "Learning aim reference is not in pinned LARS v12"}
    if not _within(start_date, aim.effective_from, aim.effective_to):
        return {"valid": False, "reason": "Learning aim is outside its LARS effective dates", "aim": aim}
    # 2026/27 LearnAimRef_132 and _114-116 use ANY for funded standards.
    # StandardAims lists associations, not a mandatory component whitelist.
    # Older lookup clients pass the standard code without a programme type.
    standard_programme = funding_model == "36" and (
        programme_type == "25" or (programme_type is None and bool(standard_code)))
    category = "ANY" if standard_programme else VALIDITY_CATEGORY.get(funding_model)
    if category is None:
        return {"valid": False, "reason": "Funding-model LARS validity is not implemented", "aim": aim}
    if standard_programme and standard_code:
        standard = standard_status(standard_code, start_date=start_date, previously_reported=previously_reported)
        if not standard["valid"]:
            return {**standard, "aim": aim}
    periods = validity(category).get(code, [])
    if not periods:
        return {"valid": False, "reason": f"Learning aim has no {category} validity in LARS", "aim": aim}
    # A reported aim is not necessarily a restart. Only RES exempts a new
    # standard start from the last-new-start check, never from the end date.
    exempt = restart if standard_programme and start_date >= "2021-08-01" else previously_reported
    reason = f"Learning aim is not valid for {category} on its start date"
    for first, last_new, last in periods:
        if not _within(start_date, first, last):
            continue
        if not exempt and last_new and start_date > last_new:
            reason = f"Learning start is after the last new start date for {category} ({last_new})"
            continue
        if standard_programme and actual_end_date and last and actual_end_date >= "2020-08-01" and actual_end_date > last:
            reason = f"Actual end date is after the LARS {category} validity end date ({last})"
            continue
        return {"valid": True, "reason": None, "aim": aim, "category": category}
    return {"valid": False, "reason": reason, "aim": aim}


def search(query: str, *, funding_model: str, start_date: str, standard_code: str | None = None,
           programme_type: str | None = None, limit: int = 30) -> list[dict]:
    query = query.strip().casefold()
    if len(query) < 2:
        return []
    if funding_model == "36" and standard_code:
        if not standard_status(standard_code, start_date=start_date)["valid"]:
            return []
        programme_type = programme_type or "25"
    matches = []
    for aim in aims().values():
        if query not in aim.code.casefold() and query not in aim.title.casefold():
            continue
        result = aim_status(aim.code, funding_model=funding_model, start_date=start_date,
                            programme_type=programme_type)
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

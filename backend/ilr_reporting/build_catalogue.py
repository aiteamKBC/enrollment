"""Build the 2026/27 catalogue from pinned DfE pages; run explicitly, never at import."""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path

from lxml import html

ROOT = Path(__file__).resolve().parents[2]
REFERENCES = ROOT / "docs" / "ilr-reference" / "2026-27"
OUTPUT = Path(__file__).parent / "data" / "catalogue_2026_27.json"
EXPECTED = {
    "official-schema.zip": "a19e9933b156cc3908f8f3ac224dcfb068e2ff38ce5e336b72d96638e4c77d3a",
    "validation-rules-v6.csv": "e1e5181da3f7bab81de9b79939c4b10181db6a0263afb0742b75e80e0a6987d3",
    "lars-v12-csv.zip": "b0c65066f59a787ef769359fa20af62fd2608eed756c5ee6985f14b36af21b01",
    "field-pages-snapshot.zip": "4060fcf1ad23c87bfb455cee8a861bfa22dfc9c67b5ab500808ae904bf65e522",
    "child-record-pages-snapshot.zip": "e84c0cca02a64062ad79188bf6472c5e7bb7994f849c02656beb26027e2cccef",
    "remaining-fam-pages-snapshot.zip": "cb125fcba66da6680624c4ef2b39e18aab52ee8276814e1373ab5ed9cb978811",
}


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_sources() -> dict[str, str]:
    checksums = {}
    for name, expected in EXPECTED.items():
        actual = _checksum(REFERENCES / name)
        if actual != expected:
            raise ValueError(f"Pinned ILR source checksum mismatch: {name}")
        checksums[name] = actual
    for archive, manifest in (
        ("field-pages-snapshot.zip", "field-pages-manifest.json"),
        ("child-record-pages-snapshot.zip", "child-record-pages-manifest.json"),
        ("remaining-fam-pages-snapshot.zip", "remaining-fam-pages-manifest.json"),
    ):
        pages = json.loads((REFERENCES / manifest).read_text(encoding="utf-8"))["pages"]
        with zipfile.ZipFile(REFERENCES / archive) as source:
            for page in pages:
                if hashlib.sha256(source.read(page["archive_entry"])).hexdigest() != page["sha256"]:
                    raise ValueError(f"Pinned ILR page checksum mismatch: {page['url']}")
        checksums[archive] = _checksum(REFERENCES / archive)
    return checksums


def _date(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    for pattern in ("%d %b %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"Unknown official date format: {value}")


def _rows(archive: str, entry: str) -> list[dict[str, str]]:
    with zipfile.ZipFile(REFERENCES / archive) as source:
        document = html.fromstring(source.read(entry))
    tables = document.xpath("//table")
    if not tables:
        raise ValueError(f"No code table in {entry}")
    rows = tables[0].xpath(".//tr")
    headers = [cell.text_content().strip() for cell in rows[0].xpath("./th|./td")]
    result = []
    for row in rows[1:]:
        cells = [" ".join(cell.text_content().split()) for cell in row.xpath("./th|./td")]
        if len(cells) >= len(headers):
            result.append(dict(zip(headers, cells)))
    return result


def _options(rows: list[dict[str, str]], source: str, *, parent: str | None = None) -> list[dict]:
    result = []
    for row in rows:
        code = row.get("Code", "").strip()
        title = row.get("Title") or row.get("Definition") or row.get("Grade") or code
        # DfE tables also list reserved ranges; these are never selectable.
        if not code or "unassigned" in title.lower() or re.search(r"\d\s*[-–]\s*\d", code):
            continue
        option = {
            "code": code,
            "label": title,
            "valid_from": _date(row.get("Valid from", "")),
            "valid_to": _date(row.get("Valid to", "")),
            "source": source,
        }
        if parent is not None:
            option["parent"] = parent
        result.append(option)
    return result


def build() -> dict:
    checksums = verify_sources()
    base = "https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/"
    primary = "field-pages-snapshot.zip"
    child = "child-record-pages-snapshot.zip"
    remaining = "remaining-fam-pages-snapshot.zip"
    domains: dict[str, list[dict]] = {}
    fields = {
        "aim_type": ("01-LearningDelivery_field_AimType.html", "LearningDelivery/field/AimType"),
        "funding_model": ("02-LearningDelivery_field_FundModel.html", "LearningDelivery/field/FundModel"),
        "programme_type": ("03-LearningDelivery_field_ProgType.html", "LearningDelivery/field/ProgType"),
        "completion_status": ("04-LearningDelivery_field_CompStatus.html", "LearningDelivery/field/CompStatus"),
        "outcome": ("05-LearningDelivery_field_Outcome.html", "LearningDelivery/field/Outcome"),
        "outcome_grade": ("06-LearningDelivery_field_OutGrade.html", "LearningDelivery/field/OutGrade"),
        "withdrawal_reason": ("07-LearningDelivery_field_WithdrawReason.html", "LearningDelivery/field/WithdrawReason"),
        "fam_type": ("13-LearningDeliveryFAM_field_LearnDelFAMType.html", "LearningDeliveryFAM/field/LearnDelFAMType"),
        "hours_type": ("18-HRSRecord_field_HRSType.html", "HRSRecord/field/HRSType"),
        "financial_type": ("20-AppFinRecord_field_AFinType.html", "AppFinRecord/field/AFinType"),
    }
    for domain, (entry, path) in fields.items():
        domains[domain] = _options(_rows(primary, entry), base + path)
    # The collection-year field page states FM39 starts on 1 August 2026.
    for option in domains["funding_model"]:
        if option["code"] == "39":
            option["valid_from"] = "2026-08-01"
    domains["fam_code"] = []
    attr_entries = {
        "SOF": (primary, "14-LearningDeliveryFAM_field_LearnDelFAMType_attribute_SOF.html"),
        "RES": (primary, "15-LearningDeliveryFAM_field_LearnDelFAMType_attribute_RES.html"),
        "EEF": (primary, "16-LearningDeliveryFAM_field_LearnDelFAMType_attribute_EEF.html"),
        "ACT": (primary, "17-LearningDeliveryFAM_field_LearnDelFAMType_attribute_ACT.html"),
        "LSF": (child, "04-26-27_ilr_entity_LearningDeliveryFAM_field_LearnDelFAMType_attribute_LSF.html"),
        "LDM": (child, "05-26-27_ilr_entity_LearningDeliveryFAM_field_LearnDelFAMType_attribute_LDM.html"),
        **{code: (remaining, f"{code}.html") for code in ("FFI", "ADL", "ALB", "FLN", "DAM", "ACL", "AFL", "EVI")},
    }
    for fam_type, (archive, entry) in attr_entries.items():
        domains["fam_code"].extend(_options(
            _rows(archive, entry), base + f"LearningDeliveryFAM/field/LearnDelFAMType/attribute/{fam_type}",
            parent=fam_type,
        ))
    domains["financial_code"] = []
    for financial_type, entry in {
        "TNP": "21-AppFinRecord_field_AFinType_attribute_TNP.html",
        "PMR": "22-AppFinRecord_field_AFinType_attribute_PMR.html",
        "RIP": "23-AppFinRecord_field_AFinType_attribute_RIP.html",
    }.items():
        domains["financial_code"].extend(_options(
            _rows(primary, entry), base + f"AppFinRecord/field/AFinType/attribute/{financial_type}",
            parent=financial_type,
        ))
    hours_url = base + "HRSRecord/field/HRSCode"
    domains["hours_code"] = [
        {"code": code, "label": label, "valid_from": None, "valid_to": None, "source": hours_url, "parent": "HRS"}
        for code, label in (
            ("1", "Planned off-the-job training hours"), ("2", "T Level planned hours"),
            ("3", "Actual off-the-job training hours"), ("4", "Off-the-job hours removed due to prior learning"),
            ("5", "Tailored Learning course size"), ("6", "Additional ESOL delivery hours"),
        )
    ]
    domains["provider_monitoring_occurrence"] = [
        {"code": code, "label": f"{code} Occurrence", "valid_from": None, "valid_to": None,
         "source": base + "ProviderSpecDeliveryMonitoring/field/ProvSpecDelMonOccur"}
        for code in "ABCD"
    ]
    return {
        "collection_year": "2026-27", "schema_release": "January", "validation_release": "v6",
        "lars_release": "v12", "source_checksums": checksums, "domains": domains,
    }


if __name__ == "__main__":
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(build(), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {OUTPUT}")

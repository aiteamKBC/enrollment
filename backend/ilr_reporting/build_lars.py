"""Create compact deployable LARS search inputs from the verified official ZIP."""
from __future__ import annotations

import csv
import gzip
import io
import zipfile

from .build_catalogue import OUTPUT, REFERENCES, verify_sources

AIM_COLUMNS = ("LearnAimRef", "LearnAimRefTitle", "LearnAimRefType", "EffectiveFrom", "EffectiveTo", "EnglPrscID")
VALIDITY_COLUMNS = ("LearnAimRef", "ValidityCategory", "StartDate", "LastNewStartDate", "EndDate")
STANDARD_COLUMNS = ("StandardCode", "StandardName", "EffectiveFrom", "LastDateStarts", "EffectiveTo")
STANDARD_AIM_COLUMNS = ("StandardCode", "LearnAimRef", "EffectiveFrom", "EffectiveTo")


def _write(source: zipfile.ZipFile, entry: str, columns: tuple[str, ...], target: str) -> None:
    with source.open(entry) as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(columns)
        for row in reader:
            writer.writerow(row[column] for column in columns)
    with (OUTPUT.parent / target).open("wb") as file:
        with gzip.GzipFile(fileobj=file, mode="wb", mtime=0) as compressed:
            compressed.write(buffer.getvalue().encode("utf-8"))


def build() -> None:
    verify_sources()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(REFERENCES / "lars-v12-csv.zip") as source:
        _write(source, "CSV/LearningDelivery.csv", AIM_COLUMNS, "lars_aims_v12.csv.gz")
        _write(source, "CSV/Validity.csv", VALIDITY_COLUMNS, "lars_validity_v12.csv.gz")
        _write(source, "CSV/Standard.csv", STANDARD_COLUMNS, "lars_standards_v12.csv.gz")
        _write(source, "CSV/StandardAims.csv", STANDARD_AIM_COLUMNS, "lars_standard_aims_v12.csv.gz")


if __name__ == "__main__":
    build()
    print("Built deployable LARS v12 indexes")

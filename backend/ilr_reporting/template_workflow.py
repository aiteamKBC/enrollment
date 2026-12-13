"""Pure draft/publication transition plans; persistence must be transactional.

The returned values are plans for a future ORM repository. This module never
stores drafts, versions or learner records, and is not a substitute datastore.
"""
from __future__ import annotations

from copy import deepcopy

from .catalogue import release
from .template_rules import publication_snapshot, validate_template


class TemplateConflict(ValueError):
    pass


class TemplateInvalid(ValueError):
    def __init__(self, validation: dict):
        super().__init__("Template validation failed")
        self.validation = validation


def prepare_draft_save(existing: dict | None, *, expected_revision: int, template: dict) -> dict:
    """Plan an optimistic draft update; incomplete drafts remain allowed."""
    current_revision = existing["revision"] if existing else 0
    if type(expected_revision) is not int or expected_revision != current_revision:
        raise TemplateConflict("Draft changed since it was loaded; reload before saving")
    validation = validate_template(template, stage="draft")
    if any(row["severity"] == "error" for row in validation["issues"]):
        raise TemplateInvalid(validation)
    return {"revision": current_revision + 1, "template": deepcopy(template),
            "validation": validation}


def prepare_publication(draft: dict, *, expected_revision: int, latest_version: int) -> dict:
    """Plan a new immutable version; the repository must lock the programme."""
    if type(expected_revision) is not int or expected_revision != draft.get("revision"):
        raise TemplateConflict("Draft changed since review; reload before publishing")
    if type(latest_version) is not int or latest_version < 0:
        raise ValueError("latest_version must be a non-negative integer")
    template = draft.get("template")
    validation = validate_template(template, stage="publish")
    if not validation["publishable"]:
        raise TemplateInvalid(validation)
    snapshot, digest = publication_snapshot(template)
    metadata = release(snapshot['collection_year'])
    return {"version": latest_version + 1, "based_on_draft_revision": expected_revision,
            "snapshot": snapshot, "snapshot_sha256": digest,
            "validation_release": metadata['validation_release'], "lars_release": metadata['lars_release']}

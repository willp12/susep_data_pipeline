"""What the workflows and Terraform have to agree on, and no tool checks."""

from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent


def test_the_login_that_writes_is_bound_to_the_ingest_workflow() -> None:
    # GCP knows the workflow by its name. If they drift apart, the next ingestion
    # can't log in; if another name gets in, that workflow can write to our tables.
    workflow = (_ROOT / ".github/workflows/ingest.yml").read_text(encoding="utf-8")
    terraform = (_ROOT / "infra/wif.tf").read_text(encoding="utf-8")
    names = re.findall(r"^name: (\S+)$", workflow, re.MULTILINE)
    assert re.findall(r'/attribute\.workflow/([^"]*)"', terraform) == names

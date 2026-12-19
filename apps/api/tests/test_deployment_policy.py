import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
OWNER = "11111111-1111-4111-8111-111111111111"


def validate(partners: str) -> subprocess.CompletedProcess[str]:
    script = ROOT / "scripts" / "validate_access_policy.py"
    return subprocess.run(
        [sys.executable, str(script), "--owner", OWNER, "--partners", partners],
        capture_output=True,
        text=True,
    )


def test_empty_partners_allow_owner_only_access() -> None:
    result = validate("[]")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


def test_partner_policy_accepts_configured_groups() -> None:
    partners = [{"objectId": "22222222-2222-4222-8222-222222222222", "resourceGroups": ["ExampleGroup"]}]
    result = validate(json.dumps(partners))
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == partners


@pytest.mark.parametrize(
    "partners", ["null", "{}", "invalid", json.dumps([{"objectId": OWNER, "resourceGroups": []}])]
)
def test_invalid_partner_policy_is_rejected(partners: str) -> None:
    result = validate(partners)
    assert result.returncode == 1
    assert "Invalid AzureOps access policy" in result.stderr

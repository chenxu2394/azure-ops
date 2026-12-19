"""Run bootstrap up to its confirmation prompt with local stand-ins for Azure and GitHub."""

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SITE = "/subscriptions/sub/resourceGroups/Apps/providers/Microsoft.Web/sites/my-app"
TAGS = {"application": "AzureOps"}
TAKEN = {"nameAvailable": False, "reason": "AlreadyExists"}


def stub(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\nset -eu\n" + body)
    path.chmod(0o755)


@pytest.mark.parametrize(
    ("availability", "sites", "expected"),
    [
        ({"nameAvailable": True}, [], "is available"),
        (TAKEN, [{"id": SITE.upper(), "tags": TAGS}], "Reusing existing"),
        (TAKEN, [], "is unavailable"),
        (TAKEN, [{"id": SITE.replace("Apps", "Other"), "tags": TAGS}], "is unavailable"),
        (TAKEN, [{"id": SITE.replace("/sub/", "/elsewhere/"), "tags": TAGS}], "is unavailable"),
        (TAKEN, [{"id": SITE, "tags": {}}], "is unavailable"),
        ({"nameAvailable": False, "reason": "Invalid", "message": "Invalid name"}, [], "Invalid name"),
        ({"nameAvailable": "true"}, [], "unexpected name availability response"),
        (None, [], "Could not check web app name"),
        (TAKEN, None, "Could not verify the existing AzureOps web app"),
    ],
)
def test_web_app_name_check(tmp_path: Path, availability, sites, expected: str) -> None:
    config = json.loads((ROOT / "infra/deployment.config.example.json").read_text())
    config.update(
        bootstrapResourceGroupName="bootstrap",
        applicationResourceGroupName="apps",
        identityName="deployment",
        azureOpsPlan="plan",
        azureOpsWebApp="overridden-name",
        ownerObjectId="11111111-1111-4111-8111-111111111111",
        partners=[],
    )
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))
    stub(
        tmp_path / "gh",
        """case "$*" in
  "auth status") ;;
  "api repos/test/repo") echo '{"owner":{"id":123},"id":456,"default_branch":"main"}' ;;
  *) echo "Unexpected gh: $*" >&2; exit 1 ;;
esac""",
    )
    stub(
        tmp_path / "az",
        """case "$*" in
  "account show --output json") echo '{"id":"sub","name":"Example subscription"}' ;;
  "rest --method POST --url https://management.azure.com/subscriptions/sub/providers/Microsoft.Web/checknameavailability?"*)
    [[ "$*" == *'--body {"name":"my-app","type":"Microsoft.Web/sites"}'* ]]
    [[ "$AVAILABILITY" != null ]]
    echo "$AVAILABILITY" ;;
  "resource list --subscription sub --resource-type Microsoft.Web/sites --name my-app"*)
    [[ "$SITES" != null ]]
    echo "$SITES" ;;
  *) echo "Unexpected az: $*" >&2; exit 1 ;;
esac""",
    )
    result = subprocess.run(
        [ROOT / "scripts/bootstrap-azure.sh"],
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "DEPLOYMENT_CONFIG": str(config_path),
            "GITHUB_REPOSITORY": "test/repo",
            "GITHUB_BRANCH": "release",
            "AZUREOPS_APP_NAME": "my-app",
            "AVAILABILITY": json.dumps(availability),
            "SITES": json.dumps(sites),
        },
        input="cancel\n",
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "Unexpected" not in result.stderr
    assert expected in result.stdout + result.stderr
    allowed = expected in {"is available", "Reusing existing"}
    assert ("AzureOps bootstrap:" in result.stdout) == allowed
    assert ("Bootstrap cancelled" in result.stderr) == allowed
    if allowed:
        assert "Example subscription (sub)" in result.stdout
        assert "repo:test@123/repo@456:ref:refs/heads/release" in result.stdout

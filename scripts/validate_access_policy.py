"""Validate deployment-supplied AzureOps user access without tenant-specific defaults."""

import argparse
import json
import sys
from uuid import UUID


def normalize_partners(owner_object_id: str, partners_json: str) -> str:
    owner = str(UUID(owner_object_id))
    partners = json.loads(partners_json)
    if not isinstance(partners, list):
        raise ValueError("partners must be a JSON array. Use [] for owner-only access.")

    seen = {owner}
    normalized = []
    for partner in partners:
        if not isinstance(partner, dict) or set(partner) != {"objectId", "resourceGroups"}:
            raise ValueError("each partner needs objectId and resourceGroups")
        object_id = str(UUID(partner["objectId"]))
        if object_id in seen:
            raise ValueError("owner and partner object IDs must be unique")
        seen.add(object_id)
        groups = partner["resourceGroups"]
        if not isinstance(groups, list) or any(
            not isinstance(group, str) or not group.strip() for group in groups
        ):
            raise ValueError("resourceGroups must be an array of nonblank names")
        groups = [group.strip() for group in groups]
        if any(group.startswith("replace-with-") for group in groups):
            raise ValueError("replace placeholder resource group names before bootstrapping")
        if len({group.casefold() for group in groups}) != len(groups):
            raise ValueError("resource group names must be unique per partner")
        normalized.append({"objectId": object_id, "resourceGroups": groups})
    return json.dumps(normalized, separators=(",", ":"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", required=True)
    parser.add_argument("--partners", required=True)
    args = parser.parse_args()
    try:
        print(normalize_partners(args.owner, args.partners))
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        print(f"Invalid AzureOps access policy: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

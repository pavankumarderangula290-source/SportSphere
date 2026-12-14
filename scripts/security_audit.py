"""IAM least-privilege policy & runtime RBAC evaluator for SportSphere (Objective 5)."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.security_service import evaluate_iam_policy_file


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    policy_path = os.path.join(root, "infra", "iam", "ec2_instance_profile_policy.json")
    report = evaluate_iam_policy_file(policy_path)
    print(json.dumps(
        {
            "policy_file": policy_path,
            "status": report["status"],
            "score": report["score"],
            "statements_checked": report["statements_checked"],
            "findings": report["findings"],
        },
        indent=2,
    ))
    return 0 if report["score"] >= 90 else 1


if __name__ == "__main__":
    raise SystemExit(main())

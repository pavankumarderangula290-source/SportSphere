"""IAM least-privilege policy analyzer and runtime security evaluator (Objective 5)."""

from __future__ import annotations

import json
import os


def evaluate_iam_policy_file(policy_path: str) -> dict:
    """Audit an IAM policy JSON document against AWS least-privilege best practices."""
    if not os.path.exists(policy_path):
        return {
            "status": "missing",
            "score": 0,
            "findings": [{"severity": "HIGH", "message": f"Policy file not found: {policy_path}"}],
            "statements_checked": 0,
        }

    with open(policy_path, "r", encoding="utf-8") as fh:
        policy = json.load(fh)

    statements = policy.get("Statement", [])
    if isinstance(statements, dict):
        statements = [statements]

    findings = []
    score = 100

    for idx, stmt in enumerate(statements, start=1):
        sid = stmt.get("Sid", f"Statement-{idx}")
        effect = stmt.get("Effect", "")
        actions = stmt.get("Action", [])
        if isinstance(actions, str):
            actions = [actions]
        resources = stmt.get("Resource", [])
        if isinstance(resources, str):
            resources = [resources]

        if effect == "Allow":
            if "*" in actions or any(a.endswith(":*") for a in actions):
                score -= 25
                findings.append(
                    {
                        "severity": "HIGH",
                        "sid": sid,
                        "message": f"Overly permissive wildcard action detected: {actions}",
                    }
                )
            if "*" in resources:
                # Allow CloudWatch Logs/Metrics or read-only describe only with warning; penalize DynamoDB/SNS wildcard
                is_data_service = any(a.startswith(("dynamodb:", "sns:", "s3:", "iam:")) for a in actions)
                if is_data_service:
                    score -= 30
                    findings.append(
                        {
                            "severity": "CRITICAL",
                            "sid": sid,
                            "message": "Data/messaging service uses Resource='*'; scope strictly to SportSphere ARNs.",
                        }
                    )
                else:
                    score -= 5
                    findings.append(
                        {
                            "severity": "LOW",
                            "sid": sid,
                            "message": "Non-data statement uses Resource='*'; consider scoping if supported.",
                        }
                    )

            # Check DynamoDB table scoping
            if any(a.startswith("dynamodb:") for a in actions):
                for res in resources:
                    if "SportSphere_" not in res:
                        score -= 15
                        findings.append(
                            {
                                "severity": "MEDIUM",
                                "sid": sid,
                                "message": f"DynamoDB resource '{res}' does not match SportSphere_* naming scope.",
                            }
                        )

    if not findings:
        findings.append(
            {
                "severity": "PASS",
                "sid": "AllStatements",
                "message": "All IAM statements follow least-privilege scoping (no wildcard actions or unscoped data ARNs).",
            }
        )

    score = max(0, min(100, score))
    return {
        "status": "compliant" if score >= 90 else ("warning" if score >= 70 else "non_compliant"),
        "score": score,
        "statements_checked": len(statements),
        "findings": findings,
        "policy": policy,
    }

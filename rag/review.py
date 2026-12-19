"""Local operator interface. There are no network endpoints for reviewing or exporting cases."""

import argparse
import json
import sqlite3
from .feedback_store import ACTIONS, CAUSES, Store
from .settings import Settings
from .stage3 import REGISTRY, candidate, eligible


def run(queue, args):
    cmd = args.command
    if cmd == "list":
        return [
            {k: c[k] for k in ("id", "kind", "route", "consent", "state", "suggestion")}
            for c in queue.cases()
            if args.state is None or c["state"] == args.state
        ]
    if cmd == "summary":
        return queue.summary()
    if cmd == "purge":
        queue.purge()
        return {"purged_expired": True}
    if cmd == "delete":
        queue.remove(args.id)
        return {"removed": True}
    if cmd == "export":
        return queue.export()
    if cmd == "verify":
        return {"verified": len(queue.load_stage3(args.sha256))}
    if cmd == "show":
        case = next((c for c in queue.cases() if c["id"] == args.id), None)
        if not case:
            raise ValueError("Unknown or expired report")
    else:
        case = queue.review(
            args.id,
            cmd,
            cause=getattr(args, "cause", None),
            example=getattr(args, "template", None),
            proof=getattr(args, "proof", None),
        )
    result = dict(case=case, next_step=ACTIONS[case.get("cause", case["suggestion"])])
    if case["state"] == "classified":
        result["eligible_templates"] = eligible(case)
    if case["state"] == "proposed":
        result["review_before_approval"] = candidate(case, case["example"])
    return result


def main(argv=None, *, queue=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list").add_argument("--state")
    for cmd in ("summary", "purge", "export"):
        sub.add_parser(cmd)
    sub.add_parser("verify").add_argument("sha256")
    for cmd in ("show", "reject", "resolve", "delete", "approve", "propose", "classify"):
        p = sub.add_parser(cmd)
        p.add_argument("id")
        if cmd == "classify":
            p.add_argument("cause", choices=CAUSES)
        if cmd == "propose":
            p.add_argument("template", choices=sorted(REGISTRY))
        if cmd == "approve":
            p.add_argument("proof", help="SHA-256 of the exact proposed sample after human review")
    args = parser.parse_args(argv)
    try:
        result = run(queue or Store(Settings.load().cache / "feedback"), args)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

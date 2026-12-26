"""Generate release notes from the commits since the last published release."""

import argparse
import json
import os
import re
import subprocess


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], encoding="utf-8")


def version(value: str) -> tuple[int, ...]:
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", value):
        raise SystemExit(f"Expected a stable version like 0.3.2, got {value!r}")
    return tuple(map(int, value.split(".")))


def sections(subjects: list[str], target: str) -> list[str]:
    groups = {"New": [], "Fixes": [], "Maintenance": []}
    for subject in subjects:
        if re.fullmatch(
            rf"build: bump integration version to {re.escape(target)}(?: \(#[0-9]+\))?",
            subject,
        ):
            continue
        kind = re.split(r"[(!:]", subject, maxsplit=1)[0]
        heading = {"feat": "New", "fix": "Fixes"}.get(kind, "Maintenance")
        groups[heading].append(f"- {subject}")

    return [
        f"## {heading}\n\n" + "\n".join(items)
        for heading, items in groups.items()
        if items
    ]


def notes(previous: str, target: str, head: str = "HEAD") -> str:
    if not previous.startswith("v") or version(target) <= version(previous[1:]):
        raise SystemExit(f"{target} must be newer than {previous}")
    git("merge-base", "--is-ancestor", previous, head)
    subjects = git(
        "log",
        "--reverse",
        "--topo-order",
        "--no-merges",
        "--format=%s",
        f"{previous}..{head}",
    ).splitlines()
    parts = sections(subjects, target)
    if not parts:
        raise SystemExit("No changes to release")

    old = json.loads(git("show", f"{previous}:hacs.json"))["homeassistant"]
    new = json.loads(git("show", f"{head}:hacs.json"))["homeassistant"]
    if version(new) > version(old):
        parts.insert(0, f"Requires Home Assistant {new} or newer.")

    repo = os.environ.get("GITHUB_REPOSITORY", "myhades/ha-clash-controller")
    parts.append(
        f"**Full Changelog**: https://github.com/{repo}/compare/{previous}...v{target}"
    )
    return "\n\n".join(parts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", help="Previous release tag, including v")
    parser.add_argument("target", help="Next version, without v")
    args = parser.parse_args()
    print(notes(args.previous, args.target))

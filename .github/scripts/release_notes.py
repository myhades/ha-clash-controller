"""Generate release notes from the commits since the last published release."""

import argparse
import json
import os
import re
import subprocess


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], encoding="utf-8")


NUMBER = r"(?:0|[1-9][0-9]*)"
RELEASE = re.compile(rf"({NUMBER}\.{NUMBER}\.{NUMBER})(?:-(beta|rc)\.({NUMBER}))?")


def version(value: str) -> tuple[int, ...]:
    match = RELEASE.fullmatch(value)
    if not match:
        raise SystemExit(f"Expected X.Y.Z, X.Y.Z-beta.N or X.Y.Z-rc.N, got {value!r}")
    core, stage, number = match.groups()
    rank = {"beta": 0, "rc": 1, None: 2}
    return (*map(int, core.split(".")), rank[stage], int(number or 0))


def sections(subjects: list[str]) -> list[str]:
    groups = {"New": [], "Fixes": [], "Maintenance": []}
    for subject in subjects:
        if re.fullmatch(
            rf"build: bump integration version to v?{RELEASE.pattern}(?: \(#[0-9]+\))?",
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
    target = target.removeprefix("v")
    if not previous.startswith("v") or version(target) <= version(previous[1:]):
        raise SystemExit(f"{target} must be newer than {previous}")
    git("merge-base", "--is-ancestor", previous, head)
    override = os.environ.get("RELEASE_NOTES", "")
    if override.strip():
        return override

    subjects = git(
        "log",
        "--reverse",
        "--topo-order",
        "--no-merges",
        "--format=%s",
        f"{previous}..{head}",
    ).splitlines()
    parts = sections(subjects)
    if not parts:
        raise SystemExit("No changes to release")

    old = json.loads(git("show", f"{previous}:hacs.json"))["homeassistant"]
    new = json.loads(git("show", f"{head}:hacs.json"))["homeassistant"]
    if version(new) > version(old):
        parts.insert(0, f"Requires Home Assistant {new} or newer.")

    notice = os.environ.get("RELEASE_NOTICE", "")
    if notice.strip():
        parts.insert(0, notice.rstrip())

    repo = os.environ.get("GITHUB_REPOSITORY", "myhades/ha-clash-controller")
    parts.append(
        f"**Full Changelog**: https://github.com/{repo}/compare/{previous}...v{target}"
    )
    return "\n\n".join(parts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", help="Previous release tag, including v")
    parser.add_argument("target", help="Next version, with optional v prefix")
    args = parser.parse_args()
    print(notes(args.previous, args.target))

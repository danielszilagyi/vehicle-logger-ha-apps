# SPDX-License-Identifier: AGPL-3.0-or-later
"""Validate packaging release consistency without running vehicle services."""
import os
import re
import subprocess
from pathlib import Path
from urllib.request import urlopen


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def read(path, ref=None):
    if ref:
        return subprocess.check_output(["git", "show", f"{ref}:{path}"], text=True)
    return Path(path).read_text()


def app_version(app, ref=None):
    match = re.search(r'^version: "(\d+\.\d+\.\d+)"$', read(f"{app}/config.yaml", ref), re.M)
    require(match, f"{app}: expected a semantic app version")
    return tuple(map(int, match.group(1).split(".")))


def image(app, ref=None):
    match = re.search(r"^FROM (\S+)$", read(f"{app}/Dockerfile", ref), re.M)
    require(match, f"{app}: expected a single literal FROM image")
    return match.group(1)


def validate_changelog(app, current_image, current_version):
    changelog = read(f"{app}/CHANGELOG.md")
    match = re.match(
        r"# Changelog\n\n<!-- renovate-changelog: (\S+) -->\n\n## (\d+\.\d+\.\d+)\n",
        changelog,
    )
    require(match, f"{app}: expected Renovate image marker and latest changelog heading")
    require(match.group(1) == current_image, f"{app}: changelog image marker differs from Dockerfile")
    require(tuple(map(int, match.group(2).split("."))) == current_version,
            f"{app}: latest changelog heading differs from app version")
    # Only the newest section can document a newly selected image.
    return changelog[match.end():].split("\n## ", 1)[0]


apps = ("teslamate", "grafana", "postgres")
versions = {app: app_version(app) for app in apps}
images = {app: image(app) for app in apps}
latest_entries = {app: validate_changelog(app, images[app], versions[app]) for app in apps}

tag = images["teslamate"].removeprefix("teslamate/teslamate:")
require(re.fullmatch(r"\d+\.\d+\.\d+", tag), "Expected a stable upstream TeslaMate version")
require(images["grafana"] == f"teslamate/grafana:{tag}", "TeslaMate image versions differ")
sources = read("SOURCES.md")
postgres_image = images["postgres"]
require(re.fullmatch(r"postgres:18\.\d+-alpine", postgres_image), "Expected an explicit PostgreSQL 18 minor Alpine tag; major upgrades require manual review")
require(f"| {postgres_image} |" in sources, "PostgreSQL source table differs from Dockerfile")
require(f"for image in teslamate/teslamate:{tag} teslamate/grafana:{tag} {postgres_image};" in sources, "Source build example differs from Dockerfiles")
require(all(ref == postgres_image for ref in re.findall(r"postgres:\d+(?:\.\d+)?-alpine\b", sources)), "Stale PostgreSQL image reference in SOURCES.md")
for reference in (
    f"teslamate/teslamate:{tag}",
    f"teslamate/grafana:{tag}",
    f"tree/v{tag}",
    f"releases/tag/v{tag}",
    f"blob/v{tag}/LICENSE",
    f"blob/v{tag}/NOTICE",
    f"blob/v{tag}/TRADEMARK.md",
    f"pinned to release {tag}",
    f"for image in teslamate/teslamate:{tag} teslamate/grafana:{tag}",
):
    require(reference in sources, f"Missing source reference: {reference}")
require(not re.search(r"teslamate/(?:teslamate|grafana):(?!"+re.escape(tag)+r"\b)\d+\.\d+\.\d+", sources), "Stale image version in SOURCES.md")
require(not re.search(r"teslamate/(?:tree|blob)/v(?!"+re.escape(tag)+r"\b)\d+\.\d+\.\d+", sources), "Stale source version in SOURCES.md")
require(f"pinned to upstream release `{tag}`" in read("README.md"), "README upstream release differs")

for name in ("LICENSE", "NOTICE"):
    with urlopen(f"https://raw.githubusercontent.com/teslamate-org/teslamate/v{tag}/{name}", timeout=30) as response:
        require(response.read() == Path(name).read_bytes(), f"Review upstream {name}: contents differ")

base = os.environ.get("BASE_SHA")
if base:
    for app in apps:
        previous = app_version(app, base)
        current = versions[app]
        require(current >= previous, f"{app}: version decreased")
        if images[app] != image(app, base):
            require(images[app] in latest_entries[app],
                    f"{app}: latest changelog entry must mention the new image {images[app]}")
        # Any runtime packaging change must be published as an app update.
        changed = subprocess.check_output(
            ["git", "diff", "--name-only", base, "HEAD", "--", f"{app}/"],
            text=True,
        ).splitlines()
        runtime = [path for path in changed if Path(path).suffix.lower() not in
                   (".md", ".png", ".jpg", ".jpeg", ".svg", ".webp")]
        if runtime:
            require(current > previous,
                    f"{app}: runtime packaging changed without an app version bump: "
                    + ", ".join(runtime))
print("Packaging release validation passed.")

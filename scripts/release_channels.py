"""Build and validate a stable + optional beta publication plan. No signing keys are read here."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import zipfile

PACKAGE = "com.stillshelf.app"
TAG = re.compile(r"^v(\d+)\.(\d+)(?:\.(\d+))?(?:-(alpha|beta|rc)\.(\d+))?$")


def version(release):
    match = TAG.fullmatch(release.get("tag_name", ""))
    if not match or release.get("draft"):
        return None
    major, minor, patch, channel, number = match.groups()
    if bool(channel) != bool(release.get("prerelease")):
        return None
    return (int(major), int(minor), int(patch or 0),
            {"alpha": 0, "beta": 1, "rc": 2, None: 3}[channel], int(number or 0))


def planned_release(release):
    tag = release["tag_name"]
    name = f"StillShelf-{tag}-fdroid.zip"
    assets = {a["name"]: a for a in release.get("assets", []) if a.get("state", "uploaded") == "uploaded"}
    if tag == "v0.9.2" and name not in assets:
        name = f"StillShelf-{tag}-fdroid.apk"  # Original distribution compatibility.
    if name not in assets:
        raise ValueError(f"{tag} is missing {name}; leaving the deployed repository unchanged")
    asset = assets[name]
    return {"tag": tag, "prerelease": release["prerelease"], "asset": name,
            "assetId": asset.get("id"), "digest": asset.get("digest"),
            "size": asset.get("size"), "updatedAt": asset.get("updated_at")}


def select_releases(releases, requested_tag=""):
    # GitHub --paginate --slurp returns a list of pages; tests may supply a flat list.
    releases = [r for page in releases for r in page] if releases and isinstance(releases[0], list) else releases
    candidates = [(version(r), r) for r in releases if version(r) is not None]
    stable = max((p for p in candidates if not p[1]["prerelease"]), default=None, key=lambda p: p[0])
    if stable is None:
        raise ValueError("No published stable release found; refusing a beta-only repository")
    selected = [planned_release(stable[1])]
    # Betas of an already-stable version must not return after stable promotion.
    beta = max((p for p in candidates if p[1]["prerelease"] and p[0][:3] > stable[0][:3]),
               default=None, key=lambda p: p[0])
    if beta:
        selected.append(planned_release(beta[1]))
    if requested_tag and requested_tag not in {r["tag"] for r in selected}:
        raise ValueError("Requested tag is not the current stable/beta selection; refusing a rollback")
    return {"schema": 1, "stableTag": selected[0]["tag"], "releases": selected}


def extract_assets(plan, downloads, repo):
    repo.mkdir(parents=True, exist_ok=True)
    for release in plan["releases"]:
        asset = downloads / release["asset"]
        if release["size"] is not None and asset.stat().st_size != release["size"]:
            raise ValueError(f"Wrong asset size: {asset.name}")
        digest = release["digest"]
        if digest and digest != "sha256:" + hashlib.sha256(asset.read_bytes()).hexdigest():
            raise ValueError(f"Wrong asset digest: {asset.name}")
        apk = f"StillShelf-{release['tag']}-fdroid.apk"
        if asset.suffix == ".zip":
            with zipfile.ZipFile(asset) as archive:
                if archive.namelist() != [apk] or archive.getinfo(apk).file_size > 512 * 1024 * 1024:
                    raise ValueError(f"Unexpected APK contents in {asset.name}")
                data = archive.read(apk)
        else:
            data = asset.read_bytes()
        (repo / apk).write_bytes(data)


def verified_versions(plan, badging):
    result = []
    for release in plan["releases"]:
        first = (badging / f"{release['tag']}.txt").read_text().splitlines()[0]
        if not first.startswith("package: "):
            raise ValueError("Missing APK package metadata")
        fields = dict(token.split("=", 1) for token in shlex.split(first)[1:])
        code = int(fields["versionCode"])
        if fields["name"] != PACKAGE or fields["versionName"] != release["tag"][1:] or code <= 0:
            raise ValueError(f"APK does not match its release: {release['tag']}")
        result.append({"name": fields["versionName"], "code": code, "beta": release["prerelease"]})
    if len(result) == 2 and result[1]["code"] <= result[0]["code"]:
        raise ValueError("Beta versionCode must be higher than stable; refusing ambiguous update ordering")
    return result


def validate_indexes(versions, repo):
    v2 = json.loads((repo / "index-v2.json").read_text())
    actual = v2["packages"][PACKAGE]["versions"].values()
    indexed = {v["manifest"]["versionCode"]: v for v in actual}
    if set(indexed) != {v["code"] for v in versions}:
        raise ValueError("Index must retain exactly the selected stable and optional beta")
    for expected in versions:
        item = indexed[expected["code"]]
        channels = item.get("releaseChannels", [])
        if item["manifest"]["versionName"] != expected["name"] or channels != (["Beta"] if expected["beta"] else []):
            raise ValueError("Incorrect version name or release channel in generated index")
    if any(v["beta"] for v in versions) and "Beta" not in v2["repo"].get("releaseChannels", {}):
        raise ValueError("Beta channel definition missing from index")
    v1 = json.loads((repo / "index-v1.json").read_text())
    app = next(app for app in v1["apps"] if app["packageName"] == PACKAGE)
    stable = next(v for v in versions if not v["beta"])
    if int(app["suggestedVersionCode"]) != stable["code"]:
        raise ValueError("Stable must remain the recommended update in the compatibility index")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["select", "extract", "metadata", "validate"])
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--releases", type=Path)
    parser.add_argument("--deployed", type=Path)
    parser.add_argument("--requested-tag", default="")
    parser.add_argument("--downloads", type=Path)
    parser.add_argument("--repo", type=Path, default=Path("repo"))
    parser.add_argument("--badging", type=Path)
    parser.add_argument("--metadata", type=Path)
    args = parser.parse_args()
    if args.command == "select":
        plan = select_releases(json.loads(args.releases.read_text()), args.requested_tag)
        deployed = json.loads(args.deployed.read_text()) if args.deployed and args.deployed.exists() else None
        changed = plan != deployed or os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        args.plan.write_text(json.dumps(plan, indent=2) + "\n")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                out.write(f"publish={str(changed).lower()}\nstable_tag={plan['stableTag']}\n")
        print(json.dumps({"publish": changed, "stable": plan["stableTag"],
                          "beta": next((r["tag"] for r in plan["releases"] if r["prerelease"]), None)}))
        return
    plan = json.loads(args.plan.read_text())
    if args.command == "extract":
        extract_assets(plan, args.downloads, args.repo)
        return
    versions = verified_versions(plan, args.badging)
    if args.command == "metadata":
        import yaml
        data = yaml.safe_load(args.metadata.read_text())
        stable = next(v for v in versions if not v["beta"])
        data.update(CurrentVersion=stable["name"], CurrentVersionCode=stable["code"])
        args.metadata.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    else:
        validate_indexes(versions, args.repo)
        print("Verified: stable recommended; selected beta is opt-in only")


if __name__ == "__main__":
    main()

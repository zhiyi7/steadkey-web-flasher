"""Synchronize the latest and immediately preceding stable signed releases."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
import shutil

REPO = "zhiyi7/steadkey"
TARGETS = {("esp32-s3", 4), ("esp32-s3", 8), ("rp2350-zero", 2), ("rp2350-zero", 4)}


def stable_version(tag):
    match = re.fullmatch(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", tag)
    return tuple(map(int, match.groups())) if match else None


def selected_tags(releases):
    stable = {r["tagName"]: stable_version(r["tagName"]) for r in releases}
    stable = {tag: version for tag, version in stable.items() if version is not None}
    if not stable:
        return []
    latest = next((r["tagName"] for r in releases
                   if r.get("isLatest") and r["tagName"] in stable), None)
    latest = latest or max(stable, key=stable.get)
    older = [tag for tag, version in stable.items() if version < stable[latest]]
    return [latest] + ([max(older, key=stable.get)] if older else [])


def sync_release(dl, out, tag):
    rm = json.loads((dl / "release-manifest.json").read_text())
    if rm.get("schema_version") != 1 or rm.get("version") != tag or rm.get("channel", "stable") != "stable":
        raise ValueError(f"{tag}: unexpected release manifest")
    fw = out / "firmware" / tag
    fw.mkdir(parents=True, exist_ok=True)
    builds, seen = [], set()
    for b in rm["builds"]:
        if b.get("signed") is not True or b.get("identity") != "steadkey":
            continue
        target = b["board"], b["flash_mib"]
        if target not in TARGETS or target in seen:
            raise ValueError(f"{tag}: unexpected or duplicate signed target {target}")
        seen.add(target)
        expected = {"bootloader": 0, "partition_table": 0xF000, "app": 0x10000} if target[0] == "esp32-s3" else {"uf2": None}
        files = []
        for f in b["files"]:
            name = f["name"]
            if not isinstance(name, str) or Path(name).name != name or not name.startswith(f"steadkey-{tag}-"):
                raise ValueError(f"{tag}: invalid firmware asset name")
            data = (dl / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != f["sha256"].lower():
                raise ValueError(f"{tag}: SHA-256 mismatch for {name}")
            role = f["role"]
            if role not in expected or expected.pop(role) != f.get("address"):
                raise ValueError(f"{tag}: unexpected file role or address: {name}")
            shutil.copy2(dl / name, fw / name)
            files.append({**f, "url": f"./firmware/{tag}/{name}"})
        if expected:
            raise ValueError(f"{tag}: missing files for {target}: {expected}")
        builds.append({**b, "files": files})
    if seen != TARGETS:
        raise ValueError(f"{tag}: missing signed firmware targets: {TARGETS - seen}")
    return {"version": tag, "channel": "stable", "commit": rm["commit"], "builds": builds}, rm["built_at_utc"]


def build_manifest(out, downloaded, tags, published_dates):
    releases = []
    updated_at = None
    for tag in tags:
        release, built_at = sync_release(downloaded / tag, out, tag)
        release["published_at_utc"] = published_dates[tag]
        releases.append(release)
        if updated_at is None:
            updated_at = built_at
    return {
        "schema_version": 1,
        "updated_at": updated_at,
        "default_channel": "stable",
        "note_i18n": {
            "en": "Community-signed firmware synced from GitHub Releases. The latest release is recommended.",
            "zh": "已从 GitHub Releases 自动同步社区签名固件，推荐使用最新发行版。"
        },
        "identities": [{
            "id": "steadkey",
            "label": "SteadKey Open-Source Default",
            "label_en": "SteadKey Open-Source Default",
            "label_zh": "SteadKey 开源默认身份",
            "requires_disclaimer": False,
        }],
        "releases": releases,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--download-dir", type=Path, default=Path("release-dl"))
    parser.add_argument("--output", type=Path, default=Path(".firmware-assets"))
    args = parser.parse_args()
    releases = json.loads(subprocess.check_output([
        "gh", "release", "list", "--repo", REPO, "--limit", "100",
        "--exclude-drafts", "--exclude-pre-releases", "--json", "tagName,isLatest,publishedAt",
    ], text=True))
    tags = selected_tags(releases)
    if not tags:
        print("No stable release available; skipping deployment.")
        return
    for tag in tags:
        dl = args.download_dir / tag
        dl.mkdir(parents=True, exist_ok=True)
        subprocess.run(["gh", "release", "download", tag, "--repo", REPO,
                        "--dir", str(dl), "--pattern", "release-manifest.json",
                        "--pattern", "*-signed*"], check=True)
    published_dates = {r["tagName"]: r["publishedAt"] for r in releases if r["tagName"] in tags}
    manifest = build_manifest(args.output, args.download_dir, tags, published_dates)
    shutil.copy2("firmware-headers", args.output / "_headers")
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    print(f"Synced signed firmware releases: {', '.join(tags)}.")


if __name__ == "__main__":
    main()

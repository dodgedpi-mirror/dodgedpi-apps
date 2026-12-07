"""Mirror the official Google Play builds of Discord and Roblox into GitHub releases + apps.json."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = "dodgedpi-mirror/dodgedpi-apps"
APPS = {"com.discord": ("discord", "Discord"), "com.roblox.client": ("roblox", "Roblox")}
ABIS = {"arm64-v8a": "px_9a", "armeabi-v7a": "sm_a13_5g"}
ALLOWED = {
    "com.discord": {"3c39d23cf9367849a5c699395647fe0e5bfea5a1f1f40d8c717ddc70f8bfa113"},
    "com.roblox.client": {
        "2bebd189e8d3106401347056c93d045b61e20e22d0c3cbed85474aeb00a3d12a",
        "44932ea35a17a267372d71b54d1a0cb3da0dca5113e94406ae2fe18090ba1477",
    },
}
INDEX = Path("apps.json")


# ---- pure part ----

def check_parts(pkg, infos, allowed):
    """Raise ValueError unless every part is `pkg`, officially signed and one version. Returns (code, name)."""
    codes = {i["version_code"] for i in infos}
    if len(codes) != 1:
        raise ValueError(f"{pkg}: mixed version codes {sorted(codes)}")
    for i in infos:
        if i["package"] != pkg:
            raise ValueError(f"{pkg}: part belongs to {i['package']}")
        if not i["certs"] or not i["certs"] <= allowed[pkg]:
            raise ValueError(f"{pkg}: part not signed by an official key")
    name = next((i["version_name"] for i in infos if i["version_name"]), "")
    return codes.pop(), name


def merge_index(old, fresh):
    """Apply fresh builds (None = keep old). Returns (new_index, changed)."""
    new = json.loads(json.dumps(old))
    changed = False
    for (pkg, abi), build in fresh.items():
        app = next((a for a in new["apps"] if a["package"] == pkg), None)
        if app is None:
            if build is None:
                continue
            app = {"package": pkg, "name": APPS[pkg][1], "abis": {}}
            new["apps"].append(app)
        have = app["abis"].get(abi)
        if build is None or (have and have["versionCode"] == build["versionCode"]):
            continue
        app["abis"][abi] = build
        changed = True
    return new, changed


def unreferenced_tags(index_refs, tags):
    return [t for t in tags if re.match(r"^(discord|roblox)-", t) and t not in index_refs]


# ---- side effects ----

def run(*args, **kw):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kw)


def tool(name):
    base = Path(os.environ["ANDROID_HOME"]) / "build-tools"
    newest = max((d for d in base.iterdir() if d.is_dir()), key=lambda d: [int(x) for x in re.findall(r"\d+", d.name)])
    return str(newest / name)


def parse_badging(text):
    m = re.search(r"package: name='([^']*)' versionCode='(\d+)'(?: versionName='([^']*)')?", text)
    if not m:
        raise ValueError("no package line in badging")
    return m.group(1), int(m.group(2)), m.group(3) or ""


def part_info(apk):
    certs = run(tool("apksigner"), "verify", "--print-certs", str(apk)).stdout
    badging = run(tool("aapt2"), "dump", "badging", str(apk)).stdout
    package, code, name = parse_badging(badging)
    return dict(
        package=package, version_code=code, version_name=name,
        certs={c.lower() for line in certs.splitlines() if "Source Stamp" not in line
               for c in re.findall(r"certificate SHA-256 digest: ([0-9a-fA-F]{64})", line)},
    )


def download(pkg, profile, tmp):
    # Credentials only travel as subprocess args; stderr is never printed (it could echo them).
    run("apkeep", "-d", "google-play", "-e", os.environ["PLAY_EMAIL"], "-t", os.environ["PLAY_AAS_TOKEN"],
        "--accept-tos", "-o", f"split_apk=true,device={profile},locale=tr_TR", "-a", pkg, str(tmp))
    parts = []
    for apk in sorted((tmp / pkg).glob("*.apk")):
        name = "base.apk" if apk.name == f"{pkg}.apk" else apk.name.removeprefix(f"{pkg}.")
        apk.rename(apk.with_name(name))
        parts.append(apk.with_name(name))
    return parts


def fetch(pkg, abi, old_code):
    """Download + verify + release one build. Returns the apps.json build, or None if unchanged."""
    short = APPS[pkg][0]
    with tempfile.TemporaryDirectory() as t:
        parts = download(pkg, ABIS[abi], Path(t))
        code, name = check_parts(pkg, [part_info(p) for p in parts], ALLOWED)
        if code == old_code:
            return None
        tag = f"{short}-{abi}-{code}"
        subprocess.run(["gh", "release", "delete", tag, "--cleanup-tag", "-y"], capture_output=True)  # stale half-run
        run("gh", "release", "create", tag, "--latest=false", "--title", tag, "--notes", f"{name} ({abi})",
            *map(str, parts))
        return {"versionCode": code, "versionName": name, "parts": [
            {"name": p.name, "url": f"https://github.com/{REPO}/releases/download/{tag}/{p.name}",
             "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "size": p.stat().st_size}
            for p in parts]}


def main():
    old = json.loads(INDEX.read_text("utf-8")) if INDEX.exists() else {"apps": []}
    fresh, failed = {}, False
    for pkg in APPS:
        for abi in ABIS:
            app = next((a for a in old["apps"] if a["package"] == pkg), {})
            old_code = app.get("abis", {}).get(abi, {}).get("versionCode")
            try:
                fresh[(pkg, abi)] = fetch(pkg, abi, old_code)
                print(f"{pkg} {abi}: {'new build' if fresh[(pkg, abi)] else 'up to date'}")
            except (ValueError, subprocess.CalledProcessError, OSError) as e:
                fresh[(pkg, abi)] = None
                failed = True
                # Never print e for subprocess errors: the command line holds the credentials.
                print(f"{pkg} {abi}: FAILED ({type(e).__name__}"
                      f"{': ' + str(e) if isinstance(e, ValueError) else ''})")
    new, changed = merge_index(old, fresh)
    if changed:
        INDEX.write_text(json.dumps(new, indent=2) + "\n", "utf-8", newline="\n")
        bot = ["-c", "user.name=github-actions[bot]", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com"]
        run("git", "add", "apps.json")
        run("git", *bot, "commit", "-m", "chore: update mirrored apps")
        run("git", "push", "origin", "HEAD:main")
    refs = {f"{APPS[a['package']][0]}-{abi}-{b['versionCode']}" for a in new["apps"] for abi, b in a["abis"].items()}
    tags = run("gh", "release", "list", "--limit", "200", "--json", "tagName", "-q", ".[].tagName").stdout.split()
    for tag in unreferenced_tags(refs, tags):
        run("gh", "release", "delete", tag, "--cleanup-tag", "-y")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

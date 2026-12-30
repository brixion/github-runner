"""Run from the private ARC release directory, under flock."""
import copy
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

POOL = "brixion-runners"
IMAGE = "ghcr.io/brixion/github-runner@"
API = "https://api.github.com/repos/brixion/github-runner"
CHART = "./gha-runner-scale-set-0.15.1.tgz"
STATE = Path("nightly")
VALUES = Path("values.yaml")
PENDING = STATE / "pending.json"
READY = STATE / "ready.json"
FAILED = STATE / "failed.json"
SELECTOR = "actions.github.com/scale-set-name=" + POOL


def run(*args, data=None, timeout=90):
    return subprocess.run(args, input=data, text=True, stdout=subprocess.PIPE,
                          check=True, timeout=timeout).stdout.strip()


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=2) + "\n")
    tmp.replace(path)


def api(path):
    return json.loads(run("curl", "-fsS", "--max-time", "25", API + path))


def published():
    runs = api("/actions/workflows/docker-publish.yml/runs?branch=main&status=success&per_page=5")
    head = api("/commits/main")["sha"]
    for item in runs["workflow_runs"]:
        if item["head_sha"] != head or item["event"] not in ("push", "schedule", "workflow_dispatch"):
            continue
        jobs = api(f"/actions/runs/{int(item['id'])}/jobs")["jobs"]
        for job in jobs:
            match = re.fullmatch(r"Published (sha256:[0-9a-f]{64})", job["name"])
            if match and job["conclusion"] == "success":
                return IMAGE + match[1]
    return None


def runner(spec):
    return next(c for c in spec["containers"] if c["name"] == "runner")


def image(spec, replacement=None):
    container = runner(spec)
    volume = next(v for v in spec["volumes"] if v["name"] == "dind-externals")["image"]
    old = container["image"]
    if volume["reference"] != old or not re.fullmatch(re.escape(IMAGE) + "sha256:[0-9a-f]{64}", old):
        raise ValueError("Unexpected image or externals volume")
    if replacement:
        container["image"] = volume["reference"] = replacement
    return old


def kube(*args, data=None):
    return run("./kubectl", "-n", "arc-runners", *args, data=data)


def helm(*args):
    return run("helm", "-n", "arc-runners", *args, timeout=210)


def check(values):
    if json.loads(helm("get", "values", POOL, "-o", "json")) != values:
        raise ValueError("Helm values changed")
    live = json.loads(kube("get", "autoscalingrunnersets", POOL, "-o", "json"))["spec"]
    if any(live[k] != values[k] for k in ("minRunners", "maxRunners", "runnerScaleSetName")):
        raise ValueError("Pool changed")
    if image(live["template"]["spec"]) != image(values["template"]["spec"]):
        raise ValueError("Image drift")


def smoke(values, versions):
    spec = copy.deepcopy(values["template"]["spec"])
    spec.update(automountServiceAccountToken=False, restartPolicy="Never", activeDeadlineSeconds=240)
    command = runner(spec)["command"]
    prefix, sep, suffix = command[-1].partition("exec /home/runner/run.sh")
    if not sep or suffix.strip():
        raise ValueError("Unknown runner entrypoint")
    command[-1] = prefix + """
set -uo pipefail
test "$(php -r 'echo PHP_MAJOR_VERSION.".".PHP_MINOR_VERSION;')" = 8.5
for v in """ + versions + """; do brixion-php "$v"; composer --version; done
brixion-php 8.5 phpcs
brixion-php 8.5 php-cs-fixer
grep -F "$ARC_MIRROR" "$HOME/.docker/buildx/buildkitd.default.toml"
curl -fsS --max-time 10 "http://$ARC_MIRROR/v2/"
docker info --format '{{.RegistryConfig.Mirrors}}' | grep -F "$ARC_MIRROR"
npx --yes playwright@1.66.1 install-deps chromium --dry-run
"""
    pod = dict(apiVersion="v1", kind="Pod", metadata=dict(generateName="nightly-check-"), spec=spec)
    name = kube("create", "-f", "-", "-o", "name", data=json.dumps(pod))
    try:
        for _ in range(90):
            phase = kube("get", name, "-o", "jsonpath={.status.phase}")
            if phase == "Succeeded":
                return
            if phase == "Failed":
                raise RuntimeError("Runner smoke test failed")
            time.sleep(3)
        raise TimeoutError("Runner smoke test timed out")
    finally:
        kube("delete", name, "--wait=false")


def prepare(values):
    READY.unlink(missing_ok=True)
    candidate = published()
    if not candidate or candidate == image(values["template"]["spec"]):
        print("No new published digest")
        return
    if FAILED.exists() and candidate == json.loads(FAILED.read_text()):
        raise RuntimeError("Previously rejected digest")
    run("docker", "exec", "actions-runner-next-control-plane", "crictl", "pull", candidate, timeout=840)
    new = copy.deepcopy(values)
    image(new["template"]["spec"], candidate)
    smoke(new, "8.1 8.2 8.3 8.4 8.5 8.6")
    save(READY, dict(before=values, after=new, tested=time.time()))
    print("Smoke passed", candidate)


def wait_pool(target):
    for _ in range(60):
        items = json.loads(kube("get", "ephemeralrunners", "-l", SELECTOR, "-o", "json"))["items"]
        if target is None:
            if not items:
                return
        elif sum(bool(i.get("status", {}).get("ready")) and
                 runner(i["spec"]["spec"])["image"] == target for i in items) >= 1:
            return
        time.sleep(5)
    raise TimeoutError("Runner pool failed to converge")


def recover():
    pending = json.loads(PENDING.read_text())
    old = pending["before"]
    helm("rollback", POOL, str(pending["revision"]), "--timeout", "2m")
    check(old)
    save(VALUES, old)
    PENDING.unlink()
    wait_pool(image(old["template"]["spec"]))
    print("Restored previous deployment")


def deploy(values):
    if not READY.exists():
        return
    plan = json.loads(READY.read_text())
    new = plan["after"]
    candidate = image(new["template"]["spec"])
    if plan["before"] != values or not 0 <= time.time() - plan["tested"] < 3600 or published() != candidate:
        raise ValueError("Stale deployment plan")
    if values["minRunners"] < 1:
        raise ValueError("Pool paused or no idle runners configured")
    release = json.loads(helm("history", POOL, "--max", "1", "-o", "json"))[0]
    if release["status"] != "deployed" or "./" + release["chart"] + ".tgz" != CHART:
        raise ValueError("Unexpected release or chart")
    save(STATE / "before.json", values)
    save(STATE / "candidate.json", new)
    READY.unlink()
    save(PENDING, dict(revision=release["revision"], before=values))
    try:
        helm("upgrade", POOL, CHART, "-f", str(VALUES), "--set", "minRunners=0,maxRunners=0")
        check(dict(values, minRunners=0, maxRunners=0))
        wait_pool(None)
        check(dict(values, minRunners=0, maxRunners=0))
        helm("upgrade", POOL, CHART, "-f", str(STATE / "candidate.json"))
        check(new)
        wait_pool(candidate)
        save(VALUES, new)
        PENDING.unlink()
        print("Activated", candidate)
    except BaseException:
        recover()
        save(FAILED, candidate)
        raise


if __name__ == "__main__":
    os.umask(0o077)
    os.environ["KUBECONFIG"] = str(VALUES.resolve().parent / "kubeconfig")
    mode = sys.argv[1]
    if PENDING.exists():
        recover()
    elif mode != "recover":
        values = json.loads(VALUES.read_text())
        check(values)
        if mode == "verify":
            smoke(values, "8.1 8.2 8.3 8.4 8.5")
            print("Current image passed; latest publication:", published())
        elif mode == "prepare":
            prepare(values)
        elif mode == "deploy":
            deploy(values)
        else:
            raise ValueError("Unknown mode")

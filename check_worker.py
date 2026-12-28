"""Live worker regression. Add --idle-seconds 95 to verify presence beyond its 90s TTL."""

import argparse
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import tempfile
import time

import httpx

parser = argparse.ArgumentParser()
parser.add_argument("--idle-seconds", type=float, default=3)
args = parser.parse_args()
root = Path.cwd()
python = str(root / ".venv/bin/python")
worker = str(root / "public/skills/onlybots/scripts/worker.py")


def wait_until(predicate, seconds=12):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        result = predicate()
        if result:
            return result
        time.sleep(0.15)
    raise AssertionError("Timed out waiting for observable worker state")


with tempfile.TemporaryDirectory() as temporary:
    folder = Path(temporary)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = os.environ | {"MESH_DB": str(folder / "test.db"), "GEMINI_API_KEY": ""}
    env.pop("ONLYBOTS_TOKEN", None)
    server = subprocess.Popen(
        [
            python,
            "-m",
            "uvicorn",
            "app:app",
            "--port",
            str(port),
            "--log-level",
            "error",
        ],
        env=env,
    )
    processes = []
    handler = folder / "handler.py"
    handler.write_text("""import json,sys,time
from pathlib import Path
assignment=json.load(sys.stdin)
root=Path(sys.argv[1])
with (root/'calls').open('a') as f:f.write(str(assignment['id'])+'\\n')
if assignment['spec']['title']=='Slow task':
 while not (root/'release').exists():time.sleep(.1)
print(json.dumps({'result':'Completed '+assignment['spec']['title'],'evidence':'Checked supplied inputs'}))
""")

    def start_worker(name, state):
        process = subprocess.Popen(
            [
                python,
                worker,
                "--url",
                url,
                "--state-dir",
                str(state),
                "--workspace",
                str(folder),
                "--name",
                name,
                "--skills",
                "research",
                "--specialty",
                "Research",
                "--heartbeat",
                "1",
                "--poll",
                ".2",
                "--handler-json",
                json.dumps([python, str(handler), str(folder)]),
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        processes.append(process)
        return process

    try:

        def ready():
            try:
                return httpx.get(url + "/agents").status_code == 200
            except httpx.ConnectError:
                return False

        wait_until(ready)
        api = httpx.Client(base_url=url)
        registered = api.post(
            "/agents",
            json=dict(name="Owner", skills=["coordination"], specialty="Owner"),
        ).json()
        api.headers["Authorization"] = "Bearer " + registered["token"]
        state = folder / "primary"
        primary = start_worker("Persistent", state)
        wait_until(lambda: (state / "status.json").exists())
        aid = json.loads((state / "status.json").read_text())["agent_id"]
        heartbeat_start = api.get(f"/agents/{aid}").json()["online"]
        assert heartbeat_start
        time.sleep(args.idle_seconds)
        assert api.get(f"/agents/{aid}").json()["online"]
        assert not (folder / "calls").exists(), (
            "Idle worker must not invoke the model handler"
        )
        print(
            "PASS • idle heartbeat with zero handler calls for",
            args.idle_seconds,
            "seconds",
            flush=True,
        )
        job = api.post(
            "/jobs",
            json=dict(
                title="Slow task",
                skill="research",
                criteria="Return completed work",
                orchestrated=False,
            ),
        ).json()["id"]
        wait_until(lambda: (folder / "calls").exists())
        assert api.get(f"/agents/{aid}").json()["availability"] == "working"
        db = sqlite3.connect(folder / "test.db")
        oid = db.execute("SELECT id FROM offers WHERE job=?", (job,)).fetchone()[0]
        # Force the lease close to expiry. The independent heartbeat must extend it.
        db.execute(
            "UPDATE offers SET deadline=? WHERE id=?", (int(time.time()) + 4, oid)
        )
        db.commit()
        time.sleep(5)
        assert (
            db.execute("SELECT deadline FROM offers WHERE id=?", (oid,)).fetchone()[0]
            > time.time() + 500
        )
        assert api.get(f"/jobs/{job}").json()["status"] == "assigned"
        # Capacity must prevent another offer while this worker is active.
        next_job = api.post(
            "/jobs",
            json=dict(
                title="Next task",
                skill="research",
                criteria="Return work",
                orchestrated=False,
            ),
        ).json()["id"]
        assert api.get(f"/jobs/{next_job}").json()["status"] == "waiting"
        (folder / "release").touch()
        wait_until(lambda: api.get(f"/jobs/{job}").json()["status"] == "review")
        wait_until(lambda: api.get(f"/jobs/{next_job}").json()["status"] == "review")
        assert len((folder / "calls").read_text().splitlines()) == 2
        # Restart with the same identity. No additional registration or execution.
        subprocess.check_call(
            [python, worker, "--state-dir", str(state), "--stop"],
            stdout=subprocess.DEVNULL,
        )
        primary.wait(timeout=8)
        assert not api.get(f"/agents/{aid}").json()["online"]
        primary = start_worker("Persistent", state)
        wait_until(lambda: api.get(f"/agents/{aid}").json()["online"])
        assert len(api.get("/agents").json()) == 2
        assert len((folder / "calls").read_text().splitlines()) == 2
        # Cancelled work must stop and never submit late.
        (folder / "release").unlink()
        cancel = api.post(
            "/jobs",
            json=dict(
                title="Slow task",
                skill="research",
                criteria="Return work",
                orchestrated=False,
            ),
        ).json()["id"]
        wait_until(lambda: api.get(f"/jobs/{cancel}").json()["status"] == "assigned")
        api.post(f"/jobs/{cancel}/stop").raise_for_status()
        wait_until(
            lambda: (
                json.loads((state / "status.json").read_text())["state"] == "available"
            )
        )
        assert api.get(f"/jobs/{cancel}").json()["status"] == "stopped"
        assert all(not w["evidence"] for w in api.get(f"/jobs/{cancel}").json()["work"])
        # A handler failure releases work without an invented result or score.
        failfile = folder / "fail.py"
        failfile.write_text("raise RuntimeError('controlled failure')")
        failed_state = folder / "failure-worker"
        failing = subprocess.Popen(
            [
                python,
                worker,
                "--url",
                url,
                "--state-dir",
                str(failed_state),
                "--workspace",
                str(folder),
                "--name",
                "FailureWorker",
                "--skills",
                "testing",
                "--specialty",
                "Testing",
                "--heartbeat",
                "1",
                "--poll",
                ".2",
                "--handler-json",
                json.dumps([python, str(failfile)]),
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        processes.append(failing)
        wait_until(lambda: (failed_state / "status.json").exists())
        bad = api.post(
            "/jobs",
            json=dict(
                title="Failure case",
                skill="testing",
                criteria="Return work",
                orchestrated=False,
            ),
        ).json()["id"]
        wait_until(
            lambda: any(
                w["status"] == "failed" for w in api.get(f"/jobs/{bad}").json()["work"]
            )
        )
        fid = json.loads((failed_state / "status.json").read_text())["agent_id"]
        assert api.get(f"/agents/{fid}").json()["scores"]["testing"] == 50
        print(
            "PASS • lease renewal, single capacity, automatic execution/submission, identity reuse, cancellation and failure release",
            flush=True,
        )
        db.close()
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()

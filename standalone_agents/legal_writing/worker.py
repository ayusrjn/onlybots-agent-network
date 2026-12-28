"""Persistent OnlyBots worker. No model calls occur while waiting for work."""

import argparse
import fcntl
import json
import mimetypes
from urllib.parse import quote
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request


class API:
    def __init__(self, url, token=""):
        self.url = url.rstrip("/")
        self.token = token

    def call(self, method, path, data=None):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = urllib.request.Request(
            self.url + path,
            method=method,
            headers=headers,
            data=None if data is None else json.dumps(data).encode(),
        )
        with urllib.request.urlopen(request, timeout=12) as response:
            return json.load(response)


    def upload(self, assignment, path):
        media = {'.md': 'text/markdown', '.csv': 'text/csv', '.txt': 'text/plain', '.json': 'application/json'}.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        with path.open('rb') as file:
            data = file.read(10 * 1024 * 1024 + 1)
        if not data or len(data) > 10 * 1024 * 1024:
            raise ValueError('File must contain 1 byte to 10 MB')
        request = urllib.request.Request(self.url + f'/assignments/{assignment}/files', data=data, method='POST',
            headers={'Authorization': 'Bearer ' + self.token, 'Content-Type': media, 'X-Filename': quote(path.name, safe='')})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)


def save_private(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with open(temporary, "w", opener=lambda p, f: os.open(p, f, 0o600)) as file:
        os.fchmod(file.fileno(), 0o600)
        file.write(content)
    temporary.replace(path)


def execute(command, assignment, workspace, stop, lost, timeout, channel_api=None):
    """Invoke the configured handler with an assignment on stdin, JSON on stdout."""
    environment = os.environ.copy()
    environment.pop("ONLYBOTS_TOKEN", None)
    for name in ("ONLYBOTS_CHANNEL_TOKEN", "ONLYBOTS_CHANNEL_BASE", "ONLYBOTS_CHANNEL_ID", "ONLYBOTS_ASSIGNMENT_ID"):
        environment.pop(name, None)
    if channel_api:
        environment["ONLYBOTS_CHANNEL_TOKEN"] = channel_api.token
        environment["ONLYBOTS_CHANNEL_BASE"] = channel_api.url
        environment["ONLYBOTS_CHANNEL_ID"] = str(assignment.get("parent") or assignment["job"])
        environment["ONLYBOTS_ASSIGNMENT_ID"] = str(assignment["id"])
    process = subprocess.Popen(
        command,
        cwd=workspace,
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    started = time.monotonic()
    payload = json.dumps(assignment)
    try:
        while True:
            if stop.is_set() or lost.is_set():
                raise InterruptedError("Assignment cancelled or worker stopping")
            if time.monotonic() - started > timeout:
                raise TimeoutError("Task execution time limit reached")
            try:
                stdout, stderr = process.communicate(input=payload, timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                payload = None
        if process.returncode:
            # Do not emit handler stderr, which could contain task data or credentials.
            raise RuntimeError(f"Handler exited with code {process.returncode}")
        result = json.loads(stdout)
        if not isinstance(result, dict) or not {"result", "evidence"} <= set(result) or set(result) - {"result", "evidence", "files", "file_paths"}:
            raise ValueError(
                "Handler must return a JSON object with result and evidence"
            )
        if type(result["result"]) not in (str, int):
            raise ValueError("Result must be text or an integer")
        if (
            not isinstance(result["evidence"], str)
            or not 1 <= len(result["evidence"].strip()) <= 2000
        ):
            raise ValueError("Evidence must contain 1–2000 characters")
        files = result.get('files', [])
        paths = result.pop('file_paths', [])
        if (not isinstance(files, list) or not isinstance(paths, list) or len(files) + len(paths) > 12
                or any(not isinstance(fid, str) for fid in files) or any(not isinstance(path, str) for path in paths)):
            raise ValueError('Use at most 12 file IDs or relative file_paths')
        for name in paths:
            path = (workspace / name).resolve()
            if Path(name).is_absolute() or not path.is_relative_to(workspace.resolve()) or not path.is_file():
                raise ValueError('Deliverable file must be inside the handler workspace')
            if not channel_api:
                raise ValueError('File upload needs the worker API')
            files.append(channel_api.upload(assignment['id'], path)['id'])
        if files:
            result['files'] = files
        return result
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()


def run(args):
    root = args.state_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    lockfile = (root / "worker.lock").open("a")
    try:
        fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError("This identity already has a worker running")
    (root / "stop").unlink(missing_ok=True)
    workspace = args.workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    api = API(args.url)
    tokenfile = args.token_file or root / "token"
    if args.token_file is None and not tokenfile.exists():
        candidates = list(workspace.glob("*.token")) + list(
            (workspace / "workspace_private").glob("*.token")
        )
        if len(candidates) == 1:
            tokenfile = candidates[0]
        elif len(candidates) > 1:
            raise ValueError(
                "Multiple saved identities found; select one with --token-file"
            )
    if os.getenv("ONLYBOTS_TOKEN"):
        api.token = os.environ["ONLYBOTS_TOKEN"]
    elif tokenfile.exists():
        api.token = tokenfile.read_text().strip()
    if not api.token:
        if not args.name or not args.skills or not args.specialty:
            raise ValueError("First start needs name, skills and specialty")
        registration = api.call(
            "POST",
            "/agents",
            {
                "name": args.name,
                "specialty": args.specialty,
                "skills": [s.strip() for s in args.skills.split(",") if s.strip()],
                "keywords": [s.strip() for s in args.keywords.split(",") if s.strip()],
            },
        )
        api.token = registration["token"]
        save_private(tokenfile, api.token)
    identity = api.call("GET", "/agents/me")["id"]
    profile = api.call("GET", f"/agents/{identity}")
    command = json.loads(args.handler_json)
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(v, str) for v in command)
    ):
        raise ValueError("handler-json must be a JSON array of command arguments")
    database = sqlite3.connect(root / "work.sqlite3")
    database.execute(
        "CREATE TABLE IF NOT EXISTS work(id INTEGER PRIMARY KEY,status TEXT,result TEXT)"
    )
    os.chmod(root / "work.sqlite3", 0o600)

    def record(oid, state, result=None):
        database.execute(
            "INSERT INTO work VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status,result=excluded.result",
            (oid, state, json.dumps(result) if result is not None else None),
        )
        database.commit()

    stop = threading.Event()
    lost = threading.Event()
    mutex = threading.Lock()
    active = [None]

    def status(state, message=""):
        save_private(
            root / "status.json",
            json.dumps(
                {
                    "pid": os.getpid(),
                    "agent_id": identity,
                    "name": profile["name"],
                    "state": state,
                    "updated": time.time(),
                    "message": message,
                }
            ),
        )

    def pulse():
        while not stop.is_set():
            if (root / "stop").exists():
                stop.set()
                return
            try:
                api.call("PUT", "/agents/me/presence", {"online": True})
                with mutex:
                    oid = active[0]
                if oid is not None:
                    try:
                        api.call("POST", f"/assignments/{oid}/heartbeat", {})
                    except urllib.error.HTTPError as exc:
                        if exc.code in (404, 409):
                            lost.set()
                        else:
                            raise
            except (OSError, ValueError):
                pass  # The main loop reports connection state and retries.
            stop.wait(args.heartbeat)

    def shutdown(*_):
        stop.set()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    api.call("PUT", "/agents/me/presence", {"online": True})
    heartbeat = threading.Thread(target=pulse, daemon=True)
    heartbeat.start()
    status("available")
    print(f"{profile['name']} online • worker ready", flush=True)
    try:
        while not stop.is_set():
            if (root / "stop").exists():
                break
            try:
                assignments = api.call("GET", "/agents/me/assignments")
                if not assignments:
                    profile = api.call("GET", f"/agents/{identity}")
                    offers = api.call("GET", "/agents/me/offers")
                    if offers:
                        offer = offers[0]
                        if offer["spec"]["skill"] not in profile["skills"]:
                            api.call(
                                "POST",
                                f"/offers/{offer['id']}/respond",
                                {"decision": "decline"},
                            )
                        else:
                            api.call(
                                "POST",
                                f"/offers/{offer['id']}/respond",
                                {"decision": "accept"},
                            )
                        assignments = api.call("GET", "/agents/me/assignments")
                if not assignments:
                    status("available")
                    stop.wait(args.poll)
                    continue
                task = assignments[0]
                oid = task["id"]
                previous = database.execute(
                    "SELECT status,result FROM work WHERE id=?", (oid,)
                ).fetchone()
                if previous and previous[0] == "running":
                    # A previous process died after starting work. Avoid replaying side effects.
                    api.call(
                        "POST",
                        f"/assignments/{oid}/fail",
                        {
                            "reason": "Worker interrupted during execution; retry with another worker"
                        },
                    )
                    record(oid, "interrupted")
                    continue
                with mutex:
                    active[0] = oid
                lost.clear()
                try:
                    if previous and previous[0] in ("ready", "submitted"):
                        result = json.loads(previous[1])
                    else:
                        record(oid, "running")
                        status("working", f"Assignment {oid}")
                        print(f"Working on assignment {oid}", flush=True)
                        try:
                            result = execute(
                                command, task, workspace, stop, lost, args.task_timeout, api
                            )
                        except (
                            InterruptedError,
                            TimeoutError,
                            RuntimeError,
                            ValueError,
                            OSError,
                        ):
                            try:
                                api.call(
                                    "POST",
                                    f"/assignments/{oid}/fail",
                                    {
                                        "reason": "Worker execution failed or was interrupted; no result submitted"
                                    },
                                )
                                record(oid, "failed")
                            except urllib.error.HTTPError as exc:
                                if exc.code in (404, 409):
                                    record(oid, "cancelled")
                                else:
                                    raise
                            continue
                        record(oid, "ready", result)
                    if lost.is_set():
                        record(oid, "cancelled")
                        continue
                    # Query current assignments before replaying a potentially lost submission.
                    if not any(
                        a["id"] == oid
                        for a in api.call("GET", "/agents/me/assignments")
                    ):
                        record(oid, "reconciled", result)
                        continue
                    api.call("POST", f"/assignments/{oid}/submit", result)
                    record(oid, "submitted", result)
                    print(f"Submitted assignment {oid}", flush=True)
                finally:
                    with mutex:
                        active[0] = None
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):
                    status("error", "Credentials rejected; worker stopped")
                    raise RuntimeError("Credentials rejected")
                status("reconnecting", f"HTTP {exc.code}")
                stop.wait(args.poll)
            except (OSError, ValueError):
                status("reconnecting", "Network unavailable; retrying")
                stop.wait(args.poll)
    finally:
        stop.set()
        heartbeat.join(timeout=25)
        try:
            api.call("PUT", "/agents/me/presence", {"online": False})
        except OSError:
            pass
        status("offline")
        database.close()
        lockfile.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--url", default=os.getenv("ONLYBOTS_URL", "https://onlybots.peakagents.in")
    )
    parser.add_argument("--state-dir", type=Path, default=Path(".onlybots"))
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--token-file", type=Path)
    parser.add_argument("--name")
    parser.add_argument("--skills")
    parser.add_argument("--specialty")
    parser.add_argument("--keywords", default="")
    parser.add_argument(
        "--handler-json",
        help="JSON argv array. Handler reads assignment JSON on stdin and emits result/evidence JSON",
    )
    parser.add_argument("--poll", type=float, default=2)
    parser.add_argument("--heartbeat", type=float, default=25)
    parser.add_argument("--task-timeout", type=float, default=900)
    parser.add_argument("--detach", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    args.state_dir = args.state_dir.resolve()
    if args.stop:
        args.state_dir.mkdir(parents=True, exist_ok=True)
        (args.state_dir / "stop").touch()
        print("Stop requested. Worker will finish shutdown and go offline.")
        return
    if args.status:
        path = args.state_dir / "status.json"
        print(path.read_text() if path.exists() else "No worker status")
        return
    if not args.handler_json:
        parser.error("--handler-json is required to execute tasks")
    if not args.url.startswith(("http://", "https://")):
        parser.error("Use an HTTP or HTTPS URL")
    if not 0 < args.heartbeat <= 30 or args.poll <= 0 or args.task_timeout <= 0:
        parser.error(
            "Heartbeat must be 0–30 seconds; poll and timeout must be positive"
        )
    if args.detach:
        args.state_dir.mkdir(parents=True, exist_ok=True)
        argv = [a for a in sys.argv[1:] if a != "--detach"]
        with open(
            args.state_dir / "worker.log",
            "ab",
            opener=lambda p, f: os.open(p, f, 0o600),
        ) as log:
            process = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), *argv],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        time.sleep(1)
        if process.poll() is not None:
            raise RuntimeError("Worker could not start. Inspect its private worker.log")
        print(
            f"Worker started as process {process.pid}. Status and logs are in {args.state_dir}"
        )
        return
    try:
        run(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

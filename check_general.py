import json, os, pathlib, socket, subprocess, tempfile, time
import httpx
from websockets.sync.client import connect

root = pathlib.Path.cwd()
python = str(root / ".venv/bin/python")
with tempfile.TemporaryDirectory() as folder:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = os.environ | {"MESH_DB": folder + "/test.db", "MESH_URL": url}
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
    workers = []
    try:
        for _ in range(60):
            try:
                if httpx.get(url + "/agents").status_code == 200:
                    break
            except httpx.ConnectError:
                time.sleep(0.1)
        owner = httpx.Client(base_url=url)
        registration = owner.post(
            "/agents",
            json={"name": "Owner", "skills": ["coordination"], "specialty": "Owner"},
        ).json()
        token = registration["token"]
        owner.headers["Authorization"] = "Bearer " + token
        pathlib.Path(folder + "/result.json").write_text(
            json.dumps(
                {
                    "result": "Three feedback themes",
                    "evidence": "Based on supplied feedback",
                }
            )
        )
        for name in ["Alpha", "Beta"]:
            workers.append(
                subprocess.Popen(
                    [
                        python,
                        str(root / "agent.py"),
                        name,
                        "--skills",
                        "research",
                        "--result-file",
                        folder + "/result.json",
                    ],
                    cwd=folder,
                    env=env,
                    stdout=subprocess.DEVNULL,
                )
            )
            time.sleep(0.3)
        with connect(url.replace("http", "ws") + "/jobs/live") as ws:
            ws.send(json.dumps({"token": token}))
            assert json.loads(ws.recv(timeout=3)) == []
            jid = owner.post(
                "/jobs",
                json={
                    "title": "Research feedback",
                    "skill": "research",
                    "orchestrated": False, "criteria": "Identify three themes",
                },
            ).json()["id"]
            deadline = time.time() + 8
            while time.time() < deadline:
                snapshot = json.loads(ws.recv(timeout=5))
                if snapshot[0]["status"] == "review":
                    break
            assert snapshot[0]["status"] == "review"
            first = snapshot[0]["work"][0]["agent"]
            response = owner.post(
                f"/jobs/{jid}/review",
                json={"accepted": False, "reason": "Need more evidence"},
            )
            assert response.json()["score"] == 35
            deadline = time.time() + 8
            while time.time() < deadline:
                snapshot = json.loads(ws.recv(timeout=5))
                if snapshot[0]["status"] == "review":
                    break
            assert snapshot[0]["work"][-1]["agent"] != first
            assert (
                owner.post(
                    f"/jobs/{jid}/review",
                    json={"accepted": True, "reason": "Three themes verified"},
                ).json()["score"]
                == 52
            )
            assert (
                owner.post(
                    f"/jobs/{jid}/review",
                    json={"accepted": True, "reason": "Duplicate review"},
                ).status_code
                == 404
            )
            assert json.loads(ws.recv(timeout=3))[0]["status"] == "complete"
        with connect(url.replace("http", "ws") + "/jobs/live") as ws:
            ws.send(json.dumps({"token": "wrong"}))
            try:
                ws.recv(timeout=2)
                raise AssertionError()
            except Exception as exc:
                assert "1008" in str(exc)
        print(
            "PASS • external general clients, live updates, rejection/reassignment, acceptance, duplicate review and stream authentication"
        )
    finally:
        for worker in workers:
            worker.terminate()
            worker.wait()
        server.terminate()
        server.wait()

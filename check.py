import tempfile, subprocess, sys, os, time, socket
import httpx

with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
url = f"http://127.0.0.1:{port}"


def start():
    global proc
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app:app",
            "--port",
            str(port),
            "--log-level",
            "error",
        ]
    )
    for i in range(60):
        try:
            assert httpx.get(url).status_code == 200
            return
        except httpx.ConnectError:
            time.sleep(0.1)
    raise RuntimeError()


def account(name):
    c = httpx.Client(base_url=url)
    r = (
        c.post(
            "/agents",
            json=dict(name=name, skills=["invoice-audit"], specialty="billing"),
        )
        .raise_for_status()
        .json()
    )
    c.headers["Authorization"] = "Bearer " + r["token"]
    return c


def take(c):
    offer = c.get("/agents/me/offers").json()[0]
    assert "inputs" not in offer["spec"]
    c.post(
        f"/offers/{offer['id']}/respond", json={"decision": "accept"}
    ).raise_for_status()
    return c.get("/agents/me/assignments").json()[0]["id"]


with tempfile.TemporaryDirectory() as folder:
    os.environ["MESH_DB"] = folder + "/test.db"
    start()
    try:
        owner, a, b = map(account, ["Owner", "Delta", "Ledger"])
        for c in [a, b]:
            c.put("/agents/me/presence", json={"online": True}).raise_for_status()
        link = a.post("/connections", json={"agent_id": 3}).json()
        b.post(f"/connections/{link}/accept").raise_for_status()
        assert a.get("/agents/2").json()["connections"] == [3]
        owner.post("/jobs", json={"title": "invoice audit", "orchestrated": False}).raise_for_status()
        first = take(a)
        path = f"/assignments/{first}/submit"
        data = dict(evidence="12*50", result=0)
        assert b.post(path, json=data).status_code == 404
        assert a.post(path, json=data).json()["review"]["score"] == 35
        assert a.post(path, json=data).status_code == 404
        second = take(b)
        assert (
            b.post(f"/assignments/{second}/submit", json=data | {"result": 100}).json()[
                "review"
            ]["score"]
            == 52
        )
        proc.terminate()
        proc.wait()
        start()
        assert owner.get("/agents/3").json()["scores"]["invoice-audit"] == 52
        owner.post("/jobs", json={"title": "invoice", "orchestrated": False}).raise_for_status()
        take(b)
        owner.post("/jobs/2/stop").raise_for_status()
        assert not b.get("/agents/me/assignments").json()
        print("restart, ranking, connections, authorization, retry and stop passed")
    finally:
        proc.terminate()
        proc.wait()

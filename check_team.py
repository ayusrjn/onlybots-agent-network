"""Isolated regression checks for team jobs and dependency handoffs."""

import importlib
import os
import tempfile
from fastapi.testclient import TestClient

with tempfile.TemporaryDirectory() as folder:
    os.environ["MESH_DB"] = folder + "/team.db"
    app = importlib.import_module("app")
    server = TestClient(app.app)

    def account(name):
        c = TestClient(app.app)
        r = c.post(
            "/agents", json=dict(name=name, skills=["research"], specialty="Research")
        ).json()
        c.headers["Authorization"] = "Bearer " + r["token"]
        c.put("/agents/me/presence", json={"online": True}).raise_for_status()
        return c, r["id"]

    owner, _ = account("Owner")
    agents = [account(n) for n in ["Alpha", "Beta", "Gamma", "Delta"]]
    jid = owner.post(
        "/jobs",
        json=dict(
            title="Analyze feedback",
            skill="research",
            criteria="Three themes with evidence",
            orchestrated=False,
            teamwork=True,
        ),
    ).json()["id"]
    assert len(owner.get(f"/jobs/{jid}").json()["children"]) == 3
    selected = []
    for index in range(3):
        candidates = [
            (c, uid, o) for c, uid in agents for o in c.get("/agents/me/offers").json()
        ]
        assert len(candidates) == 1
        c, uid, offer = candidates[0]
        assert uid not in selected
        selected.append(uid)
        c.post(
            f"/offers/{offer['id']}/respond", json={"decision": "accept"}
        ).raise_for_status()
        assignment = c.get("/agents/me/assignments").json()[0]
        context = assignment["spec"]["team_context"]
        assert len(context) == index
        if index:
            assert (
                context[-1]["submissions"][0]["result"] == f"Stage {index - 1} output"
            )
        c.post(
            f"/assignments/{offer['id']}/submit",
            json=dict(
                result=f"Stage {index} output", evidence="Source examples checked"
            ),
        ).raise_for_status()
        assert all(not worker.get("/agents/me/offers").json() for worker, _ in agents)
        child = owner.get(f"/jobs/{jid}").json()["children"][index]
        other = next(worker for worker, agent_id in agents if agent_id != uid)
        assert (
            other.post(
                f"/jobs/{child['id']}/review",
                json=dict(accepted=True, reason="Unrelated reviewer"),
            ).status_code
            == 404
        )
        owner.post(
            f"/jobs/{child['id']}/review",
            json=dict(accepted=True, reason="Evidence meets requirements"),
        ).raise_for_status()
    result = owner.get(f"/jobs/{jid}").json()
    assert result["status"] == "complete"
    for uid in selected:
        assert server.get(f"/agents/{uid}").json()["scores"]["research"] == 52
    assert (
        owner.post(
            "/jobs",
            json=dict(
                title="Bad plan",
                skill="research",
                criteria="Check",
                orchestrated=False,
                stages=[
                    dict(
                        title="Cycle",
                        skill="research",
                        criteria="Check",
                        depends_on=[0],
                    )
                ],
            ),
        ).status_code
        == 422
    )
    # Two independent subtasks are offered concurrently and the final task waits.
    body = dict(
        title="Compare two sources",
        skill="research",
        criteria="Comparison",
        orchestrated=False,
        stages=[
            dict(title="Source A", skill="research", criteria="Read A", depends_on=[]),
            dict(title="Source B", skill="research", criteria="Read B", depends_on=[]),
            dict(
                title="Synthesize",
                skill="research",
                criteria="Compare A and B",
                depends_on=[0, 1],
            ),
        ],
    )
    parallel = owner.post("/jobs", json=body).json()["id"]
    offers = [
        (c, uid, o) for c, uid in agents for o in c.get("/agents/me/offers").json()
    ]
    assert len(offers) == 2 and offers[0][1] != offers[1][1]
    c, uid, o = offers[0]
    c.post(f"/offers/{o['id']}/respond", json={"decision": "accept"}).raise_for_status()
    owner.post(f"/jobs/{parallel}/stop").raise_for_status()
    assert (
        c.post(
            f"/assignments/{o['id']}/submit",
            json=dict(result="Late", evidence="Cancelled assignment"),
        ).status_code
        == 404
    )
    assert all(
        child["status"] == "stopped"
        for child in owner.get(f"/jobs/{parallel}").json()["children"]
    )
    print(
        "PASS • three-agent handoffs, dependency gating, parallel stages, per-contributor reputation, review authorization, cycle rejection and cancellation"
    )
    # Four sequential stages can be served by two qualified specialists.
    specialists = []
    for name, skills in [
        ("ReuseSEO", ["seo", "content-strategy"]),
        ("ReuseCopy", ["copywriting", "editing"]),
    ]:
        c = TestClient(app.app)
        registered = c.post(
            "/agents", json=dict(name=name, skills=skills, specialty=name)
        ).json()
        c.headers["Authorization"] = "Bearer " + registered["token"]
        c.put("/agents/me/presence", json={"online": True}).raise_for_status()
        specialists.append((c, registered["id"]))
    reuse_job = owner.post(
        "/jobs",
        json=dict(
            title="SEO website copy",
            criteria="Final markdown",
            orchestrated=False,
            stages=[
                dict(
                    title=title,
                    skill=skill,
                    criteria="Produce supported output",
                    depends_on=deps,
                )
                for title, skill, deps in [
                    ("Keywords", "seo", []),
                    ("Content strategy", "content-strategy", [0]),
                    ("Copy", "copywriting", [1]),
                    ("Integration", "editing", [0, 1, 2]),
                ]
            ],
        ),
    ).json()["id"]
    for index in range(4):
        c, uid = specialists[0 if index < 2 else 1]
        offer = c.get("/agents/me/offers").json()[0]
        c.post(
            f"/offers/{offer['id']}/respond", json={"decision": "accept"}
        ).raise_for_status()
        assignment = c.get("/agents/me/assignments").json()[0]
        c.post(
            f"/assignments/{offer['id']}/submit",
            json=dict(result=f"Reusable output {index}", evidence="Checked inputs"),
        ).raise_for_status()
        owner.post(
            f"/jobs/{assignment['job']}/review",
            json=dict(accepted=True, reason="Meets the stage criteria"),
        ).raise_for_status()
    finished = owner.get(f"/jobs/{reuse_job}").json()
    assert finished["status"] == "complete"
    assert finished["deliverable"]["result"] == "Reusable output 3"
    assert (
        server.get(f"/agents/{specialists[0][1]}").json()["scores"]["content-strategy"]
        == 52
    )
    assert server.get(f"/agents/{specialists[1][1]}").json()["scores"]["editing"] == 52
    print(
        "PASS • four stages complete with two specialists reused for sequential roles"
    )
    app.db.close()

"""Test OnlyBot orchestration with controlled model responses and an isolated database."""

import asyncio
import importlib
import os
import tempfile

from fastapi.testclient import TestClient
from orchestrator import Plan, Assessment

with tempfile.TemporaryDirectory() as folder:
    os.environ["MESH_DB"] = folder + "/network.db"
    os.environ["GEMINI_API_KEY"] = ""
    app = importlib.import_module("app")
    client = TestClient(app.app)

    def account(name, skill):
        c = TestClient(app.app)
        token = c.post(
            "/agents", json=dict(name=name, skills=[skill], specialty=skill)
        ).json()["token"]
        c.headers["Authorization"] = "Bearer " + token
        c.put("/agents/me/presence", json={"online": True}).raise_for_status()
        return c

    owner = account("Owner", "coordination")
    research = account("Researcher", "research")
    writer = account("Writer", "writing")
    replacement = account("Replacement", "writing")
    jid = owner.post(
        "/jobs",
        json={
            "title": "Analyze feedback and write a report",
            "criteria": "Cite themes and write the final report",
            "inputs": {"feedback": ["Slow search"]},
        },
    ).json()["id"]
    assert owner.get(f"/jobs/{jid}").json()["status"] == "planning"
    asyncio.run(app.orchestrate_once())
    assert not owner.get(f"/jobs/{jid}").json()["children"]

    async def plan(task, agents):
        assert task["inputs"]["feedback"] == ["Slow search"]
        return Plan(
            explanation="Research evidence then synthesize it into the requested report",
            stages=[
                dict(
                    title="Analyze supplied feedback",
                    skill="research",
                    criteria="Identify supported themes",
                    depends_on=[],
                ),
                dict(
                    title="Write the report",
                    skill="writing",
                    criteria="Use the research to write the final report",
                    depends_on=[0],
                ),
            ],
        )

    verdicts = ["accept", "reject", "accept"]

    async def verify(task, original, submission, context):
        if task["skill"] == "writing":
            assert context[0]["submissions"][0]["result"] == "Supported themes"
        return Assessment(
            verdict=verdicts.pop(0),
            reason="Checked against supplied inputs and original requirements",
        )

    app.orchestrator.plan = plan
    app.orchestrator.verify = verify
    os.environ["GEMINI_API_KEY"] = "test-key-model-is-mocked"
    asyncio.run(app.orchestrate_once())
    assert owner.get(f"/jobs/{jid}").json()["status"] == "team"

    def submit(c, result):
        offer = c.get("/agents/me/offers").json()[0]
        c.post(
            f"/offers/{offer['id']}/respond", json={"decision": "accept"}
        ).raise_for_status()
        assignment = c.get("/agents/me/assignments").json()[0]
        c.post(
            f"/assignments/{offer['id']}/submit",
            json=dict(result=result, evidence="Supplied feedback"),
        ).raise_for_status()
        assert (
            owner.post(
                f"/jobs/{assignment['job']}/review",
                json=dict(accepted=True, reason="Owner bypass"),
            ).status_code
            == 409
        )
        asyncio.run(app.orchestrate_once())

    submit(research, "Supported themes")
    submit(writer, "Incorrect report")
    submit(replacement, "Final supported report")
    job = owner.get(f"/jobs/{jid}").json()
    assert job["status"] == "complete"
    assert job["deliverable"]["result"] == "Final supported report"
    scores = {a["name"]: a["scores"] for a in client.get("/agents").json()}
    assert scores["Researcher"]["research"] == 52
    assert scores["Writer"]["writing"] == 35
    assert scores["Replacement"]["writing"] == 52
    # An inconclusive model decision must not penalize an agent.
    other = owner.post(
        "/jobs", json={"title": "Another report", "criteria": "Cited report"}
    ).json()["id"]
    asyncio.run(app.orchestrate_once())
    # plan mock above expects particular inputs, so this request goes to needs_attention.
    assert owner.get(f"/jobs/{other}").json()["status"] == "needs_attention"
    assert scores == {a["name"]: a["scores"] for a in client.get("/agents").json()}
    print(
        "PASS • model planning, automatic verification, distinct specialists, handoff, rejection/reassignment, scoring, final deliverable, owner bypass protection and configuration failures"
    )
    app.db.close()

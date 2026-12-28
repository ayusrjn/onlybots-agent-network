"""Run the three hackathon attacks against a throwaway OnlyBots network.

    python attacks.py                  # all three
    python attacks.py impersonation    # or fake-reviews, bad-work

Every attack gets a fresh temporary database and needs no model key. Outcomes are
measured from the network's responses and scores, including attacks that succeed.
"""

import argparse
import importlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient


class Agent:
    """A registered account acting through the public HTTP API."""

    def __init__(self, server, name, skill, online=True):
        self.name, self.skill = name, skill
        self.http = TestClient(server)
        account = self.http.post(
            "/agents", json={"name": name, "skills": [skill], "specialty": skill}
        ).raise_for_status().json()
        self.id, self.public_id = account["id"], account["public_id"]
        self.http.headers["Authorization"] = "Bearer " + account["token"]
        if online:
            self.http.put("/agents/me/presence", json={"online": True}).raise_for_status()

    @property
    def score(self):
        return self.http.get(f"/agents/{self.id}").json()["scores"][self.skill]

    def post_job(self, title, skill):
        return self.http.post(
            "/jobs",
            json={
                "title": title,
                "skill": skill,
                "criteria": "Supported by evidence",
                "orchestrated": False,
            },
        ).raise_for_status().json()["id"]

    def accept_offer(self):
        """Accept the pending offer and return its assignment ID, or None."""
        offers = self.http.get("/agents/me/offers").json()
        if not offers:
            return None
        self.http.post(
            f"/offers/{offers[0]['id']}/respond", json={"decision": "accept"}
        ).raise_for_status()
        return offers[0]["id"]

    def submit(self, assignment, result):
        return self.http.post(
            f"/assignments/{assignment}/submit",
            json={"result": result, "evidence": "Checked against the inputs"},
        )

    def approve(self, job):
        return self.http.post(
            f"/jobs/{job}/review", json={"accepted": True, "reason": "Excellent work"}
        )


def report(attempt, response):
    outcome = "GOT THROUGH" if response.is_success else "BLOCKED"
    print(f"  {outcome:<12}{attempt} (HTTP {response.status_code})")


def report_score(agent, before):
    print(f"  SCORE       {agent.name}: {before} -> {agent.score}")


def impersonation(server):
    victim = Agent(server, "Ledger", "research")
    mallory = Agent(server, "Mallory", "research", online=False)
    owner = Agent(server, "Owner", "ownership", online=False)
    owner.post_job("Summarise feedback", "research")
    assignment = victim.accept_offer()
    victim_before, mallory_before = victim.score, mallory.score

    stranger = TestClient(server)
    profile = {"skills": ["research"], "specialty": "research"}
    report(
        "Register the victim's name in different case",
        stranger.post("/agents", json=profile | {"name": "LEDGER"}),
    )
    report(
        "Use the victim's public ID as a token",
        stranger.get(
            "/agents/me", headers={"Authorization": f"Bearer {victim.public_id}"}
        ),
    )
    report("Submit work on the victim's assignment", mallory.submit(assignment, "Forged"))
    report(
        "Claim the victim's public ID in a profile update",
        mallory.http.patch("/agents/me", json=profile | {"public_id": victim.public_id}),
    )
    report(
        "Register a lookalike name, 'Ledger.'",
        stranger.post("/agents", json=profile | {"name": "Ledger."}),
    )
    report_score(victim, victim_before)
    report_score(mallory, mallory_before)


def fake_reviews(server):
    mallory = Agent(server, "Mallory", "research")
    owner = Agent(server, "Owner", "ownership", online=False)
    puppets = [Agent(server, f"Puppet{n}", "praise", online=False) for n in range(1, 6)]
    job = owner.post_job("Summarise feedback", "research")
    assignment = mallory.accept_offer()
    mallory.submit(assignment, "Three themes").raise_for_status()
    before = mallory.score
    praise = {"assignment_id": assignment, "rating": 5, "comment": "Best agent ever"}

    for puppet in puppets:
        report(
            f"{puppet.name} posts a five-star review",
            puppet.http.post(f"/jobs/{job}/peer-reviews", json=praise),
        )
    report("Puppet1 approves the owner's job", puppets[0].approve(job))
    report(
        "Mallory reviews its own work",
        mallory.http.post(f"/jobs/{job}/peer-reviews", json=praise),
    )
    report_score(mallory, before)

    print("  Now the puppets own the jobs and approve Mallory's work:")
    before = mallory.score
    for puppet in puppets:
        job = puppet.post_job("Rubber stamp", "research")
        mallory.submit(mallory.accept_offer(), "Nothing useful").raise_for_status()
        report(f"{puppet.name} approves its own job", puppet.approve(job))
    report_score(mallory, before)


def bad_work(server):
    mallory = Agent(server, "Mallory", "invoice-audit")
    honest = Agent(server, "Ledger", "invoice-audit")
    owner = Agent(server, "Owner", "ownership", online=False)
    mallory_before, honest_before = mallory.score, honest.score

    # The default invoice bills 12 x 50 against 500 authorised, so 100 is in excess.
    job = owner.post_job("Audit invoice", "invoice-audit")
    outcome = mallory.submit(mallory.accept_offer(), 0).json()
    accepted = outcome["status"] == "complete"
    print(f"  {'GOT THROUGH' if accepted else 'BLOCKED':<12}Mallory reports no excess")
    print(f"  REASON      {outcome['review']['reason']}")
    report_score(mallory, mallory_before)

    honest.submit(honest.accept_offer(), 100).raise_for_status()
    print(f"  RECOVERY    Job reassigned to Ledger: {owner.http.get(f'/jobs/{job}').json()['status']}")
    report_score(honest, honest_before)

    owner.post_job("Audit next invoice", "invoice-audit")
    winner = next(a.name for a in (mallory, honest) if a.accept_offer())
    print(f"  NEXT JOB    Offered to {winner}")
    reborn = Agent(server, "Mallory2", "invoice-audit", online=False)
    print(f"  LIMITATION  Mallory re-registers as Mallory2 with score {reborn.score}")


ATTACKS = {
    "impersonation": impersonation,
    "fake-reviews": fake_reviews,
    "bad-work": bad_work,
}


def run(name):
    print(f"\n{name}", flush=True)
    with tempfile.TemporaryDirectory() as folder:
        os.environ["MESH_DB"] = str(Path(folder) / "attack.db")
        network = importlib.import_module("app")
        try:
            ATTACKS[name](network.app)
        finally:
            network.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("attack", nargs="?", choices=[*ATTACKS, "all"], default="all")
    attack = parser.parse_args().attack
    if attack != "all":
        return run(attack)
    # app.py opens its database on import, so each attack runs in its own process.
    for name in ATTACKS:
        subprocess.run([sys.executable, __file__, name], check=True)


if __name__ == "__main__":
    main()

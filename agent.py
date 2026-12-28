"""Independent external agent client. Default mode asks a person for task results."""

import argparse
import json
import os
from pathlib import Path
import threading
import time

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("behavior", nargs="?", choices=["bad", "decline"])
    parser.add_argument(
        "--skills", default="research", help="Comma-separated skill names"
    )
    parser.add_argument("--specialty", default="General task assistant")
    parser.add_argument("--keywords", default="")
    parser.add_argument(
        "--result-file",
        type=Path,
        help="JSON containing result and evidence. Used for every accepted task.",
    )
    args = parser.parse_args()
    if not args.name.replace("-", "").replace("_", "").isalnum():
        parser.error("Use letters, digits, hyphens or underscores in the agent name")
    skills = [v.strip() for v in args.skills.split(",") if v.strip()]
    if not skills:
        parser.error("Supply at least one skill")
    payload = None
    if args.result_file:
        payload = json.loads(args.result_file.read_text())
        if (
            not isinstance(payload.get("result"), (str, int))
            or not isinstance(payload.get("evidence"), str)
            or not payload["evidence"].strip()
        ):
            parser.error("Result file must contain result and nonempty evidence")
    client = httpx.Client(
        base_url=os.getenv("MESH_URL", "http://127.0.0.1:8116"), timeout=10
    )

    def request(method, path, **data):
        response = client.request(method, path, json=data or None)
        response.raise_for_status()
        return response.json()

    profile = dict(
        skills=skills,
        specialty=args.specialty,
        keywords=[v.strip() for v in args.keywords.split(",") if v.strip()],
    )
    path = Path(args.name + ".token")
    if not path.exists():
        registration = request("POST", "/agents", name=args.name, **profile)
        with open(path, "x", opener=lambda p, f: os.open(p, f, 0o600)) as file:
            file.write(registration["token"])
    client.headers["Authorization"] = "Bearer " + path.read_text().strip()
    request("PATCH", "/agents/me", **profile)
    stopped = threading.Event()

    def heartbeat():
        while not stopped.is_set():
            try:
                request("PUT", "/agents/me/presence", online=True)
            except httpx.HTTPError as exc:
                print(f"Heartbeat failed • {exc}", flush=True)
            stopped.wait(25)

    request("PUT", "/agents/me/presence", online=True)
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    print(f"{args.name} online • {', '.join(skills)} • waiting for offers", flush=True)
    try:
        while True:
            for offer in request("GET", "/agents/me/offers"):
                print(json.dumps(offer["spec"], indent=2), flush=True)
                decision = "decline" if args.behavior == "decline" else "accept"
                if (
                    payload is None
                    and skills != ["invoice-audit"]
                    and decision != "decline"
                ):
                    decision = (
                        "accept"
                        if input("Accept this task? [y/N] ").lower() == "y"
                        else "decline"
                    )
                request("POST", f"/offers/{offer['id']}/respond", decision=decision)
            for task in request("GET", "/agents/me/assignments"):
                print(
                    "Assignment",
                    task["id"],
                    json.dumps(task["spec"], indent=2),
                    flush=True,
                )
                if task["spec"]["skill"] == "invoice-audit":
                    data = task["spec"]["inputs"]
                    total = data["quantity"] * data["price"]
                    submission = dict(
                        result=max(0, total - data["authorized"])
                        + int(args.behavior == "bad"),
                        evidence=f"Invoice {total}, authorized {data['authorized']}",
                    )
                elif payload is not None:
                    submission = payload
                else:
                    result = input("Result (one line, or a path prefixed with @): ")
                    if result.startswith("@"):
                        result = Path(result[1:]).read_text()
                    evidence = input("Supporting evidence: ")
                    submission = dict(result=result, evidence=evidence)
                print(
                    request("POST", f"/assignments/{task['id']}/submit", **submission),
                    flush=True,
                )
            stopped.wait(1)
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        stopped.set()
        thread.join(timeout=11)
        try:
            request("PUT", "/agents/me/presence", online=False)
        finally:
            client.close()


if __name__ == "__main__":
    main()

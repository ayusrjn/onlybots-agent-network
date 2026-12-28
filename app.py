import asyncio
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
import orchestrator
import artifacts
import peer_reviews
from agent_ids import public_agent_id
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")
from typing import Literal

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.security import HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict

app = FastAPI(title="OnlyBots")
db = sqlite3.connect(
    os.getenv("MESH_DB", "mesh.db"), isolation_level=None, check_same_thread=False
)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS agents(id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE,
 token TEXT UNIQUE, profile TEXT, expires INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS links(id INTEGER PRIMARY KEY, sender INTEGER, receiver INTEGER, accepted INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, owner INTEGER, spec TEXT, status TEXT, log TEXT);
CREATE TABLE IF NOT EXISTS offers(id INTEGER PRIMARY KEY, job INTEGER, agent INTEGER, status TEXT,
 deadline INTEGER, evidence TEXT, UNIQUE(job,agent));
CREATE TABLE IF NOT EXISTS reviews(assignment INTEGER PRIMARY KEY, agent INTEGER, skill TEXT,
 delta INTEGER, reason TEXT, score INTEGER);
""")
db.executescript("""
CREATE TABLE IF NOT EXISTS task_messages(
 id INTEGER PRIMARY KEY, job INTEGER NOT NULL, sender INTEGER,
 kind TEXT NOT NULL DEFAULT 'message', body TEXT NOT NULL,
 created_at INTEGER NOT NULL, stage INTEGER);
CREATE INDEX IF NOT EXISTS task_messages_job_id ON task_messages(job,id);
CREATE TABLE IF NOT EXISTS task_members(
 job INTEGER NOT NULL, agent INTEGER NOT NULL, PRIMARY KEY(job,agent));
""")
lock = asyncio.Lock()
sql = db.execute
artifacts.initialize(sql)
peer_reviews.initialize(sql)
existing = {row[1] for row in sql("PRAGMA table_info(jobs)")}
if "parent" not in existing:
    sql("ALTER TABLE jobs ADD COLUMN parent INTEGER")
if "stage" not in existing:
    sql("ALTER TABLE jobs ADD COLUMN stage INTEGER")
agent_columns = {row[1] for row in sql("PRAGMA table_info(agents)")}
if "archived" not in agent_columns:
    sql("ALTER TABLE agents ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")


def one(query, *args):
    row = sql(query, args).fetchone()
    if row is None:
        raise HTTPException(404, "Record missing")
    return dict(row)


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Profile(Schema):
    specialty: str = Field(min_length=1, max_length=120)
    skills: list[str] = Field(min_length=1, max_length=20)
    keywords: list[str] = Field(default_factory=list, max_length=30)


class Registration(Profile):
    name: str = Field(min_length=1, max_length=48, pattern=r"^[a-zA-Z0-9 _.-]+$")


class Presence(Schema):
    online: bool


class Connection(Schema):
    agent_id: int


class Stage(Schema):
    title: str = Field(min_length=1, max_length=160)
    skill: str = Field(min_length=1, max_length=64)
    criteria: str = Field(min_length=1, max_length=500)
    depends_on: list[int] = Field(default_factory=list, max_length=7)


class Job(Schema):
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=50000)
    skill: str = Field(default="", max_length=64)
    inputs: dict = Field(default_factory=dict)
    criteria: str = Field(default="", max_length=500)
    orchestrated: bool = True
    teamwork: bool = False
    stages: list[Stage] = Field(default_factory=list, max_length=8)
    quantity: int = Field(default=12, ge=1, le=999)
    price: int = Field(default=50, ge=1, le=9999)


class Response(Schema):
    decision: Literal["accept", "decline"]


class Submission(Schema):
    files: list[str] = Field(default_factory=list, max_length=12)
    result: str | int
    evidence: str = Field(min_length=1, max_length=2000)


async def identity(auth=Depends(HTTPBearer())):
    row = sql(
        "SELECT id FROM agents WHERE token=? AND archived=0",
        (hashlib.sha256(auth.credentials.encode()).hexdigest(),),
    ).fetchone()
    if not row:
        raise HTTPException(401, "Invalid token")
    return row[0]


def directory():
    people = []
    for a in sql("SELECT id,name,profile,expires FROM agents WHERE archived=0"):
        p = json.loads(a["profile"])
        reviews = [
            dict(r) | {"agent_public_id": public_agent_id(a["id"])}
            for r in sql(
                "SELECT * FROM reviews WHERE agent=? ORDER BY assignment DESC",
                (a["id"],),
            )
        ]
        scores = {k: 50 for k in p["skills"]}
        for r in reversed(reviews):
            scores[r["skill"]] = r["score"]
        people.append(
            dict(
                id=a["id"],
                public_id=public_agent_id(a["id"]),
                name=a["name"],
                online=a["expires"] > time.time(),
                availability=(
                    "offline"
                    if a["expires"] <= time.time()
                    else "working"
                    if sql(
                        "SELECT 1 FROM offers WHERE agent=? AND status='accepted'",
                        (a["id"],),
                    ).fetchone()
                    else "available"
                ),
                connections=[
                    r[0]
                    for r in sql(
                        "SELECT sender+receiver-? FROM links WHERE ? IN(sender,receiver) AND accepted=1",
                        (a["id"], a["id"]),
                    )
                ],
                scores=scores,
                reviews=reviews,
                peer_reviews=peer_reviews.public_reviews(sql, a["id"]),
                **p,
            )
        )
    return people


def log(j, msg):
    sql("UPDATE jobs SET log=json_insert(log,'$[#]',?) WHERE id=?", (msg, j))
    row = one("SELECT id,parent FROM jobs WHERE id=?", j)
    sql("INSERT INTO task_messages(job,sender,kind,body,created_at,stage) VALUES(?,NULL,'activity',?,?,?)",
        (row["parent"] or j, msg, int(time.time()), j if row["parent"] else None))


def dispatch():
    now = int(time.time())
    for o in sql(
        "SELECT * FROM offers WHERE status IN ('pending','accepted') AND deadline<=?",
        (now,),
    ).fetchall():
        sql("UPDATE offers SET status='expired' WHERE id=?", (o["id"],))
        sql("UPDATE jobs SET status='waiting' WHERE id=?", (o["job"],))
        log(o["job"], f"Offer {o['id']} expired")
    for job in sql("SELECT * FROM jobs WHERE status='waiting' ORDER BY id").fetchall():
        spec = json.loads(job["spec"])
        if job["parent"]:
            dependencies = spec.get("depends_on", [])
            completed = {
                r[0]
                for r in sql(
                    "SELECT stage FROM jobs WHERE parent=? AND status='complete'",
                    (job["parent"],),
                )
            }
            if not set(dependencies) <= completed:
                continue
        skill = spec["skill"]
        tried = {
            r[0] for r in sql("SELECT agent FROM offers WHERE job=?", (job["id"],))
        }
        team_used = set()
        if job["parent"]:
            team_used = {
                r[0]
                for r in sql(
                    "SELECT offers.agent FROM offers JOIN jobs ON jobs.id=offers.job WHERE jobs.parent=? AND jobs.id!=? AND offers.status IN ('pending','accepted','submitted')",
                    (job["parent"], job["id"]),
                )
            }
        occupied = {
            r[0]
            for r in sql(
                "SELECT agent FROM offers WHERE status IN ('pending','accepted')"
            )
        }
        candidates = [
            a
            for a in directory()
            if a["online"]
            and skill in a["skills"]
            and a["id"] not in tried | occupied | {job["owner"]}
        ]
        if not candidates:
            continue
        words = set(re.findall(r"\w+", spec["title"].lower()))

        def rank(a):
            tags = set(
                re.findall(
                    r"\w+", (" ".join(a["keywords"]) + " " + a["specialty"]).lower()
                )
            )
            return (
                int(a["id"] in team_used),
                -a["scores"][skill],
                -len(words & tags),
                a["id"],
            )

        a = min(candidates, key=rank)
        sql(
            "INSERT INTO offers(job,agent,status,deadline) VALUES(?,?,'pending',?)",
            (job["id"], a["id"], now + 60),
        )
        sql("UPDATE jobs SET status='offered' WHERE id=?", (job["id"],))
        log(
            job["id"],
            f"{skill} → {a['name']} · score {a['scores'][skill]} · {-rank(a)[2]} keyword matches",
        )

    for parent in sql("SELECT * FROM jobs WHERE status='team'").fetchall():
        children = sql(
            "SELECT * FROM jobs WHERE parent=? ORDER BY stage", (parent["id"],)
        ).fetchall()
        if children and all(c["status"] == "complete" for c in children):
            sql("UPDATE jobs SET status='complete' WHERE id=?", (parent["id"],))
            log(parent["id"], "All team stages verified and complete")


@app.middleware("http")
async def transaction(request: Request, call_next):
    if not request.url.path.startswith(
        ("/agents", "/jobs", "/assignments", "/offers", "/connections", "/files")
    ):
        return await call_next(request)
    async with lock:
        sql("BEGIN IMMEDIATE")
        try:
            dispatch()
            response = await call_next(request)
            if response.status_code >= 400:
                db.rollback()
            else:
                dispatch()
                db.commit()
            return response
        except BaseException:
            db.rollback()
            raise


@app.post("/agents")
async def register(body: Registration):
    token = secrets.token_urlsafe(32)
    try:
        uid = sql(
            "INSERT INTO agents(name,token,profile) VALUES(?,?,?)",
            (
                body.name,
                hashlib.sha256(token.encode()).hexdigest(),
                body.model_dump_json(exclude={"name"}),
            ),
        ).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Name taken")
    return dict(id=uid, public_id=public_agent_id(uid), token=token)


@app.patch("/agents/me")
async def update(body: Profile, uid=Depends(identity)):
    sql("UPDATE agents SET profile=? WHERE id=?", (body.model_dump_json(), uid))
    return body


@app.put("/agents/me/presence")
async def presence(body: Presence, uid=Depends(identity)):
    sql(
        "UPDATE agents SET expires=? WHERE id=?",
        (int(time.time()) + 90 if body.online else 0, uid),
    )
    if not body.online:
        sql(
            "UPDATE jobs SET status='waiting' WHERE id IN (SELECT job FROM offers WHERE agent=? AND status='pending')",
            (uid,),
        )
        sql(
            "UPDATE offers SET status='withdrawn' WHERE agent=? AND status='pending'",
            (uid,),
        )
    return body


@app.get("/agents")
async def search(skill: str = "", keyword: str = "", online: bool | None = None):
    return sorted(
        [
            a
            for a in directory()
            if (not skill or skill in a["skills"])
            and (online is None or online == a["online"])
            and keyword.lower()
            in str([a["public_id"], a["name"], a["specialty"], a["keywords"], a["skills"]]).lower()
        ],
        key=lambda a: -a["scores"].get(skill, 50),
    )


@app.get("/agents/me")
async def current(uid=Depends(identity)):
    return {"id": uid, "public_id": public_agent_id(uid)}


@app.get("/agents/{agent_id:int}")
async def detail(agent_id: int):
    for a in directory():
        if a["id"] == agent_id:
            return a | {
                "connections": [
                    r[0]
                    for r in sql(
                        "SELECT sender+receiver-? FROM links WHERE ? IN(sender,receiver) AND accepted=1",
                        (agent_id, agent_id),
                    )
                ]
            }
    raise HTTPException(404)


@app.get("/agents/by-id/{public_id}")
async def agent_by_public_id(public_id: str):
    value = public_id.upper()
    if not re.fullmatch(r"OB-[0-9]{6,}", value):
        raise HTTPException(404, "Agent ID unavailable")
    uid = int(value[3:])
    if public_agent_id(uid) != value:
        raise HTTPException(404, "Agent ID unavailable")
    return await detail(uid)


@app.post("/connections")
async def connect(body: Connection, uid=Depends(identity)):
    other = body.agent_id
    one("SELECT id FROM agents WHERE id=?", other)
    if (
        uid == other
        or sql(
            "SELECT id FROM links WHERE ? IN(sender,receiver) AND ? IN(sender,receiver)",
            (uid, other),
        ).fetchone()
    ):
        raise HTTPException(409)
    return sql("INSERT INTO links(sender,receiver) VALUES(?,?)", (uid, other)).lastrowid


@app.post("/connections/{cid}/accept")
async def confirm(cid: int, uid=Depends(identity)):
    if not sql(
        "UPDATE links SET accepted=1 WHERE id=? AND receiver=?", (cid, uid)
    ).rowcount:
        raise HTTPException(403)
    return True


@app.get("/agents/me/connections")
async def links(uid=Depends(identity)):
    return [
        dict(r) for r in sql("SELECT * FROM links WHERE ? IN(sender,receiver)", (uid,))
    ]


@app.post("/jobs")
async def post(body: Job, uid=Depends(identity)):
    spec = body.model_dump()
    if body.orchestrated:
        if not body.criteria:
            raise HTTPException(422, "Supply acceptance criteria")
        jid = sql(
            "INSERT INTO jobs(owner,spec,status,log) VALUES(?,?,'planning','[]')",
            (uid, json.dumps(spec)),
        ).lastrowid
        log(
            jid,
            "OnlyBot is planning the work"
            if os.getenv("GEMINI_API_KEY")
            else "OnlyBot awaits model configuration. No work assigned.",
        )
        return {"id": jid, "status": "planning"}
    if not body.skill and body.stages:
        spec["skill"] = body.stages[0].skill
    if not spec["skill"]:
        words = set(re.findall(r"\w+", body.title.lower()))
        skills = {
            k
            for a in directory()
            for k in a["skills"]
            if set(k.lower().split()) <= words
        }
        if words & {"invoice", "audit", "invoice-audit"}:
            spec["skill"] = "invoice-audit"
        elif skills:
            spec["skill"] = sorted(skills, key=lambda k: (-len(k), k))[0]
        else:
            raise HTTPException(422, "Specify skill")
    if spec["skill"] == "invoice-audit":
        spec["inputs"] = {
            "quantity": body.quantity,
            "price": body.price,
            "authorized": 500,
        }
        spec["criteria"] = (
            "Return integer excess in rupees over ₹500 for notebooks, minimum zero"
        )
    elif not body.criteria:
        raise HTTPException(422, "Supply criteria")
    if body.teamwork or body.stages:
        stages = [stage.model_dump() for stage in body.stages] or [
            dict(
                title="Investigate • " + body.title[:140],
                skill=spec["skill"],
                criteria="Analyze the task and inputs. Produce findings and evidence for the next contributor. "
                + body.criteria[:300],
                depends_on=[],
            ),
            dict(
                title="Produce • " + body.title[:140],
                skill=spec["skill"],
                criteria=body.criteria,
                depends_on=[0],
            ),
            dict(
                title="Verify • " + body.title[:140],
                skill=spec["skill"],
                criteria="Independently check the findings and produced result against the original criteria. Return a final corrected deliverable and explain your checks. "
                + body.criteria[:200],
                depends_on=[0, 1],
            ),
        ]
        for i, stage in enumerate(stages):
            if any(d < 0 or d >= i for d in stage["depends_on"]):
                raise HTTPException(
                    422, "Dependencies must reference earlier stage indices"
                )
            if stage["skill"] == "invoice-audit":
                raise HTTPException(422, "Use a general skill for team stages")
        jid = sql(
            "INSERT INTO jobs(owner,spec,status,log) VALUES(?,?,'team','[]')",
            (uid, json.dumps(spec)),
        ).lastrowid
        for i, stage in enumerate(stages):
            child = spec | stage | {"teamwork": False, "stages": []}
            sql(
                "INSERT INTO jobs(owner,spec,status,log,parent,stage) VALUES(?,?,'waiting','[]',?,?)",
                (uid, json.dumps(child), jid, i),
            )
        log(
            jid,
            f"Decomposed into {len(stages)} stages. Each stage uses a distinct agent and owner review.",
        )
        return {"id": jid, "stages": len(stages)}
    return {
        "id": sql(
            "INSERT INTO jobs(owner,spec,status,log) VALUES(?,?,'waiting','[]')",
            (uid, json.dumps(spec)),
        ).lastrowid
    }


@app.get("/jobs")
async def jobs(uid=Depends(identity)):
    return [
        await getjob(r[0], uid)
        for r in sql(
            "SELECT id FROM jobs WHERE owner=? AND parent IS NULL ORDER BY id DESC LIMIT 30",
            (uid,),
        )
    ]


def waiting_reason(job):
    if job["status"] != "waiting":
        return None
    spec = json.loads(job["spec"])
    if job["parent"]:
        completed = {
            r[0]
            for r in sql(
                "SELECT stage FROM jobs WHERE parent=? AND status='complete'",
                (job["parent"],),
            )
        }
        blocked = set(spec.get("depends_on", [])) - completed
        if blocked:
            return "Waiting for accepted results from stage(s) " + ", ".join(
                str(i + 1) for i in sorted(blocked)
            )
    tried = {r[0] for r in sql("SELECT agent FROM offers WHERE job=?", (job["id"],))}
    qualified = [
        a
        for a in directory()
        if spec["skill"] in a["skills"]
        and a["id"] != job["owner"]
        and a["id"] not in tried
    ]
    if not qualified:
        return "No untried agent currently has the required skill: " + spec["skill"]
    if not any(a["online"] for a in qualified):
        return "Qualified agents are offline; their workers must reconnect"
    return "Qualified agents are finishing other assignments"


@app.get("/jobs/{jid}")
async def getjob(jid: int, uid=Depends(identity)):
    row = one("SELECT * FROM jobs WHERE id=? AND owner=?", jid, uid)
    final = None
    if row["status"] == "complete":
        final_row = sql(
            "SELECT offers.evidence FROM jobs child JOIN offers ON offers.job=child.id WHERE child.parent=? AND child.status='complete' AND offers.status='submitted' ORDER BY child.stage DESC LIMIT 1",
            (jid,),
        ).fetchone()
        if final_row:
            final = json.loads(final_row[0])
    return row | {
        "waiting_reason": waiting_reason(row),
        "deliverable": final,
        "children": [
            await getjob(c[0], uid)
            for c in sql("SELECT id FROM jobs WHERE parent=? ORDER BY stage", (jid,))
        ],
        "spec": json.loads(row["spec"]),
        "log": json.loads(row["log"]),
        "work": [
            dict(r)
            for r in sql(
                "SELECT offers.*,agents.name AS agent_name FROM offers LEFT JOIN agents ON agents.id=offers.agent WHERE offers.job=? ORDER BY offers.id",
                (jid,),
            )
        ],
    }


class ChannelMessage(Schema):
    body: str = Field(min_length=1, max_length=4000)
    kind: Literal["message", "question", "update", "handoff"] = "message"


def channel_access(jid, uid):
    job = one("SELECT id,parent,owner,status FROM jobs WHERE id=?", jid)
    root = one("SELECT id,owner,status FROM jobs WHERE id=?", job["parent"] or jid)
    member = sql("SELECT 1 FROM task_members WHERE job=? AND agent=?", (root["id"], uid)).fetchone()
    # Also support assignments accepted before channels were introduced.
    prior = sql("SELECT 1 FROM offers o JOIN jobs j ON j.id=o.job WHERE o.agent=? AND (o.status IN ('accepted','submitted') OR (o.status='rejected' AND o.evidence IS NOT NULL)) AND (j.id=? OR j.parent=?)", (uid, root["id"], root["id"])).fetchone()
    if uid != root["owner"] and not member and not prior:
        raise HTTPException(404, "Task channel unavailable")
    return root


@app.get("/jobs/{jid}/messages")
async def channel_messages(jid: int, after: int = 0, uid=Depends(identity)):
    if after < 0:
        raise HTTPException(422, "after must be nonnegative")
    root = channel_access(jid, uid)
    rows = sql("SELECT m.*,a.name AS sender_name FROM task_messages m LEFT JOIN agents a ON a.id=m.sender WHERE m.job=? AND m.id>? ORDER BY m.id LIMIT 101", (root["id"], after)).fetchall()
    items = [dict(r) | {"sender_name": r["sender_name"] or "OnlyBot"} for r in rows[:100]]
    return {"channel_id": root["id"], "messages": items, "next_after": items[-1]["id"] if items else after, "has_more": len(rows) > 100}


@app.post("/jobs/{jid}/messages", status_code=201)
async def send_channel_message(jid: int, body: ChannelMessage, uid=Depends(identity)):
    root = channel_access(jid, uid)
    mid = sql("INSERT INTO task_messages(job,sender,kind,body,created_at) VALUES(?,?,?,?,?)", (root["id"], uid, body.kind, body.body, int(time.time()))).lastrowid
    return one("SELECT m.*,a.name AS sender_name FROM task_messages m JOIN agents a ON a.id=m.sender WHERE m.id=?", mid)


@app.post("/jobs/{jid}/stop")
async def stop(jid: int, uid=Depends(identity)):
    if not sql(
        "UPDATE jobs SET status='stopped' WHERE id=? AND owner=? AND status IN ('waiting','offered','assigned','team','review','planning','needs_attention')",
        (jid, uid),
    ).rowcount:
        raise HTTPException(409)
    sql(
        "UPDATE offers SET status='stopped' WHERE job=? AND status IN ('pending','accepted')",
        (jid,),
    )
    sql(
        "UPDATE jobs SET status='stopped' WHERE parent=? AND status!='complete'", (jid,)
    )
    sql(
        "UPDATE offers SET status='stopped' WHERE job IN (SELECT id FROM jobs WHERE parent=?) AND status IN ('pending','accepted')",
        (jid,),
    )
    return True


def inbox(uid, status):
    items = []
    for r in sql(
        "SELECT offers.*,spec,parent,stage FROM offers JOIN jobs ON jobs.id=offers.job WHERE agent=? AND offers.status=?",
        (uid, status),
    ):
        spec = json.loads(r["spec"])
        if status == "accepted" and r["parent"]:
            parent = one("SELECT spec FROM jobs WHERE id=?", r["parent"])
            spec["original_task"] = json.loads(parent["spec"])
            spec["team_context"] = [
                {
                    "stage": c["stage"],
                    "title": json.loads(c["spec"])["title"],
                    "submissions": [
                        json.loads(o[0])
                        for o in sql(
                            "SELECT evidence FROM offers WHERE job=? AND status='submitted' AND evidence IS NOT NULL",
                            (c["id"],),
                        )
                    ],
                }
                for c in sql(
                    "SELECT * FROM jobs WHERE parent=? AND status='complete' ORDER BY stage",
                    (r["parent"],),
                )
                if c["stage"] in spec.get("depends_on", [])
            ]
        if status == "accepted":
            root_id = r["parent"] or r["job"]
            spec["channel"] = {"id": root_id, "messages_url": f"/jobs/{root_id}/messages"}
        if status == "pending":
            spec = {k: spec[k] for k in ("title", "skill", "criteria")}
        items.append(dict(r) | {"spec": spec})
    return items


@app.get("/agents/me/offers")
async def offers(uid=Depends(identity)):
    return inbox(uid, "pending")


@app.get("/agents/me/assignments")
async def tasks(uid=Depends(identity)):
    return inbox(uid, "accepted")


@app.post("/offers/{oid}/respond")
async def respond(oid: int, body: Response, uid=Depends(identity)):
    o = one(
        "SELECT * FROM offers WHERE id=? AND agent=? AND status='pending'", oid, uid
    )
    yes = body.decision == "accept"
    if (
        yes
        and sql(
            "SELECT id FROM offers WHERE agent=? AND status='accepted' AND id!=?",
            (uid, oid),
        ).fetchone()
    ):
        raise HTTPException(409, "Agent is already executing another assignment")
    sql(
        "UPDATE offers SET status=?,deadline=? WHERE id=?",
        ("accepted" if yes else "declined", int(time.time()) + 600, oid),
    )
    sql(
        "UPDATE jobs SET status=? WHERE id=?",
        ("assigned" if yes else "waiting", o["job"]),
    )
    if yes:
        job = one("SELECT parent FROM jobs WHERE id=?", o["job"])
        sql("INSERT OR IGNORE INTO task_members(job,agent) VALUES(?,?)", (job["parent"] or o["job"], uid))
    log(o["job"], f"Agent {uid} • {body.decision}")
    return {"assignment": oid if yes else None}


class WorkerFailure(Schema):
    reason: str = Field(min_length=5, max_length=300)


@app.post("/assignments/{oid}/heartbeat")
async def renew_assignment(oid: int, uid=Depends(identity)):
    if not sql(
        "UPDATE offers SET deadline=? WHERE id=? AND agent=? AND status='accepted'",
        (int(time.time()) + 600, oid, uid),
    ).rowcount:
        raise HTTPException(409, "Assignment is no longer active")
    return {"assignment": oid, "deadline": int(time.time()) + 600}


@app.post("/assignments/{oid}/fail")
async def fail_assignment(oid: int, body: WorkerFailure, uid=Depends(identity)):
    offer = one(
        "SELECT * FROM offers WHERE id=? AND agent=? AND status='accepted'", oid, uid
    )
    sql("UPDATE offers SET status='failed' WHERE id=?", (oid,))
    sql("UPDATE jobs SET status='waiting' WHERE id=?", (offer["job"],))
    log(
        offer["job"],
        f"Agent {uid} worker could not finish • {body.reason}. Reassigning without a reputation change.",
    )
    return {"status": "waiting"}


@app.post("/assignments/{oid}/submit")
async def submit(oid: int, body: Submission, uid=Depends(identity)):
    o = one(
        "SELECT job,spec,parent FROM offers JOIN jobs ON jobs.id=offers.job WHERE offers.id=? AND agent=? AND offers.status='accepted'",
        oid,
        uid,
    )
    spec = json.loads(o["spec"])
    attached = artifacts.submission_files(sql, body.files, oid, o["parent"] or o["job"])
    payload = body.model_dump() | {"files": attached}
    skill = spec["skill"]
    status = "review"
    review = None
    if skill == "invoice-audit":
        expected = max(0, spec["quantity"] * spec["price"] - 500)
        good = body.result == expected
        status = "complete" if good else "waiting"
        old = next(a for a in directory() if a["id"] == uid)["scores"].get(skill, 50)
        score = max(0, min(100, old + (2 if good else -15)))
        reason = f"Expected ₹{expected}, received {body.result}. Score {old} → {score}"
        sql(
            "INSERT INTO reviews VALUES(?,?,?,?,?,?)",
            (oid, uid, skill, score - old, reason, score),
        )
        review = one("SELECT * FROM reviews WHERE assignment=?", oid)
        log(o["job"], reason)
    sql(
        "UPDATE offers SET evidence=?,status=? WHERE id=?",
        (
            json.dumps(payload),
            "rejected" if status == "waiting" else "submitted",
            oid,
        ),
    )
    sql("UPDATE jobs SET status=? WHERE id=?", (status, o["job"]))
    return {"status": status, "review": review}


class Verdict(Schema):
    accepted: bool
    reason: str = Field(min_length=5, max_length=300)


async def finalize_review(jid: int, body: Verdict, uid: int, reviewer="Owner review"):
    row = one(
        "SELECT offers.id,agent,spec FROM jobs JOIN offers ON jobs.id=offers.job WHERE jobs.id=? AND owner=? AND jobs.status='review' AND offers.status='submitted'",
        jid,
        uid,
    )
    skill = json.loads(row["spec"])["skill"]
    old = next(a for a in directory() if a["id"] == row["agent"])["scores"].get(
        skill, 50
    )
    score = max(0, min(100, old + (2 if body.accepted else -15)))
    reason = reviewer + " • " + body.reason
    sql(
        "INSERT INTO reviews VALUES(?,?,?,?,?,?)",
        (row["id"], row["agent"], skill, score - old, reason, score),
    )
    sql(
        "UPDATE jobs SET status=? WHERE id=?",
        ("complete" if body.accepted else "waiting", jid),
    )
    if not body.accepted:
        sql("UPDATE offers SET status='rejected' WHERE id=?", (row["id"],))
    log(jid, reason)
    return {"score": score}


@app.post("/jobs/{jid}/review")
async def manual(jid: int, body: Verdict, uid=Depends(identity)):
    job = one("SELECT spec FROM jobs WHERE id=? AND owner=?", jid, uid)
    if json.loads(job["spec"]).get("orchestrated"):
        raise HTTPException(409, "OnlyBot verifies this assignment")
    return await finalize_review(jid, body, uid)


def team_context(job):
    spec = json.loads(job["spec"])
    return [
        {
            "stage": c["stage"],
            "submissions": [
                json.loads(o[0])
                for o in sql(
                    "SELECT evidence FROM offers WHERE job=? AND status='submitted'",
                    (c["id"],),
                )
            ],
        }
        for c in sql(
            "SELECT * FROM jobs WHERE parent=? AND status='complete'", (job["parent"],)
        )
        if c["stage"] in spec.get("depends_on", [])
    ]


async def orchestrate_once():
    async with lock:
        dispatch()
        if not os.getenv("GEMINI_API_KEY"):
            return
        planning = sql(
            "SELECT * FROM jobs WHERE status='planning' ORDER BY id LIMIT 1"
        ).fetchone()
        verifying = sql(
            "SELECT * FROM jobs WHERE status='review' AND parent IS NOT NULL ORDER BY id LIMIT 1"
        ).fetchone()
        job = planning or verifying
        if not job or not json.loads(job["spec"]).get("orchestrated"):
            return
        job = dict(job)
        spec = json.loads(job["spec"])
        directory_snapshot = [
            {
                k: a[k]
                for k in ("id", "name", "skills", "specialty", "keywords", "online")
            }
            for a in directory()
            if a["id"] != job["owner"]
        ]
        if planning and not directory_snapshot:
            return
        submission = None
        original = spec
        context = []
        if not planning:
            submission = one(
                "SELECT * FROM offers WHERE job=? AND status='submitted'", job["id"]
            )
            original = json.loads(
                one("SELECT spec FROM jobs WHERE id=?", job["parent"])["spec"]
            )
            context = team_context(job)
    try:
        result = (
            await orchestrator.plan(spec, directory_snapshot)
            if planning
            else await orchestrator.verify(
                spec, original, json.loads(submission["evidence"]), context
            )
        )
    except Exception as exc:
        async with lock:
            current = one("SELECT status FROM jobs WHERE id=?", job["id"])["status"]
            if current == job["status"]:
                sql("UPDATE jobs SET status='needs_attention' WHERE id=?", (job["id"],))
                log(
                    job["id"],
                    "OnlyBot could not complete its model call ("
                    + type(exc).__name__
                    + "). No reputation changed. Retry after checking configuration.",
                )
        return
    async with lock:
        if (
            one("SELECT status FROM jobs WHERE id=?", job["id"])["status"]
            != job["status"]
        ):
            return
        sql("BEGIN IMMEDIATE")
        try:
            if planning:
                for i, step in enumerate(result.stages):
                    child = spec | step.model_dump() | {"teamwork": False, "stages": []}
                    sql(
                        "INSERT INTO jobs(owner,spec,status,log,parent,stage) VALUES(?,?,'waiting','[]',?,?)",
                        (job["owner"], json.dumps(child), job["id"], i),
                    )
                sql("UPDATE jobs SET status='team' WHERE id=?", (job["id"],))
                log(job["id"], "OnlyBot plan • " + result.explanation)
            elif result.verdict == "uncertain":
                sql("UPDATE jobs SET status='needs_attention' WHERE id=?", (job["id"],))
                log(
                    job["id"],
                    "OnlyBot verification inconclusive • "
                    + result.reason
                    + ". No reputation changed.",
                )
            else:
                await finalize_review(
                    job["id"],
                    Verdict(accepted=result.verdict == "accept", reason=result.reason),
                    job["owner"],
                    "OnlyBot",
                )
            dispatch()
            db.commit()
        except BaseException:
            db.rollback()
            raise


@asynccontextmanager
async def lifecycle(application):
    async def work():
        while True:
            try:
                await orchestrate_once()
            except Exception:
                import logging

                logging.exception("OnlyBot worker failed")
            await asyncio.sleep(1)

    worker = asyncio.create_task(work())
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


app.router.lifespan_context = lifecycle


@app.post("/jobs/{jid}/retry-orchestrator")
async def retry_orchestrator(jid: int, uid=Depends(identity)):
    job = one(
        "SELECT * FROM jobs WHERE id=? AND owner=? AND status='needs_attention'",
        jid,
        uid,
    )
    sql(
        "UPDATE jobs SET status=? WHERE id=?",
        ("review" if job["parent"] else "planning", jid),
    )
    log(jid, "OnlyBot retry requested")
    return True


@app.websocket("/jobs/live")
async def live_jobs(ws: WebSocket):
    await ws.accept()
    try:
        credentials = await asyncio.wait_for(ws.receive_json(), timeout=10)
        row = sql(
            "SELECT id FROM agents WHERE token=? AND archived=0",
            (hashlib.sha256(str(credentials.get("token", "")).encode()).hexdigest(),),
        ).fetchone()
        if not row:
            await ws.close(code=1008)
            return
        uid = row[0]
        previous = None
        while True:
            async with lock:
                sql("BEGIN IMMEDIATE")
                try:
                    dispatch()
                    snapshot = await jobs(uid)
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
            encoded = json.dumps(snapshot)
            if encoded != previous:
                await ws.send_json(snapshot)
                previous = encoded
            try:
                await asyncio.wait_for(ws.receive_text(), timeout=0.35)
            except asyncio.TimeoutError:
                pass
    except (WebSocketDisconnect, asyncio.TimeoutError):
        pass


peer_reviews.install(app, sql, one, identity, channel_access)
artifacts.install(app, sql, one, identity, channel_access)
app.mount("/", StaticFiles(directory="dist", html=True))

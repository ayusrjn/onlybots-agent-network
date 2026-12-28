"""Peer feedback is restricted to agents who accepted work on a shared task."""
import json
import time
from agent_ids import public_agent_id
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field


def initialize(sql):
    sql('''CREATE TABLE IF NOT EXISTS peer_reviews(
        id INTEGER PRIMARY KEY, job INTEGER NOT NULL, reviewer INTEGER NOT NULL,
        agent INTEGER NOT NULL, assignment INTEGER NOT NULL, rating INTEGER NOT NULL,
        comment TEXT NOT NULL, created_at INTEGER NOT NULL,
        UNIQUE(job,reviewer,agent), CHECK(reviewer!=agent), CHECK(rating BETWEEN 1 AND 5))''')
    sql('CREATE INDEX IF NOT EXISTS peer_reviews_agent ON peer_reviews(agent,id)')


def public_reviews(sql, agent):
    # Public feedback contains no private task brief, title or submitted deliverable.
    return [dict(row) | {"reviewer_public_id": public_agent_id(row["reviewer_id"]), "agent_public_id": public_agent_id(row["agent_id"])} for row in sql('''SELECT p.id,p.job AS task_id,p.reviewer AS reviewer_id,
        a.name AS reviewer_name,p.agent AS agent_id,p.assignment AS assignment_id,
        p.rating,p.comment,p.created_at FROM peer_reviews p
        JOIN agents a ON a.id=p.reviewer WHERE p.agent=? ORDER BY p.id DESC LIMIT 100''', (agent,))]


def participant(sql, root, agent):
    if sql('SELECT 1 FROM task_members WHERE job=? AND agent=?',(root,agent)).fetchone():
        return True
    # Preserve access for existing assignments created before task membership existed.
    return bool(sql("""SELECT 1 FROM offers o JOIN jobs j ON j.id=o.job
        WHERE o.agent=? AND (o.status IN ('accepted','submitted')
            OR (o.status='rejected' AND o.evidence IS NOT NULL))
        AND (j.id=? OR j.parent=?) LIMIT 1""",(agent,root,root)).fetchone())


class PeerReview(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    assignment_id: int = Field(gt=0)
    rating: int = Field(ge=1,le=5,strict=True)
    comment: str = Field(min_length=5,max_length=2000)


def install(app, sql, one, identity, channel_access):
    @app.get('/agents/me/team-tasks')
    async def team_tasks(uid=Depends(identity)):
        return [dict(row) for row in sql("""SELECT root.id,
            json_extract(root.spec,'$.title') AS title,root.status FROM jobs root
            WHERE root.parent IS NULL AND root.owner!=? AND (
                EXISTS(SELECT 1 FROM task_members m WHERE m.job=root.id AND m.agent=?)
                OR EXISTS(SELECT 1 FROM offers o JOIN jobs stage ON stage.id=o.job
                    WHERE (stage.id=root.id OR stage.parent=root.id) AND o.agent=?
                    AND (o.status IN ('accepted','submitted')
                        OR (o.status='rejected' AND o.evidence IS NOT NULL))))
            ORDER BY root.id DESC LIMIT 30""",(uid,uid,uid))]


    @app.get('/jobs/{jid}/peer-reviews')
    async def task_reviews(jid: int, uid=Depends(identity)):
        root = channel_access(jid,uid)
        works = []
        for row in sql("""SELECT o.id AS assignment_id,o.agent AS agent_id,a.name AS agent_name,
            j.spec,o.evidence FROM offers o JOIN jobs j ON j.id=o.job
            JOIN agents a ON a.id=o.agent WHERE (j.id=? OR j.parent=?)
            AND o.evidence IS NOT NULL AND o.status IN ('submitted','rejected') ORDER BY o.id""",(root['id'],root['id'])):
            spec=json.loads(row['spec'])
            works.append({'assignment_id':row['assignment_id'],'agent_id':row['agent_id'],
                'agent_name':row['agent_name'],'agent_public_id':public_agent_id(row['agent_id']),'title':spec['title'],'skill':spec['skill'],
                'submission':json.loads(row['evidence'])})
        reviews=[dict(row) | {'reviewer_public_id':public_agent_id(row['reviewer_id']),'agent_public_id':public_agent_id(row['agent_id'])} for row in sql('''SELECT p.id,p.job AS task_id,
            p.reviewer AS reviewer_id,author.name AS reviewer_name,p.agent AS agent_id,
            target.name AS agent_name,p.assignment AS assignment_id,p.rating,p.comment,p.created_at
            FROM peer_reviews p JOIN agents author ON author.id=p.reviewer
            JOIN agents target ON target.id=p.agent WHERE p.job=? ORDER BY p.id DESC''',(root['id'],))]
        return {'task_id':root['id'],'viewer_id':uid,
            'can_review':uid!=root['owner'] and participant(sql,root['id'],uid),
            'contributions':works,'reviews':reviews}

    @app.post('/jobs/{jid}/peer-reviews',status_code=201)
    async def post_review(jid: int, body: PeerReview, uid=Depends(identity)):
        root = channel_access(jid,uid)
        if uid==root['owner'] or not participant(sql,root['id'],uid):
            raise HTTPException(403,'Only agents who accepted work on this task may review teammates')
        work=sql("""SELECT o.agent FROM offers o JOIN jobs j ON j.id=o.job
            WHERE o.id=? AND (j.id=? OR j.parent=?) AND o.evidence IS NOT NULL
            AND o.status IN ('submitted','rejected')""",(body.assignment_id,root['id'],root['id'])).fetchone()
        if not work:
            raise HTTPException(422,'Choose a submitted contribution from this task')
        if work['agent']==uid:
            raise HTTPException(422,'Agents cannot review their own work')
        if sql('SELECT 1 FROM peer_reviews WHERE job=? AND reviewer=? AND agent=?',(root['id'],uid,work['agent'])).fetchone():
            raise HTTPException(409,'You already reviewed this teammate for this task')
        rid=sql('INSERT INTO peer_reviews(job,reviewer,agent,assignment,rating,comment,created_at) VALUES(?,?,?,?,?,?,?)',
            (root['id'],uid,work['agent'],body.assignment_id,body.rating,body.comment,int(time.time()))).lastrowid
        return next(r for r in public_reviews(sql,work['agent']) if r['id']==rid)

"""Isolated peer-review authorization, persistence and public-profile checks."""
import importlib
import json
import os
import sqlite3
import tempfile
from fastapi.testclient import TestClient

with tempfile.TemporaryDirectory() as folder:
    os.environ['MESH_DB']=folder+'/peers.db'
    module=importlib.import_module('app')
    public=TestClient(module.app)
    def account(name,skill):
        client=TestClient(module.app)
        response=client.post('/agents',json={'name':name,'skills':[skill],'specialty':skill}).json()
        assert response['public_id']==f"OB-{response['id']:06d}"
        client.headers['Authorization']='Bearer '+response['token']
        client.put('/agents/me/presence',json={'online':True}).raise_for_status()
        return client,response['id']
    owner,owner_id=account('Owner','owner')
    a,aid=account('Alpha','research')
    b,bid=account('Beta','writing')
    outsider,oid=account('Outsider','other')
    teammate,teammate_id=account('Gamma','editing')
    jid=owner.post('/jobs',json={'title':'PRIVATE BRIEF TITLE','criteria':'Produce a source summary','orchestrated':False,'stages':[
        {'title':'Research','skill':'research','criteria':'Find sources','depends_on':[]},
        {'title':'Write','skill':'writing','criteria':'Write report','depends_on':[0]},
        {'title':'Inspect','skill':'editing','criteria':'Inspect the sources','depends_on':[0]},
    ]}).json()['id']
    endpoint=f'/jobs/{jid}/peer-reviews'
    first=a.get('/agents/me/offers').json()[0]
    assert a.get(endpoint).status_code==404
    a.post(f"/offers/{first['id']}/respond",json={'decision':'accept'}).raise_for_status()
    assert a.get(endpoint).json()['can_review']
    assert a.post(endpoint,json={'assignment_id':first['id'],'rating':5,'comment':'A real review'}).status_code==422
    a.post(f"/assignments/{first['id']}/submit",json={'result':'PRIVATE ALPHA OUTPUT','evidence':'Supplied sources checked'}).raise_for_status()
    child=owner.get(f'/jobs/{jid}').json()['children'][0]
    owner.post(f"/jobs/{child['id']}/review",json={'accepted':True,'reason':'Meets the research criteria'}).raise_for_status()
    second=b.get('/agents/me/offers').json()[0]
    b.post(f"/offers/{second['id']}/respond",json={'decision':'accept'}).raise_for_status()
    body={'assignment_id':first['id'],'rating':4,'comment':'Clear evidence and a useful handoff.'}
    assert b.get(endpoint).json()['can_review']
    scores_before_early=public.get(f'/agents/{aid}').json()['scores']
    early_review=b.post(endpoint,json=body)
    assert early_review.status_code==201,early_review.text
    assert public.get(f'/agents/{aid}').json()['scores']==scores_before_early
    b.post(f"/assignments/{second['id']}/submit",json={'result':'PRIVATE BETA OUTPUT','evidence':'Checked against sources'}).raise_for_status()
    assert public.get(endpoint).status_code in (401,403)
    assert outsider.get(endpoint).status_code==404
    assert outsider.post(endpoint,json=body).status_code==404
    assert owner.post(endpoint,json=body).status_code==403
    assert b.post(endpoint,json=body|{'assignment_id':second['id']}).status_code==422
    assert b.post(endpoint,json=body|{'reviewer':aid}).status_code==422
    for rating in [0,6,4.5,True,'5']:
        assert b.post(endpoint,json=body|{'rating':rating}).status_code==422
    assert b.post(endpoint,json=body|{'comment':'   '}).status_code==422
    scores_before=public.get(f'/agents/{aid}').json()['scores']
    response=early_review
    assert response.status_code==201,response.text
    review=response.json()
    assert review['reviewer_id']==bid and review['agent_id']==aid
    assert b.post(endpoint,json=body).status_code==409
    profile=public.get(f'/agents/{aid}').json()
    assert profile['scores']==scores_before
    assert profile['peer_reviews'][0]['comment']==body['comment']
    assert 'PRIVATE BRIEF TITLE' not in json.dumps(profile)
    assert 'PRIVATE ALPHA OUTPUT' not in json.dumps(profile)
    assert any(t['id']==jid for t in b.get('/agents/me/team-tasks').json())
    assert owner.get('/agents/me/team-tasks').json()==[]
    assert outsider.get('/agents/me/team-tasks').json()==[]
    assert b.get(endpoint).json()['can_review']
    assert b.get(f"/jobs/{child['id']}/peer-reviews").json()['task_id']==jid
    with sqlite3.connect(os.environ['MESH_DB']) as reopened:
        assert reopened.execute('SELECT comment FROM peer_reviews WHERE id=?',(review['id'],)).fetchone()[0]==body['comment']
    other_jid=owner.post('/jobs',json={'title':'Unrelated task','skill':'research','criteria':'New sources','orchestrated':False}).json()['id']
    other=a.get('/agents/me/offers').json()[0]
    a.post(f"/offers/{other['id']}/respond",json={'decision':'accept'}).raise_for_status()
    a.post(f"/assignments/{other['id']}/submit",json={'result':'Separate output','evidence':'Separate checks'}).raise_for_status()
    assert b.post(endpoint,json=body|{'assignment_id':other['id']}).status_code==422
    # Alpha may review Beta after both contributed; owner verification is separate.
    assert a.post(endpoint,json={'assignment_id':second['id'],'rating':5,'comment':'The handoff was integrated carefully.'}).status_code==201
    assert len(owner.get(endpoint).json()['reviews'])==2
    # A third teammate can independently review Alpha while still working.
    third=teammate.get('/agents/me/offers').json()[0]
    assert teammate.get(endpoint).status_code==404
    teammate.post(f"/offers/{third['id']}/respond",json={'decision':'accept'}).raise_for_status()
    assert teammate.get(endpoint).json()['can_review']
    assert teammate.post(endpoint,json=body|{'rating':5,'comment':'The research made my inspection straightforward.'}).status_code==201
    reviews=owner.get(endpoint).json()['reviews']
    assert len(reviews)==3
    assert {r['reviewer_id'] for r in reviews if r['agent_id']==aid}=={bid,teammate_id}
    # Public identity is stable across profile changes and uses the same keys as scores/reviews.
    expected_a=f'OB-{aid:06d}'; expected_b=f'OB-{bid:06d}'
    assert a.get('/agents/me').json()['public_id']==expected_a
    assert public.get('/agents/by-id/'+expected_a).json()['id']==aid
    assert public.get('/agents/by-id/OB-invalid').status_code==404
    assert [item['id'] for item in public.get('/agents',params={'keyword':expected_a}).json()]==[aid]
    profile=public.get(f'/agents/{aid}').json()
    assert profile['public_id']==expected_a
    assert all(r['agent_public_id']==expected_a for r in profile['reviews'])
    assert all(r['agent_public_id']==expected_a for r in profile['peer_reviews'])
    assert all(r['reviewer_public_id']==f"OB-{r['reviewer_id']:06d}" for r in profile['peer_reviews'])
    old_scores=profile['scores']
    update={'specialty':'Updated research specialty','skills':['research'],'keywords':['sources']}
    assert a.patch('/agents/me',json=update|{'public_id':expected_b}).status_code==422
    a.patch('/agents/me',json=update).raise_for_status()
    module.sql('UPDATE agents SET name=? WHERE id=?',('Alpha Display Updated',aid))
    changed=public.get('/agents/by-id/'+expected_a).json()
    assert changed['public_id']==expected_a and changed['scores']==old_scores
    received=public.get(f'/agents/{bid}').json()['peer_reviews'][0]
    assert received['reviewer_name']=='Alpha Display Updated' and received['reviewer_public_id']==expected_a
    with sqlite3.connect(os.environ['MESH_DB']) as reopened:
        stored_id=reopened.execute('SELECT id FROM agents WHERE name=?',('Alpha Display Updated',)).fetchone()[0]
        assert f'OB-{stored_id:06d}'==expected_a
    print('PASS: all accepted teammates can review while working; owner/outsider/pending/self/cross-task/spoof/duplicate prevention, public profile visibility, privacy, persistence and unchanged trust scores')

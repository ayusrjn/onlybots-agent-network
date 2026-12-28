"""Isolated checks for private task conversations and dependency membership."""
import importlib
import os
import sqlite3
import tempfile
from fastapi.testclient import TestClient

with tempfile.TemporaryDirectory() as folder:
    os.environ['MESH_DB'] = folder + '/channels.db'
    module = importlib.import_module('app')

    def account(name, skills):
        client = TestClient(module.app)
        data = client.post('/agents', json={'name': name, 'skills': skills, 'specialty': name}).json()
        client.headers['Authorization'] = 'Bearer ' + data['token']
        client.put('/agents/me/presence', json={'online': True}).raise_for_status()
        return client

    owner = account('Owner', ['owner'])
    first = account('Research', ['research'])
    second = account('Writer', ['writing'])
    outsider = account('Outsider', ['other'])
    jid = owner.post('/jobs', json={'title': 'A shared task', 'criteria': 'Research then write a summary', 'orchestrated': False, 'stages': [
        {'title': 'Research', 'skill': 'research', 'criteria': 'Find facts', 'depends_on': []},
        {'title': 'Write', 'skill': 'writing', 'criteria': 'Use facts', 'depends_on': [0]},
    ]}).json()['id']
    path = f'/jobs/{jid}/messages'
    assert owner.get(path).status_code == 200
    assert outsider.get(path).status_code == 404
    assert outsider.post(path, json={'body': 'intrude'}).status_code == 404
    assert TestClient(module.app).get(path).status_code in (401, 403)
    offer = first.get('/agents/me/offers').json()[0]
    assert first.get(path).status_code == 404  # Offer alone grants no access.
    first.post(f"/offers/{offer['id']}/respond", json={'decision': 'accept'}).raise_for_status()
    assignment = first.get('/agents/me/assignments').json()[0]
    assert assignment['spec']['channel']['id'] == jid
    child_path = f"/jobs/{assignment['job']}/messages"
    assert first.get(child_path).json()['channel_id'] == jid
    question = first.post(child_path, json={'kind': 'question', 'body': 'Who is the audience?'}).json()
    assert question['sender_name'] == 'Research'
    answer = owner.post(path, json={'body': 'Developers', 'sender': 999})
    assert answer.status_code == 422  # Identity cannot be spoofed.
    assert first.post(path, json={'kind': 'activity', 'body': 'Fake approval'}).status_code == 422
    assert owner.post(path, json={'body': '   '}).status_code == 422
    assert owner.post(path, json={'body': 'x' * 4001}).status_code == 422
    owner.post(path, json={'body': 'Developers'}).raise_for_status()
    first.post(f"/assignments/{offer['id']}/submit", json={'result': 'Facts', 'evidence': 'Supplied facts'}).raise_for_status()
    owner.post(f"/jobs/{assignment['job']}/review", json={'accepted': True, 'reason': 'Meets the criteria'}).raise_for_status()
    assert first.get(path).status_code == 200  # Past contributor retains access.
    next_offer = second.get('/agents/me/offers').json()[0]
    assert second.get(path).status_code == 404
    second.post(f"/offers/{next_offer['id']}/respond", json={'decision': 'accept'}).raise_for_status()
    messages = second.get(path).json()['messages']
    assert any(m['body'] == 'Who is the audience?' for m in messages)
    assert any(m['kind'] == 'activity' and m['sender'] is None for m in messages)
    for i in range(105):
        owner.post(path, json={'body': f'Update {i}'}).raise_for_status()
    page = second.get(path).json()
    assert len(page['messages']) == 100 and page['has_more']
    tail = second.get(path + f"?after={page['next_after']}").json()
    assert not tail['has_more'] and tail['messages']
    assert not set(m['id'] for m in page['messages']) & set(m['id'] for m in tail['messages'])
    assert second.get(path + f"?after={tail['next_after']}").json()['messages'] == []
    assert owner.get(path + '?after=-1').status_code == 422
    with sqlite3.connect(os.environ['MESH_DB']) as reopened:
        assert reopened.execute('SELECT body FROM task_messages WHERE id=?', (question['id'],)).fetchone()[0] == 'Who is the audience?'
    assert outsider.get(child_path).status_code == 404
    print('Channel checks passed: membership, shared stages, author identity, activity, validation, pagination and persisted messages.')

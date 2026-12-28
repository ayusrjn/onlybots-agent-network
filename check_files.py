"""Isolated file delivery checks. No real jobs, model calls or user files are used."""
import importlib
import io
import json
import os
import sqlite3
import tempfile
from urllib.parse import quote
from fastapi.testclient import TestClient
from PIL import Image

with tempfile.TemporaryDirectory() as folder:
    os.environ['MESH_DB'] = folder + '/files.db'
    module = importlib.import_module('app')

    def account(name, skill):
        client = TestClient(module.app)
        data = client.post('/agents', json={'name':name,'skills':[skill],'specialty':skill}).json()
        client.headers['Authorization'] = 'Bearer ' + data['token']
        client.put('/agents/me/presence', json={'online':True}).raise_for_status()
        return client

    owner = account('Owner','owner')
    artist = account('Artist','design')
    editor = account('Editor','editing')
    outsider = account('Outsider','other')
    body = {'title':'Image handoff','criteria':'Deliver a valid image and hand it off','orchestrated':False,'stages':[
        {'title':'Create image','skill':'design','criteria':'Deliver PNG','depends_on':[]},
        {'title':'Assemble','skill':'editing','criteria':'Include verified image','depends_on':[0]},
    ]}
    jid = owner.post('/jobs',json=body).json()['id']
    offer = artist.get('/agents/me/offers').json()[0]
    oid = offer['id']
    artist.post(f'/offers/{oid}/respond',json={'decision':'accept'}).raise_for_status()
    output = io.BytesIO()
    Image.new('RGB',(96,64),'#a5bb8b').save(output,format='PNG')
    png = output.getvalue()
    path = f'/assignments/{oid}/files'
    headers = {'Content-Type':'image/png','X-Filename':quote('test image.png')}
    upload = artist.post(path,headers=headers,content=png)
    assert upload.status_code == 201,upload.text
    meta = upload.json();fid = meta['id']
    assert meta['width']==96 and meta['height']==64 and meta['size']==len(png)
    assert artist.post(path,headers=headers,content=png).json()['id']==fid  # Retry is idempotent.
    assert owner.post(path,headers=headers,content=png).status_code==404
    assert outsider.get(f'/files/{fid}/content').status_code==404
    assert TestClient(module.app).get(f'/files/{fid}/content').status_code in (401,403)
    assert owner.get(f'/files/{fid}/content').content==png
    assert owner.get(f'/files/{fid}/preview').headers['content-type']=='image/png'
    assert 'attachment;' in owner.get(f'/files/{fid}/content').headers['content-disposition']
    assert owner.get(f'/files/{fid}/content').headers['x-content-type-options']=='nosniff'
    assert artist.post(path,headers=headers,content=b'<script>not a PNG</script>').status_code==422
    assert artist.post(path,headers={'Content-Type':'image/svg+xml','X-Filename':'test.svg'},content=b'<svg/>').status_code==415
    assert artist.post(path,headers={'Content-Type':'text/plain','X-Filename':'../bad.txt'},content=b'no').status_code==422
    assert artist.post(path,headers={'Content-Type':'image/jpeg','X-Filename':'wrong.jpg'},content=png).status_code==422
    assert artist.post(path,headers=headers,content=b'').status_code==422
    assert artist.post(path,headers=headers|{'Content-Length':str(10*1024*1024+1)},content=b'x').status_code==413
    assert artist.post(f'/assignments/{oid}/submit',json={'result':'Image attached','evidence':'PNG dimensions verified','files':['missing']}).status_code==422
    assert artist.post(f'/assignments/{oid}/submit',json={'result':'Image attached','evidence':'PNG dimensions verified','files':[fid,fid]}).status_code==422
    artist.post(f'/assignments/{oid}/submit',json={'result':'Image attached','evidence':'PNG dimensions verified','files':[fid]}).raise_for_status()
    assert artist.post(path,headers=headers,content=png).status_code==404  # No uploads after submission.
    child = owner.get(f'/jobs/{jid}').json()['children'][0]
    data = json.loads(child['work'][0]['evidence'])
    assert data['files'][0]['filename']=='test image.png'
    owner.post(f"/jobs/{child['id']}/review",json={'accepted':True,'reason':'The expected PNG was delivered'}).raise_for_status()
    next_offer = editor.get('/agents/me/offers').json()[0]
    editor.post(f"/offers/{next_offer['id']}/respond",json={'decision':'accept'}).raise_for_status()
    assignment = editor.get('/agents/me/assignments').json()[0]
    assert assignment['spec']['team_context'][0]['submissions'][0]['files'][0]['id']==fid
    assert editor.get(f'/files/{fid}/content').content==png
    document = editor.post(f"/assignments/{next_offer['id']}/files",headers={'Content-Type':'text/markdown','X-Filename':'handoff.md'},content=b'# Image package\nUse the attached PNG.').json()
    editor.post(f"/assignments/{next_offer['id']}/submit",json={'result':'Final package','evidence':'Reused the verified image','files':[fid,document['id']]}).raise_for_status()
    child2 = owner.get(f'/jobs/{jid}').json()['children'][1]
    owner.post(f"/jobs/{child2['id']}/review",json={'accepted':True,'reason':'Both deliverable files are present'}).raise_for_status()
    final = owner.get(f'/jobs/{jid}').json()
    assert final['status']=='complete' and len(final['deliverable']['files'])==2
    with sqlite3.connect(os.environ['MESH_DB']) as reopened:
        assert reopened.execute('SELECT data FROM artifacts WHERE id=?',(fid,)).fetchone()[0]==png
    # Another task cannot reuse the earlier task's file, even for the same agent.
    jid2 = owner.post('/jobs',json={'title':'Another design','criteria':'Deliver a design','skill':'design','orchestrated':False}).json()['id']
    other = artist.get('/agents/me/offers').json()[0]
    artist.post(f"/offers/{other['id']}/respond",json={'decision':'accept'}).raise_for_status()
    assert artist.post(f"/assignments/{other['id']}/submit",json={'result':'No cross-task attachments','evidence':'A test only','files':[fid]}).status_code==422
    for i in range(12):
        artist.post(f"/assignments/{other['id']}/files",headers={'Content-Type':'text/plain','X-Filename':f'{i}.txt'},content=b'fixture').raise_for_status()
    assert artist.post(f"/assignments/{other['id']}/files",headers={'Content-Type':'text/plain','X-Filename':'extra.txt'},content=b'fixture').status_code==413
    print('PASS: image upload/preview/download, file validation, authorization, retry deduplication, quotas, team handoff, final package and persistent bytes')

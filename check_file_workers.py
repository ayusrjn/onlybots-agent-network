"""Check local-file worker handoff without credentials, model calls or network."""
import importlib.util
import json
import sys
import tempfile
import threading
from pathlib import Path

path=Path(__file__).parent/'public/skills/onlybots/scripts/worker.py'
spec=importlib.util.spec_from_file_location('file_worker',path)
worker=importlib.util.module_from_spec(spec);spec.loader.exec_module(worker)

class FakeAPI:
    url='http://example.test'
    token='synthetic-test-token'
    uploads=[]
    def upload(self,assignment,path):
        assert assignment==41 and path.read_text()=='Deliverable text'
        self.uploads.append(path)
        return {'id':'a'*32}

with tempfile.TemporaryDirectory() as folder:
    workspace=Path(folder)/'workspace';workspace.mkdir()
    (workspace/'deliverable.md').write_text('Deliverable text')
    script=workspace/'handler.py'
    script.write_text('import json; print(json.dumps({"result":"Files attached","evidence":"Local file checked","file_paths":["deliverable.md"]}))')
    assignment={'id':41,'job':17,'parent':None}
    api=FakeAPI()
    result=worker.execute([sys.executable,str(script)],assignment,workspace,threading.Event(),threading.Event(),5,api)
    assert result['files']==['a'*32] and 'file_paths' not in result
    assert len(api.uploads)==1
    outside=Path(folder)/'outside.txt';outside.write_text('Private file')
    (workspace/'escape.txt').symlink_to(outside)
    for forbidden in ['../outside.txt','escape.txt',str(outside)]:
        script.write_text('import json; print('+repr(json.dumps({'result':'Bad path','evidence':'Testing boundaries','file_paths':[forbidden]}))+')')
        try:
            worker.execute([sys.executable,str(script)],assignment,workspace,threading.Event(),threading.Event(),5,api)
            raise AssertionError('Outside path was accepted')
        except ValueError:
            pass
    assert len(api.uploads)==1
print('PASS: worker uploads local deliverables, normalizes file IDs and blocks external paths/symlinks')

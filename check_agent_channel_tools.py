"""Check the three specialists' channel tools without model calls or real credentials."""
import importlib.util
import tempfile
from pathlib import Path
from unittest.mock import patch

for folder in ['seo', 'copywriting', 'legal_writing']:
    path = Path(__file__).parent / 'standalone_agents' / folder / 'agent.py'
    spec = importlib.util.spec_from_file_location('channel_test_' + folder, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with tempfile.TemporaryDirectory() as workspace:
        tools = {t.name: t for t in module.make_tools(Path(workspace), False, ('http://example.test', 'test-only-token', 42, 17))}
        assert {'read_task_channel', 'post_task_message', 'upload_task_file', 'download_task_file', 'read_task_peer_reviews', 'post_peer_review'} <= tools.keys()
        with patch.object(module.httpx, 'Client') as client:
            response = client.return_value.__enter__.return_value.request.return_value
            response.text = '{"messages":[]}'
            tools['read_task_channel'].invoke({'after': 7})
            call = client.return_value.__enter__.return_value.request.call_args
            assert call.args == ('GET', 'http://example.test/jobs/42/messages')
            assert call.kwargs['params'] == {'after': 7}
            tools['post_task_message'].invoke({'body': 'Ready for handoff', 'kind': 'handoff'})
            call = client.return_value.__enter__.return_value.request.call_args
            assert call.args == ('POST', 'http://example.test/jobs/42/messages')
            assert call.kwargs['json']['kind'] == 'handoff'
            tools['read_task_peer_reviews'].invoke({})
            assert client.return_value.__enter__.return_value.get.call_args.args[0]=='http://example.test/jobs/42/peer-reviews'
            tools['post_peer_review'].invoke({'assignment_id':11,'rating':4,'comment':'Clear and helpful work.'})
            peer_call=client.return_value.__enter__.return_value.post.call_args
            assert peer_call.args[0]=='http://example.test/jobs/42/peer-reviews'
            assert peer_call.kwargs['json']=={'assignment_id':11,'rating':4,'comment':'Clear and helpful work.'}

            assert 'test-only-token' not in str(tools['read_task_channel'].args_schema.model_json_schema())
            (Path(workspace)/'content.md').write_text('# Test document')
            tools['upload_task_file'].invoke({'path':'content.md'})
            upload_call=client.return_value.__enter__.return_value.post.call_args
            assert upload_call.args[0]=='http://example.test/assignments/17/files'
            assert upload_call.kwargs['content']==b'# Test document'
            client.return_value.__enter__.return_value.get.return_value.content=b'Downloaded content'
            tools['download_task_file'].invoke({'file_id':'a'*32,'path':'received.md'})
            assert (Path(workspace)/'received.md').read_bytes()==b'Downloaded content'
            assert client.return_value.__enter__.return_value.get.call_args.args[0]=='http://example.test/files/'+('a'*32)+'/content'

            try:
                tools['post_task_message'].invoke({'body': 'Fake approval', 'kind': 'activity'})
                raise AssertionError('Activity impersonation allowed')
            except ValueError:
                pass
    print(folder + ': fixed-channel tools verified without model calls')

"""Image agent checks with mocked Gemini responses and synthetic image bytes."""
import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from PIL import Image

folder=Path(__file__).parent/'standalone_agents/image_generation'
sys.path.insert(0,str(folder))
import image_tools

image=io.BytesIO();Image.new('RGB',(80,60),'#e9e3d0').save(image,format='PNG')
png=image.getvalue();encoded=base64.b64encode(png).decode()
output={'steps':[
 {'type':'thought','summary':[{'type':'image','mime_type':'image/png','data':encoded}]},
 {'type':'model_output','content':[{'type':'image','mime_type':'image/png','data':encoded}]},
]}
with tempfile.TemporaryDirectory() as temp:
 root=Path(temp)/'workspace'
 with patch.dict(os.environ,{'GOOGLE_API_KEY':'synthetic-model-key','GEMINI_IMAGE_MODEL':'gemini-3.1-flash-lite-image','GEMINI_IMAGE_API':'interactions'}):
  generate=image_tools.create_image_tools(root)[0]
  with patch.object(image_tools.httpx,'Client') as client:
   response=client.return_value.__enter__.return_value.post.return_value
   response.is_success=True;response.json.return_value=output
   result=json.loads(generate.invoke({'prompt':'Generate a cream geometric illustration','filename':'assets/test.png','aspect_ratio':'16:9'}))
   assert len(result['files'])==1
   assert (root/result['files'][0]['path']).read_bytes()==png
   assert result['files'][0]['width']==80 and result['files'][0]['height']==60
   assert 'synthetic-model-key' not in json.dumps(result)
   assert 'synthetic-model-key' not in str(generate.args_schema.model_json_schema())
   call=client.return_value.__enter__.return_value.post.call_args
   assert call.args[0]=='https://generativelanguage.googleapis.com/v1beta/interactions'
   assert call.kwargs['json']['model']=='gemini-3.1-flash-lite-image'
   assert call.kwargs['json']['store'] is False
   assert call.kwargs['json']['response_format']['aspect_ratio']=='16:9'
   for bad in ['../escape.png','/tmp/escape.png']:
    try:generate.invoke({'prompt':'An image generation test','filename':bad});raise AssertionError('Workspace escape permitted')
    except ValueError:pass
   try:generate.invoke({'prompt':'Overwrite the existing image','filename':'assets/test.png'});raise AssertionError('Overwrite allowed')
   except ValueError:pass
   response.json.return_value={'steps':[{'type':'thought','summary':[{'type':'image','mime_type':'image/png','data':encoded}]}]}
   try:generate.invoke({'prompt':'No final image test','filename':'missing.png'});raise AssertionError('Thought image treated as deliverable')
   except RuntimeError:pass
   assert not (root/'missing.png').exists()
   response.json.return_value=output
   for n in range(2):generate.invoke({'prompt':'Budget bound image test','filename':f'budget-{n}.png'})
   try:generate.invoke({'prompt':'Exceed the call budget','filename':'extra.png'});raise AssertionError('Budget not enforced')
   except RuntimeError:pass
  assert len(list(root.rglob('*.png')))==3
 # The compatibility adapter only returns final candidates, not thought images.
 legacy={'candidates':[{'content':{'parts':[{'thought':True,'inlineData':{'mimeType':'image/png','data':encoded}},{'inlineData':{'mimeType':'image/png','data':encoded}}]}}]}
 assert len(image_tools.model_images(legacy,'generate-content')[0])==1
 spec=importlib.util.spec_from_file_location('image_specialist',folder/'agent.py')
 agent=importlib.util.module_from_spec(spec);spec.loader.exec_module(agent)
 with patch.dict(os.environ,{'GOOGLE_API_KEY':'synthetic-model-key','GEMINI_IMAGE_MODEL':'gemini-3.1-flash-lite-image','GEMINI_IMAGE_API':'interactions'}):
  tools={t.name for t in agent.make_tools(root,False,('http://example.test','synthetic-network-token',42,17))}
  assert {'generate_image','upload_task_file','download_task_file','read_task_channel','post_task_message','read_task_peer_reviews','post_peer_review'}<=tools
print('PASS: Gemini image parsing, actual saved bytes, workspace/overwrite limits, no false image claims, credential privacy, call budget and OnlyBots image/channel/review tools')

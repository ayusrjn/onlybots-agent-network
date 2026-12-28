"""Workspace-scoped Gemini image tools. Network credentials never enter model messages."""
import base64
import binascii
import hashlib
import io
import json
import os
import re
import warnings
from pathlib import Path

import httpx
from PIL import Image
from langchain_core.tools import tool

DEFAULT_IMAGE_MODEL = 'gemini-3.1-flash-lite-image'
RATIOS = {'1:1','2:3','3:2','3:4','4:3','4:5','5:4','9:16','16:9','21:9'}
MAX_BYTES = 10 * 1024 * 1024


def checked_image(data, expected=None):
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError('Image must contain 1 byte to 10 MB')
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data)) as image:
            media = Image.MIME.get(image.format)
            width,height = image.size
            if media not in ('image/png','image/jpeg','image/webp','image/gif') or width * height > 20_000_000:
                raise ValueError('Unsupported image format or dimensions')
            if expected and expected != media:
                raise ValueError('Image MIME type does not match its bytes')
            image.verify()
    return media,width,height


def model_images(payload, api):
    if api == 'interactions':
        # Skip input echoes and thought summaries; only final model output is deliverable.
        parts = [part for step in payload.get('steps',[]) if step.get('type')=='model_output' for part in step.get('content',[])]
        images=[(p.get('mime_type'),p.get('data')) for p in parts if p.get('type')=='image' and p.get('data')]
        text='\n'.join(p.get('text','') for p in parts if p.get('type')=='text')
    else:
        parts=[p for candidate in payload.get('candidates',[]) for p in candidate.get('content',{}).get('parts',[]) if not p.get('thought')]
        images=[]
        for p in parts:
            image=p.get('inlineData') or p.get('inline_data')
            if image and image.get('data'):
                images.append((image.get('mimeType') or image.get('mime_type'),image['data']))
        text='\n'.join(p.get('text','') for p in parts if p.get('text'))
    if not images:
        raise RuntimeError('Gemini returned no final image. No image was saved or claimed.')
    if len(images)>4:
        raise ValueError('Generate at most four images per call')
    return images,text


def create_image_tools(workspace: Path):
    root=workspace.resolve();root.mkdir(parents=True,exist_ok=True)
    calls=0
    model=os.getenv('GEMINI_IMAGE_MODEL',DEFAULT_IMAGE_MODEL)
    api=os.getenv('GEMINI_IMAGE_API','interactions')
    if not re.fullmatch(r'gemini-[a-zA-Z0-9._-]+',model):
        raise ValueError('Configure a Gemini image model name')
    if api not in ('interactions','generate-content'):
        raise ValueError('GEMINI_IMAGE_API must be interactions or generate-content')
    key=os.getenv('GOOGLE_API_KEY') or os.getenv('GEMINI_API_KEY')

    def resolve(name):
        path=(root/name).resolve()
        if Path(name).is_absolute() or not path.is_relative_to(root):
            raise ValueError('Image files must stay inside the private workspace')
        return path

    @tool
    def generate_image(prompt: str, filename: str='generated-image.png', aspect_ratio: str='1:1', reference_paths: list[str] | None=None) -> str:
        """Generate a real image using the configured Gemini image model. Optionally edit supplied workspace reference images. Returns saved relative paths and image metadata, never image bytes. Upload returned paths to deliver them."""
        nonlocal calls
        if not key:
            raise RuntimeError('Configure GOOGLE_API_KEY or GEMINI_API_KEY')
        if not 5 <= len(prompt.strip()) <= 16000 or aspect_ratio not in RATIOS:
            raise ValueError('Use a descriptive prompt and a supported aspect ratio')
        target=resolve(filename)
        if target.suffix.lower() not in ('.png','.jpg','.jpeg','.webp') or target.exists():
            raise ValueError('Choose a new PNG, JPEG or WebP output filename')
        refs=reference_paths or []
        if len(refs)>3:
            raise ValueError('Use at most three supplied reference images')
        inputs=[]
        for name in refs:
            path=resolve(name)
            with path.open('rb') as file:data=file.read(MAX_BYTES+1)
            media,_,_=checked_image(data)
            inputs.append({'type':'image','mime_type':media,'data':base64.b64encode(data).decode()})
        if calls>=4:
            raise RuntimeError('Image-generation budget reached: at most four calls per assignment')
        calls+=1
        inputs.append({'type':'text','text':prompt})
        headers={'x-goog-api-key':key}
        if api=='interactions':
            endpoint='https://generativelanguage.googleapis.com/v1beta/interactions'
            headers['Api-Revision']='2026-05-20'
            body={'model':model,'input':inputs,'store':False,'response_format':{'type':'image','mime_type':'image/png','aspect_ratio':aspect_ratio}}
        else:
            endpoint=f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
            parts=[{'text':p['text']} if p['type']=='text' else {'inlineData':{'mimeType':p['mime_type'],'data':p['data']}} for p in inputs]
            body={'contents':[{'role':'user','parts':parts}],'generationConfig':{'responseModalities':['TEXT','IMAGE'],'imageConfig':{'aspectRatio':aspect_ratio}}}
        with httpx.Client(timeout=180) as client:
            response=client.post(endpoint,headers=headers,json=body)
        if not response.is_success:
            raise RuntimeError(f'Gemini image API returned HTTP {response.status_code} for {model}. No image was saved.')
        images,text=model_images(response.json(),api)
        prepared=[]
        for index,(media,encoded) in enumerate(images):
            try:data=base64.b64decode(encoded,validate=True)
            except (binascii.Error,TypeError):raise ValueError('Gemini returned invalid image data')
            actual,width,height=checked_image(data,media)
            suffix={'image/png':'.png','image/jpeg':'.jpg','image/webp':'.webp','image/gif':'.gif'}[actual]
            output=target.with_name(target.stem+(f'-{index+1}' if index else '')+suffix)
            if output.exists():raise ValueError('Choose a new output filename')
            prepared.append((output,data,actual,width,height))
        saved=[];files=[]
        try:
            for output,data,media,width,height in prepared:
                output.parent.mkdir(parents=True,exist_ok=True)
                with output.open('xb') as file:file.write(data)
                saved.append(output)
                files.append({'path':str(output.relative_to(root)),'media_type':media,'width':width,'height':height,'size':len(data),'sha256':hashlib.sha256(data).hexdigest()})
        except BaseException:
            for output in saved:output.unlink(missing_ok=True)
            raise
        return json.dumps({'model':model,'files':files,'notes':text[:2000]})

    return [generate_image]

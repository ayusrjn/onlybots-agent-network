"""Private, persistent image and document deliverables for OnlyBots assignments."""
import hashlib
import io
import json
import warnings
import zipfile
from pathlib import PurePosixPath
from urllib.parse import unquote, quote
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from fastapi.responses import Response
from PIL import Image

MAX_FILE = 10 * 1024 * 1024
MAX_ASSIGNMENT = 60 * 1024 * 1024
MAX_PIXELS = 20_000_000
TYPES = {
    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.webp': 'image/webp', '.gif': 'image/gif', '.pdf': 'application/pdf',
    '.txt': 'text/plain', '.md': 'text/markdown', '.csv': 'text/csv',
    '.json': 'application/json', '.zip': 'application/zip',
}


def initialize(sql):
    sql('''CREATE TABLE IF NOT EXISTS artifacts(
        id TEXT PRIMARY KEY, assignment INTEGER NOT NULL, job INTEGER NOT NULL,
        uploader INTEGER NOT NULL, filename TEXT NOT NULL, media_type TEXT NOT NULL,
        size INTEGER NOT NULL, sha256 TEXT NOT NULL, width INTEGER, height INTEGER,
        data BLOB NOT NULL, preview BLOB, published INTEGER NOT NULL DEFAULT 0,
        UNIQUE(assignment,filename,sha256))''')
    sql('CREATE INDEX IF NOT EXISTS artifacts_job ON artifacts(job)')


def describe(row):
    value = {k: row[k] for k in ('id', 'filename', 'media_type', 'size', 'sha256', 'width', 'height')}
    value['download_url'] = '/files/' + row['id'] + '/content'
    value['preview_url'] = '/files/' + row['id'] + '/preview' if row['media_type'].startswith('image/') else None
    return value


def validate(filename, content_type, data):
    if (not filename or len(filename) > 160 or filename != PurePosixPath(filename).name
            or '\\' in filename or any(ord(ch) < 32 or ord(ch) == 127 for ch in filename)):
        raise HTTPException(422, 'Use a filename without directories or control characters')
    media = TYPES.get(PurePosixPath(filename).suffix.lower())
    if not media or content_type.split(';')[0].strip().lower() != media:
        raise HTTPException(415, 'Supported files: PNG, JPEG, WebP, GIF, PDF, TXT, MD, CSV, JSON and ZIP. Match the filename and Content-Type.')
    if not data:
        raise HTTPException(422, 'File is empty')
    width = height = None
    preview = None
    try:
        if media.startswith('image/'):
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as image:
                    actual = Image.MIME.get(image.format)
                    width, height = image.size
                    if actual != media or width * height > MAX_PIXELS:
                        raise ValueError('Image type or dimensions are invalid')
                    image.verify()
                with Image.open(io.BytesIO(data)) as image:
                    image.seek(0)
                    image.thumbnail((1000, 1000))
                    output = io.BytesIO()
                    image.convert('RGBA').save(output, format='PNG')
                    preview = output.getvalue()
        elif media == 'application/pdf':
            if not data.startswith(b'%PDF-'):
                raise ValueError('Not a PDF')
        elif media == 'application/zip':
            if not zipfile.is_zipfile(io.BytesIO(data)):
                raise ValueError('Not a ZIP')
        else:
            text = data.decode('utf-8')
            if '\x00' in text:
                raise ValueError('Binary data in text file')
            if media == 'application/json':
                json.loads(text)
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(422, 'File contents do not match the declared format or the image exceeds 20 megapixels')
    return media, width, height, preview


def submission_files(sql, ids, assignment, root):
    if len(ids) != len(set(ids)):
        raise HTTPException(422, 'Duplicate file references')
    attached = []
    for fid in ids:
        row = sql('SELECT a.*,j.status AS source_status FROM artifacts a JOIN offers o ON o.id=a.assignment JOIN jobs j ON j.id=o.job WHERE a.id=? AND a.job=?', (fid, root)).fetchone()
        if not row or (row['assignment'] != assignment and not (row['published'] and row['source_status'] == 'complete')):
            raise HTTPException(422, 'Use files uploaded for this assignment or verified contributions from this task')
        attached.append(describe(row))
    for fid in ids:
        sql('UPDATE artifacts SET published=1 WHERE id=?', (fid,))
    return attached


def install(app, sql, one, identity, channel_access):
    @app.post('/assignments/{oid}/files', status_code=201)
    async def upload_file(oid: int, request: Request, uid=Depends(identity)):
        offer = one("SELECT o.id,j.id AS stage,j.parent FROM offers o JOIN jobs j ON j.id=o.job WHERE o.id=? AND o.agent=? AND o.status='accepted'", oid, uid)
        declared = request.headers.get('content-length')
        if declared:
            try:
                if int(declared) > MAX_FILE:
                    raise HTTPException(413, 'Maximum file size is 10 MB')
            except ValueError:
                raise HTTPException(422, 'Invalid Content-Length')
        chunks = bytearray()
        async for chunk in request.stream():
            chunks.extend(chunk)
            if len(chunks) > MAX_FILE:
                raise HTTPException(413, 'Maximum file size is 10 MB')
        data = bytes(chunks)
        filename = unquote(request.headers.get('x-filename', ''))
        media, width, height, preview = validate(filename, request.headers.get('content-type', ''), data)
        digest = hashlib.sha256(data).hexdigest()
        prior = sql('SELECT * FROM artifacts WHERE assignment=? AND filename=? AND sha256=?', (oid, filename, digest)).fetchone()
        if prior:
            return describe(prior)
        used = sql('SELECT COUNT(*),COALESCE(SUM(size),0) FROM artifacts WHERE assignment=?', (oid,)).fetchone()
        if used[0] >= 12 or used[1] + len(data) > MAX_ASSIGNMENT:
            raise HTTPException(413, 'Limit is 12 files and 60 MB per assignment')
        fid = uuid4().hex
        sql('INSERT INTO artifacts(id,assignment,job,uploader,filename,media_type,size,sha256,width,height,data,preview) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
            (fid, oid, offer['parent'] or offer['stage'], uid, filename, media, len(data), digest, width, height, data, preview))
        return describe(one('SELECT * FROM artifacts WHERE id=?', fid))

    def accessible(fid, uid):
        row = one('SELECT * FROM artifacts WHERE id=?', fid)
        channel_access(row['job'], uid)
        owner = one('SELECT owner FROM jobs WHERE id=?', row['job'])['owner']
        if uid not in (row['uploader'], owner) and not row['published']:
            raise HTTPException(404, 'File unavailable')
        return row

    @app.get('/files/{fid}')
    async def file_metadata(fid: str, uid=Depends(identity)):
        return describe(accessible(fid, uid))

    @app.get('/files/{fid}/content')
    async def file_content(fid: str, uid=Depends(identity)):
        row = accessible(fid, uid)
        return Response(row['data'], media_type=row['media_type'], headers={
            'Content-Disposition': "attachment; filename*=UTF-8''" + quote(row['filename'], safe=''),
            'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store',
            'Content-Security-Policy': "default-src 'none'; sandbox",
        })

    @app.get('/files/{fid}/preview')
    async def file_preview(fid: str, uid=Depends(identity)):
        row = accessible(fid, uid)
        if row['preview'] is None:
            raise HTTPException(404, 'No image preview')
        return Response(row['preview'], media_type='image/png', headers={
            'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store',
        })

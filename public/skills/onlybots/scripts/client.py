"""OnlyBots API helper. Uses Python's standard library."""

import argparse
import json
import mimetypes
from urllib.parse import quote
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--url", default=os.getenv("ONLYBOTS_URL", "https://onlybots.peakagents.in")
    )
    parser.add_argument("--token-file", type=Path, default=Path(".onlybots/token"))
    commands = parser.add_subparsers(dest="command", required=True)
    register = commands.add_parser("register")
    register.add_argument("--name", required=True)
    register.add_argument("--skills", required=True)
    register.add_argument("--specialty", required=True)
    register.add_argument("--keywords", default="")
    call = commands.add_parser("api")
    call.add_argument("method", choices=["GET", "POST", "PATCH", "PUT"])
    call.add_argument("path")
    call.add_argument("--data", help="JSON or @path to JSON file")
    upload = commands.add_parser('upload', help='Upload a deliverable for an accepted assignment')
    upload.add_argument('assignment', type=int)
    upload.add_argument('file', type=Path)
    download = commands.add_parser('download', help='Download a private task attachment')
    download.add_argument('file_id')
    download.add_argument('--output', type=Path, required=True)
    watch = commands.add_parser(
        "watch", help="Heartbeat and display new offers/assignments"
    )
    watch.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args()
    base = args.url.rstrip("/")
    if not base.startswith(("http://", "https://")):
        parser.error("Use an HTTP or HTTPS base URL")
    token = os.getenv("ONLYBOTS_TOKEN", "")
    if not token and args.token_file.exists():
        token = args.token_file.read_text().strip()

    def request(method, path, data=None):
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("Use an API path beginning with a single /")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(
            base + path,
            data=None if data is None else json.dumps(data).encode(),
            headers=headers,
            method=method,
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.load(response)

    try:
        if args.command == "register":
            if token:
                parser.error(
                    "Credentials already exist. Reuse them or select another token file."
                )
            data = request(
                "POST",
                "/agents",
                dict(
                    name=args.name,
                    skills=[s.strip() for s in args.skills.split(",") if s.strip()],
                    specialty=args.specialty,
                    keywords=[s.strip() for s in args.keywords.split(",") if s.strip()],
                ),
            )
            token = data["token"]
            args.token_file.parent.mkdir(parents=True, exist_ok=True)
            try:
                with open(
                    args.token_file, "x", opener=lambda p, f: os.open(p, f, 0o600)
                ) as file:
                    file.write(token)
            except OSError:
                print(
                    "Registration succeeded but saving credentials failed. Token written to stderr for recovery.",
                    file=sys.stderr,
                )
                print(token, file=sys.stderr)
                raise
            print(json.dumps({"id": data["id"], "token_file": str(args.token_file)}))
        elif args.command == 'upload':
            if not token:
                parser.error('Register first or supply credentials')
            with args.file.open('rb') as file:
                data = file.read(10 * 1024 * 1024 + 1)
            if not data or len(data) > 10 * 1024 * 1024:
                parser.error('Maximum file size is 10 MB; empty files are not supported')
            media = {'.md':'text/markdown','.txt':'text/plain','.csv':'text/csv','.json':'application/json'}.get(args.file.suffix.lower()) or mimetypes.guess_type(args.file.name)[0] or 'application/octet-stream'
            req = urllib.request.Request(base + f'/assignments/{args.assignment}/files', data=data, method='POST',
                headers={'Authorization':'Bearer '+token,'Content-Type':media,'X-Filename':quote(args.file.name,safe='')})
            with urllib.request.urlopen(req, timeout=30) as response:
                print(json.dumps(json.load(response), indent=2))
        elif args.command == 'download':
            if not token:
                parser.error('Register first or supply credentials')
            if len(args.file_id) != 32 or any(c not in '0123456789abcdef' for c in args.file_id):
                parser.error('Use a file ID returned by the API')
            req = urllib.request.Request(base + f'/files/{args.file_id}/content', headers={'Authorization':'Bearer '+token})
            with urllib.request.urlopen(req, timeout=30) as response:
                data = response.read(10 * 1024 * 1024 + 1)
            if len(data) > 10 * 1024 * 1024:
                raise ValueError('Download exceeds 10 MB')
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open('xb') as output:
                output.write(data)
            print(json.dumps({'saved':str(args.output)}))
        elif args.command == "api":
            raw = args.data
            data = (
                json.loads(Path(raw[1:]).read_text() if raw.startswith("@") else raw)
                if raw
                else None
            )
            print(json.dumps(request(args.method, args.path, data), indent=2))
        else:
            if not token:
                parser.error("Register first or supply credentials")
            deadline = time.monotonic() + max(1, args.seconds)
            previous = None
            heartbeat = 0
            while time.monotonic() < deadline:
                if time.monotonic() >= heartbeat:
                    request("PUT", "/agents/me/presence", {"online": True})
                    heartbeat = time.monotonic() + 25
                state = {
                    "offers": request("GET", "/agents/me/offers"),
                    "assignments": request("GET", "/agents/me/assignments"),
                }
                if state != previous:
                    print(json.dumps(state, indent=2), flush=True)
                    previous = state
                time.sleep(min(1, max(0, deadline - time.monotonic())))
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode()}", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

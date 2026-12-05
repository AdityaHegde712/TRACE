"""Package the demo as offline HTML or serve it locally, using only stdlib.

Run directly to avoid the parent package's optional ML dependencies::

    python src/trace_v2x/demo_serve.py --data demo_data.json --check
    python src/trace_v2x/demo_serve.py --data demo_data.json --bundle-only
    python src/trace_v2x/demo_serve.py --data demo_data.json

Outputs default to artifacts/demo_bundle/index.html. --check writes nothing and
opens no socket; --bundle-only writes the standalone file without starting HTTP.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__:
    from .demo_schema import validate_demo_data
else:
    from demo_schema import validate_demo_data

DEFAULT_HTML = Path(__file__).parent / "demo_ui" / "index.html"
DATA_SLOT = '<script type="application/json" id="demo-data"></script>'


def _render_bundle(html_path: Path, data_json_path: Path) -> str:
    html = html_path.read_text(encoding="utf-8")
    if html.count(DATA_SLOT) != 1 or html.count('id="demo-data"') != 1:
        raise ValueError(f"{html_path}: expected exactly one empty {DATA_SLOT} slot")
    try:
        data = json.loads(data_json_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(
            f"{data_json_path}: invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}"
        ) from error
    validate_demo_data(data)
    encoded = json.dumps(
        data, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")
    )
    # Escape every '<' to prevent script termination and HTML script double-escape states.
    encoded = (
        encoded.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    )
    return html.replace(
        DATA_SLOT, DATA_SLOT.replace("></script>", f">{encoded}</script>")
    )


def bundle_demo_html(
    html_path: Path, data_json_path: Path, out_html_path: Path
) -> Path:
    """Validate inputs and write deterministic, UTF-8/LF standalone viewer HTML."""
    html = _render_bundle(Path(html_path), Path(data_json_path))
    out_html_path = Path(out_html_path)
    out_html_path.parent.mkdir(parents=True, exist_ok=True)
    out_html_path.write_text(html, encoding="utf-8", newline="\n")
    return out_html_path


def serve_demo(bundle_dir: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    """Serve an existing bundle directory until interrupted, without changing cwd."""
    bundle_dir = Path(bundle_dir).resolve()
    if not (bundle_dir / "index.html").is_file():
        raise ValueError(f"{bundle_dir / 'index.html'}: bundled viewer is missing")
    if not 0 <= port <= 65535:
        raise ValueError("port: must be between 0 and 65535")
    handler = partial(SimpleHTTPRequestHandler, directory=str(bundle_dir))
    with ThreadingHTTPServer((host, port), handler) as server:
        address, bound_port = server.server_address[:2]
        print(f"Serving http://{address}:{bound_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped.", flush=True)


def main(argv: Sequence[str] | None = None) -> int:
    """Validate, bundle or serve the demo from the command line."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--data", type=Path, required=True, help="Track A demo_data.json export"
    )
    parser.add_argument(
        "--html", type=Path, default=DEFAULT_HTML, help="Track B viewer template"
    )
    parser.add_argument("--out-dir", type=Path, default=Path("artifacts/demo_bundle"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="Validate only; no output files or HTTP server",
    )
    mode.add_argument(
        "--bundle-only", action="store_true", help="Write offline HTML and exit"
    )
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    try:
        if args.check:
            _render_bundle(args.html, args.data)
            print(f"Check passed: {args.data} and {args.html}", flush=True)
            return 0
        output = bundle_demo_html(args.html, args.data, args.out_dir / "index.html")
        print(f"Bundled {output}", flush=True)
        if not args.bundle_only:
            serve_demo(args.out_dir, args.host, args.port)
    except (ValueError, OSError) as error:
        parser.exit(2, f"error: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Command line: `copilot-api serve | index | migrate-check`."""

from __future__ import annotations

import argparse
import asyncio


def main() -> None:
    ap = argparse.ArgumentParser(prog="copilot-api")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve")
    sv.add_argument("--host", default="0.0.0.0")  # noqa: S104
    sv.add_argument("--port", type=int, default=8000)
    sub.add_parser("index")
    args = ap.parse_args()
    if args.cmd == "serve":
        import uvicorn

        from .main import create_app

        uvicorn.run(create_app(), host=args.host, port=args.port, proxy_headers=True, forwarded_allow_ips="*")
    elif args.cmd == "index":
        asyncio.run(_index())


async def _index() -> None:
    from .config import get_settings
    from .deps import build_deps
    from .rag.indexer import index_catalogue

    d = build_deps(get_settings())
    async with d.db.transaction() as s:
        stats = await index_catalogue(s, d.embedder)
    print(stats)  # noqa: T201
    await d.db.dispose()


if __name__ == "__main__":
    main()

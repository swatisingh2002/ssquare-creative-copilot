"""Command line: `copilot-api serve | index | migrate-check`."""

from __future__ import annotations

import argparse

from . import aio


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

        server = uvicorn.Server(uvicorn.Config(create_app(), host=args.host, port=args.port, proxy_headers=False))
        if aio.loop_factory() is None:
            server.run()  # uvicorn's own loop choice (uvloop when installed), as uvicorn.run does
        else:
            # uvicorn picks the Proactor loop on Windows, which psycopg cannot use.
            aio.run(server.serve())
    elif args.cmd == "index":
        aio.run(_index())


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

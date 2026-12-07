"""CLI launcher for Mighty Arena spectator server."""

from __future__ import annotations

import argparse
import asyncio
import logging

from mighty_arena import __version__
from mighty_arena.models import discover_models
from mighty_arena.orchestrator import MatchOrchestrator
from mighty_arena.server import ArenaServer


async def main() -> None:
    parser = argparse.ArgumentParser(description="Mighty Arena 5-AI Spectator Server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    args = parser.parse_args()

    orch = MatchOrchestrator()
    orch.models_catalog = await discover_models()
    print(f"[Mighty Arena v{__version__}] Discovered {len(orch.models_catalog)} models.")

    srv = ArenaServer(orch)
    server = await asyncio.start_server(srv.handle_client, args.host, args.port)
    addrs = ", ".join(str(sock.getsockname()) for sock in server.sockets)
    print(f"[Mighty Arena v{__version__}] Listening on {addrs}")

    async with server:
        await server.serve_forever()


def sync_main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[Mighty Arena] Server stopped.")


if __name__ == "__main__":
    sync_main()

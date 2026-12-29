"""Command-line interface: ``priorauth <command>``."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from typing import Any

from priorauth import __version__
from priorauth.config import ConfigError, Settings, load_settings
from priorauth.ingest import IngestError
from priorauth.logging_utils import configure_logging
from priorauth.pipeline import STEPS, GateError, run_steps
from priorauth.transform import TransformError

logger = logging.getLogger("priorauth")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="priorauth",
        description="Prior authorization metrics from synthetic FHIR data, served to AI agents.",
    )
    parser.add_argument(
        "--config", help="Path to pipeline YAML (default: $PA_CONFIG or config/pipeline.yaml)"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="Run every step in order")
    for step, text in [
        ("generate", "Generate synthetic FHIR resources"),
        ("ingest", "Check the resources against their contracts and load them"),
        ("transform", "Build and test the dbt models"),
        ("publish", "Copy the served marts into the MCP server's database"),
        ("evaluate", "Check metrics and access rules against the quality gates"),
    ]:
        sub.add_parser(step, help=text)
    serve = sub.add_parser("serve", help="Start the MCP server (stdio by default)")
    serve.add_argument("--http", action="store_true", help="Streamable HTTP with bearer tokens")
    call = sub.add_parser("call", help="Call one MCP tool and print the result")
    call.add_argument("tool")
    call.add_argument("args", nargs="?", default="{}", help="JSON object of arguments")
    call.add_argument("--principal", help="Act as this principal")
    agent = sub.add_parser("evaluate-agent", help="Score Claude on the MCP tools (costs money)")
    agent.add_argument("--limit", type=int, help="Ask only the first N questions")
    sub.add_parser("show-config", help="Print the resolved configuration")
    return parser


async def _call(settings: Settings, tool: str, args: dict[str, Any], who: str | None) -> int:
    from mcp import Client  # noqa: PLC0415

    from priorauth.serving.server import create_server  # noqa: PLC0415

    principal = settings.principal(who or settings.serving.stdio_principal)
    async with Client(create_server(settings, principal=principal)) as client:
        result = await client.call_tool(tool, args)
    if result.is_error:
        print("\n".join(c.text for c in result.content if c.type == "text"))
        return 1
    print(json.dumps(result.structured_content, indent=2))
    return 0


def _serve(settings: Settings, http: bool) -> None:
    from priorauth.serving.server import create_server  # noqa: PLC0415

    server = create_server(settings, http=http)
    if http:
        serving = settings.serving
        server.run("streamable-http", host=serving.host, port=serving.port, stateless_http=True)
    else:
        server.run("stdio")


def _dispatch(args: argparse.Namespace, settings: Settings) -> int:
    if args.command == "show-config":
        print(settings.model_dump_json(indent=2))
    elif args.command == "run":
        run_steps(settings)
    elif args.command in STEPS:
        run_steps(settings, [args.command])
    elif args.command == "serve":
        _serve(settings, args.http)
    elif args.command == "call":
        return asyncio.run(_call(settings, args.tool, json.loads(args.args), args.principal))
    elif args.command == "evaluate-agent":
        from priorauth.evaluation.agent import evaluate_agent  # noqa: PLC0415

        graded = asyncio.run(evaluate_agent(settings, limit=args.limit))
        print(f"{sum(g.correct for g in graded)} of {len(graded)} correct")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = load_settings(args.config)
    except ConfigError as exc:
        configure_logging()
        logger.error("%s", exc)
        return 2
    configure_logging(settings.log_level)
    # The SDK logs each refused call. Refusals are normal here and are in the audit log.
    logging.getLogger("mcp").setLevel(logging.WARNING)
    try:
        return _dispatch(args, settings)
    except GateError as exc:
        logger.error("Quality gate failed: %s", exc)
        return 1
    except (IngestError, TransformError, FileNotFoundError, ValueError) as exc:
        logger.error("%s", exc)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

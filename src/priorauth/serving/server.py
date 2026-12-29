"""MCP server. Six read-only tools over the published marts.

Over stdio the caller is the principal named in the configuration. Over HTTP it is the
owner of the bearer token, and there is no default to fall back to.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl, Field

from priorauth import __version__
from priorauth.catalog import load_catalog
from priorauth.config import ConfigError, Principal, Settings
from priorauth.serving.audit import AuditLog
from priorauth.serving.service import (
    AccessDeniedError,
    Dimension,
    Measure,
    NotAvailableError,
    PriorAuthService,
    Priority,
    Row,
)

INSTRUCTIONS = """\
Read-only access to prior authorization metrics and, for reviewers, to single requests.
- Take every number from a tool result. Report the definition's scope when it matters.
- A null value means there was nothing to measure. Do not report it as zero.
- Withheld segments are private. Do not estimate them.
- These tools cannot approve, deny or change a request, and you should not recommend a
  decision. A qualified person decides."""

READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False)

PlanId = Annotated[str, Field(description="Plan id from list_plans", max_length=40)]
Year = Annotated[int, Field(description="Calendar year of the decision", ge=2000, le=2100)]


class ConfiguredTokenVerifier(TokenVerifier):
    """Checks bearer tokens from the configuration. A deployment would use its identity provider."""

    def __init__(self, settings: Settings) -> None:
        self._resource = settings.serving.public_url
        self._principals = [p for p in settings.principals if p.token.get_secret_value()]
        if not self._principals:
            raise ConfigError("HTTP needs at least one principal with a token (PA_TOKEN_...)")

    async def verify_token(self, token: str) -> AccessToken | None:
        given = hashlib.sha256(token.encode()).digest()
        match = None
        for principal in self._principals:
            known = hashlib.sha256(principal.token.get_secret_value().encode()).digest()
            if hmac.compare_digest(given, known):
                match = principal
        if match is None:
            return None
        return AccessToken(
            token=token,
            client_id=match.name,
            scopes=[],
            subject=match.name,
            resource=self._resource,
        )


def _from_token(settings: Settings) -> Callable[[], Principal]:
    def resolve() -> Principal:
        token = get_access_token()
        if token is None or token.subject is None:
            raise ToolError("Not signed in.")
        return settings.principal(token.subject)

    return resolve


def create_server(
    settings: Settings, *, http: bool = False, principal: Principal | None = None
) -> MCPServer[Any]:
    """Build the server. ``principal`` overrides the stdio caller, for tests and evaluation."""
    service = PriorAuthService(settings.paths.serving, load_catalog(), settings.serving)
    audit = AuditLog(settings.paths.audit_log)
    if http:
        caller = _from_token(settings)
        server: MCPServer[Any] = MCPServer(
            "prior-auth",
            instructions=INSTRUCTIONS,
            version=__version__,
            token_verifier=ConfiguredTokenVerifier(settings),
            auth=AuthSettings(
                issuer_url=AnyHttpUrl(settings.serving.public_url),
                resource_server_url=AnyHttpUrl(settings.serving.public_url),
                validate_token_resource=True,
            ),
            log_level=None,
        )
    else:
        fixed = principal or settings.principal(settings.serving.stdio_principal)

        def caller() -> Principal:
            return fixed

        server = MCPServer(
            "prior-auth", instructions=INSTRUCTIONS, version=__version__, log_level=None
        )

    def call(tool: str, method: Callable[..., Row], **args: Any) -> Row:
        """Run one service method as the caller and record what happened."""
        who = caller()
        try:
            result = method(who, **args)
        except AccessDeniedError as exc:
            audit.write(who.name, tool, args, "denied")
            raise ToolError(str(exc)) from exc
        except NotAvailableError as exc:
            audit.write(who.name, tool, args, "not_available")
            raise ToolError(str(exc)) from exc
        except Exception:
            audit.write(who.name, tool, args, "error")
            raise
        audit.write(who.name, tool, args, "ok")
        return result

    @server.tool(annotations=READ_ONLY)
    def list_plans() -> dict[str, Any]:
        """List the health plans you can use, their line of business, and the years with data."""
        return call("list_plans", service.list_plans)

    @server.tool(annotations=READ_ONLY)
    def list_metrics() -> dict[str, Any]:
        """List every metric with its exact definition and whether CMS requires it."""
        return call("list_metrics", service.list_metrics)

    @server.tool(annotations=READ_ONLY)
    def get_metric(
        metric: Annotated[str, Field(description="Name from list_metrics", max_length=60)],
        plan_id: PlanId,
        year: Year,
    ) -> dict[str, Any]:
        """Get one annual metric for one plan: approval, denial, appeal, timeliness or decision
        time. Returns the value with its counts and definition."""
        return call("get_metric", service.get_metric, metric=metric, plan_id=plan_id, year=year)

    @server.tool(annotations=READ_ONLY)
    def get_breakdown(
        plan_id: PlanId,
        year: Year,
        priority: Priority,
        by: Dimension,
        measure: Measure = "denied",
    ) -> dict[str, Any]:
        """Show where denials or late decisions concentrate, by service category, submission
        channel or denial reason. Small groups are withheld."""
        return call(
            "get_breakdown",
            service.get_breakdown,
            plan_id=plan_id,
            year=year,
            priority=priority,
            by=by,
            measure=measure,
        )

    @server.tool(annotations=READ_ONLY)
    def list_open_requests(
        plan_id: PlanId,
        due_within_hours: Annotated[float, Field(ge=0, le=720)] = 24,
        limit: Annotated[int, Field(ge=1, le=500)] = 20,
    ) -> dict[str, Any]:
        """List undecided requests that are overdue or due soon, most urgent first.
        Reviewers only."""
        return call(
            "list_open_requests",
            service.list_open_requests,
            plan_id=plan_id,
            due_within_hours=due_within_hours,
            limit=limit,
        )

    @server.tool(annotations=READ_ONLY)
    def get_request(
        request_id: Annotated[str, Field(description="For example PA0000123", max_length=40)],
    ) -> dict[str, Any]:
        """Get the timeline and status of one request. Reviewers only. Clinical notes are not
        included; has_clinical_note says whether one exists in the source system."""
        return call("get_request", service.get_request, request_id=request_id)

    return server

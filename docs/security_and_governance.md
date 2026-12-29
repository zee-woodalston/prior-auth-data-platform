# Security and governance

This repository contains **only synthetic data**. It never needs, stores, or processes protected
health information (PHI). It is built the way a system that *will* touch PHI should be built,
and this page is explicit about what that does and does not cover.

## Trust boundary

An AI agent is an untrusted client. It may be confused, or steered by text it has read. So nothing
depends on the agent behaving well: every rule is enforced in the server, before data is read.

The server opens `serving.duckdb`, which `priorauth publish` fills with four marts and two
reference tables. Raw FHIR, member ids and note text stay in the warehouse file.

## What the code already does

| Practice | Implementation |
|---|---|
| Least data | The served database has no member id, name, birth date or note text |
| Least function | Six read-only tools with fixed, parameterized SQL. No query tool and no way to change a request |
| Roles | Analysts see aggregates. Reviewers also see single requests |
| Plan-level access | Each principal has a list of plans, checked on every call |
| No probing | Another plan's request and a missing request get the same answer |
| Caller identity | Over HTTP the caller is the token's owner. Without a valid token there is no default caller |
| Small counts | Groups with 1 to 10 requests, denials or late decisions are withheld, along with any group that would reveal them by subtraction |
| Prompt injection | Free text is never returned. The server says only that a note exists |
| Audit log | Principal, tool, arguments and outcome of each call that reaches a tool, without results |
| Safe errors | A crash returns a generic message to the client. Details stay in the server log |
| Quarantine without content | Rejected rows are logged by file, line and reason, because a broken row can still hold PHI |
| Weak tokens rejected | Outside the `local` environment, tokens need at least 32 characters |
| No data in git | `.gitignore` and a pre-commit hook block extracts and databases |
| Least-privilege container | The Docker image runs as a non-root user with data on mounted volumes |

`priorauth evaluate` tests the access rules and scans allowed responses on every run. The leak scan
is itself tested: with suppression turned off, it has to report leaks.

## What it does not do

* **Plan-level counts are not suppressed.** The rule requires the percentages to be public, and
  small counts can often be worked out from them. Suppression applies to the breakdowns, which
  are not public.
* **Request ids are visible to reviewers.** They are internal ids, but with access to the source
  system they lead to a person.
* **Suppression looks at one table at a time.** It covers subtraction from the plan total. It does
  not track what one caller could combine across many different questions.
* **Calls with invalid arguments are not in the audit log.** The MCP library refuses them before a
  tool runs.
* **It does not control the model.** What an agent says after it gets a correct number needs its own
  evaluation, and a person reading the answer.
* **Tokens come from environment variables.** That is enough for a demo, not for a company.

## What a real deployment adds

1. **Business Associate Agreement (BAA)** with every vendor that stores or processes PHI,
   including the AI provider if reviewers' answers reach a model.
2. **Identity provider**: OAuth access tokens with short lifetimes, checked in place of
   `ConfiguredTokenVerifier`.
3. **Encryption** at rest and in transit, with TLS in front of the HTTP server.
4. **Audit retention** per policy (commonly six years) in storage the application cannot edit.
5. **Rate limits and alerts** on refused calls and unusual volumes.
6. **Definition ownership**: a named compliance owner who signs off on
   [the choices CMS leaves open](metric_definitions.md).

This document is an engineering checklist, not legal advice.

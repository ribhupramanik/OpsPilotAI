# Security Policy

## Deployment Scope

OpsPilotAI is a production-inspired agentic incident investigation and remediation system designed for a controlled local sandbox. It is not intended for direct public internet exposure or unattended remediation of production infrastructure.

## Security Controls

- Localhost-only published service ports.
- Operator bearer-token authentication with constant-time credential comparison.
- Separate authentication for sandbox fault-control endpoints.
- Restricted PostgreSQL application and migration roles.
- Redis authentication with restricted access control lists.
- Non-root application containers with dropped Linux capabilities and privilege escalation restrictions.
- Allowlisted remediation actions and target services.
- Deterministic remediation policy enforcement.
- Fingerprint-bound human approval for state-changing remediation.
- Conditional fault reset with instance and generation validation.
- Persistent execution records and independent recovery verification.
- Sensitive-data redaction in application logging.
- Environment credentials excluded from Git and Docker build contexts.
- Disabled external LLM tracing.

## Security Audit — December 12, 2026

| Check                                               | Result                                               |
| --------------------------------------------------- | ---------------------------------------------------- |
| Python runtime dependency audit                     | No known vulnerabilities reported                    |
| Frontend dependency audit                           | No known vulnerabilities reported                    |
| Gitleaks Git history scan                           | 365 commits scanned; no leaks detected               |
| Retained Docker log credential scan                 | 12 containers scanned; no literal credential matches |
| PostgreSQL application-role permissions             | Passed                                               |
| Runtime operator authentication                     | Passed                                               |
| Published port verification                         | Localhost only                                       |
| Backend regression tests                            | 2,667 passed; 55 skipped                             |
| Backend statement coverage                          | 100%                                                 |
| Selected Docker integration tests                   | 51 passed                                            |
| Backend image critical vulnerabilities              | 0                                                    |
| Backend image fixable critical/high vulnerabilities | 0                                                    |

## Completed Security Remediation

The vulnerable orjson dependency was replaced with meteorjson through compatible LangGraph, LangGraph SDK and LangSmith upgrades.

The backend Docker image was rebuilt with available Debian security updates for OpenSSL and glibc.

High-severity backend image findings were reduced from six to one. All five findings with available fixes were remediated.

## Known Residual Vulnerability

- Advisory: CVE-2026-148636
- Source package: Perl
- Installed binary package: perl-base
- Installed version: 5.40.1-6+deb13u1
- Reported severity: High
- Fix availability at audit time: No fix reported by Docker Scout

The package is retained because perl-base is an essential Debian system package. The finding has not been suppressed. Its applicability to the installed binary package has not been independently established.

Future image maintenance should include checking Debian security updates, rebuilding the backend image and repeating vulnerability scans.

## Security Limitations

OpsPilotAI uses a shared local operator identity rather than a production multi-user identity and authorization system.

LLM-generated conclusions may contain unsupported assumptions. Deterministic execution policies restrict permitted actions but do not guarantee the factual correctness of generated investigation reports.

The security audit is a point-in-time assessment, not a comprehensive penetration test. The container vulnerability scan covers the custom Linux ARM64 backend image and does not establish the security status of every third-party infrastructure image.

The Python base image is digest-pinned, but Debian security package versions may change between builds.

## Reporting Vulnerabilities

Please report suspected vulnerabilities privately to the repository maintainer. Do not include credentials, API keys or sensitive operational records in public issues.

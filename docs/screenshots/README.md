# OpsPilotAI — Screenshot gallery

[Back to project README](../../README.md)

Real screenshots of the local OpsPilotAI sandbox, captured December 13, 2026. Historical records are retained from earlier controlled runs. Browser chrome was cropped; operational values were not modified.

The target-unavailable incident shown in the incident details is separate from the historical high-latency investigation and remediation example.

## Operator workspace

### Operations overview

Operator dashboard after the final incident resolved: zero active incidents, pending approvals and active recoveries; API ready.

![Operations overview](overview.png)

### Incident history

Persisted incident records, classifications and resolution statuses.

![Incident history](incidents.png)

### Incident details

A separate historical target-unavailable incident with its observation timestamps and investigation entry point.

![Incident details](incident-detail.png)

## Investigation and evidence

### AI investigation

Historical high-latency investigation showing five evidence records, two tool calls and AI-generated hypotheses. These hypotheses are not confirmed causes; this older report includes unsupported temporal and causal inferences.

![AI investigation](investigation.png)

### Operational evidence

Reviewed Prometheus and Loki evidence from the high-latency investigation, including availability, throughput, error rate, estimated P95 and a bounded log summary.

![Operational evidence](investigation-evidence.png)

## Planning and human authorization

### Remediation history

Persisted plans with risk, state-change and approval requirements.

![Remediation history](remediation-history.png)

### Remediation proposal

Ordered diagnostic actions and planning classification for the historical high-latency incident.

![Remediation proposal](remediation.png)

### Evidence reference verification

Reference checks and the authorization boundary. Reference integrity does not establish factual correctness or permission to execute.

![Evidence reference verification](evidence-verification.png)

### Fingerprint-bound review

Validated review response and fingerprint identifying the reviewed snapshot.

![Fingerprint-bound review](review-integrity.png)

### Recorded fault-state binding

Historical fault instance and generation associated with the investigation; not a current live-state check.

![Recorded fault-state binding](fault-binding.png)

### Human authorization

Recorded approval matching the reviewed snapshot, with reviewer, reason and existing execution status.

![Human authorization](approval.png)

## Execution and recovery

### Execution outcome

Persisted successful execution, four of four actions succeeded, with execution and reset acknowledgement timestamps.

![Execution outcome](execution.png)

### Diagnostic execution results

Read-only health and metrics inspection results collected before the state-changing action.

![Diagnostic execution results](diagnostic-actions.png)

### Conditional sandbox reset

Persisted reset result showing high_latency to normal, with matching instance identity and generation increment from 1 to 2.

![Conditional sandbox reset](conditional-reset.png)

### Independent recovery verification

Persisted recovery evidence and successful recovery attempt. The observed post-reset P95 was 4.75 ms; the pre-reset diagnostic snapshot recorded 1,475 ms. These are separate measurement windows from one controlled sandbox run.

![Independent recovery verification](recovery.png)

## Observability

### Grafana observability dashboard

Service availability, historical P95 latency, HTTP 5xx error rate and structured application logs. Current throughput is zero in this idle snapshot.

![Grafana observability dashboard](grafana.png)


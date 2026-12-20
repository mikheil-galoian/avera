# AVERA | NVIDIA Inception readiness
Planning gate: approved for technical preparation by Codex. No submission or paid compute.
Existing product and architecture references: README.md, ARCHITECTURE.md, docs/AVERA_ARCHITECTURE.md.
Predecessor: tasks/active/ui-change-review/BACKLOG.md, T-02.01.01 at 1ff20fb.
The sections below serve as the stage PRD, epics, backlog, runway and debt register.

## PRD
A validation engineer must be able to review a regression without installing AVERA or sharing private data.
A technical evaluator must be able to reproduce the measurements behind the pitch.
Success means a public example works in a clean browser, decision parity is documented,
and every performance claim is traceable to a recorded run and hardware configuration.
Scope excludes customer uploads, public model access, automated release approval, paid compute
and program submission. No customer adoption, certification, or NVIDIA acceleration claims.

## EP-12 | External product review
US-12.01 As an engineer I can examine a change, see why it failed and inspect its source evidence.
Acceptance: pass, review and block all visible. BMS-REQ-112 shows 47.1 to 52.8 against <= 50.
- [x] T-12.01.01 Selected bounded indices over free text. Preserved the alternative outside this branch.
  13 web tests passed, including full review parity (excluding the transient request token).
  Select one implementation. Verify gate and export unchanged online, offline and on invalid response.
- [x] T-12.01.02 Read-only demo from synthetic fixtures, checked at 390 and 1440 px.
  Public HTML matched local build by SHA256. Rebuild with PYTHONPATH=src python3 scripts/build_review_demo.py > index.html.
  Label recorded AI selections. Check desktop, narrow view and external URLs. No local server exposed.
- [ ] T-12.01.03 Preview published to https://mikheil-galoian.github.io/avera/. Check PR and CI,
  verify anonymously, then replace the obsolete Railway URL in README and GitHub About.

## EN-12 | Measurement infrastructure
US-12.02 As a reviewer I can reproduce a comparison from the same fixtures and configuration.
- [x] T-12.02.01 Recorded environment and results in BENCHMARK.md and measure.jsonl.
  Run rules only, then rules with local selection. Compare decision fields and measure separate stages.
- [ ] T-12.02.02 Verify model and backend compatibility on authorized GPU hardware.
  Run the protocol in BENCHMARK.md. Publish failures as well as successes.
Acceptance: no decision drift. A missing runtime or missing GPU is an explicit gap.

## EP-13 | Inception materials
US-13.01 As a technical evaluator I can see what AVERA does and why a GPU evaluation matters.
- [ ] T-13.01.01 Produce editable English slides using PITCH.md. Include actual demo capture and measured scope.
- [ ] T-13.01.02 Check website, legal entity, incorporation date, founder operations, technology use case
  and deck against https://www.nvidia.com/en-us/startups/ before preparing application fields.
Acceptance: verified links, dated measurements and no invented company information. Submission requires owner authorization.

## Architecture and sequencing
Deterministic report -> bounded options -> optional loopback inference -> validated selection -> local UI.
Public preview consumes sanitized snapshots only. No path to loopback, uploads, credentials or gate writes.
Start T-12.01.01 then T-12.01.02 and T-12.02.01. Verify before T-12.01.03.
Prepare slides from local evidence and revise after GPU testing. Hardware access is independent of demo publication.

## Debt register
- TD-12.01 Railway returned Application not found (404). Broken first contact. Retire link in T-12.01.03.
- TD-12.02 One observation per fixture cannot establish throughput or accuracy. Resolve in EN-12.
- TD-12.03 Two local implementations risk conflicting behavior. Resolve before merge in T-12.01.01.
Reserve about 20% for measurement and release checks.

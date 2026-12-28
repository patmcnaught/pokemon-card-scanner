# Pokemon Card Scanner

Scan a stack of Pokemon cards on a Fujitsu fi-7160 (duplex), pair fronts and backs reliably, identify cards with local AI on a Mac Studio, review, and publish approved cards to eBay.

Status: development. See PROJECT_STATUS.md for what works and what is unverified. Nothing has been tested on the physical scanner or against eBay yet.

- PROJECT_STATUS.md: functionality audit and risks
- ARCHITECTURE.md: hosts, data flow, invariants
- ROADMAP.md: milestones
- DEPLOYMENT.md: setup on Sol and the Windows scanner PC
- LOCAL_AI.md: local models and measurements
- TEST_RESULTS.md: what was tested and how (simulated vs real vs physical)
- DECISIONS.md, CHANGELOG.md, VALIDATION_HANDOFF.md

Quick start (Sol): see DEPLOYMENT.md. Tests: `.venv/bin/python -m pytest -q`.

Safety defaults: cloud AI off, eBay sandbox, production publishing disabled unless `EBAY_ALLOW_PRODUCTION=true`, and every listing needs explicit selection, approval and confirmation.

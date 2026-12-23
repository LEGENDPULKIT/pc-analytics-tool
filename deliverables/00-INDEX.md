# Team B Submission Deliverables — PC Analytics Tool (PineScope)

**Database:** Pinecone Starter (read-only by default)  
**Team:** Pulkit & Faizan (~16 person-hours total)

---

## Quick Reading Order

| # | Folder | What's Inside | Assessment Requirement |
|---|---|---|---|
| **1** | `02-pdfs/` | Print-ready PDFs of all written docs (`portability-roadmap.pdf` = 2 pages, `decision-log.pdf` = 1 page) | Easiest format to read & print |
| **2** | `03-audit-outputs/` | `findings.jsonl`, `scorecard.json`, `report.txt`, `validation.md` | **Part B:** Required output format + 10/10 validation |
| **3** | `01-documentation/` | Source Markdown versions of `metrics-catalog.md`, `portability-roadmap.md`, `decision-log.md`, `project-readme.md` | **Part A & C** + decision log & AI note |
| **4** | `04-presentation/` | `slide-deck.html` (10-slide presentation) & `project-guide.html` (interactive visual guide) | Walkthrough visuals & SVG diagrams |

## Highlights Verified

- **Core output schema (`03-audit-outputs/findings.jsonl`):** 10 findings, all 11 required fields present, 0 invalid values.
- **Validation (`03-audit-outputs/validation.md`):** 10/10 planted findings caught, 0 missed, 0 false alarms.
- **Unit tests:** 56 / 56 offline tests passing (`python -m unittest discover`).
- **Page limits:** `portability-roadmap.pdf` (2 pages ≤ 2) · `decision-log.pdf` (1 page ≤ 1).
- **Note:** Export full AI session transcripts separately if required; a summary of AI use and two caught AI mistakes is in `decision-log.md` / `decision-log.pdf`.

## How to Reproduce

```sh
python demo.py                      # Offline batch audit + 10/10 validation
python -m unittest discover -v      # Run 56 offline unit tests
python dashboard.py                 # Start PineScope UI at http://127.0.0.1:8765/
python start_demo.py                # Connect & start Catalog Demo at http://127.0.0.1:8768/
```

# Web app

A browser UI over the same pipeline the `gp-notes` CLI runs. It reads the same
`config/settings.yaml` and writes to the same `output/` folder, so the CLI and
the app can be used interchangeably.

| Page | What it does |
|------|--------------|
| PDFs | Browse cached PDFs and run the pipeline on a selection; list and fetch documents from the source (FactSet / local folder) |
| Jobs | Live progress of runs, fetches and combines (stage stepper and log) |
| Results | Each PDF's consolidated and raw rows, and the combined deliverable |
| Post-process | Combine all PDFs into `combined_results.csv` / `.xlsx` (and optionally the results database) |
| Mappings | Cached company/fund matches, and the reference holdings loaded from the database |
| Run logs | One row per processed document |
| Documentation | How the pipeline works and where to configure it |

## Running it

Production (single process, port 8765):

```bash
pip install -e ".[app]"
app/scripts/build.sh          # builds app/frontend/dist (needs Node 18+)
gp-notes serve                # http://127.0.0.1:8765
```

Development (hot reload; UI on http://localhost:5180, API on :8765):

```bash
app/scripts/dev.sh
```

`gp-notes serve --host 0.0.0.0` exposes the app on the network. It has no
login of its own, so put it behind your SSO / reverse proxy when you do that.

## Layout

```
app/
├── backend/
│   ├── main.py         FastAPI app; serves the built UI from frontend/dist
│   ├── deps.py         settings, document source, shared pipeline (holdings loaded once)
│   ├── jobs.py         background jobs, one at a time; output/jobs/<id>/{job,status}.json + log.txt
│   ├── streaming.py    SSE tailers for status.json / log.txt
│   └── api/            one router per page: pdfs, runs, stream, results, postprocess, mappings, logs, settings
└── frontend/           React + TypeScript + Vite + Tailwind
    └── src/
        ├── routes/     one file per page
        ├── components/ DataTable (AG Grid), cell renderers, stage stepper, job card, PDF viewer
        └── api/client.ts  typed API wrappers
```

Jobs run one at a time on a background thread. A queued job can be cancelled;
a running job finishes its current document. Restarting the server marks any
unfinished job as `interrupted`.

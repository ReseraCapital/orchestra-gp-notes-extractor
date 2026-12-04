# Cloud file storage (Azure Blob or S3)

By default everything stays on the machine running the pipeline: PDFs and
parsed markdown in `data/`, results in `output/`. With cloud storage switched
on, that machine keeps a **working copy** and every file is also kept in your
Azure container or S3 bucket:

| What | Uploaded when | Why it matters |
|---|---|---|
| PDFs (`data/pdfs/*.pdf`) + `manifest.json` | right after fetching | never download from FactSet twice, on any machine |
| Parsed markdown (`*.llamaparse.md`, `*.md`) | right after parsing | never pay to parse the same PDF twice |
| Per-document results (`output/runs/…`) | at the end of each run | durable, and visible from any machine |
| Combined results | after each combine | the deliverable, in one shared place |
| Run logs | at the end of each run | audit trail |
| Matching caches (`output/cache/*.json`) | at the end of each run | matches learned anywhere (paid Claude calls) are reused everywhere |

Files missing locally are **pulled down on demand**: running a PDF that exists
only in the cloud, opening it in the viewer, listing results, or combining.

```mermaid
flowchart LR
    subgraph m["This machine (working copy)"]
        D["data/pdfs/<br/><small>PDFs · markdown · manifest</small>"]
        O["output/<br/><small>runs · combined · logs · caches</small>"]
    end
    subgraph c["Azure container / S3 bucket"]
        CD["&lt;prefix&gt;/data/pdfs/"]
        CO["&lt;prefix&gt;/output/"]
    end
    D -- "push after fetch / parse" --> CD
    O -- "push after run / combine" --> CO
    CD -.->|"pull when missing"| D
    CO -.->|"pull when missing"| O
```

The layout in the cloud mirrors the local folders under a prefix:

```
gp-notes/data/pdfs/Example Fund IV Q2 2026.pdf
gp-notes/data/pdfs/Example Fund IV Q2 2026.llamaparse.md
gp-notes/data/pdfs/manifest.json
gp-notes/output/runs/Example_Fund_IV_Q2_2026_20260715_101500_results_consolidated.csv
gp-notes/output/combined_results.csv
gp-notes/output/cache/name_mapping.json
gp-notes/output/run_logs/20260715_101500_Example_Fund_IV_Q2_2026.json
```

## Set up: Azure Blob Storage

1. `pip install -e ".[azure]"`
2. Create a container (e.g. `gp-notes`) in a storage account.
3. Authenticate with **one** of:
   - **Connection string** (simplest): copy it from the storage account's
     *Access keys* page into `.env` as `AZURE_STORAGE_CONNECTION_STRING`.
   - **Microsoft Entra ID** (no key on disk): set `account_url` and sign in
     with `az login`, or run on a VM / App Service with a managed identity.
     The identity needs the **Storage Blob Data Contributor** role on the container.
4. In `settings.yaml` (or Settings → File storage in the app):
   ```yaml
   storage:
     type: azure
     prefix: gp-notes
     azure:
       container: gp-notes
       account_url: https://<account>.blob.core.windows.net   # only for Entra ID sign-in
   ```

## Set up: Amazon S3 (or S3-compatible)

1. `pip install -e ".[s3]"`
2. Create a bucket.
3. Credentials: `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` in `.env`, **or**
   leave them empty to use the standard AWS chain (profile, SSO, EC2/ECS role).
   The identity needs `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject` (used
   only by the connection test) and `s3:ListBucket` on the bucket.
4. Settings:
   ```yaml
   storage:
     type: s3
     prefix: gp-notes
     s3:
       bucket: my-gp-notes-bucket
       region: us-east-1
       endpoint_url: ""     # MinIO / Cloudflare R2 / other S3-compatible stores only
   ```

## Test it

- App: **Settings → File storage → Test storage**. It writes, reads back and
  deletes a small probe object.
- CLI: `gp-notes check` prints a `storage:` line.

## Moving existing files

```bash
gp-notes sync --up      # upload local data/ and output/ files missing in the cloud
gp-notes sync --down    # on a new machine: download everything
```

`sync --up` compares sizes, so it only uploads what's new or changed. Web-app
job folders and live status files are machine-local and are never uploaded.

## Behaviour notes

- **Uploads never fail a run.** If an upload fails (network, permissions), the
  run still completes with its local files, a warning is logged, and the next
  `gp-notes sync --up` uploads what was missed.
- **Local files are kept.** Free disk space by deleting `data/pdfs/` or
  `output/runs/`; files are pulled back when needed.
- **Several machines.** PDFs, markdown and results are written under unique
  names, so machines don't overwrite each other's work. The matching caches and
  `manifest.json` are shared files: the last writer wins, and both are rebuilt
  automatically if entries go missing.
- **Encryption and retention** are whatever the container or bucket is
  configured with (server-side encryption, lifecycle rules, soft delete).

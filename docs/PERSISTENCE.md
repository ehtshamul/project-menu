# Persistence and backup

## The problem

Streamlit Community Cloud runs each app in a container with an **ephemeral
filesystem**. The SQLite database, the ChromaDB vector store and the OCR cache
live under `data/` (git-ignored), so a redeploy, restart or container reset can
wipe them. The scanned books under `Images-by-Topic/` are committed and safe.

## Interim strategy (implemented)

Nothing here changes the storage architecture; it makes data loss recoverable.

| Mechanism | Where | What it does |
|---|---|---|
| Automatic daily backup | on app start (`backup.maybe_daily_backup`) | One backup per day, pruned to the newest 7 |
| Full backup (.zip) | Settings page | Packs the DB, config and vector store into one downloadable file |
| Off-container copy | `scripts/backup_now.py` | Same zip, optionally copied to `BACKUP_DIR` (external drive/network share) |
| Restore | `backup.restore_backup(path)` | Restores DB + vector store; saves the current state first |

Recommended routine:

1. Once a day (or before every deploy), open **Settings → Prepare full backup**
   and download the zip somewhere outside the app.
2. Locally, schedule `scripts/backup_now.py` with Task Scheduler and
   `BACKUP_DIR` pointing at an external disk.
3. To restore, run `backup.restore_backup("<backup folder>")` while the app is
   stopped, then restart it.

## Planned migration (not executed)

Moving to a persistent architecture is a separate project because it needs
infrastructure and credentials this repository does not contain, and it must be
verified against a real server before any data moves.

### Target architecture

| Data | Target |
|---|---|
| Questions, exams, answers, results, reservations, job state | PostgreSQL |
| Uploaded books, OCR text, exports, backups | S3-compatible object storage |
| Embeddings | Qdrant (or pgvector if staying in one database) |

### Phases

1. **Prepare** - provision PostgreSQL and Qdrant; add connection settings to
   `.env`/Streamlit secrets; keep SQLite as the default fallback.
2. **Abstract** - introduce a small storage layer so the existing `sqlite3`
   calls can be swapped without rewriting the domain logic; convert SQLite-only
   SQL (`INSERT OR IGNORE`, partial indexes, `PRAGMA`) to portable equivalents.
3. **Migrate** - copy the data with a verified script (row counts and checksums
   per table), never by resetting the source.
4. **Verify** - run the full test suite against the new backend plus a
   read-only comparison of counts; keep SQLite read-only for two weeks.
5. **Cut over** - switch the deployment, monitor, and keep the SQLite backup
   for rollback.

### Why it is not done yet

- No PostgreSQL/Qdrant server or credentials are available to test against.
- Moving prematurely risks the data the whole application exists to protect.
- Streamlit Cloud's disk is the real constraint; until the app runs somewhere
  with a persistent volume, backups are the only reliable protection.

A simpler intermediate option: deploy on a VPS or Render/Railway with a
persistent disk, which keeps SQLite/ChromaDB and makes the migration optional.

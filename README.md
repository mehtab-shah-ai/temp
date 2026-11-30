# ZV Steels credit control backend

One customer gets one statement covering every positive balance due on the follow-up date, within one issuing company. The backend includes an API for the future CRM interface, a source importer, a persistent approval queue, an email renderer and a delivery worker. The reference DOCX provided business context. The implemented cadence follows the requested repeating schedule.

## Run locally

Use Python 3.12, one host and a local disk for SQLite. Run from this directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn api:app --host 127.0.0.1 --port 8000
```

In a second terminal run `.\.venv\Scripts\python worker.py` or append `--once` for one cycle. The worker must stay running for automatic imports and sends. Install both processes under the host's service supervisor for unattended operation. The API publishes its contract at `/openapi.json` and interactive API documentation at `/docs`.

Merge desired settings from `.env.example` into the existing `.env`. Preserve the four provider keys. Set named, unique, random bearer tokens under `FMS_USERS`. Generate a token with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Grant Accounts the import role, CRM the review role and the mailbox supervisor the resolve role. Named credentials provide the audit identity. All reviewers currently share one portfolio. Keep the API on loopback or behind an authenticated HTTPS gateway. Keep credentials, private exports and the database off shared/public drives.

The default is preview mode. For delivery configure the approved brand, signature, MAIL_FROM, SMTP host, STARTTLS port and mailbox credentials. Preview an exact draft, pilot it with an internal recipient, then set DELIVERY_MODE=live and restart the API and worker. SMTP acceptance records successful handoff. Inbox delivery and bounce monitoring belong to the sending mailbox. Google Sheets service-account credentials are separate from the Gemini keys.

## Operational flow

1. Accounts supplies one complete, dated bill-level snapshot. The connector validates it atomically. In combined mode both sources must agree. A failed connector refresh places the sending queue on hold and records the reason. A new business day also requires a new snapshot.
2. The API derives one work item per issuing company and stable client ID. The initial reminder is due on the due date, or the imported appointment when later. Each accepted email or recorded call schedules the next follow-up three calendar days later by default. An overdue action remains available until addressed. Local dates use Asia/Kolkata by default.
3. CRM reads `GET /queue`. Sections include review, approved, completed today, upcoming, denied, failed and exceptions. `GET /drafts/{id}` returns the recipient, sender, exact HTML, plain text, source rows, totals and content digest. The client sees due and overdue invoices only. A new invoice joins the customer’s next scheduled reminder.
4. Review individual statements, then submit all selected decisions to `POST /decisions` as an array of objects with `id`, `digest`, `action` and optional `note`. Actions are approve, deny and reopen. A stale member rejects the entire batch. Denial suppresses that version for the day. A material source change generates a new draft. A changed date also requires fresh approval.
5. The worker claims each approved statement individually. A successful handoff clears it from today's review list automatically. A completed call can be recorded through `POST /drafts/{id}/call` with the reviewed digest and a note. This also clears a pending email and advances the cadence.
6. Partial payment updates the remaining amount. A zero-balance bill drops out. A bill omitted from an explicitly complete snapshot drops out of collection without creating a payment transaction. Prior reviewed and sent statements remain available by ID. Source rows and the user's Sheet are never reordered or overwritten.
7. `GET /audit?after=0` returns up to 250 events with sequence cursors. `GET /health` reports service availability. Check `/queue` for source freshness, unresolved deliveries and failed actions.

## Source contract

| Field | Meaning |
|---|---|
| company, client_id | Issuing legal entity and stable ERP customer code. Distinct entities create separate statements. |
| name, email | Customer display name and one accounts mailbox. Missing or malformed recipient routes the customer to exceptions. |
| invoice, invoice_key | Display invoice reference. Supply a stable ERP bill key when printed numbers repeat across years. The default key is the invoice reference within the issuing entity. |
| product | Product label or consolidated item description. For a multi-item bill, send a single consolidated description and one bill balance. |
| issued, due | Invoice and due dates. Dates use the configured input format. Days late is computed from the business date. |
| amount, balance, currency | Original bill amount and posted pending amount. INR with up to two decimal places. Money is summed in integer paise. Unallocated credits, negative balances and currencies beyond INR need Accounts reconciliation. |
| as_of | Source accounting date on every row. Must match the current business day. |
| captured_at | Snapshot version from the source publishing process, ISO timestamp with time zone. One shared value per connector export. Manual API supplies it in the envelope. Replayed older versions or conflicting data for one version block sending. |
| last_followup, next_followup | Optional migration dates. The most recent historical contact sets a minimum interval. The earliest supplied next appointment among open bills can delay the group until that date. |

Supported feed modes:

- `manual` accepts `POST /snapshots` with `{"complete":true,"captured_at":"<ISO timestamp>","rows":[...]}` under the import credential. Supply row fields as strings. An intentionally empty ledger additionally needs `confirm_empty:true`.
- `sheet` reads one rectangular range using a Google service account with read access. Use a bounded **column** range spanning every bill row, one unique header per actual column, and source formats that match SOURCE_DATE_FORMAT. Set SHEET_RANGE to the actual table width. Format invoice references and client IDs as text to preserve leading zeros.
- `csv` reads one complete normalized UTF-8 CSV from SOURCE_CSV. Publish by atomic file replacement. A normalized Tally export enriched with contacts can use this mode.
- `sheet_tally` joins Sheets and a normalized Tally bill-level CSV on company, client ID and bill key. The Tally projection needs the identity fields, issued, due, currency, amount, balance and as_of. An unmatched positive bill, duplicate accounting key or financial/date disagreement holds the run for reconciliation. A sheet bill with explicit zero balance may be absent from an outstanding-only Tally report. Tally access here is file based. Native XML/ODBC access depends on the client's installation.

Set COLUMN_MAP and TALLY_COLUMN_MAP to JSON objects mapping canonical field to actual header, e.g. `{"invoice":"Invoice No","amount":"Invoice Amt","balance":"Outstanding","due":"Due On","email":"Accounts Email"}`. Use SOURCE_DATE_FORMAT=%d-%m-%Y for dates like the reference. Preserve the true export date and version when publishing. A formula showing the current time on old balances cannot establish freshness. Configure a single-owner feed and publish the complete extract before the worker reads it. Connector mode deliberately treats a header-only file as a failed read. Publish explicit zero balances to retire the final invoices automatically.

## Failure handling and operating limits

| Event | Backend behaviour |
|---|---|
| Wrong date, duplicate bill, conflicting customer details or invalid amount | Reject the snapshot and show the source error. Accounts corrects the feed. |
| Changed balance, recipient or due list | Supersede the old draft at refresh and require approval for the new contents. |
| Timeout before mail submission or explicit temporary SMTP failure | Bounded retry for classified transient failures, backoff, and the same approved statement. MAX_SEND_ATTEMPTS defaults to 3. A permanent rejection enters failed review. |
| Disconnect during submission, or worker crash after claiming | Hold the customer across days. Check the sender's logs for the draft UUID in Message-ID. A supervisor submits accepted, handoff_date and evidence to POST /delivery/{id}/resolve. A verified failed handoff can be reopened after review. |
| Concurrent workers or repeat approval | A SQLite write transaction and unique active customer index serialize claims. The final validation and SMTP handoff are serialized with local imports. |
| AI unavailable, invalid reply or quota exhausted | Use approved local wording. The AI selects among predefined greetings once per stage category per day per process. Only generic text is submitted. The four keys support credential/provider fallback. A shared quota response skips to the next provider. |
| Missing or partial source export | The caller must distinguish a complete snapshot from a partial export. Truncation that still looks like a valid complete ledger cannot always be detected in single-source mode. Use combined reconciliation where a second source exists. |
| Source edited between polls | Approval and sending validate against the latest successfully imported snapshot. External Sheets/Tally edits become effective at the next poll. Tune POLL_SECONDS to the payment-posting workflow. |

Single-host SQLite is appropriate for the initial internal deployment. SMTP handoff briefly holds a database write lock. Load-test the real daily bill volume and SMTP latency before choosing the production worker count. For multi-host deployment, migrate the claim and outbox transactions to a shared transactional database. Use SQLite's online backup API or stop both processes before taking a consistent copy. Restore the database together with deployment configuration and reconcile any in-flight sends against mailbox logs before restarting delivery.

## Reference decisions

Google Sheets exposes row values with configurable rendering. The connector uses read-only access and mapped display fields. [Sheets values API](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/get)

Tally's bill-wise receivables reports distinguish pending balances and due dates. Accounts must provide bill-level values and stable identifiers for reconciliation. [Tally receivables](https://help.tallysolutions.com/manage-receivables-outstanding-tally/) · [Tally report export](https://help.tallysolutions.com/export-data-in-tally/)

The configurable defaults are Groq openai/gpt-oss-20b and Gemini gemini-3.1-flash-lite. Actual free access depends on the account, model and provider quotas. Groq limits can be organization-wide and Gemini limits are per project. Billing controls remain in the provider accounts. [Groq models](https://console.groq.com/docs/models) · [Groq limits](https://console.groq.com/docs/rate-limits) · [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing/) · [Gemini limits](https://ai.google.dev/gemini-api/docs/rate-limits)

## Verification

Install the test dependency with `python -m pip install -r requirements-dev.txt` in the same environment. Run `python -m unittest -v`. Tests use temporary databases and simulated SMTP/providers. The statement fixture checks the two outstanding amounts from the attached image. The sample email in this folder uses a fictional buyer and the production renderer.

For customer rollout, obtain one anonymized paired Sheet/Tally extract with posting dates and unique identifiers, confirm the authoritative balance, approve the sender/template and complete a real internal-mailbox pilot. Correctness against live customer data depends on that mapping.


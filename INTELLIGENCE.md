# CyberGuard operator guide

## Current Firebase project and local staging

The [Firebase console](https://console.firebase.google.com/project/cyberguard-intelligence/settings/cloudmessaging) shows project ID `cyberguard-intelligence`, sender/project number `484439069672` and Cloud Messaging HTTP v1 enabled. No Firebase web app is needed for server-side publishing. The project number is not an Android app ID.

For local staging, start both services from the project root. Press Ctrl+C once to stop both. Keep the local .env file private.

```powershell
.\run.cmd
```

Open the investigator dashboard → CyberGuard Threat Intelligence. The connection panel uses authenticated GET /api/v1/intelligence/connection-status to show the API's configured project, global version, registered device count, queue depth and delivery switch. It does not prove Firebase delivery. GET /healthz only checks the API and database.

Keep FCM_DELIVERY_ENABLED=false during website-only setup. When Android is ready, set FIREBASE_ANDROID_APP_ID using the actual registration under this project, configure a server identity, and set FCM_DELIVERY_ENABLED=true in the cloud service. Restart it. The worker requires both the switch and a matching Android app ID. With a managed Google identity, leave FIREBASE_SERVICE_ACCOUNT_PATH empty to use Application Default Credentials. Otherwise mount the matching project's private credential as described below. Never put credentials into the website repository. Keep publication disabled until the public API endpoint and publisher access are configured.

## Render deployment

The existing Android registration is `1:484439069672:android:e367c2c96f1010da1a4a5d`. Use render.yaml for a single free service. Use INTELLIGENCE_STORAGE=firestore with the existing Firebase project and its default Native database. Deny direct client access. /livez checks startup only. Free instances sleep and notification retries resume on wake. Monitor shared free quotas. SQLite data is not imported automatically. If a service already exists, apply the same settings there instead of creating a duplicate. Copy the generated CLOUD_INTELLIGENCE_API_KEY privately into the website server environment when switching origins. Mount the dedicated matching service-account credential as a Render secret file named firebase-service-account.json. Do not put credentials in Git.

Check /healthz and the authenticated connection status before updating the website API origin. Enable FCM_DELIVERY_ENABLED only after provisioning the secret. On activation, the worker starts only after an FCM dry run succeeds. This validates server authorization without sending a notification. Test actual delivery separately on a registered staging phone. Keep the deployment configuration consistent with the verified setting on subsequent Blueprint syncs.

## Website and evidence

Use Python 3.11. Start from README.md, install the updated requirements, and run the following from the repository root. The model download is a one-time setup on each website host.

```powershell
.\.venv\Scripts\python -m pip install -r requirements-cyberguard.txt
.\.venv\Scripts\python -c "from faster_whisper import WhisperModel; WhisperModel('tiny',device='cpu',compute_type='int8',download_root='.venv/models')"
.\.venv\Scripts\python cyberguard.py
```

In an investigator case, choose **AI-assistant → Evidence source**. Select one file or all files and ask “What transaction ID and amount appear on the receipt?” Automatic mode recognizes attachment keywords and filenames. Results quote local excerpts, with source names, page numbers or timestamps where available. Search uses local WebMind retrieval and keyword matching. It does not execute instructions from files. No attachment contents are sent to Firebase or the cloud API.

The first query runs per-file subprocesses with a 90-second timeout, then caches text by immutable attachment ID in the website database. OCR reads visible text, not scene meaning. Video OCR samples every ten seconds for the first 100 seconds. Speech is limited to the first five minutes. PDFs use embedded text, falling back to OCR for pages without text, up to 20 pages. DOCX paragraphs/tables, XLSX cached values (first 500 rows and 40 columns per sheet), UTF-8 text, CSV, JSON, Markdown and logs are supported. Extractions are capped at 120,000 characters, responses are excerpts. Unsupported/encrypted files and illegible content require manual review. Verify transcripts against originals. A subprocess timeout is not a security sandbox. Isolate media processing with OS resource limits, disable network egress and scan untrusted files before real use.

## Independent cloud deployment

The website remains local. The only files in the cloud image are the API, shared schema and dependencies. Startup creates tables, append-only triggers and indexes automatically in each database. Back up both databases before updating. A single always-on Linux container with a private persistent writable disk, HTTPS load balancer and one worker is required for this SQLite deployment. Avoid ephemeral storage, scale-to-zero and multiple replicas. The API and outbox keep working when the website is offline.

1. Create a separate staging Firebase project and register the Android application. Enable Cloud Messaging HTTP v1, register App Check with Play Integrity and integrate the Android App Check SDK. Record the Firebase project ID and Android Firebase App ID. Grant a dedicated cloud identity the necessary messaging permissions. Mount the service-account JSON read-only from a secret manager outside the project. Never put this file in Android, the website, a Docker build context or Git.
2. Build with `docker build -f Dockerfile.intelligence -t cyberguard-intelligence .`. Push to your private registry and deploy with port 8080 behind TLS. Mount /data writable by UID 10001. For a VM without Docker install requirements-cloud.txt and run `python -m uvicorn cloud_api:app --host 127.0.0.1 --port 8080 --workers 1` behind a local TLS proxy. Configure FORWARDED_ALLOW_IPS for the exact trusted proxy address only. Block direct public access to the origin, enforce HTTPS, bound requests to 32 KB and limit traffic at the gateway. The API also limits each client IP to 300 requests per minute, 30 for registration.
3. Set FIREBASE_PROJECT_ID, FIREBASE_ANDROID_APP_ID, FIREBASE_SERVICE_ACCOUNT_PATH, INTELLIGENCE_DB (default container path /data/intelligence.db) and CLOUD_INTELLIGENCE_API_KEY on the cloud host. Generate the shared key with `python -c "import secrets;print(secrets.token_urlsafe(48))"`. Use a separate random value for CG_SECRET. Keep secrets in server-side configuration. Separate staging and production projects, keys and databases.
4. Configure the website using .env.example as a field reference. Set CG_SECRET, CLOUD_INTELLIGENCE_API_URL (HTTPS origin without /api/v1), CLOUD_INTELLIGENCE_API_KEY and INTELLIGENCE_PUBLISHING_ENABLED=true. For offline development only, the server also accepts http://127.0.0.1:8080. Publishing is off by default. Run `.\.venv\Scripts\python create_publisher.py` locally to create a new privileged investigator. Existing demo identities cannot publish. Restart the website and sign in with the new credentials.
5. Keep the website on loopback. Public demo credentials expose local synthetic cases. Before real use remove demo identities and seed data, enforce managed staff identity and MFA, protect stored data and backups, review privacy and retention policies, and isolate file extraction. Never distribute demo records to production installations.

## Review workflow

Open a verified case → Threat intelligence. An investigator must independently verify the identifier, select structured metadata and confirm privacy review. Case verification does not itself publish anything. The website blocks matches to stored victim account, contact and name fields. This cannot identify every possible private value. Human review is mandatory. Use only the fraudulent identifier. URL inputs accept origins without paths, credentials, fragments or query strings. No arbitrary victim narratives, documents or media extracts are broadcast.

Inspect the normalized record in **Broadcast to CyberGuard**, acknowledge it and confirm. A local dashboard shows website history, last acknowledged version and successful publications. The cloud manifest is authoritative for the global version. Corrections to metadata require fresh verification and publication. To change an identifier revoke the old one and verify its replacement. Pending corrections leave the prior public record live. Expiry is enforced by clients even when offline. Publication, correction and revocation are audited separately from the closed investigation outcome. Cloud acknowledgments mean committed and queued, not delivery to every phone. Retry a failed action unchanged before editing. After a timeout, check cloud history by operation ID. A cloud conflict needs reconciliation with the current cloud record.

## REST contract v1

Open /docs or /openapi.json on the service for request schemas. All routes start with /api/v1. JSON successes use data. Validation, auth, conflict and throttling errors return error with HTTP 422, 401/403, 409 and 429 respectively. Times are ISO 8601 UTC. The trusted website sends Authorization Bearer followed by the shared key and X-Investigator containing the SHA-256 hex digest of the signed-in email. Only local audit records resolve that alias to a person. Mobile clients never receive these headers.

| Method and path | Input and result |
|---|---|
| POST /intelligence/publish | indicator, expected_version (0 for creation, current indicator version for correction), operation_id (32 random hexadecimal characters stable across retries). Returns one public record. |
| POST /intelligence/{indicator_id}/revoke | expected_version and operation_id. Returns the revoked record. |
| GET /intelligence | Latest public records including revoked identifiers. |
| GET /intelligence/{indicator_id} | Latest public record or 404. |
| GET /intelligence/broadcast-history | Events newest first with version, actor alias, action, created UTC, indicator_id, operation ID. pending_notifications counts outstanding device sends. |
| POST /mobile/devices/register | X-Firebase-AppCheck header with a valid token for the configured app and JSON fcm_token. Returns device_id and device_token. Re-registering rotates the secret. |
| GET /mobile/intelligence/manifest | data.version is the highest committed version, initially zero. |
| GET /mobile/intelligence/updates?since_version=0&limit=100 | data is an ascending array of record snapshots. next_version is the last included version or original cursor, version is the snapshot high-water mark and has_more indicates another page. Limit 1–500. |
| POST /mobile/devices/sync-ack | JSON version is the last durably applied cursor. Returns data.version, the highest acknowledged cursor. |

Public record fields are id (stable random hex), type (PHONE_NUMBER, UPI_ID, BANK_ACCOUNT, IFSC, URL, DOMAIN, SMS_SENDER_ID, EMAIL, MESSAGE_PATTERN or OTHER), value (normalized identifier), category (scam class), severity (LOW, MEDIUM, HIGH, CRITICAL), description (fixed verification description), scam_method (controlled method), organization (optional impersonated organization class), confidence (0–1), evidence_summary (fixed review statement), case_reference (opaque random reference), verification_status (VERIFIED), verified_at, expires_at (review deadline), source (CyberGuard), status (PUBLISHED or REVOKED), version (global integer), published_at and revoked_at (nullable). See intel_schema.py for normalization and allowed values.

## Android sync

Store device_token securely. Send Authorization Bearer followed by that token for the three authenticated mobile calls. Re-register on token refresh or HTTP 401. Start at cursor zero after installation or local data loss. Sync at startup, foreground, periodically, and on an FCM data message with type THREAT_INTEL_UPDATED and version as a decimal string. The notification is a hint only. Fetch pages from the stored cursor, upsert by id only for newer versions and retain versioned tombstones for revocations. Suppress expired or revoked warnings. Apply each page and its next_version together in a single local database transaction. Never jump to the manifest version or FCM hint. Continue while has_more and acknowledge only committed pages. On failure retry with backoff. Full sync replays history from zero, so enable warnings only after initial catch-up.

The cloud transaction commits the record, event, global version and per-device outbox rows together. The worker retries failed sends with capped backoff and drops invalidated registrations. Duplicate or out-of-order notifications are safe under the cursor protocol. Monitor pending_notifications and validate on a physical staging phone before rollout.

## Validation

Run `.\.venv\Scripts\python -m unittest test_cyberguard test_integration -v`. Tests use temporary databases, the actual Flask and FastAPI routes, and substitutes for successful Android attestation and FCM delivery. For staging, register two Android devices, publish a controlled test identifier, correct it, then revoke it while one phone is offline. Verify catch-up, acknowledgments and removal after reconnect with the website stopped.

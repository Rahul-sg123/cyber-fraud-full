# CyberGuard

See [Evidence analysis and threat intelligence](INTELLIGENCE.md) for the speech model, publisher provisioning, cloud deployment, Firebase setup and Android API contract.

A local financial complaint and investigation demo. The original Streamlit applications, research database and source CSV files remain separate. CyberGuard uses Flask, SQLite and the in-process [WebMind SDK](https://github.com/codehavyaka27/WebMind/tree/013444ac93686bb7e1922f97df0c14ef44bf41bb).

## Run on Windows

With Python 3.11 and Git available, run these from the project directory. The first two lines are only needed for a fresh installation.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-cyberguard.txt
.\.venv\Scripts\python cyberguard.py
```

Open [CyberGuard](http://127.0.0.1:5173). The local server binds to loopback. The first launch seeds cyberguard.db. Subsequent launches retain changes. Restarting signs out existing sessions unless CG_SECRET is set to a stable random secret.

| Portal | Email | Password |
|---|---|---|
| Victim | victim@cyberguard.demo | victim123 |
| Second victim | victim2@cyberguard.demo | victim123 |
| Investigator | investigator@cyberguard.demo | investigator123 |
| Second investigator | investigator2@cyberguard.demo | investigator123 |

## Walkthrough

1. Sign in as a victim. Open **New complaint**, expand **Try a sample bank transaction** and fill the sample. Optionally attach synthetic evidence, choose **Review complaint**, preview the files and submit. Copy the case ID.
2. Sign out and sign in as an investigator. Search for that ID. Compare the purchase with the disputed transfer. Confirm the fraud decision only for the matching row.
3. Open account nodes in **Money flow**. Select the recipient and any confirmed downstream participants. Supply a reason and save. Victim and merchant nodes are protected.
4. Ask **AI-assistant** for the victim contact or the transaction path. For a repeated recipient, open CASE0001 and ask which other cases involve the fraudster.
5. Save a victim-facing update in **Investigation**. Sign in as the second investigator, review the flow, confirm review, enter findings and close. Check both names in **Case log**. Return as the victim to see the result.

[Login preview](docs/login.png) · [Money flow preview](docs/network.png)

## Evidence and limitations

- Attach up to eight non-empty files per complaint, 20 MiB per file and 50 MiB combined. The review screen previews supported images, audio, video, PDFs and text before upload. Browser codec and PDF support vary. Text previews show the first 100 KB. Other formats are download-only after submission.
- The complaint owner and investigators can open attachments inside the case. Files and extracted text stay in local SQLite. Investigators can select attachments for local WebMind retrieval. The demo does not scan files for malware or encrypt the database. Use synthetic files only.

- Synthetic data only. 150 imported reports are divided between two demo profiles. Contact numbers are per report. Every fifth report starts completed. Imported timestamps in the audit log reflect database initialization.
- The disputed amount and time come from the original initial transfer. The original total loss appears in the narrative. The demo adds synthetic downstream branches and payment destinations using remaining balances. The first launch of the expanded map adds these once without rewriting existing transfers. These paths do not reconstruct the research dataset's original scenarios.
- Drag the network to pan, use wheel or pinch to zoom, and select any oval or transfer label for details. CASE0134 has converging transfers and CASE0010 includes an ATM withdrawal.
- The assistant uses local filter rules with WebMind chart and table helpers. Try “Graph transfers above ₹10,000”, “Table of ATM withdrawals”, “Top 3 risk scores bar chart” or “Table of transfers from ACC00494 between 18:00 and 19:00”. Check the applied filters in the answer.
- Submission never creates bank evidence. Matching requires the same accounts, exact paise and a time within 30 minutes. Unmatched reports can be closed with a written explanation. A transaction match alone cannot establish criminal intent.
- Risk is a synthetic account-level heuristic. An investigator can add five points per eligible selected account per save, up to 100. This demo uses known fixture roles. Production requires independently verified eligibility, bank integrations and oversight.
- The assistant creates a temporary WebMind index per question, using local hashing embeddings and restricted investigator access. It returns matching evidence excerpts. No hosted model or API key is used. Related case references are limited to accounts from the open complaint or verified trail.
- SQLite triggers block ordinary log edits and deletion. Database administrators still control the file. Use independent audit storage, managed staff identity, secure hosting and reviewed privacy controls before handling real data. Demo passwords are public.

## Tests

```powershell
.\.venv\Scripts\python -m unittest test_cyberguard -v
```

Tests use temporary databases. They cover role boundaries, complaint ownership, bank matching, protected accounts, concurrent changes, closure, log immutability and WebMind retrieval.

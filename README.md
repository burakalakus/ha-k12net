# K12Net School Tasks

Prototype Home Assistant 2026.11+ integration. Fetches recent unread parent-portal messages and extracts actions using a selectable native AI Task entity. No assignments or attachments yet.

## Setup
Add this repository to Marketplace as an integration, download, restart, and add K12Net School Tasks in Devices & Services. Enter your own login and school portal subdomains, student portal ID, account credentials, task list name and AI Task entity. Do not commit credentials. Defaults: 30-minute polls, seven-day rolling lookback, ten AI calls per poll. Explicit consent is required: recent message subjects and bodies and relevant task summaries are sent to the selected AI provider. Global Bedrock can route outside the EU. Only enable if authorized to share school content. Credentials stay in HA.

## Entities
- `todo.<list_name>`: native local to-do entity with due dates and completion.
- `sensor.k12net_last_sync`: last completed poll.
- `sensor.k12net_sync_status`: initialization, success, backlog or sanitized error.
- `button.k12net_refresh`: request a poll.

Task details, completion and message fingerprints persist in HA storage. Completed, deleted and cancelled tasks are not intentionally reopened. No explicit portal write operations (including marking messages read); the message-detail endpoint's possible server-side effects remain unverified.

## Limitations
Live API investigation found Messages/Inbox is capped at 100 stale records and ignores paging parameters. Live synchronization uses Messages/Unread every poll and UnreadCount for diagnostics; unchanged message fingerprints suppress repeated AI calls. The rolling lookback applies to unread messages. Messages read before polling may be missed; this version does not attempt history search or mark any messages read. Actual unread response shape still requires validation on the HA account. Unknown formats fail closed; raw responses and credentials are not logged. AI extraction and semantic deduplication can be incorrect. No school-specific information belongs in this repository. Run `python -m unittest discover -s tests -v` for offline tests.

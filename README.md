# K12Net School Tasks

Prototype Home Assistant 2026.11+ integration. Fetches recent parent-portal inbox messages and extracts actions using a selectable native AI Task entity. No assignments or attachments yet.

## Setup
Add this repository to Marketplace as an integration, download, restart, and add K12Net School Tasks in Devices & Services. Enter your own login and school portal subdomains, student portal ID, account credentials, task list name and AI Task entity. Do not commit credentials. Defaults: 30-minute polls, seven-day rolling lookback, ten AI calls per poll. Explicit consent is required: recent message subjects and bodies and relevant task summaries are sent to the selected AI provider. Global Bedrock can route outside the EU. Only enable if authorized to share school content. Credentials stay in HA.

## Entities
- `todo.<list_name>`: native local to-do entity with due dates and completion.
- `sensor.k12net_last_sync`: last completed poll.
- `sensor.k12net_sync_status`: initialization, success, backlog or sanitized error.
- `button.k12net_refresh`: request a poll.

Task details, completion and message fingerprints persist in HA storage. Completed, deleted and cancelled tasks are not intentionally reopened. No explicit portal write operations (including marking messages read); the message-detail endpoint's possible server-side effects remain unverified.

## Limitations
API paths and login sequence are based on existing K12Net API documentation. Actual inbox schema, pagination, cookie behavior and detail shapes require live validation. Unknown formats fail closed; raw responses and credentials are not logged. Rolling lookback does not guarantee all historical/paginated messages. AI extraction and semantic deduplication can be incorrect. No school-specific information belongs in this repository. Run `python -m unittest discover -s tests -v` for offline tests.

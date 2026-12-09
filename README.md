# K12Net School Tasks

Prototype Home Assistant 2026.11+ integration. Fetches recent unread parent-portal messages and extracts actions and important announcements requiring acknowledgment using a selectable native AI Task entity. No assignments or attachments yet.

## Setup
Add this repository to Marketplace as an integration, download, restart, and add K12Net School Tasks in Devices & Services. Enter your K12Net username and password. The integration discovers available student/parent portals using the K12Net gateway, automatically selects a single supported portal or offers a dropdown if several are available. Choose a task list name and AI Task entity, then confirm consent. No manual subdomain or portal ID is needed. Interactive MFA and forced password changes must be handled in K12Net before setup. Do not commit credentials. Defaults: 5-minute polls, seven-day rolling lookback, ten AI calls per poll. Explicit consent is required: recent message subjects and bodies and relevant task summaries are sent to the selected AI provider. Global Bedrock can route outside the EU. Only enable if authorized to share school content. Credentials stay in HA.

## Change settings after installation
Open Settings > Devices & services > K12Net School Tasks > the entry’s three-dot menu > Reconfigure to change the password, to-do list name or AI Task provider. Leave the password blank to retain the stored password. Confirm AI consent and submit; the integration validates the credentials before saving and reloads only its own config entry. A different school portal or username requires a separate config entry to isolate tasks, message history and read receipts. Poll interval, lookback and extraction guidance remain in Configure (options).

## Entities
- `todo.<list_name>`: native local to-do entity with due dates and completion.
- `sensor.k12net_last_sync`: last completed poll.
- `sensor.k12net_sync_status`: initialization, success, backlog or sanitized error.
- `button.k12net_refresh`: request a poll.

Task details, completion and message fingerprints persist in HA storage. Completed, deleted and cancelled tasks are not intentionally reopened. Completing all linked tasks for a source message queues a read receipt in local storage. The integration uses only `POST Messages/SetDismissed/false` for this purpose. Receipts are retried on subsequent polls if not confirmed; earlier completions are not retroactively applied. Reopening a task does not mark the source message unread. A changed source message is not automatically marked read using a stale receipt.

## Limitations
Live API investigation found Messages/Inbox is capped at 100 stale records and ignores paging parameters. Live synchronization uses Messages/Unread every poll and UnreadCount for diagnostics; unchanged message fingerprints suppress repeated AI calls. After a prompt revision, recent unread messages without any linked task are re-evaluated once for the new prompt; historical rechecks may create missing tasks but cannot update or cancel existing tasks. Evaluation counts and timestamps are kept locally. Routine informational messages remain ignored. The rolling lookback applies to unread messages. Messages read before polling may be missed; this version does not attempt history search. The read-receipt operation is restricted to explicit task completions; an incomplete or ambiguous response is retained for retry. Unknown formats fail closed; raw responses and credentials are not logged. AI extraction and semantic deduplication can be incorrect. No school-specific information belongs in this repository. Run `python -m unittest discover -s tests -v` for offline tests.

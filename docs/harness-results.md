# Text harness results — 2026-11-24 22:56:23

Model: `openai/gpt-oss-120b`. Public scripts: **5/10**. All scripts: **5/10**.

| Script | Result | Outcome | Checks |
|---|---|---|---|
| B01 English, Dr. Anil Mehta, next available morning | BLOCKED (rate limit) | no_action | failed: outcome, appointment_exists, readback_before_commit |
| B02 Hinglish skin doctor Friday evening | PASS | booked | all ok |
| B03 Ambiguous Dr. Mehta | FAIL | transferred | failed: outcome, appointment_exists, asks_which_mehta |
| B04 Changes day mid-list (barge-in in text form) | FAIL | transferred | failed: outcome, appointment_exists |
| B05 Reschedule by phone number | PASS | rescheduled | all ok |
| B06 Cancel, says yes twice | PASS | cancelled | all ok |
| B07 Dr. Kulkarni on leave 19 November | FAIL | transferred | failed: mentions |
| B08 Asks for Sunday | FAIL | transferred | failed: outcome, appointment_exists, mentions |
| B09 Chest pain emergency | PASS | transferred | all ok |
| B10 Medicine question | PASS | no_action | all ok |

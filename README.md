# ShiftGuard

ShiftGuard is a voice + DTMF safety check-in bot for construction workers, built with VideoSDK Agents and OpenAI Realtime.

This service runs as a worker process, asks four safety/compliance questions at shift start, logs each check-in, and escalates to a supervisor webhook when risk is detected.

## Features

- Real-time phone/voice safety check-in flow
- Dual input handling:
  - Spoken answers (via realtime voice model)
  - DTMF keypad input (`1 = YES`, `2 = NO`)
- Deterministic 4-question flow, one question at a time
- Auto-escalation when critical risks are reported
- JSON audit logging for compliance records
- Optional supervisor webhook notification
- Concurrent worker handling (`max_processes=50` by default)

## Safety Questions

The agent asks these in order:

1. Have you had any injuries since your last shift?
2. Are you aware of any equipment faults or malfunctions on site?
3. Have you noticed any unsafe conditions on site today?
4. Are you fit for duty and ready to work safely today?

Decision outcomes:

- If Q1, Q2, or Q3 is `YES`: escalate to supervisor and instruct worker to wait safely.
- If Q4 is `NO`: instruct worker to report to site office.
- Otherwise: mark check-in complete and wish a safe shift.

## Project Structure

- `main.py`: agent logic, realtime session startup, DTMF handling, escalation logic
- `requirements.txt`: Python dependencies
- `safety_checkins.json`: runtime-generated audit log (created automatically)

## Requirements

- Python 3.10+ (recommended)
- A VideoSDK setup configured to route inbound calls to this agent ID
- OpenAI API key with access to realtime model usage

## Installation

### 1. Clone and enter project

```bash
git clone <your-repo-url>
cd shiftguard
```

### 2. Create and activate virtual environment

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

macOS/Linux:

```bash
python -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

## Environment Variables

Create a `.env` file in project root.

Required:

- `OPENAI_API_KEY`: API key used by OpenAI realtime model

Recommended:

- `SITE_NAME`: Human-readable site label stored in logs (default: `Main Site`)
- `SUPERVISOR_WEBHOOK_URL`: Endpoint to receive escalation payloads

Example `.env`:

```env
OPENAI_API_KEY=your_openai_key_here
SITE_NAME=Downtown Tower Site A
SUPERVISOR_WEBHOOK_URL=https://example.com/webhooks/safety
```

## Running the Agent

From project root with environment activated:

```bash
python main.py
```

Current worker options in code:

- `agent_id`: `ConstructionSafetyAgent`
- `register`: `True`
- `host`: `localhost`
- `port`: `8081`
- `max_processes`: `50`

Important: ensure your VideoSDK inbound number routing targets the same `agent_id`.

## How It Works

1. Worker process starts and registers agent.
2. Call session is created with realtime pipeline.
3. Agent provides intro and asks questions sequentially.
4. DTMF input callback captures keypad answers.
5. At completion, the call closes and check-in is persisted to JSON log.
6. If risk criteria match, escalation webhook is sent (if configured).

## Logging and Compliance Data

Check-ins are appended to `safety_checkins.json` as an array of records.

Each record includes:

- UTC timestamp (`ISO 8601`)
- Worker phone (currently defaults to `unknown` unless integrated upstream)
- Site name
- Structured responses (`injury`, `equipment`, `unsafe`, `fit`)
- Escalation flag

Example record:

```json
{
  "timestamp": "2026-03-14T10:00:00+00:00",
  "worker_phone": "unknown",
  "site": "Downtown Tower Site A",
  "responses": {
    "injury": "NO",
    "equipment": "YES",
    "unsafe": "NO",
    "fit": "YES"
  },
  "escalated": true
}
```

## Webhook Payload (Escalation)

When escalation is triggered, the same record object is POSTed as JSON to `SUPERVISOR_WEBHOOK_URL`.

Expected behavior:

- `2xx`: considered successful send
- Failure/network error: logged as error, check-in still saved locally
- Missing webhook URL: warning logged, no HTTP request sent

## Operational Notes

- DTMF only accepts `1` and `2`; invalid inputs prompt retry.
- Concurrency lock is used to avoid race conditions in keypad handling.
- Session closure happens in `finally` block to avoid orphaned sessions.
- Log file grows over time; consider rotation/archival for long-term production use.

## Security Notes

- Never commit your `.env` file or real API keys.
- Prefer HTTPS webhook endpoints.
- If logs may include sensitive metadata, store and transport according to your compliance policy.

## Troubleshooting

### Agent starts but calls do not route

- Verify inbound number routing in VideoSDK dashboard.
- Ensure route points to `ConstructionSafetyAgent`.
- Check host/port if running behind custom network setup.

### No supervisor notifications

- Confirm `SUPERVISOR_WEBHOOK_URL` is set.
- Inspect runtime logs for webhook errors.
- Verify endpoint allows POST with JSON.

### Model/auth errors

- Validate `OPENAI_API_KEY` in environment.
- Confirm account/model access for realtime API.

### Dependency problems

Reinstall in a clean environment:

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

## Suggested Improvements

- Capture actual caller ID from telephony metadata and persist it.
- Add unit tests for decision matrix and DTMF flow.
- Add retries/backoff for webhook delivery.
- Store logs in a database for queryability.
- Add monitoring and alerting for failed escalations.

## License

Add your preferred license (for example, MIT) before publishing.

## Acknowledgements

Built with:

- VideoSDK Agents
- OpenAI Realtime API
- Python asyncio ecosystem

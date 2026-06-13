# MyUnity Unofficial API

Unofficial Python integrations for MyUnity.

## Integrations

- `myunity_visit_report_sent_to_office.py` - `visit_report_sent_to_office` (4 live events).
- `myunity_read_visit_note.py` - `read_visit_note` (1 live events).

## Usage

Each file exposes a `run(input, context)` or `run(headers, input)` style entrypoint, matching the source integration runtime.
Authenticated request headers/cookies are expected to be supplied by the caller when required.

Install dependencies:

```bash
pip install -r requirements.txt
```

## Info

This unofficial API is built by [Integuru.ai](https://integuru.ai/).

For custom requests or hosted authentication, contact richard@taiki.online.

See the [complete list of APIs by Integuru](https://github.com/Integuru-AI/APIs-by-Integuru).

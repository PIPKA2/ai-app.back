# Development credential keys

Local key ring is opt-in and intended only for disposable development data.
Never use this mechanism as production KMS. With settings absent the
existing credential broker remains fail-closed.

Inject DEVELOPMENT_KEYS__ENABLED=true, DEVELOPMENT_KEYS__ACTIVE_KEY_ID and
DEVELOPMENT_KEYS__KEYS (JSON object mapping IDs to independently generated
32-byte hex secrets) into both Gateway and Control through a trusted launcher.
Do not commit values, store in dotenv files or print configuration.
The base Compose file does not forward these settings automatically.

For rotation first provision the expanded ring to all processes with the
old active ID, then switch all writers to the new active ID while retaining
old keys for reading. Never remove a key until all dependent wrapped DEKs
and retained backups have been migrated or retired. This change does not
implement rewrapping, hot reload, KMS or key retirement automation.
Existing ciphertext format and DB schema are unchanged.

Run uv run pytest -q tests/test_development_keys.py.
Tests authored, not executed in repository environment.

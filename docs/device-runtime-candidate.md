# Device-scoped runtime: offline candidate

This is an isolated Python module, not a production server change. Existing routes, database schema, firmware, deployment configuration and wire protocol are untouched. Do not connect it to a shared production instance yet.

## Boundaries

- `DeviceRuntime(path)` uses a separate SQLite file in a private local directory. Never point it at a production database. PostgreSQL integration is not implemented.
- `provision(owner_id, device_id)` is a trusted server-side enrollment primitive only; it assumes verified ownership and returns a random device credential once. It is not an HTTP endpoint or a replacement for the current binding flow. Owner IDs must come from authenticated sessions, not request parameters. MAC addresses are not credentials.
- Device operations check the credential against the exact device row in the same transaction as each read/write. Only a SHA-256 digest of the 256-bit random credential is stored. Rotation replaces the digest; revocation removes it and discards pending commands. Reassignment of a device to another owner is deliberately not supported.
- State and market revisions are independent. Only sync consumes queued commands, even at an equal revision. Queue consumption is atomic across local connections and persistent. This preserves legacy at-most-once dequeue semantics: a lost response may lose a command; there is no execution receipt or exactly-once delivery guarantee.
- The candidate exposes a partial sync/market-shaped payload, not a complete legacy payload. Initial state is empty, and an authorized caller must initialize safe per-device defaults; top-level patch values are replaced, not recursively merged. Full schema validation, calendar/i18n, scheduler, long polling, weather/market workers, telemetry retention and HTTP/portal integration are not implemented. Never seed a new device from a different device's live state.

## Verification

From the repository root:

```sh
python -m unittest discover -s tests -v
python -m compileall -q backend/core/device_runtime.py tests/test_device_runtime.py
```

Tests use temporary SQLite databases and synthetic identities only. Cover two owners, multiple devices under the same owner, independent revisions, queue separation, concurrent enqueue/dequeue, invalid credentials, owner authorization, active rotation/revocation, reopen persistence, digest storage and validation. No network or hardware is required. These tests do not establish HTTP integration, production PostgreSQL correctness or actual device behavior.

## Integration and rollback gates

1. Before adding routes, define authenticated enrollment, short-lived one-time binding proof, owner/device lookup, rotation/revocation and ownership transfer. Authenticate before any state lookup, telemetry, wait registration or command dequeue; revalidate after waiting. Reject unknown/unbound/revoked credentials and remove implicit last-device selection from controls. Check all write and read paths, including staff scopes and OTA.
2. Keep sync and market channels separate; verify exact response schemas, cache revisions, scheduler and per-device upstream subscriptions. Do not enable unauthenticated legacy requests on a shared instance. Use a separate access-controlled, single-device test environment with synthetic data until legacy firmware can authenticate.
3. Require verified HTTPS with an explicit trusted CA or managed certificate bundle, hostname checks, no insecure fallback and trustworthy time before credentials are sent. Apply equivalent checks to short requests, long polling and OTA. Test expired, untrusted and wrong-host certificates and redirect handling; use signed firmware verification as a separate OTA gate. Replace embedded default network credentials with explicit provisioning; do not log or copy their values. Any credential rotation requires owner approval.
4. Implement and test PostgreSQL transactions and migration separately, including concurrent enrollment, revoke-versus-sync and backup/restore. Validate all portal roles, data scopes, rate limits and live HTTP compatibility before rollout. Hardware build and real device verification are separate gates.
5. Rollback of this unconnected candidate means excluding these new files or reverting their isolated commit. No deployed schema or firmware is changed, and no production data migration or rollback is performed.

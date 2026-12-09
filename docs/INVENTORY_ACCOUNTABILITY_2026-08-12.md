# Inventory accountability, reconciliation, and automation health

This release turns Nodebyte's collectors into accountable, source-scoped inventory
workflows.

## Behavior

- Audit events are append-only records without an update API or `updated_at` field.
  They retain actor identifiers, resource identity, before/after snapshots, source and
  sync-run context, and timestamps. Secrets and raw credentials are never recorded.
- A sync preview calculates creates, updates, unchanged records, and missing records
  without mutating nodes. A preview expires after 30 minutes. An identical retry
  of a successful apply returns its previous result.
- Only active records owned by the same source are eligible for missing-record
  retirement. Set `retire_missing=true` explicitly when applying a reconciled snapshot.
- An observation updates freshness and keeps lifecycle and review history intact.
  User-edited fields, manual tags and parents remain under user control.
- Owners and admins can review and apply pending previews in the Automation UI. The
  registration token is never sent to the browser.
- Sources report healthy, stale, failing, or never-synced status from their expected
  interval and latest success/failure timestamps.

## Collector controls

| Variable | Default | Effect |
| --- | --- | --- |
| `NODEBYTE_SYNC_MODE` | `apply` | Use `preview` for a non-mutating dry run. |
| `NODEBYTE_RETIRE_MISSING` | `0` | Set to `1` to retire source-owned missing records during apply. |
| `NODEBYTE_RECONCILE_MISSING` | `1` | Set to `0` to omit missing-record comparison. |
| `NODEBYTE_EXPECTED_INTERVAL_MINUTES` | `1440` | Expected collector cadence used by health evaluation. |

## Integrity boundaries

- Machine apply requires the token that created the preview.
- Human apply requires team admin or owner access.
- Apply locks the run, revalidates its targets, and rejects expiration, stale
  snapshots and revoked or expired credentials.
- Node changes, sync status, source health, and audit events commit atomically.
- Lookup first uses the source's external ID. A unique compatible hostname can
  adopt a legacy inventory record. A name is a fallback only for an existing
  record already owned by the same source and lacking a stronger incoming identity.

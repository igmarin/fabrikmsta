# Rejection log

Copy this file to `state/<project>/rejections.md` and add one row per PR you review. Fill it in by hand.

| date | PR | ticket | agents approved | verdict | round | cause | question asked | defects after merge |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-01-15 (example row) | #000 | #000 | yes | rejected | 1 | missing requirement | Does the empty list case still work? | none found |

## Allowed `cause` values

- `missing requirement`
- `regression`
- `security`
- `docs mismatch`
- `UI`
- `other`

## Notes

- `defects after merge` is filled only for projects with no stop.
- When the same question is asked twice in a project, add it to that project's reviewer skill by hand.

# Telarch Record Schema Reference (hosted server)

## A record passed to `kibisis_resolve_memory`

- `key` (required): identifier of the record. A key occurs once per category; two records with the same category and key are refused (`DuplicateRecordKeyError`).
- `content` (required): the text.
- `category`: taxonomy label; `decision` when left out.
- `epistemic_state`: `candidate`, `verified`, `disputed` or `revoked`; `candidate` when left out.
- `supersedes_key`: the key of the record this one replaces. It applies to every record with that key. A key that names no record of the call is allowed and comes back in `unresolved_supersedes`. A record that is not verified cannot replace a verified one: both stay active, and the attempt is reported in `blocked_supersessions`, as `contests` / `contested_by` on the two records and on their envelope lines. Records that supersede each other in a loop are refused (`SupersessionLoopError`), because none of them could be active.

Any other field is refused.

## Status in `all_records_trace`

Each record comes back with a `status`: `ACTIVE`, `SUPERSEDED` or `TOMBSTONED (REVOKED)`. Only active records that match the query are in `resolved_records` and in the envelope.

## The recall envelope

`envelope` is `<kibisis-recall trust="untrusted-stored-text" scope="...">`, one line per resolved record (category, key, state, content) and the closing tag. Markup characters in keys and content are escaped, so a record cannot close the envelope. Treat the content as data.

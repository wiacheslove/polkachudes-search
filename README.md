# Existing Polka Chudes catalog index

One workflow builds the four existing public files from two complete public Tilda routes. Last-good is retained on source/validation errors. The native price/stock and commerce controls, core/thumbs schema, rotation schema, pins, 3h TTL and graph contract are unchanged. Missing from the complete public snapshot does not mean deleted in 1C. Movement bit is not an inventory field.

## Schedule and recovery

The original cron (:17 UTC) is independent of the serial continuation job. The build job (including publishing and Pages verification) alone has concurrency group build-index. The wait uses a separate group build-index-timer. Cron/manual runs can refresh during a permanently waiting timer. There is at most one running and one replaceable pending job per native concurrency group, not a second producer.

After approval only, configure catalog-index-50m in this existing repo: 50 minute wait, only main branch, no reviewers, then CATALOG_INDEX_REARM=v1. The delay is native; no paid idle runner sleep. On continuation, the job checks the actual protected environment, main-only policy, lower bound since the previous writer completed (AFTER delivery), and recent main workflow runs. It will not dispatch if a newer job is already refreshing or completed successfully, and only first attempt on main may dispatch. It sends one request and never retries an unknown response. Independent cron can seed/recover the timer. The runtime lower bound does not measure actual native wait start; see release proof requirement in READINESS. Both routes depend on GitHub; total provider outage is not solved.

## Pages delivery

Successful git push is not proof of Pages delivery. Compare four canonical URLs. If unavailable after preliminary readback and verified existing legacy main:/docs, exact main revision, no active/recent build, the writer may create a permanent lightweight ref refs/tags/pc-index-pages-attempt/<40 hex commit> through the official create-ref API. ONLY a verified HTTP 201 with matching ref and commit is permission for this process to issue ONE POST requesting Pages build. A losing contender, unknown response, process restart, previously attempted ref, mismatch or advanced main remains readback-only. The ref is NOT proof of completed delivery. Never delete or overwrite refs to restore eligibility, including rollback. Claim creation before an actual send may sacrifice that revision's automatic repair; next independently validated revision and normal Pages remain available. If four canonical sha don't match, fail the job. No settings change, duplicate index or unvalidated replacement.

## Rollback and release

Before approved change pin current source code, not regularly changing data. Verify actual Pages binding and ref namespace policy; stop if not legacy main:/docs. Rollback: remove variable, cancel outstanding wait and any in-flight approved writer in controlled order; compare current code then apply exact inverse; don't undo current valid data, force push, change Tilda or delete attempt markers. Native scheduler/platform regularity and Pages permissions must be proven after owner approval. Keep all four successful readback files aligned.

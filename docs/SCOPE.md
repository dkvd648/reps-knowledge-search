# Scope

The brief is implemented as a searchable, cited, multi-tenant demo. These cuts keep that path small enough to run and review.

**No end-user login.** The picker impersonates a rep. `SECURITY.md` states that anyone who knows a user id can act as that user until a real session exists. Adding auth without changing the filter would not have changed the retrieval result.

**No second store for chat.** Checkpoints stay in Postgres. The DynamoDB checkpointer is a written tradeoff only.

**No correction memory.** A later version could keep a verified-correction collection and prefer the newest note for that user and product. It is not built. Conflicts are not a second index.

**Thumbnails for seven assets.** Only the stills called out for the UI are mapped. Other videos and images have no card image. There is no video playback.

**Rerank is one vendor call plus one fallback.** There is no in-process cross-encoder and no retry loop on Cohere 429.

**Eval numbers are filled after a live run.** `make eval` writes citation hit rate and p50/p95 with rerank on and off. The table in the README is a placeholder so the report has a home before that run.

**Body limit and rate limit are coarse.** The body limit trusts `Content-Length`. The rate limit is two minute buckets in Postgres, not a row per request. Both are enough to stop a trivial flood. A finer window would matter under sustained concurrent abuse.

**One web process.** Ingest is a CLI or a startup flag, not a separate worker. Qdrant and Postgres are external. The API does not autoscale retrieval.

## With more time

Replace the picker with a session, and keep using the same server-side scope. Add the verified-correction index. Generate thumbnails for every video and image, and play the transcript against a real media file when one exists. Move checkpoints to a store partitioned by user and thread once chat volume justifies a second database. Run `make eval` against the deployed API and replace the placeholder latency table with the measured hit rate and percentiles.

# Scope

The brief is implemented as a searchable, cited, multi-tenant demo. These cuts keep that path small enough to run and review.

**No end-user login.** The picker impersonates a rep. `SECURITY.md` states that anyone who knows a user id can act as that user until a real session exists. Adding auth without changing the filter would not have changed the retrieval result.

**No second store for chat.** Checkpoints stay in Postgres. The DynamoDB checkpointer is a written tradeoff only.

**No correction memory.** A later version could keep a verified-correction collection and prefer the newest note for that user and product. It is not built. Conflicts are not a second index.

**Thumbnails for seven assets.** Only the stills called out for the UI are mapped. Other videos and images have no card image. There is no video playback.

**Rerank is one vendor call plus one fallback.** There is no in-process cross-encoder and no retry loop on Cohere 429.

**Live eval, commit cd799be.** Rerank on: citation hit rate 0.86, p50 13,882 ms, p95 36,403 ms, rerank p50 186 ms, p95 267 ms. Rerank off: hit rate 0.86, p50 15,368 ms, p95 28,003 ms. Overall 10 of 14. Known misses: 2.3 omitted "94"; 3.2 had no citation hit and omitted 24.5, 21.8, and 11.02. Two further eval misses were not named. Smoke 9 of 13. Known smoke misses: K-Stream's 22° was answered with GridMaster's 21.8°C; the comparison said the baseline was absent; an action question returned "No results found." Tenant isolation 5 of 6; the failing case was not named.

**Body limit and rate limit are coarse.** The body limit trusts `Content-Length`. The rate limit is two minute buckets in Postgres, not a row per request. Both are enough to stop a trivial flood. A finer window would matter under sustained concurrent abuse.

**One web process.** Ingest is a CLI or a startup flag, not a separate worker. Qdrant and Postgres are external. The API does not autoscale retrieval.

## With more time

Replace the picker with a session, and keep using the same server-side scope. Add the verified-correction index. Generate thumbnails for every video and image, and play the transcript against a real media file when one exists. Move checkpoints to a store partitioned by user and thread once chat volume justifies a second database. The live table is in the README. The remaining misses are the ones named above: keep a product's figures on that product, and keep the rep's own submission in a comparison even when a brand filter is set.

# Scope

The brief is implemented as a searchable, cited, multi-tenant demo. These cuts keep that path small enough to run and review.

**No end-user login.** The picker impersonates a rep. `SECURITY.md` states that anyone who knows a user id can act as that user until a real session exists. Adding auth without changing the filter would not have changed the retrieval result.

**No second store for chat.** Checkpoints stay in Postgres. The DynamoDB checkpointer is a written tradeoff only.

**No correction memory.** A later version could keep a verified-correction collection and prefer the newest note for that user and product. It is not built. Conflicts are not a second index.

**Thumbnails for seven assets.** Only the stills called out for the UI are mapped. Other videos and images have no card image. There is no video playback.

**Rerank is one vendor call plus one fallback.** There is no in-process cross-encoder and no retry loop on Cohere 429.

**Live results on `1f8e3ba`.** Eval 13 of 14. Hit rate 1.00 with rerank on and off. Rerank on: p50 11,057 ms, p95 83,840 ms. Rerank off: p50 9,947 ms, p95 31,290 ms. p95 is inflated by case 4.0 (about 198 seconds with rerank on). Smoke 11 of 13. Tenant isolation 6 of 6. Remaining misses: eval 4.0 and smoke 13 answered Vax-Alpha with Amproxin figures instead of the cannot-find sentence; smoke 4 missed 22 and a K-Stream citation for "What temperature did I state for K-Stream?" Daphne's only submission is the GridMaster pitch. Miles stated 22° and is assigned K-Stream.

**Body limit and rate limit are coarse.** The body limit trusts `Content-Length`. The rate limit is two minute buckets in Postgres, not a row per request. Both are enough to stop a trivial flood. A finer window would matter under sustained concurrent abuse.

**One web process.** Ingest is a CLI or a startup flag, not a separate worker. Qdrant and Postgres are external. The API does not autoscale retrieval.

## With more time

Replace the picker with a session, and keep using the same server-side scope. Add the verified-correction index. Generate thumbnails for every video and image, and play the transcript against a real media file when one exists. Move checkpoints to a store partitioned by user and thread once chat volume justifies a second database. The live table is in the README. The remaining misses are the ones named above: keep a product's figures on that product, and keep the rep's own submission in a comparison even when a brand filter is set.

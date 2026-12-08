# Scope

The brief is implemented as a searchable, cited, multi-tenant demo. These cuts keep that path small enough to run and review.

**No end-user login.** The picker impersonates a rep. `SECURITY.md` states that anyone who knows a user id can act as that user until a real session exists. Adding auth without changing the filter would not have changed the retrieval result.

**No second store for chat.** Checkpoints stay in Postgres. The DynamoDB checkpointer is a written tradeoff only.

**No correction memory.** A later version could keep a verified-correction collection and prefer the newest note for that user and product. It is not built. Conflicts are not a second index.

**Thumbnails for seven assets.** Only the stills called out for the UI are mapped. Other videos and images have no card image. There is no video playback.

**Rerank is one vendor call plus one fallback.** There is no in-process cross-encoder and no retry loop on Cohere 429.

**Live results on `3c87080`.** Eval 13 of 14. Smoke 12 of 13. Hit rate 0.86 with rerank on and off. Rerank on: p50 12,157 ms, p95 28,588 ms. Rerank off: p50 10,947 ms, p95 22,779 ms. Stalls are gone and Vax-Alpha returns the cannot-find sentence. The remaining misses are eval 2.3 and smoke 3, Aaron's antibiotics pitch, which lost his submission and the figure 94. That filter is limited to a question that names a product, and an untagged submission still matches. A category such as antibiotics counts as coverage. K-Stream still excludes a different product's pitch.

**Body limit and rate limit are coarse.** The body limit trusts `Content-Length`. The rate limit is two minute buckets in Postgres, not a row per request. Both are enough to stop a trivial flood. A finer window would matter under sustained concurrent abuse.

**One web process.** Ingest is a CLI or a startup flag, not a separate worker. Qdrant and Postgres are external. The API does not autoscale retrieval.

## With more time

Replace the picker with a session, and keep using the same server-side scope. Add the verified-correction index. Generate thumbnails for every video and image, and play the transcript against a real media file when one exists. Move checkpoints to a store partitioned by user and thread once chat volume justifies a second database. The live table is in the README. The miss named above is the one this filter change addresses.

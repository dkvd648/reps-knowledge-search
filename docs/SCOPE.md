# Scope

The brief is implemented as a searchable, cited, multi-tenant demo. These cuts keep that path small enough to run and review.

**No end-user login.** The picker impersonates a rep. `SECURITY.md` states that anyone who knows a user id can act as that user until a real session exists. Adding auth without changing the filter would not have changed the retrieval result.

**No second store for chat.** Checkpoints stay in Postgres. The DynamoDB checkpointer is a written tradeoff only.

**No correction memory.** A later version could keep a verified-correction collection and prefer the newest note for that user and product. It is not built. Conflicts are not a second index.

**Thumbnails for seven assets.** Only the stills called out for the UI are mapped. Other videos and images have no card image. There is no video playback.

**Rerank is one vendor call plus one fallback.** There is no in-process cross-encoder and no retry loop on Cohere 429.

**Live results on `63afcad`.** Smoke 13 of 13. Eval 13 of 14. Hit rate 1.00 with rerank on and off. Rerank on: p50 12,682 ms, p95 43,333 ms. Rerank off: p50 10,687 ms, p95 21,142 ms. The one miss is eval 2.3 with rerank off, which sent nothing for over 180 seconds. A retry passed in 24 seconds. The 90 second deadline now wraps routing, retrieval, verification, and the stream, and the response emits an SSE error without waiting for a hung call to finish.

**Body limit and rate limit are coarse.** The body limit trusts `Content-Length`. The rate limit is two minute buckets in Postgres, not a row per request. Both are enough to stop a trivial flood. A finer window would matter under sustained concurrent abuse.

**One web process.** Ingest is a CLI or a startup flag, not a separate worker. Qdrant and Postgres are external. The API does not autoscale retrieval.

## With more time

Replace the picker with a session, and keep using the same server-side scope. Add the verified-correction index. Generate thumbnails for every video and image, and play the transcript against a real media file when one exists. Move checkpoints to a store partitioned by user and thread once chat volume justifies a second database. The live table is in the README. The miss named above is the request deadline this change closes.

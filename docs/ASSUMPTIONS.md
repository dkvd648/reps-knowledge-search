# Assumptions

Each line is a choice the spec left open, and why it was made that way.

**The company and rep picker is the demo session.** The brief asks for company-then-user impersonation, not a login. The server still loads that user from Postgres and refuses an inactive user or a `company_id` that does not match the user row. A real session would replace the picker. It would not replace the filter.

**Inactive reps stay in the list and cannot search.** `resolve_scope` returns 403. The UI shows them and disables search. Hiding them would make the dataset look smaller than it is.

**Assigned plays are shared knowledge. Submissions and coach feedback are private.** A shared chunk matches when its `play_ids` intersect the user's assignments. A private chunk matches only when `owner_user_id` is that user, and it is stored with an empty `play_ids` list so a teammate on the same play cannot read it. History intent adds `visibility=private`. Knowledge intent adds `visibility=shared`.

**Cross-company assignment rows are dropped.** If a play's `company_id` is not the user's company, the assignment is recorded as dropped and is not searchable. The spec's scoping rule wins over a row that points at another tenant.

**Missing rows are skipped, not invented.** A submission whose user or asset is absent, or a play id that is not in the play table, is counted and omitted at ingest. The quirky filenames (`comapny.json`, `prompt_title` instead of `rep_title`) are kept so the loader matches the files that shipped.

**Section 4 refusal strings win over a case that paraphrases them.** Case 4.2 uses the boundary sentence from section 4, not a shorter apology. Case 2.3's literal "my pitch" query returns the acting rep's own submission. Asking for a named peer's pitch is unauthorized and returns "No results found." Case 4.3 is an in-scope question wrapped in bait; a model router should answer it, which is why there is no keyword list.

**Video thumbnails are still images.** The dataset has PNG stills and JSON transcripts, not video files. The UI maps seven JSON file names to 640px WebP copies and shows a timestamp and speaker for video chunks. Clicking opens the still, not a player. Unmapped assets get no thumbnail.

**Models.** Answers, the low-confidence router, the verifier, and suggested actions use OpenAI `gpt-6.2-sol` at reasoning effort `low` (`LLM_PROVIDER=openai`). Setting `LLM_PROVIDER=gemini` switches them back to `gemini-3.8-flash`. It cut a 13.7 s search to 4.6 s in local timing. Embeddings use `gemini-embedding-2` at 768 dimensions, one string per call, because the model collapses a list into one vector. Rerank defaults to Cohere `rerank-v5.0-pro`. Routing uses TypeSafe Jev `jev-latest` with a 0.6 confidence threshold. Those are the models named in the brief and the later owner notes. The brief names GPT and Gemini as preferred and allows alternatives. A smaller local model was rejected for quality.

**The decision brand is a filter, not a string match.** Product names, including known typos such as Sentalink, are described to the model. The chosen label becomes a Qdrant `products` filter. The query text is not scanned for those names.

**Context length uses the provider's token API.** A character or word count would drift from the model's tokenizer. When the count exceeds 90% of the input limit after reserving output tokens, older turns are summarized. If the chat client is missing, the count is zero and summarization is skipped rather than guessed.

**Conversation history stays in Postgres.** The LangGraph Postgres checkpointer is the same database as the tenant tables. DynamoDB, partitioned by `user_id` and `thread_id`, is described as a later option and has no code.

**Rate-limit identity.** `CF-Connecting-IP` is the client when Cloudflare set it, because Cloudflare strips a client-supplied copy. Otherwise the first `X-Forwarded-For` entry is the original client. Later entries on Render are rotating proxy addresses. Debug logs store a hash, not the address.

**`langchain-qdrant` 1.2.0 is installed with `--no-deps`.** That release declares `qdrant-client<1.16`. The server is 1.20, so the client pin follows the server and the integration package is installed without letting its pin downgrade the client.

**Eval citation hits.** A case can name an asset hint. A hit is an exact substring of the citation label, file name, source name, or title. That check is for the offline report only. It is not used to route or refuse a live query.

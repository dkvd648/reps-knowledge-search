# reps-knowledge-search
Multi-tenant Knowledge-to-Action generative search engine (Reps take-home)

## Scaling

Conversation and message history lives in Supabase Postgres through the LangGraph Postgres checkpointer (`AsyncPostgresSaver`). Each thread is keyed by `user_id` plus `thread_id`, and the checkpointer stores the message list, the running summary, and the graph checkpoint in that database.

That is the right store at this size. The same Postgres already holds companies, users, plays, assignments, and submissions, so tenant data and chat history share one backup, one connection story, and Postgres row-level security. A second database would split those guarantees for no benefit while the corpus and the number of threads are still modest.

At large scale, chat history could move to DynamoDB behind a custom LangGraph checkpointer. Partition by `user_id` + `thread_id`, and sort by timestamp, so a resume reads one partition in order and writes stay cheap as threads grow. The tradeoff is operational, not semantic: DynamoDB scales the append-only transcript without making Postgres the chat hot path, but it gives up the single store, cross-table transactions with tenant rows, and RLS. Relational scope data would stay in Supabase. Only the checkpointer adapter would change; the graph state and the `user_id` + `thread_id` key would not.

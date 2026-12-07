import { FormEvent, useEffect, useMemo, useState } from "react";
import {
  API_URL,
  Citation,
  Company,
  Recommendation,
  TraceStep,
  User,
  getCompanies,
  getUsers,
  sendFeedback,
  sourceHref,
  streamSearch,
} from "./api";

function threadKey(userId: string) {
  return `reps-thread:${userId}`;
}

export function App() {
  const [companies, setCompanies] = useState<Company[]>([]);
  const [companyId, setCompanyId] = useState("");
  const [users, setUsers] = useState<User[]>([]);
  const [userId, setUserId] = useState("");
  const [query, setQuery] = useState("");
  const [answer, setAnswer] = useState("");
  const [citations, setCitations] = useState<Citation[]>([]);
  const [recommendations, setRecommendations] = useState<Recommendation[]>([]);
  const [trace, setTrace] = useState<TraceStep[]>([]);
  const [route, setRoute] = useState<string | null>(null);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [traceId, setTraceId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [vote, setVote] = useState<"up" | "down" | "">("");
  const [correction, setCorrection] = useState("");

  useEffect(() => {
    getCompanies().then(setCompanies).catch((reason: Error) => setError(reason.message));
  }, []);

  useEffect(() => {
    if (!companyId) {
      setUsers([]);
      setUserId("");
      return;
    }
    getUsers(companyId).then(setUsers).catch((reason: Error) => setError(reason.message));
    setUserId("");
  }, [companyId]);

  useEffect(() => {
    if (!userId) return;
    setThreadId(sessionStorage.getItem(threadKey(userId)));
  }, [userId]);

  const user = useMemo(() => users.find((item) => item.id === userId), [users, userId]);

  async function onSearch(event: FormEvent) {
    event.preventDefault();
    if (!userId || !query.trim()) return;
    setBusy(true);
    setError("");
    setAnswer("");
    setCitations([]);
    setRecommendations([]);
    setTrace([]);
    setRoute(null);
    setVote("");
    const controller = new AbortController();
    try {
      await streamSearch(userId, query.trim(), threadId, {
        onMeta: (nextThread) => {
          setThreadId(nextThread);
          sessionStorage.setItem(threadKey(userId), nextThread);
        },
        onToken: (text) => setAnswer((current) => current + text),
        onReplace: (text) => setAnswer(text),
        onCitations: setCitations,
        onRecommendations: setRecommendations,
        onTrace: (step) => {
          setTrace((current) => [...current, step]);
          const detail = step.detail || {};
          if (typeof detail.trace_id === "string") setTraceId(detail.trace_id);
        },
        onDone: (nextRoute, id) => {
          setRoute(nextRoute);
          if (id) setTraceId(id);
        },
        onError: (message) => setError(message),
      }, controller.signal);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Search failed");
    } finally {
      setBusy(false);
    }
  }

  function newThread() {
    if (!userId) return;
    sessionStorage.removeItem(threadKey(userId));
    setThreadId(null);
    setAnswer("");
    setTrace([]);
    setCitations([]);
    setRecommendations([]);
  }

  async function voteFor(next: "up" | "down") {
    if (!userId || !traceId) return;
    setVote(next);
    await sendFeedback(userId, traceId, next, correction);
  }

  return (
    <main className="app">
      <header className="top">
        <div>
          <p className="kicker">Knowledge to action</p>
          <h1 className="mark">Reps</h1>
          <p className="lede">Search only the plays assigned to the rep you are standing in for, plus their own practice history.</p>
        </div>
        <button className="ghost" type="button" onClick={newThread} disabled={!userId}>New thread</button>
      </header>
      <div className="layout">
        <aside className="panel">
          <h2>Company</h2>
          <div className="choices">
            {companies.map((company) => (
              <button
                key={company.id}
                className={company.id === companyId ? "choice active" : "choice"}
                type="button"
                onClick={() => setCompanyId(company.id)}
              >
                {company.name}
                <small>{company.user_count} people</small>
              </button>
            ))}
          </div>
          <h2 style={{ marginTop: 18 }}>Rep</h2>
          <div className="choices">
            {users.map((person) => (
              <button
                key={person.id}
                className={person.id === userId ? "choice active" : "choice"}
                type="button"
                onClick={() => setUserId(person.id)}
              >
                {person.display_name}
                <small>{person.segment} · {person.plays.length} plays{person.is_active ? "" : " · inactive"}</small>
              </button>
            ))}
          </div>
          {user && (
            <ul className="plays">
              {user.plays.map((play) => <li key={play.id}>{play.title}</li>)}
              {user.plays.length === 0 && <li>No assigned plays</li>}
            </ul>
          )}
        </aside>
        <section>
          <form className="search" onSubmit={onSearch}>
            <input
              aria-label="Search assigned materials"
              value={query}
              placeholder={user ? `Ask as ${user.display_name}` : "Choose a rep first"}
              onChange={(event) => setQuery(event.target.value)}
            />
            <button type="submit" disabled={!userId || !query.trim() || busy || user?.is_active === false}>
              {busy ? "Searching" : "Search"}
            </button>
          </form>
          {error && <p className="error">{error}</p>}
          <article className="answer panel">
            <p>
              {answer || (busy ? "Reading assigned materials" : "Answers stay inside this rep’s assignments.")}
              {busy && <span className="caret" />}
            </p>
            {route && <div className="route">Route · {route}{threadId ? ` · thread ${threadId.slice(0, 8)}` : ""}</div>}
            <div className="cards">
              {citations.map((citation) => {
                const href = sourceHref(citation.source_url);
                return (
                  <article className="card" key={`${citation.n}-${citation.citation_label}`}>
                    <h3>{citation.asset_title || citation.source_name || "Source"}</h3>
                    <p>{citation.citation_label}</p>
                    <p>
                      {citation.page ? `Page ${citation.page}` : ""}
                      {citation.section_title ? ` · ${citation.section_title}` : ""}
                      {citation.timestamp_label ? ` · ${citation.timestamp_label}` : ""}
                    </p>
                    {href && <a href={href} target="_blank" rel="noreferrer">Open source</a>}
                  </article>
                );
              })}
            </div>
            {recommendations.length > 0 && (
              <>
                <h2>Next</h2>
                <div className="cards">
                  {recommendations.map((item) => (
                    <article className="card" key={item.rep_id}>
                      <h3>{item.prompt_title}</h3>
                      <p>{item.play_title} · {item.prompt_type}</p>
                    </article>
                  ))}
                </div>
              </>
            )}
            <details className="trace">
              <summary>Thought trace · {trace.length} steps</summary>
              {trace.map((step, index) => (
                <div className="step" key={`${step.step}-${index}`}>
                  <strong>{step.title}</strong>
                  {typeof step.latency_ms === "number" && <span> · {step.latency_ms.toFixed(1)} ms</span>}
                  <pre>{JSON.stringify(step.detail || {}, null, 2)}</pre>
                </div>
              ))}
            </details>
            {route && (
              <div className="feedback">
                <button className={vote === "up" ? "thumb on" : "thumb"} type="button" onClick={() => voteFor("up")}>Useful</button>
                <button className={vote === "down" ? "thumb on" : "thumb"} type="button" onClick={() => voteFor("down")}>Off</button>
                <input className="note" value={correction} placeholder="Optional correction" onChange={(event) => setCorrection(event.target.value)} />
              </div>
            )}
          </article>
          <p className="meta">API {API_URL}</p>
        </section>
      </div>
    </main>
  );
}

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
import { firstRepWithPlays, sortReps, suggestedQuestions } from "./suggestions";

function threadKey(userId: string) {
  return `reps-thread:${userId}`;
}

function matchesRep(person: User, filter: string) {
  const needle = filter.trim().toLowerCase();
  if (!needle) return true;
  const name = person.display_name.toLowerCase();
  const role = person.role.toLowerCase();
  return name.includes(needle) || role.includes(needle);
}

export function App() {
  const [companies, setCompanies] = useState<Company[]>([]);
  const [companyId, setCompanyId] = useState("");
  const [users, setUsers] = useState<User[]>([]);
  const [userId, setUserId] = useState("");
  const [repFilter, setRepFilter] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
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
    getCompanies()
      .then((list) => {
        setCompanies(list);
        setCompanyId((current) => current || (list[0] ? list[0].id : ""));
      })
      .catch((reason: Error) => setError(reason.message));
  }, []);

  useEffect(() => {
    if (!companyId) {
      setUsers([]);
      setUserId("");
      return;
    }
    let cancelled = false;
    setRepFilter("");
    getUsers(companyId)
      .then((rows) => {
        if (cancelled) return;
        const list = sortReps(rows);
        setUsers(list);
        const first = firstRepWithPlays(list);
        setAnswer("");
        setCitations([]);
        setRecommendations([]);
        setTrace([]);
        setRoute(null);
        setVote("");
        setTraceId(null);
        setQuery("");
        setUserId(first ? first.id : "");
      })
      .catch((reason: Error) => {
        if (!cancelled) setError(reason.message);
      });
    return () => {
      cancelled = true;
    };
  }, [companyId]);

  useEffect(() => {
    if (!userId) return;
    setThreadId(sessionStorage.getItem(threadKey(userId)));
  }, [userId]);

  const user = useMemo(() => users.find((item) => item.id === userId), [users, userId]);
  const visibleReps = useMemo(
    () => users.filter((person) => matchesRep(person, repFilter)),
    [users, repFilter],
  );
  const questions = useMemo(
    () => (user ? suggestedQuestions(user.plays) : []),
    [user],
  );

  async function runSearch(text: string) {
    const trimmed = text.trim();
    if (!userId || !trimmed || busy || user?.is_active === false) return;
    setQuery(trimmed);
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

  function onSearch(event: FormEvent) {
    event.preventDefault();
    void runSearch(query);
  }

  function ask(text: string) {
    void runSearch(text);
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

  function chooseRep(id: string) {
    if (id !== userId) {
      setAnswer("");
      setCitations([]);
      setRecommendations([]);
      setTrace([]);
      setRoute(null);
      setVote("");
      setTraceId(null);
      setQuery("");
    }
    setUserId(id);
    setSidebarOpen(false);
  }

  async function voteFor(next: "up" | "down") {
    if (!userId || !traceId) return;
    setVote(next);
    await sendFeedback(userId, traceId, next, correction);
  }

  return (
    <div className="app-shell">
      <aside className={sidebarOpen ? "sidebar is-open" : "sidebar"}>
        <div className="brand">
          <div className="brand-mark">
            <p className="eyebrow">Knowledge</p>
            <strong>Reps</strong>
          </div>
        </div>
        <div className="sidebar-block">
          <label htmlFor="company">Company</label>
          <select
            id="company"
            value={companyId}
            onChange={(event) => setCompanyId(event.target.value)}
          >
            <option value="">Select a company</option>
            {companies.map((company) => (
              <option key={company.id} value={company.id}>
                {company.name} ({company.user_count})
              </option>
            ))}
          </select>
        </div>
        <div className="sidebar-block">
          <label htmlFor="rep-filter">Reps</label>
          <input
            id="rep-filter"
            className="text-input"
            value={repFilter}
            placeholder="Find a rep"
            onChange={(event) => setRepFilter(event.target.value)}
            disabled={!companyId}
          />
        </div>
        <div className="rep-scroll">
          {visibleReps.map((person) => (
            <button
              key={person.id}
              type="button"
              className={
                person.id === userId
                  ? person.is_active
                    ? "rep-row active"
                    : "rep-row active inactive"
                  : person.is_active
                    ? "rep-row"
                    : "rep-row inactive"
              }
              onClick={() => chooseRep(person.id)}
            >
              <strong>{person.display_name}</strong>
              <span>
                {person.role}
                {person.segment ? ` · ${person.segment}` : ""}
                {person.is_active ? "" : " · inactive"}
                {person.plays.length > 0
                  ? person.plays.length === 1
                    ? " · 1 play"
                    : ` · ${person.plays.length} plays`
                  : " · no plays"}
              </span>
            </button>
          ))}
          {companyId && visibleReps.length === 0 && <p className="empty">No reps match that name or role.</p>}
          {user && (
            <ul className="plays">
              {user.plays.map((play) => (
                <li key={play.id}>{play.title}</li>
              ))}
              {user.plays.length === 0 && <li>No assigned plays</li>}
            </ul>
          )}
        </div>
      </aside>
      <section className="workspace">
        <form className="search-bar" onSubmit={onSearch}>
          <button
            className="btn btn-secondary menu-toggle"
            type="button"
            onClick={() => setSidebarOpen((open) => !open)}
          >
            {sidebarOpen ? "Close" : "Reps"}
          </button>
          <input
            aria-label="Search assigned materials"
            value={query}
            placeholder={user ? `Ask as ${user.display_name}` : "Choose a rep first"}
            onChange={(event) => setQuery(event.target.value)}
          />
          <button
            className="btn btn-primary"
            type="submit"
            disabled={!userId || !query.trim() || busy || user?.is_active === false}
          >
            {busy ? "Searching" : "Search"}
          </button>
          <button className="btn btn-secondary" type="button" onClick={newThread} disabled={!userId}>
            New thread
          </button>
        </form>
        <div className="work">
          <ol className="howto">
            <li><span>1</span> Pick a company.</li>
            <li><span>2</span> Pick the rep you are standing in for.</li>
            <li><span>3</span> Ask about that rep’s assigned plays. Answers only come from those assignments.</li>
          </ol>
          {user && questions.length > 0 && (
            <div className="chips" role="group" aria-label="Suggested questions">
              {questions.map((text) => (
                <button
                  key={text}
                  className="chip"
                  type="button"
                  disabled={busy || user.is_active === false}
                  onClick={() => ask(text)}
                >
                  {text}
                </button>
              ))}
            </div>
          )}
          {user && questions.length === 0 && (
            <p className="play-note">This rep has no assigned plays. Pick a rep who has plays.</p>
          )}
          {error && <p className="error">{error}</p>}
          {(answer || busy || route) && (
          <p className="answer">
            {answer || (busy ? "Reading assigned materials" : "")}
            {busy && <span className="caret" />}
          </p>
          )}
          {route && (
            <p className="route">
              Route · {route}
              {threadId ? ` · thread ${threadId.slice(0, 8)}` : ""}
            </p>
          )}
          {citations.length > 0 && <p className="section-label">Citations</p>}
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
                  {href && (
                    <a href={href} target="_blank" rel="noreferrer">
                      Open source
                    </a>
                  )}
                </article>
              );
            })}
          </div>
          {recommendations.length > 0 && <p className="section-label">Suggested actions</p>}
          {recommendations.length > 0 && (
            <div className="cards">
              {recommendations.map((item) => (
                <article className="card" key={item.rep_id}>
                  <h3>{item.prompt_title}</h3>
                  <p>
                    {item.play_title} · {item.prompt_type}
                  </p>
                </article>
              ))}
            </div>
          )}
          {(trace.length > 0 || route) && (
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
          )}
          {route && (
            <div className="feedback">
              <button className={vote === "up" ? "thumb on" : "thumb"} type="button" onClick={() => voteFor("up")}>
                Useful
              </button>
              <button className={vote === "down" ? "thumb on" : "thumb"} type="button" onClick={() => voteFor("down")}>
                Off
              </button>
              <input
                className="note"
                value={correction}
                placeholder="Optional correction"
                onChange={(event) => setCorrection(event.target.value)}
              />
            </div>
          )}
          <p className="route">API {API_URL}</p>
        </div>
      </section>
    </div>
  );
}

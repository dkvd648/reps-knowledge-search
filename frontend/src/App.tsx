import { FormEvent, useEffect, useMemo, useState } from "react";
import {
  API_URL,
  Citation,
  Company,
  Desk,
  DeskPlay,
  Recommendation,
  TraceStep,
  User,
  getCompanies,
  getDesk,
  getUsers,
  sendFeedback,
  sourceHref,
  streamSearch,
} from "./api";
import { preparedQuery } from "./searchQuery";
import { firstRepWithPlays, playQuestions, sortReps } from "./suggestions";
import { AnswerBody } from "./AnswerBody";
import { Preview, PreviewDialog, VisualCard } from "./VisualCard";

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

function playsFor(user: User | undefined, desk: Desk | null): DeskPlay[] {
  if (desk) return desk.plays;
  if (!user) return [];
  return user.plays.map((play) => ({ id: play.id, title: play.title, status: play.status, assets: [] }));
}

function whenLabel(value: string | null) {
  if (!value) return "";
  return value.length >= 10 ? value.slice(0, 10) : value;
}

export function App() {
  const [companies, setCompanies] = useState<Company[]>([]);
  const [companyId, setCompanyId] = useState("");
  const [users, setUsers] = useState<User[]>([]);
  const [usersCompanyId, setUsersCompanyId] = useState("");
  const [userId, setUserId] = useState("");
  const [desk, setDesk] = useState<Desk | null>(null);
  const [repFilter, setRepFilter] = useState("");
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
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [libraryOpen, setLibraryOpen] = useState(true);
  const [historyOpen, setHistoryOpen] = useState(true);
  const [preview, setPreview] = useState<Preview | null>(null);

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
      setUsersCompanyId("");
      setUserId("");
      return;
    }
    let cancelled = false;
    setRepFilter("");
    setUsersCompanyId("");
    setUserId("");
    setDesk(null);
    getUsers(companyId)
      .then((rows) => {
        if (cancelled) return;
        const list = sortReps(rows);
        setUsers(list);
        setUsersCompanyId(companyId);
        const first = firstRepWithPlays(list);
        setAnswer("");
        setCitations([]);
        setRecommendations([]);
        setTrace([]);
        setRoute(null);
        setVote("");
        setTraceId(null);
        setQuery("");
        setLibraryOpen(true);
        setHistoryOpen(true);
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

  useEffect(() => {
    if (!companyId || !userId || usersCompanyId !== companyId) {
      setDesk(null);
      return;
    }
    if (!users.some((person) => person.id === userId)) {
      setDesk(null);
      return;
    }
    let cancelled = false;
    getDesk(companyId, userId)
      .then((next) => {
        if (!cancelled) setDesk(next);
      })
      .catch(() => {
        if (!cancelled) setDesk(null);
      });
    return () => {
      cancelled = true;
    };
  }, [companyId, userId, users, usersCompanyId]);

  const user = useMemo(() => users.find((item) => item.id === userId), [users, userId]);
  const visibleReps = useMemo(
    () => users.filter((person) => matchesRep(person, repFilter)),
    [users, repFilter],
  );
  const plays = useMemo(() => playsFor(user, desk), [user, desk]);
  const answering = Boolean(answer || busy || route);

  async function runSearch(text: string) {
    const trimmed = preparedQuery(text);
    if (!userId || !trimmed || busy || user?.is_active === false) return;
    setQuery(trimmed);
    setBusy(true);
    setLibraryOpen(false);
    setHistoryOpen(false);
    setError("");
    setAnswer("");
    setCitations([]);
    setRecommendations([]);
    setTrace([]);
    setRoute(null);
    setVote("");
    const controller = new AbortController();
    try {
      await streamSearch(userId, companyId, trimmed, threadId, {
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

  function clearResult() {
    setAnswer("");
    setCitations([]);
    setRecommendations([]);
    setTrace([]);
    setRoute(null);
    setVote("");
    setTraceId(null);
    setQuery("");
    setLibraryOpen(true);
    setHistoryOpen(true);
  }

  function newThread() {
    if (!userId) return;
    sessionStorage.removeItem(threadKey(userId));
    setThreadId(null);
    clearResult();
  }

  function chooseRep(id: string) {
    if (id !== userId) clearResult();
    setUserId(id);
    setSidebarOpen(false);
  }

  async function voteFor(next: "up" | "down") {
    if (!userId || !traceId) return;
    setVote(next);
    await sendFeedback(userId, companyId, traceId, next, correction);
  }

  const playCount = desk ? desk.play_count : user ? user.plays.length : 0;
  const submissionCount = desk ? desk.submission_count : null;

  return (
    <div className="app-shell">
      {sidebarOpen && (
        <button className="scrim" type="button" aria-label="Close reps" onClick={() => setSidebarOpen(false)} />
      )}
      <aside className={sidebarOpen ? "sidebar is-open" : "sidebar"}>
        <div className="brand">
          <div className="brand-mark">
            <p className="eyebrow">Knowledge</p>
            <strong>Reps</strong>
          </div>
        </div>
        <div className="sidebar-block">
          <label htmlFor="company">Company</label>
          <select id="company" value={companyId} onChange={(event) => setCompanyId(event.target.value)}>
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
          <div className="search-actions">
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
          </div>
        </form>
        <div className="work">
          <ol className="howto">
            <li><span>1</span> Pick a company.</li>
            <li><span>2</span> Pick the rep you are standing in for.</li>
            <li><span>3</span> Ask about that rep’s assigned plays. Answers only come from those assignments.</li>
          </ol>
          {user && (
            <header className="rep-card">
              <div>
                <p className="eyebrow">Standing in for</p>
                <h2>{desk?.display_name || user.display_name}</h2>
                <p className="rep-meta">
                  {desk?.role || user.role}
                  {(desk?.segment || user.segment) ? ` · ${desk?.segment || user.segment}` : ""}
                </p>
              </div>
              <p className="rep-stats">
                <span>{playCount === 1 ? "1 play" : `${playCount} plays`}</span>
                <span>
                  {submissionCount === null
                    ? "Submissions"
                    : submissionCount === 1
                      ? "1 submission"
                      : `${submissionCount} submissions`}
                </span>
              </p>
            </header>
          )}
          {error && <p className="error">{error}</p>}
          {answering && (
            <div className="results">
              <div className="answer-col">
                <AnswerBody
                  text={answer || (busy ? "Reading assigned materials" : "")}
                  onCite={(n) => document.getElementById(`cite-${n}`)?.scrollIntoView({ block: "nearest" })}
                />
                {busy && <span className="caret" />}
                {route && (
                  <p className="route">
                    Route · {route}
                    {threadId ? ` · thread ${threadId.slice(0, 8)}` : ""}
                  </p>
                )}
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
              </div>
              <aside className="cite-col" aria-label="Citations">
                <p className="section-label">Citations</p>
                {citations.length === 0 && <p className="play-note">Citations show up here as the answer is read.</p>}
                {citations.map((citation) => {
                  const href = sourceHref(citation.source_url);
                  return (
                    <article className="cite-card" id={`cite-${citation.n}`} key={`${citation.n}-${citation.citation_label}`}>
                      <VisualCard
                        fileName={citation.file_name}
                        thumbnailUrl={citation.thumbnail_url}
                        assetType={citation.asset_type}
                        title={citation.asset_title || citation.source_name || "Source"}
                        page={citation.page}
                        timestamp={citation.timestamp_label}
                        speaker={citation.speaker}
                        onOpen={setPreview}
                      />
                      <h3>{citation.asset_title || citation.source_name || "Source"}</h3>
                      {citation.section_title && citation.asset_type !== "pdf" && !citation.page && (
                        <p>{citation.section_title}</p>
                      )}
                      {citation.snippet && <p>{citation.snippet}</p>}
                      {href && (
                        <a href={href} target="_blank" rel="noreferrer">
                          Open source
                        </a>
                      )}
                    </article>
                  );
                })}
              </aside>
            </div>
          )}
          <details className="fold" open={libraryOpen} onToggle={(event) => setLibraryOpen(event.currentTarget.open)}>
            <summary>{answering ? "Assigned plays" : "Assigned plays"}</summary>
            {user && plays.length === 0 && <p className="play-note">This rep has no assigned plays. Pick a rep who has plays.</p>}
            <div className="play-grid">
              {plays.map((play) => (
                <article className="play-card" key={play.id}>
                  <h3>{play.title}</h3>
                  {play.assets.length > 0 && (
                    <ul className="asset-list">
                      {play.assets.map((asset) => (
                        <li key={asset.id}>
                          <VisualCard
                            fileName={asset.file_name}
                            thumbnailUrl={asset.thumbnail_url}
                            assetType={asset.asset_type}
                            title={asset.title}
                            onOpen={setPreview}
                          />
                          <span>{asset.title}</span>
                          <em>{asset.asset_type}</em>
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="ask-row">
                    {playQuestions(play.title).map((text) => (
                      <button
                        key={text}
                        className="chip"
                        type="button"
                        disabled={busy || user?.is_active === false}
                        onClick={() => void runSearch(text)}
                      >
                        {text}
                      </button>
                    ))}
                  </div>
                </article>
              ))}
            </div>
          </details>
          <details className="fold" open={historyOpen} onToggle={(event) => setHistoryOpen(event.currentTarget.open)}>
            <summary>Practice history</summary>
            <div className="history">
              {(desk?.submissions.length ?? 0) === 0 && <p className="play-note">No submissions for this rep yet.</p>}
              {desk?.submissions.map((item) => (
                <article className="history-item" key={item.id}>
                  <h3>{item.title}</h3>
                  <p>
                    {whenLabel(item.submitted_at)}
                    {item.score !== null ? ` · score ${item.score}` : ""}
                    {item.submission_type ? ` · ${item.submission_type}` : ""}
                  </p>
                  {item.feedback && <p>{item.feedback}</p>}
                </article>
              ))}
            </div>
          </details>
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
      {preview && <PreviewDialog preview={preview} onClose={() => setPreview(null)} />}
    </div>
  );
}

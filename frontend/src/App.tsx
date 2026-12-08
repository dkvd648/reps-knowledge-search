import { FormEvent, useEffect, useMemo, useState } from "react";
import {
  API_URL,
  ApiError,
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
import {
  ArrowIcon,
  BrandMark,
  CheckIcon,
  ChevronIcon,
  CloseIcon,
  LinkIcon,
  MenuIcon,
  PlusIcon,
  SearchIcon,
  ShieldIcon,
  SparkIcon,
  ThumbIcon,
  UsersIcon,
} from "./Icons";

type RouteTone = "ok" | "warn" | "bad";

// Exact route names from the API map to a label and tone. Plain lookup, no matching.
const ROUTE_INFO: Record<string, { label: string; tone: RouteTone; note: string }> = {
  grounded: { label: "Grounded in assigned materials", tone: "ok", note: "" },
  general_professional: {
    label: "General professional answer",
    tone: "warn",
    note: "Nothing in this rep's assigned materials covers this, so this is a general answer without citations.",
  },
  proprietary: {
    label: "Not in assigned materials",
    tone: "warn",
    note: "The assigned materials do not cover this question, so nothing was made up.",
  },
  unauthorized: {
    label: "Outside this rep's access",
    tone: "bad",
    note: "This looks like it belongs to materials this rep is not assigned. Search is scoped per rep and company.",
  },
  boundary: {
    label: "Outside the scope of this tool",
    tone: "warn",
    note: "This question is outside what this assistant is built to answer.",
  },
  error: { label: "Search failed", tone: "bad", note: "" },
};

function routeInfo(route: string) {
  return ROUTE_INFO[route] ?? { label: route, tone: "warn" as RouteTone, note: "" };
}

function initials(name: string) {
  const parts = name.trim().split(" ").filter(Boolean);
  if (parts.length === 0) return "?";
  const first = parts[0][0];
  const last = parts.length > 1 ? parts[parts.length - 1][0] : "";
  return (first + last).toUpperCase();
}

function countLabel(count: number, one: string, many: string) {
  return count === 1 ? `1 ${one}` : `${count} ${many}`;
}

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
  const [asked, setAsked] = useState("");
  const [activeCite, setActiveCite] = useState(0);
  const [answer, setAnswer] = useState("");
  const [citations, setCitations] = useState<Citation[]>([]);
  const [recommendations, setRecommendations] = useState<Recommendation[]>([]);
  const [trace, setTrace] = useState<TraceStep[]>([]);
  const [route, setRoute] = useState<string | null>(null);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [traceId, setTraceId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [retryAfter, setRetryAfter] = useState<number | null>(null);
  const [rateLimited, setRateLimited] = useState(false);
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
        setAsked("");
        setActiveCite(0);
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
    setAsked(trimmed);
    setActiveCite(0);
    setBusy(true);
    setLibraryOpen(false);
    setHistoryOpen(false);
    setError("");
    setRateLimited(false);
    setRetryAfter(null);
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
      if (reason instanceof ApiError && reason.status === 429) {
        setRateLimited(true);
        setRetryAfter(reason.retryAfter);
      }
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
    setAsked("");
    setActiveCite(0);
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
  const company = companies.find((item) => item.id === companyId);
  const lastStep = trace.length > 0 ? trace[trace.length - 1].title : "";
  const info = route ? routeInfo(route) : null;
  const step = !companyId ? 1 : !userId ? 2 : 3;
  const canAsk = Boolean(userId) && user?.is_active !== false;
  const notice = errorNotice(error, rateLimited, retryAfter);

  function jumpTo(n: number) {
    setActiveCite(n);
    document.getElementById(`cite-${n}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  return (
    <div className="shell">
      <header className="topbar">
        <button className="icon-btn menu-toggle" type="button" onClick={() => setSidebarOpen((open) => !open)}>
          {sidebarOpen ? <CloseIcon /> : <MenuIcon />}
          <span className="sr-only">{sidebarOpen ? "Close reps" : "Choose company and rep"}</span>
        </button>
        <div className="brand">
          <BrandMark />
          <div>
            <strong>Reps</strong>
            <span>Knowledge to action</span>
          </div>
        </div>
        <ol className="steps" aria-label="Progress">
          <li className={step > 1 ? "done" : "now"}>
            <i>{step > 1 ? <CheckIcon /> : "1"}</i>
            <span>{company ? company.name : "Company"}</span>
          </li>
          <li className={step > 2 ? "done" : step === 2 ? "now" : ""}>
            <i>{step > 2 ? <CheckIcon /> : "2"}</i>
            <span>{user ? user.display_name : "Rep"}</span>
          </li>
          <li className={step === 3 ? "now" : ""}>
            <i>3</i>
            <span>Ask</span>
          </li>
        </ol>
      </header>

      {sidebarOpen && (
        <button className="scrim" type="button" aria-label="Close reps" onClick={() => setSidebarOpen(false)} />
      )}

      <aside className={sidebarOpen ? "rail is-open" : "rail"}>
        <section className="rail-section" aria-labelledby="company-h">
          <h2 id="company-h">
            <b>1</b> Company
          </h2>
          <div className="company-list" role="radiogroup" aria-label="Company">
            {companies.map((item) => (
              <button
                key={item.id}
                type="button"
                role="radio"
                aria-checked={item.id === companyId}
                className={item.id === companyId ? "company on" : "company"}
                onClick={() => setCompanyId(item.id)}
              >
                <span className="company-name">{item.name}</span>
                <span className="company-count">{item.user_count}</span>
              </button>
            ))}
            {companies.length === 0 && !error && <div className="skeleton-rows" aria-label="Loading companies"><i /><i /><i /></div>}
          </div>
          {company && <p className="company-desc">{company.description}</p>}
        </section>

        <section className="rail-section rail-reps" aria-labelledby="rep-h">
          <h2 id="rep-h">
            <b>2</b> Rep
            {users.length > 0 && <small>{visibleReps.length === users.length ? users.length : `${visibleReps.length} of ${users.length}`}</small>}
          </h2>
          <label className="finder">
            <SearchIcon />
            <span className="sr-only">Find a rep</span>
            <input
              id="rep-filter"
              value={repFilter}
              placeholder="Find a rep by name or role"
              onChange={(event) => setRepFilter(event.target.value)}
              disabled={!companyId}
            />
          </label>
          <div className="rep-scroll">
            {companyId && users.length === 0 && !error && (
              <div className="skeleton-rows" aria-label="Loading reps"><i /><i /><i /><i /><i /></div>
            )}
            {visibleReps.map((person) => {
              const classes = ["rep-row"];
              if (person.id === userId) classes.push("active");
              if (!person.is_active) classes.push("inactive");
              return (
                <button
                  key={person.id}
                  type="button"
                  className={classes.join(" ")}
                  aria-pressed={person.id === userId}
                  onClick={() => chooseRep(person.id)}
                >
                  <span className="avatar">{initials(person.display_name)}</span>
                  <span className="rep-text">
                    <strong>{person.display_name}</strong>
                    <span>
                      {person.role}
                      {person.segment ? ` · ${person.segment}` : ""}
                      {person.is_active ? "" : " · inactive"}
                    </span>
                  </span>
                  <span className={person.plays.length > 0 ? "play-badge" : "play-badge none"}>
                    {person.plays.length > 0 ? countLabel(person.plays.length, "play", "plays") : "no plays"}
                  </span>
                </button>
              );
            })}
            {companyId && users.length > 0 && visibleReps.length === 0 && (
              <p className="empty">No reps match that name or role.</p>
            )}
            {!companyId && <p className="empty">Pick a company to see its reps.</p>}
          </div>
        </section>
      </aside>

      <main className="stage">
        <div className="stage-inner">
          <section className="composer" aria-labelledby="ask-h">
            <div className="composer-head">
              <div className="who">
                {user ? (
                  <>
                    <span className="avatar lg">{initials(desk?.display_name || user.display_name)}</span>
                    <div>
                      <p className="kicker">Standing in for{company ? ` · ${company.name}` : ""}</p>
                      <h2 id="ask-h">{desk?.display_name || user.display_name}</h2>
                      <p className="rep-meta">
                        {desk?.role || user.role}
                        {(desk?.segment || user.segment) ? ` · ${desk?.segment || user.segment}` : ""}
                      </p>
                    </div>
                  </>
                ) : (
                  <div>
                    <p className="kicker">Step 3</p>
                    <h2 id="ask-h">Ask about a rep’s assigned plays</h2>
                    <p className="rep-meta">Choose a company and a rep to begin.</p>
                  </div>
                )}
              </div>
              {user && (
                <ul className="stats">
                  <li>
                    <strong>{playCount}</strong>
                    <span>{playCount === 1 ? "play" : "plays"}</span>
                  </li>
                  <li>
                    <strong>{submissionCount === null ? "–" : submissionCount}</strong>
                    <span>{submissionCount === 1 ? "submission" : "submissions"}</span>
                  </li>
                </ul>
              )}
            </div>
            <form className="ask" onSubmit={onSearch}>
              <div className="ask-field">
                <SearchIcon />
                <input
                  aria-label="Search assigned materials"
                  value={query}
                  placeholder={user ? `Ask as ${user.display_name}…` : "Choose a rep first"}
                  onChange={(event) => setQuery(event.target.value)}
                  disabled={!userId}
                />
              </div>
              <div className="ask-actions">
                <button className="btn btn-primary" type="submit" disabled={!canAsk || !query.trim() || busy}>
                  {busy ? "Searching…" : "Search"}
                  {!busy && <ArrowIcon />}
                </button>
                <button className="btn btn-ghost" type="button" onClick={newThread} disabled={!userId}>
                  <PlusIcon />
                  New thread
                </button>
              </div>
            </form>
            <p className="scope-note">
              <ShieldIcon />
              Answers come only from this rep’s assigned plays, with a citation for every claim.
            </p>
          </section>

          {notice && (
            <div className={notice.limited ? "banner limited" : "banner"} role="alert">
              <strong>{notice.title}</strong>
              <span>{notice.text}</span>
            </div>
          )}

          {!answering && !error && (
            <section className="welcome">
              <ol className="how">
                <li className={step > 1 ? "done" : "now"}>
                  <b>1</b>
                  <div>
                    <strong>Pick a company</strong>
                    <span>Each company’s knowledge is walled off from the others.</span>
                  </div>
                </li>
                <li className={step > 2 ? "done" : step === 2 ? "now" : ""}>
                  <b>2</b>
                  <div>
                    <strong>Pick a rep</strong>
                    <span>You answer as that rep, so only their assigned plays are searched.</span>
                  </div>
                </li>
                <li className={step === 3 ? "now" : ""}>
                  <b>3</b>
                  <div>
                    <strong>Ask anything</strong>
                    <span>Get a cited answer plus the next action to take.</span>
                  </div>
                </li>
              </ol>
            </section>
          )}

          {answering && (
            <div className="results">
              <article className="answer-card" aria-live="polite">
                <header className="answer-head">
                  <p className="kicker">Question</p>
                  <h3>{asked}</h3>
                  <div className="meta-row">
                    {info && (
                      <span className={`route-pill ${info.tone}`}>
                        {info.tone === "ok" ? <CheckIcon /> : <ShieldIcon />}
                        {info.label}
                      </span>
                    )}
                    {busy && <span className="route-pill live"><i className="pulse" />Working</span>}
                    {route && (
                      <span className="trace-line">
                        Route · {route}
                        {threadId ? ` · thread ${threadId.slice(0, 8)}` : ""}
                      </span>
                    )}
                  </div>
                </header>
                {busy && !answer && (
                  <div className="thinking">
                    <p>
                      <span className="dots"><i /><i /><i /></span>
                      Reading assigned materials{lastStep ? ` · ${lastStep}` : ""}
                    </p>
                    <div className="skeleton-text"><i /><i /><i /></div>
                  </div>
                )}
                {answer && (
                  <div className={info && info.tone !== "ok" ? "answer-wrap soft" : "answer-wrap"}>
                    <AnswerBody text={answer} onCite={jumpTo} />
                    {busy && <span className="caret" />}
                  </div>
                )}
                {info && info.note && <p className={`route-note ${info.tone}`}>{info.note}</p>}
                {route && (
                  <div className="feedback">
                    <span>Was this useful?</span>
                    <button className={vote === "up" ? "thumb on" : "thumb"} type="button" onClick={() => voteFor("up")}>
                      <ThumbIcon /> Useful
                    </button>
                    <button className={vote === "down" ? "thumb on" : "thumb"} type="button" onClick={() => voteFor("down")}>
                      <ThumbIcon down /> Off
                    </button>
                    <input
                      className="note"
                      value={correction}
                      placeholder="Optional correction"
                      onChange={(event) => setCorrection(event.target.value)}
                    />
                  </div>
                )}
                {recommendations.length > 0 && (
                  <div className="actions">
                    <p className="section-label"><SparkIcon /> Suggested actions</p>
                    <div className="cards">
                      {recommendations.map((item) => (
                        <article className="action-card" key={item.rep_id}>
                          <span className="action-type">{item.prompt_type}</span>
                          <h4>{item.prompt_title}</h4>
                          <p>From play · {item.play_title}</p>
                        </article>
                      ))}
                    </div>
                  </div>
                )}
              </article>

              <aside className="cite-col" aria-label="Citations">
                <p className="section-label">
                  Sources{citations.length > 0 && <span className="count">{citations.length}</span>}
                </p>
                {citations.length === 0 && (
                  <p className="cite-empty">
                    {busy ? "Sources appear here as the answer is read." : "No sources were used for this answer."}
                  </p>
                )}
                {citations.map((citation) => {
                  const href = sourceHref(citation.source_url);
                  const where = citation.page
                    ? `Page ${citation.page}`
                    : citation.timestamp_label
                      ? citation.timestamp_label
                      : "";
                  return (
                    <article
                      className={activeCite === citation.n ? "cite-card active" : "cite-card"}
                      id={`cite-${citation.n}`}
                      key={`${citation.n}-${citation.citation_label}`}
                    >
                      <div className="cite-top">
                        <span className="cite-n">{citation.n}</span>
                        <div className="cite-title">
                          <h4>{citation.asset_title || citation.source_name || "Source"}</h4>
                          <p>
                            {[where, citation.speaker, citation.asset_type].filter(Boolean).join(" · ")}
                          </p>
                        </div>
                      </div>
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
                      {citation.section_title && citation.asset_type !== "pdf" && !citation.page && (
                        <p className="cite-section">{citation.section_title}</p>
                      )}
                      {citation.snippet && <blockquote>{citation.snippet}</blockquote>}
                      {href && (
                        <a className="open-link" href={href} target="_blank" rel="noreferrer">
                          Open source <LinkIcon />
                        </a>
                      )}
                    </article>
                  );
                })}
              </aside>
            </div>
          )}

          <details className="fold" open={libraryOpen} onToggle={(event) => setLibraryOpen(event.currentTarget.open)}>
            <summary>
              <span>Assigned plays</span>
              {user && <em>{plays.length}</em>}
              <ChevronIcon />
            </summary>
            {user && plays.length === 0 && (
              <p className="play-note">This rep has no assigned plays. Pick a rep who has plays.</p>
            )}
            {!user && <p className="play-note">Plays for the selected rep show up here, each with one-tap questions.</p>}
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
                        <ArrowIcon />
                        {text}
                      </button>
                    ))}
                  </div>
                </article>
              ))}
            </div>
          </details>

          <details className="fold" open={historyOpen} onToggle={(event) => setHistoryOpen(event.currentTarget.open)}>
            <summary>
              <span>Practice history</span>
              {desk && <em>{desk.submissions.length}</em>}
              <ChevronIcon />
            </summary>
            <div className="history">
              {(desk?.submissions.length ?? 0) === 0 && <p className="play-note">No submissions for this rep yet.</p>}
              {desk?.submissions.map((item) => (
                <article className="history-item" key={item.id}>
                  <h3>{item.title}</h3>
                  <p className="history-meta">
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
              <summary>
                <span>Thought trace</span>
                <em>{trace.length} steps</em>
                <ChevronIcon />
              </summary>
              <ol className="trace-list">
                {trace.map((item, index) => (
                  <li className="step" key={`${item.step}-${index}`}>
                    <div className="step-head">
                      <strong>{item.title}</strong>
                      {typeof item.latency_ms === "number" && <span>{item.latency_ms.toFixed(1)} ms</span>}
                    </div>
                    <pre>{JSON.stringify(item.detail || {}, null, 2)}</pre>
                  </li>
                ))}
              </ol>
            </details>
          )}
          <footer className="foot">
            <UsersIcon />
            <span>API {API_URL}</span>
          </footer>
        </div>
      </main>
      {preview && <PreviewDialog preview={preview} onClose={() => setPreview(null)} />}
    </div>
  );
}

function errorNotice(
  message: string,
  limited: boolean,
  retryAfter: number | null,
): { title: string; text: string; limited: boolean } | null {
  if (!message) return null;
  if (limited) {
    const wait = retryAfter ? `${retryAfter} seconds` : "a minute";
    return {
      title: "You’re searching a little fast",
      text: `The search limit was reached. Try again in about ${wait}.`,
      limited: true,
    };
  }
  return { title: "Something went wrong", text: message, limited: false };
}

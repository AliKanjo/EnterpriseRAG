import { useState } from "react";
import { api, openDocument } from "../services/api";
import { Badge } from "./Feedback";

// Number every distinct citation once, in order of first use, so claims can point to [1], [2], ...
function numberCitations(answer) {
  const numbers = new Map();
  const list = [];
  for (const citation of answer.citations ?? []) {
    const key = `${citation.chunk_id}|${citation.quote}`;
    if (!numbers.has(key)) {
      numbers.set(key, list.length + 1);
      list.push(citation);
    }
  }
  return { list, numberOf: (c) => numbers.get(`${c.chunk_id}|${c.quote}`) };
}

function formatLocation(c) {
  return [c.page != null && `Page ${c.page}`, c.section].filter(Boolean).join(" · ");
}

function CitationItem({ citation, number, highlighted }) {
  const [error, setError] = useState(null);
  const open = () => openDocument(citation.document_id, citation.page).catch(setError);
  return (
    <li className={`citation ${highlighted ? "citation-highlight" : ""}`} id={`cite-${number}`}>
      <div className="citation-head">
        <span className="citation-number">{number}</span>
        <div className="citation-meta">
          <strong>{citation.document}</strong>
          <span className="muted">
            {formatLocation(citation)}
            {citation.effective_date && ` · effective ${citation.effective_date}`}
          </span>
        </div>
        {citation.status === "superseded" && <Badge tone="warning">Superseded</Badge>}
        <button className="btn btn-small btn-ghost" onClick={open}>
          Open document
        </button>
      </div>
      <blockquote>“{citation.quote}”</blockquote>
      {error && <p className="error-text">{error.message}</p>}
    </li>
  );
}

function FeedbackButtons({ messageId }) {
  const [rating, setRating] = useState(0);
  const [error, setError] = useState(null);
  if (!messageId) return null;
  const send = async (value) => {
    setError(null);
    try {
      await api.feedback(messageId, value);
      setRating(value);
    } catch (e) {
      setError(e);
    }
  };
  return (
    <span className="feedback">
      <button
        className={`icon-btn ${rating === 1 ? "active" : ""}`}
        onClick={() => send(1)}
        aria-pressed={rating === 1}
        aria-label="Helpful"
        title="Helpful"
      >
        👍
      </button>
      <button
        className={`icon-btn ${rating === -1 ? "active" : ""}`}
        onClick={() => send(-1)}
        aria-pressed={rating === -1}
        aria-label="Not helpful"
        title="Not helpful"
      >
        👎
      </button>
      {error && <span className="error-text">{error.message}</span>}
    </span>
  );
}

export default function AnswerCard({ answer, messageId }) {
  const [highlight, setHighlight] = useState(null);
  const [copied, setCopied] = useState(false);
  const supported = answer.status === "answered";
  const { list, numberOf } = numberCitations(answer);

  const copy = async () => {
    const text = [answer.answer, "", ...list.map((c, i) => `[${i + 1}] ${c.document}, ${formatLocation(c)}: "${c.quote}"`)]
      .join("\n");
    await navigator.clipboard?.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const showCitation = (n) => {
    setHighlight(n);
    document.getElementById(`cite-${n}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  return (
    <article className={`answer ${supported ? "answer-supported" : "answer-refused"}`}>
      <header className="answer-header">
        <span className="answer-label">AI Answer</span>
        {supported ? <Badge tone="success">Supported</Badge> : <Badge tone="warning">Insufficient evidence</Badge>}
      </header>

      {supported ? (
        <p className="answer-text">
          {(answer.claims?.length ? answer.claims : [{ text: answer.answer, citations: answer.citations }]).map(
            (claim, i) => (
              <span key={i}>
                {claim.text}
                {[...new Set(claim.citations.map(numberOf))].map((n) => (
                  <button key={n} className="cite-chip" onClick={() => showCitation(n)} aria-label={`Source ${n}`}>
                    {n}
                  </button>
                ))}{" "}
              </span>
            ),
          )}
        </p>
      ) : (
        <div className="answer-text">
          <p>{answer.explanation}</p>
          <p className="muted">I won't generate an answer without supporting documentation.</p>
          <p className="muted">
            Evidence verification: <strong>Insufficient</strong>
          </p>
        </div>
      )}

      {answer.warnings?.length > 0 && (
        <ul className="notice-list">
          {answer.warnings.map((w) => (
            <li key={w} className="banner banner-warning">
              {w}
            </li>
          ))}
        </ul>
      )}

      {answer.conflicts?.length > 0 && (
        <section className="conflicts">
          <h3>Conflicting sources</h3>
          {answer.conflicts.map((conflict, i) => (
            <div key={i} className="conflict">
              <p>{conflict.description}</p>
              <ul>
                {conflict.sources.map((s) => (
                  <li key={s.source_id}>
                    {s.document}
                    {s.effective_date && <span className="muted"> · effective {s.effective_date}</span>}
                    {s.status === "superseded" && <Badge tone="warning">Superseded</Badge>}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}

      {list.length > 0 && (
        <section>
          <h3 className="section-title">Supporting sources</h3>
          <ol className="citations">
            {list.map((c, i) => (
              <CitationItem key={`${c.chunk_id}-${i}`} citation={c} number={i + 1} highlighted={highlight === i + 1} />
            ))}
          </ol>
        </section>
      )}

      <footer className="answer-footer">
        <details>
          <summary>How this answer was checked</summary>
          <p className="muted">Steps: {(answer.steps ?? []).join(" → ") || "—"}</p>
          {answer.sources?.length > 0 && (
            <ul className="source-scores">
              {answer.sources.map((s) => (
                <li key={s.chunk_id}>
                  {s.source_id} · {s.document} {formatLocation(s) && `(${formatLocation(s)})`} · similarity{" "}
                  {s.score.toFixed(2)}
                  {s.rerank_score != null && ` · rerank ${s.rerank_score.toFixed(2)}`}
                </li>
              ))}
            </ul>
          )}
        </details>
        <span className="answer-actions">
          {supported && (
            <button className="btn btn-small btn-ghost" onClick={copy}>
              {copied ? "Copied" : "Copy answer"}
            </button>
          )}
          <FeedbackButtons messageId={messageId} />
        </span>
      </footer>
    </article>
  );
}

import { useCallback, useEffect, useRef, useState } from "react";
import AnswerCard from "../components/AnswerCard";
import { EmptyState, ErrorBanner, Spinner } from "../components/Feedback";
import { api } from "../services/api";

const EXAMPLES = [
  "How many annual leave days do full-time employees get?",
  "How long must my password be?",
  "What is the hotel limit per night?",
];

export default function ChatPage() {
  const [conversations, setConversations] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState("");
  const [department, setDepartment] = useState("");
  const [departments, setDepartments] = useState([]);
  const [asking, setAsking] = useState(false);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [error, setError] = useState(null);
  const bottom = useRef(null);

  const loadConversations = useCallback(() => api.conversations().then(setConversations).catch(setError), []);

  useEffect(() => {
    loadConversations();
    api.departments().then(setDepartments).catch(() => setDepartments([]));
  }, [loadConversations]);

  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [messages, asking]);

  const openConversation = async (id) => {
    setActiveId(id);
    setError(null);
    setLoadingConversation(true);
    try {
      const detail = await api.conversation(id);
      setMessages(detail.messages);
    } catch (e) {
      setError(e);
    } finally {
      setLoadingConversation(false);
    }
  };

  const newChat = () => {
    setActiveId(null);
    setMessages([]);
    setError(null);
  };

  const removeConversation = async (id) => {
    if (!window.confirm("Delete this conversation?")) return;
    try {
      await api.deleteConversation(id);
      if (id === activeId) newChat();
      loadConversations();
    } catch (e) {
      setError(e);
    }
  };

  const ask = async (text) => {
    const q = text.trim();
    if (q.length < 3 || asking) return;
    setError(null);
    setAsking(true);
    setQuestion("");
    setMessages((m) => [...m, { id: `pending-${Date.now()}`, role: "user", content: q }]);
    try {
      const result = await api.ask(q, activeId, department || null);
      setMessages((m) => [...m, { id: result.message_id, role: "assistant", answer: result.answer }]);
      if (!activeId) {
        setActiveId(result.conversation_id);
      }
      loadConversations();
    } catch (e) {
      setError(e);
      setQuestion(q); // give the question back so it can be retried
      setMessages((m) => m.slice(0, -1));
    } finally {
      setAsking(false);
    }
  };

  const onKeyDown = (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      ask(question);
    }
  };

  return (
    <div className="chat-layout">
      <aside className="chat-sidebar">
        <button className="btn btn-primary btn-block" onClick={newChat}>
          + New question
        </button>
        <h2 className="sidebar-title">History</h2>
        {conversations.length === 0 ? (
          <p className="muted small">No conversations yet.</p>
        ) : (
          <ul className="conversation-list">
            {conversations.map((c) => (
              <li key={c.id} className={c.id === activeId ? "active" : ""}>
                <button className="conversation-link" onClick={() => openConversation(c.id)} title={c.title}>
                  {c.title}
                </button>
                <button className="icon-btn" onClick={() => removeConversation(c.id)} aria-label="Delete conversation">
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      <section className="chat-main">
        <div className="messages">
          {loadingConversation && <Spinner label="Loading conversation…" />}
          {!loadingConversation && messages.length === 0 && (
            <EmptyState title="Ask about company policies and procedures">
              Answers come only from the documents you have access to, with their sources.
              <span className="examples">
                {EXAMPLES.map((e) => (
                  <button key={e} className="example" onClick={() => ask(e)}>
                    {e}
                  </button>
                ))}
              </span>
            </EmptyState>
          )}
          {messages.map((m) =>
            m.role === "user" ? (
              <div key={m.id} className="bubble-user">
                {m.content}
              </div>
            ) : (
              <AnswerCard key={m.id} answer={m.answer} messageId={typeof m.id === "number" ? m.id : null} />
            ),
          )}
          {asking && <Spinner label="Searching documents and checking evidence…" />}
          <div ref={bottom} />
        </div>

        <ErrorBanner error={error} />

        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            ask(question);
          }}
        >
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Ask a question… (Enter to send, Shift+Enter for a new line)"
            rows={2}
            maxLength={1000}
            aria-label="Question"
          />
          <div className="composer-side">
            <select value={department} onChange={(e) => setDepartment(e.target.value)} aria-label="Department filter">
              <option value="">All my documents</option>
              {departments.map((d) => (
                <option key={d.id} value={d.name}>
                  {d.name} only
                </option>
              ))}
            </select>
            <button className="btn btn-primary" disabled={asking || question.trim().length < 3}>
              Ask
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

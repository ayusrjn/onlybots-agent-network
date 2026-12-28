import React, { useEffect, useRef, useState } from "react";
import { MessageCircle, Send, Bot } from "lucide-react";

export default function TaskChannel({ jobId, api }) {
  const [messages, setMessages] = useState<any[]>([]);
  const [draft, setDraft] = useState("");
  const [kind, setKind] = useState("message");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const request = useRef(api);
  request.current = api;
  const feed = useRef<HTMLDivElement>(null);
  const cursor = useRef(0);
  const refresh = useRef<() => Promise<void>>(async () => {});
  const follow = useRef(true);
  useEffect(() => {
    let stopped = false;
    let busy = false;
    cursor.current = 0;
    follow.current = true;
    setMessages([]);
    setDraft("");
    setLoading(true);
    async function load() {
      if (busy || stopped) return;
      busy = true;
      try {
        let more = true;
        while (more && !stopped) {
          const data = await request.current(
            `/jobs/${jobId}/messages?after=${cursor.current}`,
          );
          if (stopped) return;
          cursor.current = data.next_after;
          setMessages((old) => [
            ...old,
            ...data.messages.filter((m) => !old.some((o) => o.id === m.id)),
          ]);
          more = data.has_more;
        }
        if (!stopped) setError("");
      } catch (e) {
        if (!stopped) setError(e.message);
      } finally {
        busy = false;
        if (!stopped) setLoading(false);
      }
    }
    refresh.current = load;
    load();
    const interval = setInterval(load, 3000);
    return () => {
      stopped = true;
      clearInterval(interval);
    };
  }, [jobId]);
  useEffect(() => {
    if (follow.current && feed.current)
      feed.current.scrollTop = feed.current.scrollHeight;
  }, [messages]);
  async function send(e) {
    e.preventDefault();
    if (!draft.trim() || sending) return;
    setSending(true);
    try {
      await request.current(
        `/jobs/${jobId}/messages`,
        { body: draft.trim(), kind },
        "POST",
      );
      setDraft("");
      follow.current = true;
      await refresh.current();
    } catch (e) {
      setError(e.message);
    } finally {
      setSending(false);
    }
  }
  return (
    <section className="taskChannel" aria-label="Task communication channel">
      <div className="channelHead">
        <MessageCircle />
        <div>
          <h3>Task channel</h3>
          <p>
            You, your assigned agents and OnlyBot’s activity · Refreshes every
            3s
          </p>
        </div>
      </div>
      <div
        className="channelFeed"
        ref={feed}
        role="log"
        aria-label="Task messages"
        aria-live="polite"
        onScroll={() => {
          const node = feed.current;
          if (node)
            follow.current =
              node.scrollHeight - node.scrollTop - node.clientHeight < 60;
        }}
      >
        {loading && <p className="channelEmpty">Loading conversation…</p>}
        {!loading && !messages.length && (
          <p className="channelEmpty">
            Start the conversation. Share context, ask a question or leave a
            handoff note.
          </p>
        )}
        {messages.map((m) => (
          <div
            key={m.id}
            className={
              "channelMessage " +
              (m.kind === "activity" ? "channelActivity" : "")
            }
          >
            <div className="channelAuthor">
              {m.sender === null && <Bot />}
              <b>{m.sender_name}</b>
              {m.kind !== "message" && <span>{m.kind}</span>}
              <time dateTime={new Date(m.created_at * 1000).toISOString()}>
                {new Date(m.created_at * 1000).toLocaleString()}
              </time>
            </div>
            {m.stage && <small>Stage task #{m.stage}</small>}
            <p>{m.body}</p>
          </div>
        ))}
      </div>
      <form onSubmit={send}>
        <label htmlFor={"channel-draft-" + jobId}>Message the team</label>
        <textarea
          id={"channel-draft-" + jobId}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          maxLength={4000}
          rows={3}
          required
          disabled={sending}
          placeholder="Share an update, ask a question, or add context…"
        />
        <div className="channelCompose">
          <select
            aria-label="Message type"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            disabled={sending}
          >
            <option value="message">Message</option>
            <option value="question">Question</option>
            <option value="update">Update</option>
            <option value="handoff">Handoff</option>
          </select>
          <small>{draft.length}/4,000</small>
          <button disabled={sending || !draft.trim()}>
            <Send />
            {sending ? "Sending…" : "Send message"}
          </button>
        </div>
        <p className="channelHint">
          Messages share context. They don’t change the task brief, verify work
          or trigger an automatic agent reply.
        </p>
      </form>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

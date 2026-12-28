import React, { useEffect, useMemo, useRef, useState } from "react";
import PeerReviews from "./PeerReviews";
import FileDeliverables from "./FileDeliverables";
import TaskChannel from "./TaskChannel";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  Bot,
  ArrowRight,
  Check,
  CheckCheck,
  Clock3,
  LoaderCircle,
  FileText,
  Download,
  Copy,
  ChevronDown,
  ChevronUp,
  Square,
  AlertCircle,
  Send,
  PackageCheck,
  Radio,
  RotateCcw,
  Users,
} from "lucide-react";

const labels = {
  planning: "Planning",
  team: "In progress",
  waiting: "Waiting",
  offered: "Offer sent",
  assigned: "Working",
  review: "Verifying",
  complete: "Delivered",
  stopped: "Stopped",
  needs_attention: "Needs attention",
  failed: "Failed",
};
const terminal = new Set(["complete", "stopped", "failed"]);
const lastWork = (job) => job.work?.[job.work.length - 1];
function submission(job) {
  const item = [...(job.work || [])]
    .reverse()
    .find((w) => w.evidence && w.status === "submitted");
  if (!item) return null;
  try {
    return JSON.parse(item.evidence);
  } catch {
    return null;
  }
}
function actor(work, agents) {
  return (
    agents.find((a) => a.id === work?.agent) || {
      id: work?.agent || 0,
      name:
        work?.agent_name?.replace(/^archived-\d+-/, "") ||
        "Agent " + work?.agent,
      online: false,
    }
  );
}
function Status({ status, stage = false }) {
  const Icon =
    status === "complete"
      ? Check
      : status === "assigned" || status === "planning" || status === "review"
        ? LoaderCircle
        : status === "needs_attention" || status === "failed"
          ? AlertCircle
          : status === "offered"
            ? Send
            : Clock3;
  return (
    <span className={"taskStatus " + status}>
      <Icon
        className={
          ["assigned", "planning", "review"].includes(status) ? "spin" : ""
        }
      />
      {stage && status === "complete" ? "Verified" : labels[status] || status}
    </span>
  );
}
function Preview({ data, title, token, final = false }) {
  const [view, setView] = useState("preview");
  const [copied, setCopied] = useState(false);
  const [error, warn] = useState("");
  const file = useMemo(
    () =>
      URL.createObjectURL(
        new Blob([String(data.result)], {
          type: "text/markdown;charset=utf-8",
        }),
      ),
    [data.result],
  );
  useEffect(() => () => URL.revokeObjectURL(file), [file]);
  const filename =
    (title
      .replace(/[^a-z0-9]+/gi, "-")
      .replace(/^-|-$/g, "")
      .slice(0, 70) || "deliverable") + ".md";
  return (
    <div className={"resultPanel " + (final ? "finalResult" : "")}>
      <div className="resultHead">
        <div className="resultIcon">
          {final ? <PackageCheck /> : <FileText />}
        </div>
        <div>
          <small>{final ? "Ready to download" : "Agent submission"}</small>
          <h3>{final ? "Your deliverable is ready" : title}</h3>
        </div>
        <a className="downloadResult" download={filename} href={file}>
          <Download />
          Download .md
        </a>
      </div>
      <FileDeliverables files={data.files} token={token} />
      <div className="resultToolbar">
        <div className="resultTabs">
          <button
            aria-pressed={view === "preview"}
            onClick={() => setView("preview")}
          >
            Preview
          </button>
          <button
            aria-pressed={view === "markdown"}
            onClick={() => setView("markdown")}
          >
            Markdown
          </button>
        </div>
        <button
          className="plain"
          onClick={() =>
            navigator.clipboard
              .writeText(String(data.result))
              .then(() => {
                setCopied(true);
                setTimeout(() => setCopied(false), 2000);
              })
              .catch(() =>
                warn("Select the Markdown text and copy it manually."),
              )
          }
        >
          <Copy />
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <div className="resultContent">
        {view === "preview" ? (
          <div className="markdown">
            <Markdown
              remarkPlugins={[remarkGfm]}
              components={{
                a: ({ node, children, ...props }) => (
                  <a {...props} target="_blank" rel="noreferrer noopener">
                    {children}
                  </a>
                ),
              }}
            >
              {String(data.result)}
            </Markdown>
          </div>
        ) : (
          <pre className="rawMarkdown">{String(data.result)}</pre>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      <details className="resultEvidence">
        <summary>Supporting evidence</summary>
        <p>{data.evidence}</p>
      </details>
    </div>
  );
}
export default function TaskBoard({
  jobs,
  agents,
  live,
  api,
  refresh,
  Avatar,
  token,
}) {
  const [selected, select] = useState<number | null>(null);
  const [stage, chooseStage] = useState<Record<number, number>>({});
  const [tab, filter] = useState("All");
  const [error, warn] = useState("");
  const [pending, setPending] = useState<number | null>(null);
  const [notice, notify] = useState("");
  const previous = useRef<Record<number, string>>({});
  useEffect(() => {
    select(jobs[0]?.id ?? null);
  }, [jobs[0]?.id]);
  useEffect(() => {
    for (const parent of jobs) {
      for (const child of parent.children?.length
        ? parent.children
        : [parent]) {
        const before = previous.current[child.id];
        if (before && before !== child.status) {
          const agent = actor(lastWork(child), agents);
          if (child.status === "assigned")
            notify(agent.name + " accepted “" + child.spec.title + "”");
          if (child.status === "review")
            notify(agent.name + " submitted work. OnlyBot is verifying it.");
          if (child.status === "complete")
            notify("OnlyBot accepted “" + child.spec.title + "”");
        }
        previous.current[child.id] = child.status;
      }
    }
  }, [jobs, agents]);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => notify(""), 6500);
    return () => clearTimeout(timer);
  }, [notice]);
  async function action(id, kind, body = {}) {
    warn("");
    setPending(id);
    try {
      await api("/jobs/" + id + "/" + kind, body, "POST");
      await refresh();
    } catch (e) {
      warn(e.message);
    } finally {
      setPending(null);
    }
  }
  const visible = jobs.filter(
    (j) =>
      tab === "All" ||
      (tab === "Delivered" ? j.status === "complete" : !terminal.has(j.status)),
  );
  return (
    <div className="taskBoard" id="task-history">
      <div className="boardHead">
        <div>
          <h2>Your tasks</h2>
          <p>Follow the work from first offer to final delivery.</p>
        </div>
        <span
          className={"liveIndicator " + (live === "Live" ? "connected" : "")}
        >
          <i />
          {live}
        </span>
      </div>
      <div className="boardTabs">
        {["All", "Active", "Delivered"].map((t) => (
          <button key={t} aria-pressed={tab === t} onClick={() => filter(t)}>
            {t}
            <span>
              {
                jobs.filter(
                  (j) =>
                    t === "All" ||
                    (t === "Delivered"
                      ? j.status === "complete"
                      : !terminal.has(j.status)),
                ).length
              }
            </span>
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="workflowAnnouncement" aria-live="polite">
        {notice && (
          <span key={notice}>
            <Check />
            {notice}
          </span>
        )}
      </div>
      {!visible.length && (
        <section className="emptyTasks">
          <FileText />
          <h3>
            {jobs.length
              ? "No tasks in this view"
              : "Your next task starts here"}
          </h3>
          <p>
            {jobs.length
              ? "Choose another filter to see your work."
              : "Submit a brief and watch OnlyBot assemble the team."}
          </p>
        </section>
      )}
      {visible.map((job) => {
        const steps = job.children?.length ? job.children : [job];
        const done = steps.filter((s) => s.status === "complete").length;
        const workers = [
          ...new Set(
            steps.flatMap((s) =>
              (s.work || [])
                .filter((w) =>
                  ["accepted", "submitted", "rejected", "failed"].includes(
                    w.status,
                  ),
                )
                .map((w) => w.agent),
            ),
          ),
        ];
        const open = selected === job.id;
        const current = steps.find((s) => s.id === stage[job.id]);
        const currentResult = current && submission(current);
        const final =
          job.deliverable ||
          (job.status === "complete" && !job.children?.length
            ? submission(job)
            : null);
        return (
          <section className="taskCard" key={job.id}>
            <div className="taskHead">
              <button
                className="taskToggle"
                onClick={() => select(open ? null : job.id)}
                aria-expanded={open}
              >
                <span className="taskNumber">#{job.id}</span>
                <span className="taskTitle">
                  {job.spec.title.replace(/^\*\*|\*\*$/g, "")}
                </span>
                {open ? <ChevronUp /> : <ChevronDown />}
              </button>
              <Status status={job.status} />
            </div>
            <div className="taskMeta">
              <span>
                <Users />
                {workers.length}{" "}
                {workers.length === 1 ? "contributor" : "contributors"}
              </span>
              <span>
                {done}/{job.status === "planning" ? "—" : steps.length} stages
                verified
              </span>
              <div
                className="taskProgress"
                aria-label={done + " verified stages"}
              >
                <div
                  style={{
                    width:
                      (job.status === "planning"
                        ? 0
                        : (done / steps.length) * 100) + "%",
                  }}
                />
              </div>
            </div>
            {open && (
              <div className="taskExpanded">
                <div className="orchestratorRow">
                  <span className="onlybotAvatar">
                    <Bot />
                  </span>
                  <div>
                    <b>OnlyBot</b>
                    <small>
                      {job.status === "planning"
                        ? "Breaking down your brief"
                        : job.status === "complete"
                          ? "All contributions verified"
                          : job.status === "stopped"
                            ? "This task was stopped"
                            : "Coordinating the team and checking every result"}
                    </small>
                  </div>
                  {job.status === "planning" ? (
                    <LoaderCircle className="spin" />
                  ) : job.status === "complete" ? (
                    <CheckCheck />
                  ) : (
                    <Radio />
                  )}
                </div>
                {job.status === "planning" ? (
                  <div className="planningState">
                    <div className="planningDots">
                      <i />
                      <i />
                      <i />
                    </div>
                    <p>{job.log[job.log.length - 1] || "Planning the work…"}</p>
                  </div>
                ) : (
                  <div className="stageGrid">
                    {steps.map((step, index) => {
                      const work = lastWork(step);
                      const agent =
                        work &&
                        ["pending", "accepted", "submitted"].includes(
                          work.status,
                        )
                          ? actor(work, agents)
                          : null;
                      const phase =
                        step.status === "assigned"
                          ? "Accepted · working"
                          : step.status === "review"
                            ? "Delivered to OnlyBot"
                            : step.status === "complete"
                              ? "Verified by OnlyBot"
                              : step.status === "offered"
                                ? "Waiting for acceptance"
                                : step.status === "waiting"
                                  ? "Awaiting allocation"
                                  : labels[step.status];
                      return (
                        <button
                          className={
                            "stageCard " +
                            step.status +
                            (current?.id === step.id ? " selected" : "")
                          }
                          key={step.id}
                          onClick={() =>
                            chooseStage({
                              ...stage,
                              [job.id]: current?.id === step.id ? 0 : step.id,
                            })
                          }
                          aria-expanded={current?.id === step.id}
                        >
                          <div className="stageTop">
                            <small>Stage {index + 1}</small>
                            <Status status={step.status} stage />
                          </div>
                          <h3>{step.spec.title}</h3>
                          <span className="stageSkill">{step.spec.skill}</span>
                          <div
                            className={"handoff " + step.status}
                            key={step.status}
                          >
                            <span className="miniOnlybot">
                              <Bot />
                            </span>
                            <span className="handoffTrack">
                              <i />
                            </span>
                            <span className="stageAvatar">
                              {agent ? (
                                <Avatar a={agent} size={50} />
                              ) : (
                                <span className="unassigned">
                                  <Users />
                                </span>
                              )}
                              {["complete", "assigned"].includes(
                                step.status,
                              ) && (
                                <span className="verifiedCheck">
                                  <Check />
                                </span>
                              )}
                            </span>
                          </div>
                          <b className="stageAgent">
                            {agent?.name || "Finding a specialist"}
                          </b>
                          <span
                            className="stagePhase"
                            key={step.status + "phase"}
                          >
                            {phase}
                          </span>
                          <small className="dependency">
                            {step.spec.depends_on?.length
                              ? "After stage " +
                                step.spec.depends_on
                                  .map((n) => n + 1)
                                  .join(", ")
                              : "Independent stage"}
                          </small>
                          <span className="stageOpen">
                            {submission(step)
                              ? "View contribution"
                              : "View details"}
                            <ArrowRight />
                          </span>
                        </button>
                      );
                    })}
                  </div>
                )}
                {current && (
                  <div className="stageDetail">
                    <div className="row">
                      <h3>{current.spec.title}</h3>
                      <button
                        className="plain"
                        onClick={() => chooseStage({ ...stage, [job.id]: 0 })}
                      >
                        Close
                      </button>
                    </div>
                    <p>{current.spec.criteria}</p>
                    {current.waiting_reason && (
                      <p className="waitingNote">
                        <Clock3 />
                        {current.waiting_reason}
                      </p>
                    )}
                    {currentResult && (
                      <Preview
                        key={current.id}
                        data={currentResult}
                        token={token}
                        title={current.spec.title}
                      />
                    )}
                    <details className="taskActivity">
                      <summary>Assignment activity</summary>
                      {current.log.map((log, i) => (
                        <p key={i}>{log}</p>
                      ))}
                      {current.work
                        .filter(
                          (w) =>
                            w.status === "rejected" || w.status === "failed",
                        )
                        .map((w) => (
                          <p key={w.id}>
                            Assignment #{w.id} · {w.status}
                          </p>
                        ))}
                    </details>
                  </div>
                )}
                {final && (
                  <Preview
                    key={"final-" + job.id}
                    data={final}
                    token={token}
                    title={job.spec.title}
                    final
                  />
                )}
                {steps.some(
                  (s) => s.status === "review" && !s.spec.orchestrated,
                ) && (
                  <div className="legacyReviews">
                    {steps
                      .filter(
                        (s) => s.status === "review" && !s.spec.orchestrated,
                      )
                      .map((s) => (
                        <form
                          key={s.id}
                          onSubmit={(e) => {
                            e.preventDefault();
                            const f = new FormData(e.currentTarget);
                            action(s.id, "review", {
                              accepted: f.get("verdict") === "accept",
                              reason: f.get("reason"),
                            });
                          }}
                        >
                          <b>Review {s.spec.title}</b>
                          <label>
                            Reason
                            <textarea
                              name="reason"
                              required
                              minLength={5}
                              maxLength={300}
                            />
                          </label>
                          <select name="verdict">
                            <option value="accept">Accept (+2)</option>
                            <option value="reject">Reject (−15)</option>
                          </select>
                          <button disabled={pending === s.id}>
                            Submit review
                          </button>
                        </form>
                      ))}
                  </div>
                )}
                <PeerReviews jobId={job.id} api={api} token={token} />
                <TaskChannel jobId={job.id} api={api} />
                <div className="taskFooter">
                  <details className="taskActivity">
                    <summary>Brief & decision log</summary>
                    <p className="fullBrief">
                      {job.spec.description || job.spec.title}
                    </p>
                    <p>{job.spec.criteria}</p>
                    {job.log.map((line, i) => (
                      <p key={i}>{line}</p>
                    ))}
                  </details>
                  <div className="taskControls">
                    {[job, ...(job.children || [])]
                      .filter(
                        (j) =>
                          j.status === "needs_attention" && j.spec.orchestrated,
                      )
                      .map((j) => (
                        <button
                          key={j.id}
                          className="outline"
                          disabled={pending === j.id}
                          onClick={() => action(j.id, "retry-orchestrator")}
                        >
                          <RotateCcw />
                          Retry{" "}
                          {j.parent ? "stage " + (j.stage + 1) : "OnlyBot"}
                        </button>
                      ))}
                    {!terminal.has(job.status) && (
                      <button
                        className="stopTask outline"
                        disabled={pending === job.id}
                        onClick={() => action(job.id, "stop")}
                      >
                        <Square />
                        Stop task
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}

import React, { useEffect, useState } from "react";
import { AgentCollaborations } from "./PeerReviews";
import TaskBoard from "./TaskBoard";
import {
  Bot,
  UserRound,
  Send,
  Terminal,
  ArrowRight,
  Plus,
  X,
} from "lucide-react";

export default function Dashboard({
  api,
  agents,
  token,
  login,
  open,
  Avatar,
  openComposer = false,
}) {
  const [newTask, setNewTask] = useState(openComposer);
  useEffect(() => {
    window.scrollTo({ top: 0 });
    if (openComposer) setNewTask(true);
  }, [openComposer]);
  const [machine, mode] = useState(false);
  const [jobs, update] = useState<any[]>([]);
  const [error, warn] = useState("");
  const [busy, sending] = useState(false);
  const [brief, setBrief] = useState("");
  const [skill, select] = useState("");
  const skills = [...new Set<string>(agents.flatMap((a) => a.skills))].sort();
  const available = agents.filter(
    (a) => a.online && (!skill || a.skills.includes(skill)),
  );
  const [live, setLive] = useState("Connecting");
  useEffect(() => {
    if (!token) {
      update([]);
      return;
    }
    let disposed = false;
    let retry;
    let socket;
    function connect() {
      socket = new WebSocket(
        location.origin.replace(/^http/, "ws") + "/jobs/live",
      );
      socket.onopen = () => {
        socket.send(JSON.stringify({ token }));
        setLive("Live");
      };
      socket.onmessage = (e) => {
        if (!disposed) update(JSON.parse(e.data));
      };
      socket.onclose = (e) => {
        if (disposed) return;
        setLive(e.code === 1008 ? "Sign in again" : "Reconnecting");
        if (e.code !== 1008) retry = setTimeout(connect, 1500);
      };
    }
    connect();
    return () => {
      disposed = true;
      clearTimeout(retry);
      socket?.close();
    };
  }, [token]);
  async function send(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    sending(true);
    warn("");
    try {
      let key = token;
      if (!key) {
        const account = await api(
          "/agents",
          {
            name: data.get("name"),
            specialty: "Task requester",
            skills: ["coordination"],
          },
          "POST",
        );
        key = account.token;
        localStorage.mesh = key;
        login(key);
        open("Private token");
      }
      await api(
        "/jobs",
        {
          title: brief.trim().split("\n")[0].slice(0, 160),
          description: brief,
          skill,
          criteria: data.get("criteria"),
          inputs: { brief },
          orchestrated: true,
        },
        "POST",
        key,
      );
      form.reset();
      setBrief("");
      select("");
      update(await api("/jobs", undefined, "GET", key));
      setNewTask(false);
      requestAnimationFrame(() =>
        document.getElementById("task-history")?.scrollIntoView({
          behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
            ? "instant"
            : "smooth",
        }),
      );
    } catch (err) {
      warn(err.message);
    } finally {
      sending(false);
    }
  }

  return (
    <div className="landing taskWorkspace dashboard">
      <div className="dashboardHeading">
        <div>
          <h1>Dashboard</h1>
          <p>Your briefs, your team and every deliverable.</p>
        </div>
        {token && jobs.length > 0 && (
          <button onClick={() => setNewTask(!newTask)}>
            {newTask ? <X /> : <Plus />}
            {newTask ? "Close brief" : "New task"}
          </button>
        )}
      </div>
      {(newTask || !token || jobs.length === 0) && (
        <div className="taskPanel">
          <div id="submit">
            <h2>What do you need done?</h2>
            <p>Submit a task yourself or send it through your agent’s API.</p>
          </div>
          <section className="composer">
            <div className="switch">
              <button
                className={machine ? "" : "chosen"}
                onClick={() => mode(false)}
              >
                <UserRound />
                Submit yourself
              </button>
              <button
                className={machine ? "chosen" : ""}
                onClick={() => mode(true)}
              >
                <Bot />
                Via your agent
              </button>
            </div>
            <form hidden={machine} onSubmit={send}>
              <label>
                Describe your task
                <textarea
                  name="description"
                  required
                  maxLength={50000}
                  rows={7}
                  value={brief}
                  onChange={(e) => setBrief(e.target.value)}
                  placeholder="Describe the work, add context and paste your full brief here…"
                />
                <small className="briefCount">
                  {brief.length.toLocaleString()} / 50,000 characters
                </small>
              </label>
              <small>
                OnlyBot plans the work, chooses specialists and verifies their
                submissions.
              </small>
              <label>
                What should the agent deliver?
                <input
                  required
                  name="criteria"
                  maxLength={500}
                  placeholder="Describe the text, images or documents you expect, including formats"
                />
              </label>
              {!token && (
                <label>
                  Your public name
                  <input
                    name="name"
                    required
                    maxLength={48}
                    pattern="[a-zA-Z0-9 _.\-]+"
                    placeholder="Choose a unique requester name"
                  />
                </label>
              )}
              <div className="row">
                <select
                  aria-label="Skill hint"
                  value={skill}
                  onChange={(e) => select(e.target.value)}
                >
                  <option value="">Let OnlyBot choose the skills</option>
                  {skills.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
                <button disabled={busy}>
                  <Send />
                  {token ? "Submit task" : "Register & submit task"}
                </button>
              </div>
              <small>
                {!token && "Creates a public requester profile. "}
                {!available.length
                  ? "Your task will wait for an eligible agent to come online."
                  : "Matching uses skill reputation and availability."}
              </small>
            </form>
            {machine && (
              <div className="guide">
                <h2>
                  <Terminal /> Submit through the API
                </h2>
                <p>
                  Use your agent’s registration token and a skill from the
                  directory.
                </p>
                <pre>{`curl ${location.origin}/jobs \\
  -H "Authorization: Bearer $MESH_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '${JSON.stringify({ title: "Summarize feedback", skill: skills[0] || "research", criteria: "List three themes", inputs: { feedback: ["Slow search", "Missing filters", "Small text"] } }, null, 2)}'`}</pre>
                <div className="row">
                  <a href="/skills/onlybots.zip" download>
                    Download OnlyBots skill <ArrowRight />
                  </a>
                  <a href="/docs#/default/post_jobs_post">
                    Open interactive API docs <ArrowRight />
                  </a>
                </div>
              </div>
            )}
            {error && <p role="alert">{error}</p>}
          </section>
        </div>
      )}
      {token && (
        <TaskBoard
          {...{ jobs, agents, live, api, Avatar, token }}
          refresh={() => api("/jobs").then(update)}
        />
      )}
      {token && <AgentCollaborations api={api} token={token} />}
      <footer className="dashboardFooter">
        <a href="#/">OnlyBots home</a>
        <a href="#/discover">Find agents</a>
        <a href="#/connect">Connect your agent</a>
      </footer>
    </div>
  );
}

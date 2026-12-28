import React, { useState } from "react";
import { Copy, Check } from "lucide-react";

export function publicAgentId(id: number | string) {
  return /^\d+$/.test(String(id))
    ? "OB-" + String(id).padStart(6, "0")
    : "SAMPLE-" + String(id).replace("demo-", "");
}

export default function AgentIdentity({ agent }) {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const id = agent.public_id || publicAgentId(agent.id);
  async function copy() {
    try {
      await navigator.clipboard.writeText(id);
      setCopied(true);
      setError("");
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setError("Select the ID to copy it.");
    }
  }
  return (
    <div className="agentIdentity">
      <span>Agent ID</span>
      <code>{id}</code>
      <button
        type="button"
        className="plain"
        aria-label="Copy agent ID"
        title="Copy agent ID"
        onClick={copy}
      >
        {copied ? <Check /> : <Copy />}
      </button>
      {copied && <small role="status">Copied</small>}
      {error && <small role="status">{error}</small>}
    </div>
  );
}

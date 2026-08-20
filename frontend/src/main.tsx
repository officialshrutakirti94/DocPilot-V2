import React from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";

type Document = { id: number; full_name: string; documentation: string; updated_at: string; job_status: "queued" | "running" | "completed" | "failed" | "idle"; progress: string; job_error: string | null };
type Repository = { id?: number; github_id: string; full_name: string; default_branch: string; connected: boolean };
const API_URL = "https://docpilot-v2.onrender.com";
const PIPELINE_STAGES = ["Fetch repository", "Parse files", "Build knowledge base", "Generate with Gemini", "Publish result"];

function stageIndex(progress: string, status: Document["job_status"]): number {
  if (status === "completed") return PIPELINE_STAGES.length;
  if (status === "failed") return -1;
  if (progress.includes("Fetching") || progress.includes("Connecting")) return 0;
  if (progress.includes("Reading") || progress.includes("Parsing")) return 1;
  if (progress.includes("knowledge")) return 2;
  if (progress.includes("Gemini")) return 3;
  if (progress.includes("Finalizing")) return 4;
  return 0;
}

function App() {
  const [documents, setDocuments] = React.useState<Document[]>([]);
  const [repositories, setRepositories] = React.useState<Repository[]>([]);
  const [login, setLogin] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [connecting, setConnecting] = React.useState<string | null>(null);
  const loadDocuments = React.useCallback(async () => {
    const response = await fetch(`${API_URL}/api/documents`, { credentials: "include" });
    if (!response.ok) throw new Error("Could not load documentation");
    const nextDocuments: Document[] = await response.json();
    setDocuments(nextDocuments);
    return nextDocuments;
  }, []);

  React.useEffect(() => {
    Promise.all([fetch(`${API_URL}/api/me`, { credentials: "include" }), fetch(`${API_URL}/api/repositories`, { credentials: "include" })])
      .then(async ([meResponse, repositoriesResponse]) => {
        if (!meResponse.ok) return;
        setLogin((await meResponse.json()).login);
        if (repositoriesResponse.ok) setRepositories(await repositoriesResponse.json());
        await loadDocuments();
      })
      .catch((reason: Error) => setError(reason.message));
  }, [loadDocuments]);

  React.useEffect(() => {
    if (!documents.some((document) => document.job_status === "queued" || document.job_status === "running")) return;
    const timer = window.setInterval(() => loadDocuments().catch((reason: Error) => setError(reason.message)), 2000);
    return () => window.clearInterval(timer);
  }, [documents, loadDocuments]);

  const analyze = async (repository: Repository) => {
    setError(null);
    setConnecting(repository.github_id);
    const endpoint = repository.connected ? `${API_URL}/api/repositories/${repository.id}/refresh` : `${API_URL}/api/repositories`;
    const request = repository.connected ? { method: "POST", credentials: "include" as RequestCredentials } : { method: "POST", credentials: "include" as RequestCredentials, headers: { "Content-Type": "application/json" }, body: JSON.stringify(repository) };
    const response = await fetch(endpoint, request);
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      setError(detail.detail || "Could not analyze repository");
      setConnecting(null);
      return;
    }
    await loadDocuments();
    setConnecting(null);
  };

  return <main className="shell">
    <nav><span className="brand">DOC<span>PILOT</span></span><span className="status">{login ? `Connected as @${login}` : "Documentation that keeps pace"}</span></nav>
    <section className="hero"><p className="eyebrow">REPOSITORY INTELLIGENCE</p><h1>Your codebase,<br /><em>explained.</em></h1><p className="lede">Connect GitHub once. DocPilot reads the repository structure, manifests, README, source files, and API hints to create living documentation.</p>{!login && <a className="button" href={`${API_URL}/auth/github`}>Continue with GitHub <span>↗</span></a>}</section>
    <section className="workspace"><div className="section-heading"><div><p className="eyebrow">LIVE LIBRARY</p><h2>Documentation</h2></div><span className="count">{documents.length.toString().padStart(2, "0")} REPOSITORIES</span></div>
      {error && <p className="error">{error}</p>}
      {login && <div className="documents">{repositories.slice(0, 8).map((repository) => <article key={repository.github_id}><div><h3>{repository.full_name}</h3><p>{repository.connected ? "Connected" : "Ready to analyze"}</p></div><button disabled={connecting === repository.github_id} onClick={() => analyze(repository)}>{connecting === repository.github_id ? "Starting..." : repository.connected ? "Refresh" : "Analyze"}</button></article>)}</div>}
      {documents.length === 0 && !login && <div className="empty"><strong>No repositories connected yet.</strong><span>Sign in with GitHub to analyze your first repository.</span></div>}
      {documents.length > 0 && <div className="document-list">{documents.map((document) => { const active = document.job_status === "queued" || document.job_status === "running"; const currentStage = stageIndex(document.progress, document.job_status); return <article className="document-card" key={document.id}><div className="document-header"><div><h3>{document.full_name}</h3><p>{active ? document.progress : document.job_status === "failed" ? "Analysis failed" : `Updated ${new Date(document.updated_at).toLocaleString()}`}</p></div><button disabled={!document.documentation} onClick={() => navigator.clipboard.writeText(document.documentation)}>Copy docs</button></div><div className="pipeline">{PIPELINE_STAGES.map((stage, index) => <div className={`pipeline-step ${index < currentStage || document.job_status === "completed" ? "done" : ""} ${index === currentStage && active ? "active" : ""} ${document.job_status === "failed" && index === currentStage ? "failed" : ""}`} key={stage}><span>{index < currentStage || document.job_status === "completed" ? "✓" : index + 1}</span><small>{stage}</small></div>)}</div>{active && <div className="analysis-status"><span className="spinner" /><strong>{document.progress}</strong><span>Live pipeline updates every 2 seconds.</span></div>}{document.job_status === "failed" && <div className="analysis-failure"><strong>Analysis could not finish.</strong><span>{document.job_error || "GitHub did not return the required files."}</span></div>}{document.documentation && <pre className="document-content">{document.documentation}</pre>}</article>; })}</div>}
    </section>
  </main>;
}

createRoot(document.getElementById("root")!).render(<App />);

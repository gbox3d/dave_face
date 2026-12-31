import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { fetchHelp } from "./api";
import { describe, Page } from "./flow";
import "./styles.css";

function Help() {
  const [markdown, setMarkdown] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    fetchHelp().then(text => {
      if (current) setMarkdown(text);
    }).catch(e => {
      if (current) setError(describe(e));
    });
    return () => { current = false; };
  }, []);

  if (error) return <p className="panel error" role="alert">{error}</p>;
  if (markdown === null) return <p className="panel" role="status">문서 불러오는 중</p>;
  return <pre className="panel api-help">{markdown}</pre>;
}

createRoot(document.getElementById("root")!).render(<StrictMode><Page page="help" Content={Help} /></StrictMode>);

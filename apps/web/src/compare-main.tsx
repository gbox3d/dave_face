import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Compare } from "./Compare";
import { Page } from "./flow";
import "./styles.css";

createRoot(document.getElementById("root")!).render(<StrictMode><Page page="compare" Content={Compare} /></StrictMode>);

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Recognize } from "./Recognize";
import { Page } from "./flow";
import "./styles.css";

createRoot(document.getElementById("root")!).render(<StrictMode><Page page="scan" Content={Recognize} /></StrictMode>);

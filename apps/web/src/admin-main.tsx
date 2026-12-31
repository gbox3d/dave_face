import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Admin } from "./Admin";
import { Page } from "./flow";
import "./styles.css";

createRoot(document.getElementById("root")!).render(<StrictMode><Page page="add" Content={Admin} /></StrictMode>);

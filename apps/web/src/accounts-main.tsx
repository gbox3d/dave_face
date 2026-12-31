import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Accounts } from "./Accounts";
import { Page } from "./flow";
import "./styles.css";

createRoot(document.getElementById("root")!).render(<StrictMode><Page page="accounts" Content={Accounts} /></StrictMode>);

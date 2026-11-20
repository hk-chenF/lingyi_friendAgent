import { createRoot } from "react-dom/client";

import "katex/dist/katex.min.css";
import "./globals.css";
import App from "./App";

const root = document.getElementById("root");
if (!root) throw new Error("#root 不存在");
createRoot(root).render(<App />);

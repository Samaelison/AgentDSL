import React from "react";
import ReactDOM from "react-dom/client";

function App(): React.JSX.Element {
  return (
    <main>
      <h1>AgentDSL</h1>
      <p>Каркас web-клиента создан. Чат и approvals ещё не реализованы.</p>
    </main>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);

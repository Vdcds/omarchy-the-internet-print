(() => {
  // Subtle, ephemeral editorial toast injected only on user-initiated clip actions.
  if (window.__tipToastInstalled) return;
  window.__tipToastInstalled = true;

  const api = typeof browser !== "undefined" ? browser : chrome;

  const showToast = ({ message, detail = "", showUndo = false, undoAction = "UNDO_LAST", tone = "ok" }) => {
    const existing = document.getElementById("__tip-omarchy-toast");
    if (existing) existing.remove();

    const host = document.createElement("div");
    host.id = "__tip-omarchy-toast";
    host.style.cssText =
      "position:fixed;top:16px;right:16px;z-index:2147483647;pointer-events:auto;font-family:-apple-system,BlinkMacSystemFont,'Inter',sans-serif;";

    const shadow = host.attachShadow({ mode: "closed" });
    const accent = tone === "warn" ? "#b45309" : tone === "error" ? "#b91c1c" : "#e84a24";

    shadow.innerHTML = `
      <style>
        .card {
          display: flex;
          align-items: center;
          gap: 12px;
          background: #181816;
          color: #faf9f6;
          border: 1px solid #343430;
          border-left: 3px solid ${accent};
          padding: 10px 14px;
          box-shadow: 0 8px 24px rgba(0, 0, 0, 0.28);
          max-width: 340px;
          font-size: 13px;
          line-height: 1.35;
          opacity: 0;
          transform: translateY(-6px);
          transition: opacity 150ms ease, transform 150ms ease;
        }
        .card.in { opacity: 1; transform: translateY(0); }
        .copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
        .msg { font-weight: 600; letter-spacing: -0.01em; }
        .det { font-size: 11.5px; color: #b7b5ad; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 220px; }
        button {
          background: transparent;
          color: #faf9f6;
          border: 1px solid #484842;
          padding: 4px 9px;
          font-size: 12px;
          font-weight: 500;
          cursor: pointer;
          flex: none;
        }
        button:hover { border-color: ${accent}; color: #ffffff; }
      </style>
      <div class="card" role="status" aria-live="polite">
        <div class="copy">
          <div class="msg"></div>
          ${detail ? '<div class="det"></div>' : ""}
        </div>
        ${showUndo ? '<button type="button" class="undo">Undo</button>' : ""}
      </div>
    `;

    shadow.querySelector(".msg").textContent = message;
    if (detail) shadow.querySelector(".det").textContent = detail;

    const card = shadow.querySelector(".card");
    const dismiss = () => {
      card.classList.remove("in");
      setTimeout(() => host.remove(), 170);
    };

    const timer = setTimeout(dismiss, showUndo ? 4200 : 2800);
    const undoBtn = shadow.querySelector(".undo");
    if (undoBtn) {
      undoBtn.addEventListener("click", () => {
        clearTimeout(timer);
        undoBtn.disabled = true;
        undoBtn.textContent = "Undoing…";
        try {
          api.runtime.sendMessage({ type: undoAction }, () => {
            shadow.querySelector(".msg").textContent = "Removed from The Print";
            if (shadow.querySelector(".det")) shadow.querySelector(".det").textContent = "";
            undoBtn.remove();
            setTimeout(dismiss, 1400);
          });
        } catch {
          dismiss();
        }
      });
    }

    document.documentElement.appendChild(host);
    requestAnimationFrame(() => card.classList.add("in"));
  };

  api.runtime.onMessage.addListener((msg) => {
    if (msg?.type === "TIP_SHOW_TOAST") {
      showToast(msg);
    }
  });
})();

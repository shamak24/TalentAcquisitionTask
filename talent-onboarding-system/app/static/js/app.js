// TalentFlow UI helpers
document.addEventListener("DOMContentLoaded", () => {
  if (window.lucide) window.lucide.createIcons();

  // Mobile navigation drawer
  const toggle = document.querySelector("[data-nav-toggle]");
  const setNav = (open) => {
    document.body.classList.toggle("nav-open", open);
    toggle?.setAttribute("aria-expanded", String(open));
  };
  toggle?.addEventListener("click", () => setNav(!document.body.classList.contains("nav-open")));
  document.querySelectorAll("[data-nav-close]").forEach((el) => el.addEventListener("click", () => setNav(false)));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") setNav(false); });
  window.matchMedia("(min-width: 961px)").addEventListener?.("change", (m) => { if (m.matches) setNav(false); });

  // Responsive tables: label each cell with its column header so rows can stack as cards on phones
  document.querySelectorAll("table.table").forEach((table) => {
    const heads = [...table.querySelectorAll("thead th")].map((th) => th.textContent.trim());
    if (!heads.length) return;
    table.querySelectorAll("tbody tr").forEach((tr) =>
      [...tr.children].forEach((td, i) => { if (heads[i] && !td.hasAttribute("data-label")) td.dataset.label = heads[i]; })
    );
  });

  // Auto-dismiss flash messages
  document.querySelectorAll(".flash").forEach((el) => {
    el.querySelector("button")?.addEventListener("click", () => el.remove());
    setTimeout(() => el.remove(), el.querySelector(".flash-link") || el.classList.contains("flash-error") ? 12000 : 6000);
  });

  // Tabs: <div class="tabs" data-tabs="group"><button data-tab="id">…  + .tab-panel#id
  document.querySelectorAll("[data-tabs]").forEach((bar) => {
    const buttons = bar.querySelectorAll("button[data-tab]");
    const activate = (id) => {
      buttons.forEach((b) => b.classList.toggle("on", b.dataset.tab === id));
      document.querySelectorAll(`[data-tab-group="${bar.dataset.tabs}"]`).forEach((p) =>
        p.classList.toggle("on", p.id === id)
      );
    };
    buttons.forEach((b) => b.addEventListener("click", () => activate(b.dataset.tab)));
  });

  // Confirmation dialog for consequential actions.
  //   <form data-confirm="Question?" data-confirm-ok="Label" data-confirm-danger>
  //   <button data-confirm-btn="Question?"> (only that button asks)
  const askConfirm = (message, okLabel, danger) => new Promise((resolve) => {
    if (typeof HTMLDialogElement !== "function") return resolve(window.confirm(message));
    const dlg = document.createElement("dialog");
    dlg.className = "confirm";
    dlg.innerHTML = `<p></p><div class="confirm-actions"><button type="button" class="btn" value="no">Go back</button>
      <button type="button" class="btn ${danger ? "btn-danger" : "btn-primary"}" value="yes"></button></div>`;
    dlg.querySelector("p").textContent = message;
    dlg.querySelector('[value="yes"]').textContent = okLabel || "Confirm";
    const done = (ok) => { dlg.close(); dlg.remove(); resolve(ok); };
    dlg.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => done(b.value === "yes")));
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); done(false); });
    document.body.appendChild(dlg);
    dlg.showModal();
    dlg.querySelector('[value="yes"]').focus();
  });
  document.querySelectorAll("form").forEach((f) =>
    f.addEventListener("submit", async (e) => {
      if (f.dataset.confirmed) return;
      const btn = e.submitter;
      const message = btn?.dataset.confirmBtn || f.dataset.confirm;
      if (!message) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      const ok = await askConfirm(message, btn?.dataset.confirmBtn ? null : f.dataset.confirmOk,
        f.hasAttribute("data-confirm-danger"));
      if (!ok) return;
      f.dataset.confirmed = "1";
      if (btn && btn.name) {  // keep the clicked button's name/value
        const h = document.createElement("input");
        h.type = "hidden"; h.name = btn.name; h.value = btn.value; f.appendChild(h);
      }
      f.requestSubmit ? f.requestSubmit() : f.submit();
    })
  );

  // Buttons that need a field filled first: <button data-needs="comment">
  document.querySelectorAll("button[data-needs]").forEach((b) =>
    b.addEventListener("click", (e) => {
      const field = b.form?.querySelector(`[name="${b.dataset.needs}"]`);
      if (field && !field.value.trim()) {
        e.preventDefault();
        field.setCustomValidity("Please add a short note so the new hire knows what to fix.");
        field.reportValidity();
        field.addEventListener("input", () => field.setCustomValidity(""), { once: true });
      }
    })
  );

  // Copy-to-clipboard: <button data-copy="text">
  document.querySelectorAll("[data-copy]").forEach((b) =>
    b.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(b.dataset.copy); } catch { return; }
      const label = b.innerHTML;
      b.textContent = "Copied ✓";
      setTimeout(() => { b.innerHTML = label; }, 1600);
    })
  );

  // Open a <details> when following a link to it (e.g. #schedule)
  const openTarget = (id) => {
    const el = document.getElementById(id);
    if (!el) return;
    if (el.tagName === "DETAILS") el.open = true;
    el.scrollIntoView({ behavior: "smooth", block: "start" });
    el.querySelector("input:not([type=hidden]), select")?.focus({ preventScroll: true });
  };
  document.querySelectorAll("[data-open]").forEach((a) =>
    a.addEventListener("click", (e) => { e.preventDefault(); history.replaceState(null, "", "#" + a.dataset.open); openTarget(a.dataset.open); })
  );
  if (location.hash.length > 1) {
    const el = document.getElementById(location.hash.slice(1));
    if (el?.tagName === "DETAILS") openTarget(el.id);
  }

  // Bulk selection on list pages
  document.querySelectorAll("form[data-bulk]").forEach((form) => {
    const bar = form.querySelector(".bulkbar");
    if (!bar) return;
    const boxes = [...form.querySelectorAll('input[name="ids"]')];
    const all = form.querySelector("[data-check-all]");
    const sync = () => {
      const n = boxes.filter((b) => b.checked).length;
      bar.hidden = n === 0;
      form.querySelector("[data-bulk-count]").textContent = n;
      boxes.forEach((b) => b.closest("tr")?.classList.toggle("selected", b.checked));
      if (all) { all.checked = n === boxes.length; all.indeterminate = n > 0 && n < boxes.length; }
    };
    boxes.forEach((b) => b.addEventListener("change", sync));
    all?.addEventListener("change", () => { boxes.forEach((b) => (b.checked = all.checked)); sync(); });
    form.querySelector("[data-bulk-clear]")?.addEventListener("click", () => { boxes.forEach((b) => (b.checked = false)); sync(); });
    form.addEventListener("submit", (e) => {
      const sel = form.querySelector('select[name="to_stage"]');
      if (sel.value === "rejected" && !form.dataset.confirmed) {
        e.preventDefault(); e.stopImmediatePropagation();
        const n = boxes.filter((b) => b.checked).length;
        askConfirm(`Reject ${n} candidate${n === 1 ? "" : "s"}?`, "Reject", true).then((ok) => {
          if (ok) { form.dataset.confirmed = "1"; form.submit(); }
        });
      }
    }, true);
    sync();
  });

  // Prevent double submits
  document.querySelectorAll("form").forEach((f) =>
    f.addEventListener("submit", (e) => {
      setTimeout(() => {
        if (e.defaultPrevented) return;
        f.querySelectorAll("button[type=submit], button:not([type])").forEach((b) => (b.disabled = true));
      }, 0);
    })
  );

  // Show/hide blocks based on a radio group: data-show-when="name=value"
  const syncConditional = () => {
    document.querySelectorAll("[data-show-when]").forEach((el) => {
      const [name, values] = el.dataset.showWhen.split("=");
      const checked = document.querySelector(`input[name="${name}"]:checked`);
      el.style.display = checked && values.split("|").includes(checked.value) ? "" : "none";
    });
  };
  document.querySelectorAll("input[type=radio]").forEach((r) => r.addEventListener("change", syncConditional));
  syncConditional();

  // Outbox: click a row to preview the email
  document.querySelectorAll(".mail-row").forEach((row) =>
    row.addEventListener("click", () => {
      document.querySelectorAll(".mail-row").forEach((r) => r.classList.remove("on"));
      row.classList.add("on");
      const frame = document.getElementById("mail-frame");
      frame.src = row.dataset.src;
      document.getElementById("mail-subject").textContent = row.dataset.subject;
      document.getElementById("mail-to").textContent = row.dataset.to;
    })
  );
  document.querySelector(".mail-row")?.click();
});

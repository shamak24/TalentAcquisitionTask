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
    setTimeout(() => el.remove(), 6000);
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

  // Confirm dangerous actions: <form data-confirm="Are you sure?">
  document.querySelectorAll("form[data-confirm]").forEach((f) =>
    f.addEventListener("submit", (e) => {
      if (!confirm(f.dataset.confirm)) e.preventDefault();
    })
  );

  // Prevent double submits
  document.querySelectorAll("form").forEach((f) =>
    f.addEventListener("submit", () => {
      setTimeout(() => f.querySelectorAll("button[type=submit]").forEach((b) => (b.disabled = true)), 0);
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

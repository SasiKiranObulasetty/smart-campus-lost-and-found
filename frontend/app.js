const state = {
  token: localStorage.getItem("sc_lf_token") || null,
  user: null,
  items: [],
  claims: [],
  notifications: [],
};

const CATEGORY_LABELS = {
  id_card: "ID Card",
  electronics: "Electronics",
  books: "Books",
  keys: "Keys",
  accessories: "Accessories",
  clothing: "Clothing",
  other: "Other",
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function showToast(message, type = "info") {
  const container = document.getElementById("toastContainer");
  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => toast.remove(), 3800);
}

async function apiFetch(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.token) {
    headers["Authorization"] = `Bearer ${state.token}`;
  }
  const response = await fetch(path, { ...options, headers });
  let data = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await response.json();
  }
  if (!response.ok) {
    const detail =
      typeof data?.detail === "string"
        ? data.detail
        : Array.isArray(data?.detail)
          ? data.detail.map((e) => e.msg || JSON.stringify(e)).join("; ")
          : `Request failed (${response.status})`;
    throw new Error(detail);
  }
  return data;
}

function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const active = btn.dataset.tab === tabName;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });

  if (tabName === "matches") loadMatches();
  if (tabName === "claims") loadClaims();
  if (tabName === "notifications") loadNotifications();
}

function setAuthState(token, user) {
  state.token = token;
  state.user = user;
  if (token) {
    localStorage.setItem("sc_lf_token", token);
  } else {
    localStorage.removeItem("sc_lf_token");
  }
  renderAuthHeader();
}

function renderAuthHeader() {
  const area = document.getElementById("authStatusArea");
  const reportHint = document.getElementById("reportAuthHint");
  const claimsHint = document.getElementById("claimsRoleHint");

  if (state.user) {
    const roleClass = state.user.role === "staff" ? "pill-found" : "pill-info";
    area.innerHTML = `
      <span class="pill ${roleClass}">${escapeHtml(state.user.role)}</span>
      <span style="font-size:0.86rem;font-weight:600;">${escapeHtml(state.user.full_name)}</span>
      <button type="button" class="btn btn-ghost btn-sm" id="logoutBtn">Sign Out</button>
    `;
    document.getElementById("logoutBtn").addEventListener("click", () => {
      setAuthState(null, null);
      state.claims = [];
      state.notifications = [];
      updateNotificationBadges();
      renderItems();
      renderClaims();
      renderNotifications();
      showToast("Signed out.");
    });
    reportHint.textContent = `Reporting as ${state.user.full_name} (${state.user.role})`;
    claimsHint.textContent =
      state.user.role === "staff"
        ? "Staff Verification Queue: review pending ownership claims and approve or reject."
        : "Your submitted claims and claims placed on your reported items.";
  } else {
    area.innerHTML = `<button type="button" class="btn btn-secondary btn-sm" id="openAuthModalBtn">Sign In / Register</button>`;
    document
      .getElementById("openAuthModalBtn")
      .addEventListener("click", openAuthModal);
    reportHint.textContent = "Sign in required to submit";
    claimsHint.textContent = "Sign in to view your claims or verify pending claims (staff).";
  }
}

async function loadHealth() {
  try {
    const health = await apiFetch("/health");
    document.getElementById("healthText").textContent =
      `${health.open_items_count} open items · ${health.pending_claims_count} pending claims`;
  } catch {
    document.getElementById("healthText").textContent = "API unavailable";
  }
}

async function restoreSession() {
  if (!state.token) {
    renderAuthHeader();
    return;
  }
  try {
    const user = await apiFetch("/api/auth/me");
    setAuthState(state.token, user);
  } catch {
    setAuthState(null, null);
  }
}

async function loadItems() {
  const params = new URLSearchParams();
  const q = document.getElementById("filterQuery").value.trim();
  const type = document.getElementById("filterType").value;
  const category = document.getElementById("filterCategory").value;
  const status = document.getElementById("filterStatus").value;
  if (q) params.set("q", q);
  if (type) params.set("report_type", type);
  if (category) params.set("category", category);
  if (status) params.set("status", status);

  const queryStr = params.toString() ? `?${params.toString()}` : "";
  state.items = await apiFetch(`/api/items${queryStr}`);
  renderItems();
  populateMatchItemSelector();
}

function renderItems() {
  const grid = document.getElementById("itemsGrid");
  if (!state.items.length) {
    grid.innerHTML = `<div class="empty-state">No lost or found items match your current filters.</div>`;
    return;
  }

  grid.innerHTML = state.items
    .map((item) => {
      const typeClass = item.report_type === "lost" ? "pill-lost" : "pill-found";
      const statusClass = `pill-${item.status}`;
      const tagsHtml = (item.tags || "")
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean)
        .map((t) => `<span class="tag">#${escapeHtml(t)}</span>`)
        .join("");

      const imgHtml = item.image_url
        ? `<img class="item-thumb" src="${escapeHtml(item.image_url)}" alt="${escapeHtml(item.title)}" />`
        : "";
      const hashHtml = item.image_hash
        ? `<span class="tag">hash: ${escapeHtml(item.image_hash.slice(0, 12))}...</span>`
        : "";

      const canClaim =
        item.status === "open" &&
        (!state.user || state.user.id !== item.reporter_id);
      const canToggleStatus =
        state.user &&
        (state.user.id === item.reporter_id || state.user.role === "staff") &&
        (item.status === "open" || item.status === "closed");

      return `
        <article class="item-card">
          <div class="item-card-top">
            <span class="pill ${typeClass}">${escapeHtml(item.report_type)}</span>
            <span class="pill ${statusClass}">${escapeHtml(item.status)}</span>
          </div>
          <h3 class="item-title">${escapeHtml(item.title)}</h3>
          <div class="item-meta">
            <span>${escapeHtml(CATEGORY_LABELS[item.category] || item.category)}</span>
            <span>${escapeHtml(item.location)}</span>
            <span>${escapeHtml(item.date_occurred)}</span>
          </div>
          ${imgHtml}
          <p class="item-desc">${escapeHtml(item.description)}</p>
          <div class="tag-row">${tagsHtml}${hashHtml}</div>
          <div class="item-meta">Reported by ${escapeHtml(item.reporter_name)}</div>
          <div class="item-actions">
            <button type="button" class="btn btn-secondary btn-sm" data-find-matches="${item.id}">
              Find Matches
            </button>
            ${
              canClaim
                ? `<button type="button" class="btn btn-primary btn-sm" data-claim-item="${item.id}">Submit Claim</button>`
                : ""
            }
            ${
              canToggleStatus
                ? `<button type="button" class="btn btn-ghost btn-sm" data-toggle-status="${item.id}" data-next-status="${item.status === "open" ? "closed" : "open"}">${item.status === "open" ? "Close Report" : "Reopen"}</button>`
                : ""
            }
          </div>
        </article>
      `;
    })
    .join("");

  grid.querySelectorAll("[data-find-matches]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.getAttribute("data-find-matches");
      document.getElementById("matchItemSelect").value = id;
      switchTab("matches");
    });
  });

  grid.querySelectorAll("[data-claim-item]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = Number(btn.getAttribute("data-claim-item"));
      openClaimModal(id, null);
    });
  });

  grid.querySelectorAll("[data-toggle-status]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-toggle-status");
      const nextStatus = btn.getAttribute("data-next-status");
      try {
        await apiFetch(`/api/items/${id}/status`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: nextStatus }),
        });
        showToast(`Item #${id} marked ${nextStatus}.`, "success");
        await Promise.all([loadItems(), loadHealth()]);
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
}

function populateMatchItemSelector() {
  const select = document.getElementById("matchItemSelect");
  const current = select.value;
  const openItems = state.items.filter((it) => it.status === "open");
  select.innerHTML =
    `<option value="">All Open Lost &harr; Found Pairs (System-Wide)</option>` +
    openItems
      .map(
        (it) =>
          `<option value="${it.id}">[${it.report_type.toUpperCase()}] #${it.id} ${escapeHtml(it.title)}</option>`
      )
      .join("");
  if (current && [...select.options].some((o) => o.value === current)) {
    select.value = current;
  }
}

function renderBreakdown(breakdown) {
  const tfidfPct = Math.round(breakdown.tfidf_score * 100);
  const jaccardPct = Math.round(breakdown.jaccard_score * 100);
  const metaPct = Math.round((breakdown.metadata_bonus / 0.28) * 100);
  const imgPct = Math.round((breakdown.image_hash_bonus / 0.30) * 100);
  const tokens = (breakdown.matched_tokens || [])
    .map((t) => `<span class="tag">${escapeHtml(t)}</span>`)
    .join("");

  return `
    <div class="breakdown-grid">
      <div class="metric-bar">
        <div>TF-IDF Cosine: <strong>${tfidfPct}%</strong></div>
        <div class="progress-track"><div class="progress-fill" style="width:${tfidfPct}%"></div></div>
      </div>
      <div class="metric-bar">
        <div>Token Jaccard: <strong>${jaccardPct}%</strong></div>
        <div class="progress-track"><div class="progress-fill" style="width:${jaccardPct}%"></div></div>
      </div>
      <div class="metric-bar">
        <div>Metadata Bonus: <strong>+${(breakdown.metadata_bonus * 100).toFixed(1)}%</strong></div>
        <div class="progress-track"><div class="progress-fill" style="width:${Math.min(100, metaPct)}%"></div></div>
      </div>
      <div class="metric-bar">
        <div>Image Hash Bonus: <strong>+${(breakdown.image_hash_bonus * 100).toFixed(1)}%</strong></div>
        <div class="progress-track"><div class="progress-fill" style="width:${Math.min(100, imgPct)}%"></div></div>
      </div>
    </div>
    <div class="tag-row" style="margin-top:0.65rem;">
      <span class="muted" style="align-self:center;">Reason: ${escapeHtml(breakdown.reason)}</span>
      ${tokens}
    </div>
  `;
}

async function loadMatches() {
  const container = document.getElementById("matchesList");
  const selectedId = document.getElementById("matchItemSelect").value;
  const minPct = Number(document.getElementById("matchMinScore").value || 20);
  const minScore = Math.max(0, Math.min(1, minPct / 100));

  try {
    if (selectedId) {
      const source = state.items.find((i) => String(i.id) === String(selectedId));
      const results = await apiFetch(
        `/api/items/${selectedId}/matches?min_score=${minScore}`
      );
      if (!results.length) {
        container.innerHTML = `<div class="empty-state">No open opposite-type matches met the ${minPct}% threshold.</div>`;
        return;
      }
      container.innerHTML = results
        .map((m) => {
          const confClass =
            m.confidence_pct >= 60 ? "conf-high" : m.confidence_pct >= 35 ? "conf-med" : "conf-low";
          const cand = m.candidate_item;
          const claimTargetId =
            cand.report_type === "found" ? cand.id : source ? source.id : cand.id;
          const matchedPairId =
            claimTargetId === cand.id ? (source ? source.id : null) : cand.id;
          return `
            <div class="match-card">
              <div class="match-header">
                <span class="confidence-badge ${confClass}">${m.confidence_pct}% Match Confidence</span>
                <button type="button" class="btn btn-primary btn-sm"
                        data-pair-claim="${claimTargetId}" data-pair-matched="${matchedPairId || ""}">
                  Claim Matched Item
                </button>
              </div>
              <div class="match-columns">
                ${
                  source
                    ? `<div class="match-box">
                        <span class="pill pill-${source.report_type}">${escapeHtml(source.report_type)}</span>
                        <h4>#${source.id} ${escapeHtml(source.title)}</h4>
                        <p class="muted">${escapeHtml(source.location)} · ${escapeHtml(source.date_occurred)}</p>
                        <p class="item-desc">${escapeHtml(source.description)}</p>
                      </div>`
                    : ""
                }
                <div class="match-box">
                  <span class="pill pill-${cand.report_type}">${escapeHtml(cand.report_type)}</span>
                  <h4>#${cand.id} ${escapeHtml(cand.title)}</h4>
                  <p class="muted">${escapeHtml(cand.location)} · ${escapeHtml(cand.date_occurred)}</p>
                  <p class="item-desc">${escapeHtml(cand.description)}</p>
                </div>
              </div>
              ${renderBreakdown(m.breakdown)}
            </div>
          `;
        })
        .join("");
    } else {
      const pairs = await apiFetch(`/api/matches/suggestions?min_score=${minScore}`);
      if (!pairs.length) {
        container.innerHTML = `<div class="empty-state">No Lost &harr; Found pairs met the ${minPct}% threshold.</div>`;
        return;
      }
      container.innerHTML = pairs
        .map((p) => {
          const confClass =
            p.confidence_pct >= 60 ? "conf-high" : p.confidence_pct >= 35 ? "conf-med" : "conf-low";
          return `
            <div class="match-card">
              <div class="match-header">
                <span class="confidence-badge ${confClass}">${p.confidence_pct}% Match Confidence</span>
                <button type="button" class="btn btn-primary btn-sm"
                        data-pair-claim="${p.found_item.id}" data-pair-matched="${p.lost_item.id}">
                  Claim Found Item
                </button>
              </div>
              <div class="match-columns">
                <div class="match-box">
                  <span class="pill pill-lost">LOST</span>
                  <h4>#${p.lost_item.id} ${escapeHtml(p.lost_item.title)}</h4>
                  <p class="muted">${escapeHtml(p.lost_item.location)} · ${escapeHtml(p.lost_item.date_occurred)}</p>
                  <p class="item-desc">${escapeHtml(p.lost_item.description)}</p>
                </div>
                <div class="match-box">
                  <span class="pill pill-found">FOUND</span>
                  <h4>#${p.found_item.id} ${escapeHtml(p.found_item.title)}</h4>
                  <p class="muted">${escapeHtml(p.found_item.location)} · ${escapeHtml(p.found_item.date_occurred)}</p>
                  <p class="item-desc">${escapeHtml(p.found_item.description)}</p>
                </div>
              </div>
              ${renderBreakdown(p.breakdown)}
            </div>
          `;
        })
        .join("");
    }

    container.querySelectorAll("[data-pair-claim]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const itemId = Number(btn.getAttribute("data-pair-claim"));
        const matchedRaw = btn.getAttribute("data-pair-matched");
        const matchedId = matchedRaw ? Number(matchedRaw) : null;
        openClaimModal(itemId, matchedId);
      });
    });
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function loadClaims() {
  const container = document.getElementById("claimsList");
  if (!state.user) {
    container.innerHTML = `<div class="empty-state">Sign in as a student or staff member to view and manage claims.</div>`;
    return;
  }

  const statusFilter = document.getElementById("claimStatusFilter").value;
  const query = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : "";
  try {
    state.claims = await apiFetch(`/api/claims${query}`);
    renderClaims();
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderClaims() {
  const container = document.getElementById("claimsList");
  if (!state.user) {
    container.innerHTML = `<div class="empty-state">Sign in as a student or staff member to view and manage claims.</div>`;
    return;
  }
  if (!state.claims.length) {
    container.innerHTML = `<div class="empty-state">No claims found for the selected filter.</div>`;
    return;
  }

  const isStaff = state.user.role === "staff";
  container.innerHTML = state.claims
    .map((c) => {
      const reviewSection =
        isStaff && c.status === "pending"
          ? `
            <div class="staff-review-box">
              <input type="text" id="reviewNote-${c.id}" placeholder="Optional staff verification notes..." />
              <button type="button" class="btn btn-success btn-sm" data-verify-claim="${c.id}" data-decision="approved">
                Approve Claim
              </button>
              <button type="button" class="btn btn-danger btn-sm" data-verify-claim="${c.id}" data-decision="rejected">
                Reject Claim
              </button>
            </div>
          `
          : c.review_notes
            ? `<p class="muted" style="margin-top:0.5rem;"><strong>Staff Review (${escapeHtml(c.reviewer_name || "Staff")}):</strong> ${escapeHtml(c.review_notes)}</p>`
            : "";

      return `
        <div class="claim-card">
          <div class="item-card-top">
            <div>
              <strong>Claim #${c.id}</strong> on
              <span class="pill pill-${escapeHtml(c.item_report_type)}">${escapeHtml(c.item_report_type)}</span>
              <strong>${escapeHtml(c.item_title)}</strong>
            </div>
            <span class="pill pill-${escapeHtml(c.status)}">${escapeHtml(c.status)}</span>
          </div>
          <p class="muted" style="margin:0.4rem 0;">
            Claimant: ${escapeHtml(c.claimant_name)} (${escapeHtml(c.claimant_email)})
            ${c.matched_item_id ? ` · Linked Lost/Found Match #${c.matched_item_id}` : ""}
          </p>
          <p class="item-desc"><strong>Ownership Proof:</strong> ${escapeHtml(c.proof_details)}</p>
          ${c.contact_note ? `<p class="muted" style="margin-top:0.35rem;"><strong>Contact Note:</strong> ${escapeHtml(c.contact_note)}</p>` : ""}
          ${reviewSection}
        </div>
      `;
    })
    .join("");

  container.querySelectorAll("[data-verify-claim]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const claimId = btn.getAttribute("data-verify-claim");
      const decision = btn.getAttribute("data-decision");
      const notesInput = document.getElementById(`reviewNote-${claimId}`);
      const review_notes = notesInput ? notesInput.value.trim() : "";

      try {
        await apiFetch(`/api/claims/${claimId}/verify`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ decision, review_notes }),
        });
        showToast(`Claim #${claimId} ${decision}.`, "success");
        await Promise.all([loadClaims(), loadItems(), loadNotifications(), loadHealth()]);
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
}

async function loadNotifications() {
  const container = document.getElementById("notificationsList");
  if (!state.user) {
    container.innerHTML = `<div class="empty-state">Sign in to view match alerts and claim verification updates.</div>`;
    updateNotificationBadges();
    return;
  }

  const unreadOnly = document.getElementById("notifUnreadOnly").checked;
  const query = unreadOnly ? "?unread_only=true" : "";
  try {
    state.notifications = await apiFetch(`/api/notifications${query}`);
    renderNotifications();
    updateNotificationBadges();
  } catch (err) {
    showToast(err.message, "error");
  }
}

function updateNotificationBadges() {
  const unreadCount = state.notifications.filter((n) => !n.is_read).length;
  document.getElementById("unreadBadge").textContent = String(unreadCount);
  document.getElementById("tabNotifCount").textContent = String(unreadCount);
}

function renderNotifications() {
  const container = document.getElementById("notificationsList");
  if (!state.user) {
    container.innerHTML = `<div class="empty-state">Sign in to view match alerts and claim verification updates.</div>`;
    return;
  }
  if (!state.notifications.length) {
    container.innerHTML = `<div class="empty-state">No notifications yet.</div>`;
    return;
  }

  container.innerHTML = state.notifications
    .map((n) => {
      const dateStr = new Date(n.created_at).toLocaleString();
      return `
        <div class="notif-card ${n.is_read ? "" : "unread"}">
          <div class="item-card-top">
            <strong>${escapeHtml(n.title)}</strong>
            <span class="pill ${n.is_read ? "pill-resolved" : "pill-info"}">${n.is_read ? "Read" : "Unread"}</span>
          </div>
          <p class="item-desc" style="margin:0.4rem 0;">${escapeHtml(n.message)}</p>
          <div class="item-card-top">
            <span class="muted">${escapeHtml(n.event_type)} · ${escapeHtml(dateStr)}</span>
            ${
              n.is_read
                ? ""
                : `<button type="button" class="btn btn-ghost btn-sm" data-mark-read="${n.id}">Mark Read</button>`
            }
          </div>
        </div>
      `;
    })
    .join("");

  container.querySelectorAll("[data-mark-read]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-mark-read");
      try {
        await apiFetch(`/api/notifications/${id}/read`, { method: "PATCH" });
        await loadNotifications();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
}

function openAuthModal() {
  document.getElementById("authModal").classList.remove("hidden");
}

function closeAuthModal() {
  document.getElementById("authModal").classList.add("hidden");
}

function openClaimModal(itemId, matchedItemId) {
  if (!state.user) {
    showToast("Please sign in first to submit a claim.", "error");
    openAuthModal();
    return;
  }
  const item = state.items.find((i) => i.id === itemId);
  document.getElementById("claimItemId").value = String(itemId);
  document.getElementById("claimMatchedItemId").value = matchedItemId ? String(matchedItemId) : "";
  document.getElementById("claimTargetSummary").textContent = item
    ? `Claiming [${item.report_type.toUpperCase()}] #${item.id}: ${item.title}`
    : `Claiming Item #${itemId}`;
  document.getElementById("claimProof").value = "";
  document.getElementById("claimContact").value = "";
  document.getElementById("claimModal").classList.remove("hidden");
}

function closeClaimModal() {
  document.getElementById("claimModal").classList.add("hidden");
}

function wireEvents() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.getElementById("notifShortcutBtn").addEventListener("click", () => {
    switchTab("notifications");
  });

  document.getElementById("applyFiltersBtn").addEventListener("click", () => {
    loadItems().catch((err) => showToast(err.message, "error"));
  });

  document.getElementById("resetFiltersBtn").addEventListener("click", () => {
    document.getElementById("filterQuery").value = "";
    document.getElementById("filterType").value = "";
    document.getElementById("filterCategory").value = "";
    document.getElementById("filterStatus").value = "";
    loadItems().catch((err) => showToast(err.message, "error"));
  });

  document.getElementById("refreshMatchesBtn").addEventListener("click", loadMatches);
  document.getElementById("matchItemSelect").addEventListener("change", loadMatches);
  document.getElementById("refreshClaimsBtn").addEventListener("click", loadClaims);
  document.getElementById("claimStatusFilter").addEventListener("change", loadClaims);
  document.getElementById("refreshNotifsBtn").addEventListener("click", loadNotifications);
  document.getElementById("notifUnreadOnly").addEventListener("change", loadNotifications);

  document.getElementById("markAllReadBtn").addEventListener("click", async () => {
    if (!state.user) return;
    try {
      await apiFetch("/api/notifications/read-all", { method: "POST" });
      await loadNotifications();
      showToast("All notifications marked as read.", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Auth modal
  document.getElementById("closeAuthModalBtn").addEventListener("click", closeAuthModal);
  document.getElementById("authModalBackdrop").addEventListener("click", closeAuthModal);
  document.getElementById("closeClaimModalBtn").addEventListener("click", closeClaimModal);
  document.getElementById("claimModalBackdrop").addEventListener("click", closeClaimModal);

  document.getElementById("showLoginFormBtn").addEventListener("click", () => {
    document.getElementById("showLoginFormBtn").classList.add("active");
    document.getElementById("showRegisterFormBtn").classList.remove("active");
    document.getElementById("loginForm").classList.remove("hidden");
    document.getElementById("registerForm").classList.add("hidden");
  });

  document.getElementById("showRegisterFormBtn").addEventListener("click", () => {
    document.getElementById("showRegisterFormBtn").classList.add("active");
    document.getElementById("showLoginFormBtn").classList.remove("active");
    document.getElementById("registerForm").classList.remove("hidden");
    document.getElementById("loginForm").classList.add("hidden");
  });

  document.querySelectorAll("[data-demo-email]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("showLoginFormBtn").click();
      document.getElementById("loginEmail").value = btn.getAttribute("data-demo-email");
      document.getElementById("loginPassword").value = btn.getAttribute("data-demo-pass");
    });
  });

  document.getElementById("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const result = await apiFetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: document.getElementById("loginEmail").value,
          password: document.getElementById("loginPassword").value,
        }),
      });
      setAuthState(result.access_token, result.user);
      closeAuthModal();
      showToast(`Signed in as ${result.user.full_name}.`, "success");
      await Promise.all([loadItems(), loadClaims(), loadNotifications(), loadHealth()]);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("registerForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const result = await apiFetch("/api/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          full_name: document.getElementById("regName").value,
          email: document.getElementById("regEmail").value,
          campus_id: document.getElementById("regCampusId").value,
          role: document.getElementById("regRole").value,
          password: document.getElementById("regPassword").value,
        }),
      });
      setAuthState(result.access_token, result.user);
      closeAuthModal();
      showToast(`Welcome, ${result.user.full_name}!`, "success");
      await Promise.all([loadItems(), loadClaims(), loadNotifications(), loadHealth()]);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("reportForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.user) {
      showToast("Please sign in before reporting an item.", "error");
      openAuthModal();
      return;
    }

    const fileInput = document.getElementById("reportFile");
    const hasFile = fileInput.files && fileInput.files.length > 0;

    try {
      let created;
      if (hasFile) {
        const formData = new FormData();
        formData.append("report_type", document.getElementById("reportType").value);
        formData.append("category", document.getElementById("reportCategory").value);
        formData.append("title", document.getElementById("reportTitle").value);
        formData.append("location", document.getElementById("reportLocation").value);
        formData.append("date_occurred", document.getElementById("reportDate").value);
        formData.append("tags", document.getElementById("reportTags").value);
        formData.append("description", document.getElementById("reportDescription").value);
        const manualHash = document.getElementById("reportImageHash").value.trim();
        if (manualHash) formData.append("image_hash", manualHash);
        formData.append("file", fileInput.files[0]);

        created = await apiFetch("/api/items/upload", {
          method: "POST",
          body: formData,
        });
      } else {
        created = await apiFetch("/api/items", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            report_type: document.getElementById("reportType").value,
            category: document.getElementById("reportCategory").value,
            title: document.getElementById("reportTitle").value,
            location: document.getElementById("reportLocation").value,
            date_occurred: document.getElementById("reportDate").value,
            tags: document.getElementById("reportTags").value,
            description: document.getElementById("reportDescription").value,
            image_hash: document.getElementById("reportImageHash").value.trim() || null,
          }),
        });
      }

      document.getElementById("reportForm").reset();
      document.getElementById("reportDate").value = new Date().toISOString().slice(0, 10);
      showToast(`Report #${created.id} submitted! Checking matches...`, "success");
      await Promise.all([loadItems(), loadNotifications(), loadHealth()]);
      document.getElementById("matchItemSelect").value = String(created.id);
      switchTab("matches");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("claimForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const item_id = Number(document.getElementById("claimItemId").value);
    const matchedRaw = document.getElementById("claimMatchedItemId").value;
    const matched_item_id = matchedRaw ? Number(matchedRaw) : null;

    try {
      const created = await apiFetch("/api/claims", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          item_id,
          matched_item_id,
          proof_details: document.getElementById("claimProof").value,
          contact_note: document.getElementById("claimContact").value,
        }),
      });
      closeClaimModal();
      showToast(`Claim #${created.id} submitted for staff verification.`, "success");
      await Promise.all([loadClaims(), loadNotifications(), loadHealth()]);
      switchTab("claims");
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

async function init() {
  const todayStr = new Date().toISOString().slice(0, 10);
  const dateInput = document.getElementById("reportDate");
  dateInput.value = todayStr;
  dateInput.max = todayStr;

  wireEvents();
  await restoreSession();
  await Promise.all([loadHealth(), loadItems()]);
  if (state.user) {
    await Promise.all([loadClaims(), loadNotifications()]);
  }
}

init();

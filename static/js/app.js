/* pppixiv Studio Gallery — Zero-build ES6+ Frontend */
(() => {
    "use strict";

    const MODE_META = {
        ranking: { placeholder: "Browse Pixiv rankings — select a category on the right", cta: "Load Ranking", needsInput: false },
        search: { placeholder: "Search tags or keywords (e.g. landscape, eva)...", cta: "Search", needsInput: true },
        uid: { placeholder: "Enter numeric Artist UID (e.g. 17089321)...", cta: "Load Artist", needsInput: true },
        illust_id: { placeholder: "Enter numeric Artwork ID (e.g. 59580629)...", cta: "Lookup", needsInput: true },
        bookmarks: { placeholder: "Optional user UID (leave blank for your own bookmarks)...", cta: "Load Bookmarks", needsInput: false },
        following: { placeholder: "Latest artworks from artists you follow", cta: "Refresh Feed", needsInput: false },
        vault: { placeholder: "Filter downloaded artworks by title, artist, tag, or ID...", cta: "Filter Vault", needsInput: false },
    };

    const state = {
        mode: "ranking",
        authenticated: false,
        user: null,
        items: [],
        visibleItems: [],
        selected: new Set(),
        lastSelectedIdx: -1,
        nextCursor: null,
        loading: false,
        lightboxIdx: -1,
        lightboxPage: 0,
        pkceSessionId: "",
        tasks: new Map(),
        streams: new Map(),
        prefs: {
            theme: localStorage.getItem("pppixiv_theme") || "dark",
            blurR18: localStorage.getItem("pppixiv_blur_r18") !== "false",
            hideAi: localStorage.getItem("pppixiv_hide_ai") === "true",
            density: localStorage.getItem("pppixiv_density") || "balanced",
        },
    };

    const el = (id) => document.getElementById(id);

    const DOM = {
        modeNav: el("mode-nav"),
        authBtn: el("auth-btn"),
        authDot: el("auth-dot"),
        authLabel: el("auth-label"),
        queueBtn: el("queue-btn"),
        queueBadge: el("queue-badge"),
        themeBtn: el("theme-btn"),
        themeSun: el("theme-icon-sun"),
        themeMoon: el("theme-icon-moon"),
        searchForm: el("search-form"),
        searchInput: el("search-input"),
        searchSubmit: el("search-submit"),
        ctxRanking: el("ctx-ranking"),
        ctxSearch: el("ctx-search"),
        ctxRestrict: el("ctx-restrict"),
        rankingMode: el("ranking-mode"),
        searchTarget: el("search-target"),
        searchSort: el("search-sort"),
        searchDuration: el("search-duration"),
        restrictSelect: el("restrict-select"),
        trendingStrip: el("trending-strip"),
        trendingTags: el("trending-tags"),
        vaultStats: el("vault-stats"),
        statArtworks: el("stat-artworks"),
        statPages: el("stat-pages"),
        statArtists: el("stat-artists"),
        vaultRefreshBtn: el("vault-refresh-btn"),
        resultMeta: el("result-meta"),
        filterBookmarks: el("filter-bookmarks"),
        filterOrientation: el("filter-orientation"),
        filterMedia: el("filter-media"),
        filterSort: el("filter-sort"),
        toggleR18: el("toggle-r18"),
        toggleAi: el("toggle-ai"),
        selectAllBtn: el("select-all-btn"),
        masonryGrid: el("masonry-grid"),
        skeletonGrid: el("skeleton-grid"),
        emptyState: el("empty-state"),
        emptyTitle: el("empty-title"),
        emptyDesc: el("empty-desc"),
        emptyCta: el("empty-cta"),
        loadMoreWrap: el("load-more-wrap"),
        loadMoreBtn: el("load-more-btn"),
        batchDock: el("batch-dock"),
        batchCount: el("batch-count"),
        batchClearBtn: el("batch-clear-btn"),
        batchDownloadBtn: el("batch-download-btn"),
        lightbox: el("lightbox"),
        lbBackdrop: el("lightbox-backdrop"),
        lbClose: el("lb-close"),
        lbPrev: el("lb-prev"),
        lbNext: el("lb-next"),
        lbImg: el("lb-img"),
        lbPageControls: el("lb-page-controls"),
        lbPagePrev: el("lb-page-prev"),
        lbPageNext: el("lb-page-next"),
        lbPageIndicator: el("lb-page-indicator"),
        lbBadges: el("lb-badges"),
        lbTitle: el("lb-title"),
        lbArtist: el("lb-artist"),
        lbAvatar: el("lb-avatar"),
        lbArtistName: el("lb-artist-name"),
        lbArtistId: el("lb-artist-id"),
        lbMetrics: el("lb-metrics"),
        lbStrip: el("lb-strip"),
        lbTags: el("lb-tags"),
        lbDownloadBtn: el("lb-download-btn"),
        lbSelectBtn: el("lb-select-btn"),
        lbPixivLink: el("lb-pixiv-link"),
        lbDeleteBtn: el("lb-delete-btn"),
        drawerOverlay: el("drawer-overlay"),
        queueDrawer: el("queue-drawer"),
        drawerClose: el("drawer-close"),
        queueSubtitle: el("queue-subtitle"),
        queueBody: el("queue-body"),
        authModal: el("auth-modal"),
        authModalClose: el("auth-modal-close"),
        authModalStatus: el("auth-modal-status"),
        tabPkce: el("tab-pkce"),
        tabToken: el("tab-token"),
        pkceStartBtn: el("pkce-start-btn"),
        pkceLoginLink: el("pkce-login-link"),
        pkceCodeInput: el("pkce-code-input"),
        pkceExchangeBtn: el("pkce-exchange-btn"),
        tokenInput: el("token-input"),
        tokenSaveBtn: el("token-save-btn"),
        toastStack: el("toast-stack"),
    };

    function escapeHtml(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function proxyUrl(raw) {
        if (!raw) return "";
        if (raw.startsWith("/Illusts/") || raw.startsWith("/api/")) return raw;
        return `/api/proxyImage?url=${encodeURIComponent(raw)}`;
    }

    function localFileUrl(rel) {
        if (!rel) return "";
        const encoded = String(rel).split("/").map(encodeURIComponent).join("/");
        return `/Illusts/${encoded}`;
    }

    function formatNum(n) {
        const num = Number(n || 0);
        if (num >= 1000000) return `${(num / 1000000).toFixed(1)}M`;
        if (num >= 1000) return `${(num / 1000).toFixed(1)}k`;
        return String(num);
    }

    function toast(message, type = "info") {
        const node = document.createElement("div");
        node.className = `toast ${type}`;
        node.textContent = message;
        DOM.toastStack.appendChild(node);
        setTimeout(() => {
            node.style.opacity = "0";
            node.style.transform = "translateX(14px)";
            setTimeout(() => node.remove(), 220);
        }, 3200);
    }

    async function apiJson(url, options = {}) {
        const opts = { ...options };
        if (opts.json !== undefined) {
            opts.method = opts.method || "POST";
            opts.headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
            opts.body = JSON.stringify(opts.json);
            delete opts.json;
        }
        const resp = await fetch(url, opts);
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok && data.status !== 0) {
            throw new Error(data.message || `Request failed (${resp.status})`);
        }
        return data;
    }

    function applyTheme() {
        document.documentElement.setAttribute("data-theme", state.prefs.theme);
        const isDark = state.prefs.theme === "dark";
        DOM.themeSun.hidden = !isDark;
        DOM.themeMoon.hidden = isDark;
    }

    function applyDensity() {
        DOM.masonryGrid.className = `masonry-grid density-${state.prefs.density}`;
        document.querySelectorAll(".density-btn").forEach((btn) => {
            btn.classList.toggle("active", btn.dataset.density === state.prefs.density);
        });
    }

    function updateAuthUI(statusObj) {
        state.authenticated = Boolean(statusObj && statusObj.authenticated);
        state.user = (statusObj && statusObj.user) || null;
        DOM.authDot.classList.toggle("connected", state.authenticated);
        if (state.authenticated) {
            DOM.authLabel.textContent = (state.user && state.user.name) || "Connected";
        } else {
            DOM.authLabel.textContent = "Connect";
        }
        if (statusObj && statusObj.stats) {
            DOM.statArtworks.textContent = formatNum(statusObj.stats.artworks);
            DOM.statPages.textContent = formatNum(statusObj.stats.pages);
            DOM.statArtists.textContent = formatNum(statusObj.stats.artists);
        }
    }

    function setMode(mode, { triggerFetch = false } = {}) {
        state.mode = mode;
        state.nextCursor = null;
        state.selected.clear();
        state.lastSelectedIdx = -1;
        updateBatchDock();

        document.querySelectorAll(".nav-pill").forEach((btn) => {
            btn.classList.toggle("active", btn.dataset.mode === mode);
        });

        const meta = MODE_META[mode] || MODE_META.ranking;
        DOM.searchInput.placeholder = meta.placeholder;
        DOM.searchSubmit.textContent = meta.cta;
        DOM.ctxRanking.hidden = mode !== "ranking";
        DOM.ctxSearch.hidden = mode !== "search";
        DOM.ctxRestrict.hidden = !(mode === "bookmarks" || mode === "following");
        DOM.vaultStats.hidden = mode !== "vault";
        DOM.trendingStrip.hidden = !(mode === "ranking" || mode === "search") || DOM.trendingTags.children.length === 0;

        if (triggerFetch) {
            executeSearch(false);
        }
    }

    function showSkeletons(show) {
        DOM.skeletonGrid.hidden = !show;
        if (show && !DOM.skeletonGrid.children.length) {
            const heights = [240, 320, 210, 290, 260, 340, 220, 300, 250, 280];
            DOM.skeletonGrid.innerHTML = heights.map((h) => `<div class="skeleton-card" style="height:${h}px"></div>`).join("");
        }
    }

    function showEmpty(title, desc, showConnectCta = false) {
        DOM.emptyTitle.textContent = title;
        DOM.emptyDesc.textContent = desc;
        DOM.emptyCta.hidden = !showConnectCta;
        DOM.emptyState.hidden = false;
    }

    function getFilteredItems() {
        const minBm = Number(DOM.filterBookmarks.value || 0);
        const shape = DOM.filterOrientation.value;
        const media = DOM.filterMedia.value;
        const sortBy = DOM.filterSort.value;

        let list = state.items.filter((item) => {
            if (state.mode !== "vault") {
                if (state.prefs.hideAi && Number(item.illust_ai_type) === 2) return false;
                if (minBm > 0 && Number(item.total_bookmarks || 0) < minBm) return false;
            }
            if (shape !== "all" && item.width > 0 && item.height > 0) {
                const ratio = item.width / item.height;
                if (shape === "portrait" && ratio >= 0.95) return false;
                if (shape === "landscape" && ratio <= 1.05) return false;
                if (shape === "square" && (ratio < 0.95 || ratio > 1.05)) return false;
            }
            if (media === "single" && (item.type === "ugoira" || Number(item.page_count || 1) > 1)) return false;
            if (media === "manga" && Number(item.page_count || 1) <= 1) return false;
            if (media === "ugoira" && item.type !== "ugoira") return false;
            return true;
        });

        if (sortBy === "bookmarks_desc") {
            list = [...list].sort((a, b) => Number(b.total_bookmarks || 0) - Number(a.total_bookmarks || 0));
        } else if (sortBy === "views_desc") {
            list = [...list].sort((a, b) => Number(b.total_view || 0) - Number(a.total_view || 0));
        } else if (sortBy === "newest") {
            list = [...list].sort((a, b) => String(b.create_date || b.downloaded_at || "").localeCompare(String(a.create_date || a.downloaded_at || "")));
        }
        return list;
    }

    function renderGallery() {
        state.visibleItems = getFilteredItems();
        DOM.emptyState.hidden = true;

        if (state.visibleItems.length === 0) {
            DOM.masonryGrid.innerHTML = "";
            DOM.resultMeta.textContent = "0 artworks";
            if (!state.authenticated && state.mode !== "vault") {
                showEmpty("Connect Pixiv to start browsing", "Configure your OAuth refresh token once — no browser driver required.", true);
            } else if (state.mode === "vault") {
                showEmpty("Your local Vault is empty", "Download artworks from Discover or Search and they will appear here for offline browsing.", false);
            } else {
                showEmpty("No matching artworks", "Try relaxing your filters or searching another keyword.", false);
            }
            return;
        }

        const totalLabel = state.visibleItems.length === state.items.length
            ? `${state.visibleItems.length} artworks`
            : `${state.visibleItems.length} of ${state.items.length} shown`;
        DOM.resultMeta.textContent = totalLabel;

        const html = state.visibleItems.map((item, idx) => {
            const isSelected = state.selected.has(item.id);
            const isR18 = Number(item.x_restrict || 0) > 0;
            const isAi = Number(item.illust_ai_type || 0) === 2;
            const isBlurred = isR18 && state.prefs.blurR18;
            const isVault = state.mode === "vault";
            const imgSrc = isVault ? localFileUrl(item.primary_file) : proxyUrl(item.preview_url || item.medium_url || item.large_url);
            const artistName = isVault ? (item.author_name || "Unknown") : ((item.user && item.user.name) || "Unknown");
            const pageCount = Number(item.page_count || 1);

            const badges = [];
            if (item.type === "ugoira") badges.push('<span class="micro-badge ugoira">GIF</span>');
            else if (pageCount > 1) badges.push(`<span class="micro-badge">${pageCount}P</span>`);
            if (isR18) badges.push('<span class="micro-badge r18">R-18</span>');
            if (isAi) badges.push('<span class="micro-badge ai">AI</span>');
            if (!isVault && item.already_downloaded) badges.push('<span class="micro-badge saved">Saved</span>');

            const aspectStyle = item.width > 0 && item.height > 0 ? `style="aspect-ratio:${item.width}/${item.height}"` : "";

            return `
                <article class="art-card ${isSelected ? "selected" : ""} ${isBlurred ? "is-blurred" : ""}" data-idx="${idx}" data-id="${item.id}">
                    <button class="card-select" type="button" data-action="select" aria-label="Select ${escapeHtml(item.title)}">
                        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
                            <polyline points="20 6 9 17 4 12"/>
                        </svg>
                    </button>
                    <div class="art-badges">${badges.join("")}</div>
                    <div class="art-media" ${aspectStyle}>
                        <img src="${escapeHtml(imgSrc)}" alt="${escapeHtml(item.title)}" loading="lazy" decoding="async">
                    </div>
                    <div class="art-overlay">
                        <div class="art-title">${escapeHtml(item.title)}</div>
                        <div class="art-sub">
                            <span class="art-artist">${escapeHtml(artistName)}</span>
                            ${item.total_bookmarks ? `<span class="art-likes">♥ ${formatNum(item.total_bookmarks)}</span>` : ""}
                        </div>
                    </div>
                </article>
            `;
        }).join("");

        DOM.masonryGrid.innerHTML = html;
        DOM.loadMoreWrap.hidden = !state.nextCursor;
        updateSelectAllButton();
    }

    function updateSelectAllButton() {
        const allSelected = state.visibleItems.length > 0 && state.visibleItems.every((it) => state.selected.has(it.id));
        DOM.selectAllBtn.textContent = allSelected ? "Clear All" : "Select All";
    }

    function updateBatchDock() {
        const count = state.selected.size;
        DOM.batchCount.textContent = String(count);
        DOM.batchDock.hidden = count === 0 || state.mode === "vault";
        updateSelectAllButton();
    }

    function toggleSelect(idx, shiftKey = false) {
        const item = state.visibleItems[idx];
        if (!item) return;

        if (shiftKey && state.lastSelectedIdx >= 0) {
            const start = Math.min(state.lastSelectedIdx, idx);
            const end = Math.max(state.lastSelectedIdx, idx);
            for (let i = start; i <= end; i += 1) {
                state.selected.add(state.visibleItems[i].id);
            }
        } else if (state.selected.has(item.id)) {
            state.selected.delete(item.id);
        } else {
            state.selected.add(item.id);
        }
        state.lastSelectedIdx = idx;

        document.querySelectorAll(".art-card").forEach((card) => {
            const id = Number(card.dataset.id);
            card.classList.toggle("selected", state.selected.has(id));
        });
        updateBatchDock();
    }

    async function loadTrendingTags() {
        try {
            const data = await apiJson("/getTrendingTags");
            if (data.status !== 1 || !Array.isArray(data.list) || !data.list.length) return;
            DOM.trendingTags.innerHTML = data.list.slice(0, 24).map((t) => {
                const sub = t.translated_tag ? `<span class="tag-sub">${escapeHtml(t.translated_tag)}</span>` : "";
                const thumb = t.preview_url ? `<img src="${escapeHtml(proxyUrl(t.preview_url))}" alt="" loading="lazy">` : "";
                return `<button class="tag-chip" type="button" data-tag="${escapeHtml(t.tag)}">${thumb}<span>${escapeHtml(t.tag)}</span>${sub}</button>`;
            }).join("");
            if (state.mode === "ranking" || state.mode === "search") {
                DOM.trendingStrip.hidden = false;
            }
        } catch {
            // Silent when unauthenticated
        }
    }

    async function executeSearch(append = false) {
        if (state.loading) return;
        const rawInput = DOM.searchInput.value.trim();

        if (!append && MODE_META[state.mode].needsInput && !rawInput) {
            toast("Enter a value to search.", "info");
            DOM.searchInput.focus();
            return;
        }

        state.loading = true;
        if (!append) {
            DOM.masonryGrid.innerHTML = "";
            DOM.emptyState.hidden = true;
            DOM.loadMoreWrap.hidden = true;
            showSkeletons(true);
            state.items = [];
            state.selected.clear();
            updateBatchDock();
        } else {
            DOM.loadMoreBtn.disabled = true;
            DOM.loadMoreBtn.textContent = "Loading...";
        }

        try {
            let data = null;
            if (state.mode === "ranking") {
                data = await apiJson("/getIllustRanking", {
                    json: { mode: DOM.rankingMode.value, offset: append ? (state.nextCursor || 0) : 0 },
                });
                state.nextCursor = data.next_offset ?? null;
            } else if (state.mode === "search") {
                data = await apiJson("/searchIllust", {
                    json: {
                        word: rawInput,
                        search_target: DOM.searchTarget.value,
                        sort: DOM.searchSort.value,
                        duration: DOM.searchDuration.value || null,
                        offset: append ? (state.nextCursor || 0) : 0,
                    },
                });
                state.nextCursor = data.next_offset ?? null;
            } else if (state.mode === "uid") {
                data = await apiJson("/getIllustListByUid", {
                    json: { uid: rawInput, offset: append ? (state.nextCursor || 0) : 0, fetch_all: true },
                });
                state.nextCursor = data.next_offset ?? null;
            } else if (state.mode === "illust_id") {
                data = await apiJson("/getIllustDownloadUrl", { json: { illust_id: rawInput } });
                state.nextCursor = null;
            } else if (state.mode === "bookmarks") {
                data = await apiJson("/getUserBookmarks", {
                    json: {
                        uid: rawInput || null,
                        restrict: DOM.restrictSelect.value,
                        max_bookmark_id: append ? (state.nextCursor || null) : null,
                    },
                });
                state.nextCursor = data.next_max_bookmark_id ?? null;
            } else if (state.mode === "following") {
                data = await apiJson("/getUserFollowing", {
                    json: {
                        restrict: DOM.restrictSelect.value,
                        offset: append ? (state.nextCursor || 0) : 0,
                    },
                });
                state.nextCursor = data.next_offset ?? null;
            } else if (state.mode === "vault") {
                const offset = append ? state.items.length : 0;
                const q = encodeURIComponent(rawInput);
                const res = await apiJson(`/api/history?q=${q}&limit=60&offset=${offset}`);
                if (res.stats) updateAuthUI({ authenticated: state.authenticated, user: state.user, stats: res.stats });
                const newItems = res.items || [];
                state.items = append ? [...state.items, ...newItems] : newItems;
                state.nextCursor = state.items.length < Number(res.total || 0) ? state.items.length : null;
                renderGallery();
                return;
            }

            if (data && data.status === 1 && Array.isArray(data.list)) {
                const incoming = data.list;
                if (append) {
                    const existing = new Set(state.items.map((x) => x.id));
                    state.items.push(...incoming.filter((x) => !existing.has(x.id)));
                } else {
                    state.items = incoming;
                }
                renderGallery();
            } else {
                const msg = (data && data.message) || "No results returned.";
                state.nextCursor = null;
                renderGallery();
                if (!state.authenticated) {
                    showEmpty("Connect Pixiv to start browsing", msg, true);
                } else {
                    toast(msg.replace(/^Get error\.\.\.\s*/i, ""), "info");
                }
            }
        } catch (err) {
            toast(err.message || "Request failed.", "error");
            renderGallery();
        } finally {
            state.loading = false;
            showSkeletons(false);
            DOM.loadMoreBtn.disabled = false;
            DOM.loadMoreBtn.textContent = "Load more artworks";
            DOM.loadMoreWrap.hidden = !state.nextCursor;
        }
    }

    function openLightbox(idx) {
        if (idx < 0 || idx >= state.visibleItems.length) return;
        state.lightboxIdx = idx;
        state.lightboxPage = 0;
        DOM.lightbox.hidden = false;
        document.body.style.overflow = "hidden";
        renderLightbox();
    }

    function closeLightbox() {
        DOM.lightbox.hidden = true;
        state.lightboxIdx = -1;
        document.body.style.overflow = "";
    }

    function getItemPages(item) {
        if (state.mode === "vault") {
            return (item.files || []).map(localFileUrl);
        }
        const originals = Array.isArray(item.original_urls) && item.original_urls.length
            ? item.original_urls
            : [item.large_url || item.preview_url];
        return originals.map(proxyUrl);
    }

    function renderLightbox() {
        const item = state.visibleItems[state.lightboxIdx];
        if (!item) return;

        const isVault = state.mode === "vault";
        const pages = getItemPages(item);
        const safePage = Math.max(0, Math.min(pages.length - 1, state.lightboxPage));
        state.lightboxPage = safePage;

        DOM.lbImg.src = pages[safePage] || "";
        DOM.lbImg.alt = item.title || "";
        DOM.lbPageControls.hidden = pages.length <= 1;
        DOM.lbPageIndicator.textContent = `${safePage + 1} / ${pages.length}`;

        const badges = [];
        if (item.type === "ugoira") badges.push('<span class="micro-badge ugoira">Ugoira</span>');
        if (pages.length > 1) badges.push(`<span class="micro-badge">${pages.length} pages</span>`);
        if (Number(item.x_restrict || 0) > 0) badges.push('<span class="micro-badge r18">R-18</span>');
        if (Number(item.illust_ai_type || 0) === 2) badges.push('<span class="micro-badge ai">AI</span>');
        if (item.already_downloaded || isVault) badges.push('<span class="micro-badge saved">Saved</span>');
        DOM.lbBadges.innerHTML = badges.join("");

        DOM.lbTitle.textContent = item.title || `Artwork #${item.id}`;
        const artistName = isVault ? (item.author_name || "Unknown") : ((item.user && item.user.name) || "Unknown");
        const artistId = isVault ? item.author_id : (item.user && item.user.id);
        DOM.lbArtistName.textContent = artistName;
        DOM.lbArtistId.textContent = artistId ? `UID ${artistId}` : "";
        DOM.lbAvatar.textContent = (artistName || "A").slice(0, 1).toUpperCase();
        DOM.lbArtist.dataset.uid = artistId ? String(artistId) : "";

        const metrics = [];
        if (item.width && item.height) metrics.push(["Resolution", `${item.width} × ${item.height}`]);
        if (item.total_bookmarks) metrics.push(["Bookmarks", formatNum(item.total_bookmarks)]);
        if (item.total_view) metrics.push(["Views", formatNum(item.total_view)]);
        metrics.push(["Artwork ID", String(item.id)]);
        DOM.lbMetrics.innerHTML = metrics.map(([k, v]) => `<div class="metric-box"><span>${escapeHtml(k)}</span><strong>${escapeHtml(v)}</strong></div>`).join("");

        if (pages.length > 1) {
            DOM.lbStrip.hidden = false;
            DOM.lbStrip.innerHTML = pages.map((u, i) => `<img class="lb-thumb ${i === safePage ? "active" : ""}" src="${escapeHtml(u)}" data-page="${i}" alt="Page ${i + 1}" loading="lazy">`).join("");
        } else {
            DOM.lbStrip.hidden = true;
            DOM.lbStrip.innerHTML = "";
        }

        const tags = (item.tags || []).map((t) => (typeof t === "string" ? t : t.name)).filter(Boolean);
        DOM.lbTags.innerHTML = tags.map((tag) => `<button class="lb-tag" type="button" data-tag="${escapeHtml(tag)}">#${escapeHtml(tag)}</button>`).join("");

        DOM.lbPixivLink.href = item.url || `https://www.pixiv.net/artworks/${item.id}`;
        DOM.lbDownloadBtn.hidden = isVault;
        DOM.lbSelectBtn.hidden = isVault;
        DOM.lbDeleteBtn.hidden = !isVault;
        DOM.lbSelectBtn.textContent = state.selected.has(item.id) ? "Selected ✓" : "Select";
    }

    function openDrawer() {
        DOM.drawerOverlay.hidden = false;
        DOM.queueDrawer.hidden = false;
        renderQueue();
    }

    function closeDrawer() {
        DOM.drawerOverlay.hidden = true;
        DOM.queueDrawer.hidden = true;
    }

    function updateQueueBadge() {
        let active = 0;
        for (const t of state.tasks.values()) {
            if (t.status === "running" || t.status === "queued") active += 1;
        }
        DOM.queueBadge.hidden = active === 0;
        DOM.queueBadge.textContent = String(active);
    }

    function renderQueue() {
        updateQueueBadge();
        const tasks = Array.from(state.tasks.values()).reverse();
        if (!tasks.length) {
            DOM.queueBody.innerHTML = '<div class="queue-empty">No download tasks yet. Select artworks to start batch downloading.</div>';
            return;
        }
        DOM.queueBody.innerHTML = tasks.map((task) => {
            const pct = task.total > 0 ? Math.round((task.completed / task.total) * 100) : 0;
            const cancelBtn = task.status === "running"
                ? `<button class="btn-ghost" type="button" data-cancel="${escapeHtml(task.id)}" style="padding:3px 10px;font-size:11.5px">Cancel</button>`
                : "";
            const rows = (task.items || []).slice(0, 40).map((it) => `
                <div class="task-row">
                    <span>${escapeHtml(it.title || it.id)}</span>
                    <span class="pill-status ${escapeHtml(it.status)}">${escapeHtml(it.status)}</span>
                </div>
            `).join("");
            return `
                <div class="task-card">
                    <div class="task-top">
                        <strong>Task #${escapeHtml(task.id)} · ${task.completed}/${task.total} (${pct}%)</strong>
                        ${cancelBtn}
                    </div>
                    <div class="task-bar"><div class="task-bar-fill" style="width:${pct}%"></div></div>
                    <div style="font-size:11.5px;color:var(--text-soft)">
                        ✓ ${task.succeeded} saved · ↷ ${task.skipped} skipped · ✕ ${task.failed} failed
                    </div>
                    <div class="task-items">${rows}</div>
                </div>
            `;
        }).join("");
    }

    function watchTask(task) {
        state.tasks.set(task.id, task);
        renderQueue();

        if (state.streams.has(task.id)) return;
        const es = new EventSource(`/api/tasks/${encodeURIComponent(task.id)}/stream`);
        state.streams.set(task.id, es);

        const handleSnap = (ev) => {
            try {
                const payload = JSON.parse(ev.data);
                const snap = payload.task || payload;
                if (snap && snap.id) {
                    state.tasks.set(snap.id, snap);
                    renderQueue();
                    if (payload.item && payload.item.status === "succeeded") {
                        const found = state.items.find((x) => x.id === payload.item.id);
                        if (found) found.already_downloaded = true;
                    }
                }
            } catch {
                // Ignore malformed event
            }
        };

        es.addEventListener("snapshot", handleSnap);
        es.addEventListener("progress", handleSnap);
        es.addEventListener("done", (ev) => {
            handleSnap(ev);
            es.close();
            state.streams.delete(task.id);
            toast(`Download task #${task.id} complete!`, "success");
            renderGallery();
            refreshStatus();
        });
        es.addEventListener("cancelled", (ev) => {
            handleSnap(ev);
            es.close();
            state.streams.delete(task.id);
            toast(`Task #${task.id} cancelled.`, "info");
        });
        es.onerror = () => {
            es.close();
            state.streams.delete(task.id);
            pollTask(task.id);
        };
    }

    async function pollTask(taskId) {
        try {
            const data = await apiJson(`/api/tasks/${encodeURIComponent(taskId)}`);
            if (data.status === 1 && data.task) {
                state.tasks.set(taskId, data.task);
                renderQueue();
                if (data.task.status === "running" || data.task.status === "queued") {
                    setTimeout(() => pollTask(taskId), 1200);
                } else {
                    renderGallery();
                    refreshStatus();
                }
            }
        } catch {
            // Stop polling on error
        }
    }

    async function enqueueDownloads(items) {
        if (!items.length) return;
        try {
            const data = await apiJson("/api/downloadBatch", { json: { items } });
            if (data.status === 1 && data.task) {
                toast(`Queued ${items.length} artwork(s) for download.`, "success");
                watchTask(data.task);
                openDrawer();
                state.selected.clear();
                updateBatchDock();
                renderGallery();
            } else {
                toast(data.message || "Could not enqueue download.", "error");
            }
        } catch (err) {
            toast(err.message || "Download enqueue failed.", "error");
        }
    }

    function openAuthModal() {
        DOM.authModal.hidden = false;
        DOM.authModalStatus.textContent = "";
    }

    function closeAuthModal() {
        DOM.authModal.hidden = true;
    }

    async function refreshStatus() {
        try {
            const status = await apiJson("/api/status");
            updateAuthUI(status);
            return status;
        } catch {
            return null;
        }
    }

    async function init() {
        applyTheme();
        applyDensity();
        DOM.toggleR18.classList.toggle("active", state.prefs.blurR18);
        DOM.toggleR18.setAttribute("aria-pressed", String(state.prefs.blurR18));
        DOM.toggleAi.classList.toggle("active", state.prefs.hideAi);
        DOM.toggleAi.setAttribute("aria-pressed", String(state.prefs.hideAi));

        bindEvents();
        setMode("ranking");

        const status = await refreshStatus();
        if (status && status.authenticated) {
            loadTrendingTags();
            executeSearch(false);
        } else {
            showEmpty("Connect Pixiv to start browsing", "Authenticate with OAuth 2.0 PKCE or paste your PIXIV_REFRESH_TOKEN. You can also browse previously downloaded works in Vault.", true);
        }
    }

    function bindEvents() {
        DOM.modeNav.addEventListener("click", (e) => {
            const btn = e.target.closest(".nav-pill");
            if (!btn) return;
            const mode = btn.dataset.mode;
            const autoFetch = mode === "ranking" || mode === "bookmarks" || mode === "following" || mode === "vault";
            setMode(mode, { triggerFetch: autoFetch });
        });

        DOM.searchForm.addEventListener("submit", (e) => {
            e.preventDefault();
            executeSearch(false);
        });

        DOM.rankingMode.addEventListener("change", () => executeSearch(false));
        DOM.restrictSelect.addEventListener("change", () => executeSearch(false));
        DOM.vaultRefreshBtn.addEventListener("click", () => executeSearch(false));

        [DOM.filterBookmarks, DOM.filterOrientation, DOM.filterMedia, DOM.filterSort].forEach((node) => {
            node.addEventListener("change", renderGallery);
        });

        DOM.toggleR18.addEventListener("click", () => {
            state.prefs.blurR18 = !state.prefs.blurR18;
            localStorage.setItem("pppixiv_blur_r18", String(state.prefs.blurR18));
            DOM.toggleR18.classList.toggle("active", state.prefs.blurR18);
            DOM.toggleR18.setAttribute("aria-pressed", String(state.prefs.blurR18));
            renderGallery();
        });

        DOM.toggleAi.addEventListener("click", () => {
            state.prefs.hideAi = !state.prefs.hideAi;
            localStorage.setItem("pppixiv_hide_ai", String(state.prefs.hideAi));
            DOM.toggleAi.classList.toggle("active", state.prefs.hideAi);
            DOM.toggleAi.setAttribute("aria-pressed", String(state.prefs.hideAi));
            renderGallery();
        });

        document.querySelectorAll(".density-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                state.prefs.density = btn.dataset.density;
                localStorage.setItem("pppixiv_density", state.prefs.density);
                applyDensity();
            });
        });

        DOM.themeBtn.addEventListener("click", () => {
            state.prefs.theme = state.prefs.theme === "dark" ? "light" : "dark";
            localStorage.setItem("pppixiv_theme", state.prefs.theme);
            applyTheme();
        });

        DOM.selectAllBtn.addEventListener("click", () => {
            const allSelected = state.visibleItems.length > 0 && state.visibleItems.every((it) => state.selected.has(it.id));
            if (allSelected) {
                state.selected.clear();
            } else {
                state.visibleItems.forEach((it) => state.selected.add(it.id));
            }
            renderGallery();
            updateBatchDock();
        });

        DOM.trendingTags.addEventListener("click", (e) => {
            const chip = e.target.closest(".tag-chip");
            if (!chip) return;
            DOM.searchInput.value = chip.dataset.tag;
            setMode("search", { triggerFetch: true });
        });

        DOM.masonryGrid.addEventListener("click", (e) => {
            const card = e.target.closest(".art-card");
            if (!card) return;
            const idx = Number(card.dataset.idx);
            if (e.target.closest("[data-action='select']") || e.shiftKey) {
                e.stopPropagation();
                toggleSelect(idx, e.shiftKey);
                return;
            }
            openLightbox(idx);
        });

        DOM.loadMoreBtn.addEventListener("click", () => executeSearch(true));
        DOM.batchClearBtn.addEventListener("click", () => {
            state.selected.clear();
            renderGallery();
            updateBatchDock();
        });
        DOM.batchDownloadBtn.addEventListener("click", () => {
            const items = state.items.filter((it) => state.selected.has(it.id));
            enqueueDownloads(items);
        });

        // Lightbox controls
        DOM.lbClose.addEventListener("click", closeLightbox);
        DOM.lbBackdrop.addEventListener("click", closeLightbox);
        DOM.lbPrev.addEventListener("click", () => {
            if (state.lightboxIdx > 0) {
                state.lightboxIdx -= 1;
                state.lightboxPage = 0;
                renderLightbox();
            }
        });
        DOM.lbNext.addEventListener("click", () => {
            if (state.lightboxIdx < state.visibleItems.length - 1) {
                state.lightboxIdx += 1;
                state.lightboxPage = 0;
                renderLightbox();
            }
        });
        DOM.lbPagePrev.addEventListener("click", () => {
            if (state.lightboxPage > 0) {
                state.lightboxPage -= 1;
                renderLightbox();
            }
        });
        DOM.lbPageNext.addEventListener("click", () => {
            const item = state.visibleItems[state.lightboxIdx];
            if (item && state.lightboxPage < getItemPages(item).length - 1) {
                state.lightboxPage += 1;
                renderLightbox();
            }
        });
        DOM.lbStrip.addEventListener("click", (e) => {
            const thumb = e.target.closest(".lb-thumb");
            if (!thumb) return;
            state.lightboxPage = Number(thumb.dataset.page || 0);
            renderLightbox();
        });
        DOM.lbTags.addEventListener("click", (e) => {
            const tagBtn = e.target.closest(".lb-tag");
            if (!tagBtn) return;
            closeLightbox();
            DOM.searchInput.value = tagBtn.dataset.tag;
            setMode("search", { triggerFetch: true });
        });
        DOM.lbArtist.addEventListener("click", () => {
            const uid = DOM.lbArtist.dataset.uid;
            if (!uid) return;
            closeLightbox();
            DOM.searchInput.value = uid;
            setMode("uid", { triggerFetch: true });
        });
        DOM.lbDownloadBtn.addEventListener("click", () => {
            const item = state.visibleItems[state.lightboxIdx];
            if (item) enqueueDownloads([item]);
        });
        DOM.lbSelectBtn.addEventListener("click", () => {
            if (state.lightboxIdx >= 0) {
                toggleSelect(state.lightboxIdx);
                renderLightbox();
            }
        });
        DOM.lbDeleteBtn.addEventListener("click", async () => {
            const item = state.visibleItems[state.lightboxIdx];
            if (!item) return;
            try {
                await apiJson(`/api/history/${item.id}?delete_files=false`, { method: "DELETE" });
                toast("Removed record from Vault.", "success");
                closeLightbox();
                executeSearch(false);
            } catch (err) {
                toast(err.message || "Delete failed.", "error");
            }
        });

        // Queue drawer
        DOM.queueBtn.addEventListener("click", openDrawer);
        DOM.drawerClose.addEventListener("click", closeDrawer);
        DOM.drawerOverlay.addEventListener("click", closeDrawer);
        DOM.queueBody.addEventListener("click", async (e) => {
            const btn = e.target.closest("[data-cancel]");
            if (!btn) return;
            const tid = btn.dataset.cancel;
            try {
                await apiJson(`/api/tasks/${encodeURIComponent(tid)}/cancel`, { method: "POST" });
            } catch (err) {
                toast(err.message || "Cancel failed.", "error");
            }
        });

        // Auth modal
        DOM.authBtn.addEventListener("click", openAuthModal);
        DOM.emptyCta.addEventListener("click", openAuthModal);
        DOM.authModalClose.addEventListener("click", closeAuthModal);
        DOM.authModal.addEventListener("click", (e) => {
            if (e.target === DOM.authModal) closeAuthModal();
        });
        document.querySelectorAll(".tab-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
                DOM.tabPkce.hidden = btn.dataset.tab !== "pkce";
                DOM.tabToken.hidden = btn.dataset.tab !== "token";
            });
        });

        DOM.pkceStartBtn.addEventListener("click", async () => {
            DOM.authModalStatus.textContent = "Generating PKCE login URL...";
            try {
                const res = await apiJson("/api/auth/pkce/start", { method: "POST" });
                state.pkceSessionId = res.session_id;
                DOM.pkceLoginLink.href = res.login_url;
                DOM.pkceLoginLink.hidden = false;
                DOM.authModalStatus.textContent = "Login link ready! Sign in, then paste the callback URL or code below.";
            } catch (err) {
                DOM.authModalStatus.textContent = err.message || "Failed to start PKCE flow.";
            }
        });

        DOM.pkceExchangeBtn.addEventListener("click", async () => {
            const code = DOM.pkceCodeInput.value.trim();
            if (!state.pkceSessionId) {
                DOM.authModalStatus.textContent = "Click 'Generate Login Link' first.";
                return;
            }
            if (!code) {
                DOM.authModalStatus.textContent = "Paste the callback URL or code first.";
                return;
            }
            DOM.authModalStatus.textContent = "Exchanging authorization code...";
            try {
                const res = await apiJson("/api/auth/pkce/exchange", {
                    json: { session_id: state.pkceSessionId, code },
                });
                if (res.status === 1) {
                    updateAuthUI(res.auth);
                    closeAuthModal();
                    toast("Connected to Pixiv!", "success");
                    loadTrendingTags();
                    if (state.mode === "ranking") executeSearch(false);
                } else {
                    DOM.authModalStatus.textContent = res.message || "Token exchange failed.";
                }
            } catch (err) {
                DOM.authModalStatus.textContent = err.message || "Token exchange failed.";
            }
        });

        DOM.tokenSaveBtn.addEventListener("click", async () => {
            const token = DOM.tokenInput.value.trim();
            if (!token) {
                DOM.authModalStatus.textContent = "Enter a valid refresh_token.";
                return;
            }
            DOM.authModalStatus.textContent = "Verifying refresh token...";
            try {
                const res = await apiJson("/api/auth/token", { json: { refresh_token: token, persist: true } });
                if (res.status === 1) {
                    updateAuthUI(res.auth);
                    closeAuthModal();
                    DOM.tokenInput.value = "";
                    toast("Token verified & saved!", "success");
                    loadTrendingTags();
                    if (state.mode === "ranking") executeSearch(false);
                } else {
                    DOM.authModalStatus.textContent = res.message || "Token verification failed.";
                }
            } catch (err) {
                DOM.authModalStatus.textContent = err.message || "Token verification failed.";
            }
        });

        // Global keyboard shortcuts
        document.addEventListener("keydown", (e) => {
            const inInput = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName);
            if (!DOM.lightbox.hidden) {
                if (e.key === "Escape") closeLightbox();
                else if (e.key === "ArrowLeft" && state.lightboxIdx > 0) { state.lightboxIdx -= 1; state.lightboxPage = 0; renderLightbox(); }
                else if (e.key === "ArrowRight" && state.lightboxIdx < state.visibleItems.length - 1) { state.lightboxIdx += 1; state.lightboxPage = 0; renderLightbox(); }
                else if (e.key === "ArrowUp" && state.lightboxPage > 0) { state.lightboxPage -= 1; renderLightbox(); }
                else if (e.key === "ArrowDown") {
                    const item = state.visibleItems[state.lightboxIdx];
                    if (item && state.lightboxPage < getItemPages(item).length - 1) { state.lightboxPage += 1; renderLightbox(); }
                } else if (e.key === " ") {
                    e.preventDefault();
                    toggleSelect(state.lightboxIdx);
                    renderLightbox();
                } else if (e.key.toLowerCase() === "d" && state.mode !== "vault") {
                    const item = state.visibleItems[state.lightboxIdx];
                    if (item) enqueueDownloads([item]);
                }
                return;
            }
            if (e.key === "Escape") {
                closeDrawer();
                closeAuthModal();
            } else if (e.key === "/" && !inInput) {
                e.preventDefault();
                DOM.searchInput.focus();
                DOM.searchInput.select();
            }
        });
    }

    init();
})();

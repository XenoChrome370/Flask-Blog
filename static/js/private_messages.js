document.addEventListener('DOMContentLoaded', function () {
    const thread = document.getElementById('threadMessages');
    const pmForm = document.getElementById('pmForm');
    if (!thread || !pmForm) return;

    const currentUsername = thread.getAttribute('data-username') || '';
    const otherUsername = thread.getAttribute('data-other') || '';
    const apiUrl = thread.getAttribute('data-api-url') || '/api/private-messages/';
    const apiDetailBase = apiUrl.endsWith('/') ? apiUrl : apiUrl + '/';
    const rawInboxUrl = thread.getAttribute('data-inbox-url') || '/inbox/';
    const inboxUrl = rawInboxUrl.endsWith('/') ? rawInboxUrl : rawInboxUrl + '/';

    const messageInput = document.getElementById('pmMessage');
    const imageInput = document.getElementById('pm_images');
    const statusSpan = document.getElementById('submitStatus');
    const submitBtn = document.getElementById('submitBtn');
    const loadOlderBtn = document.getElementById('loadOlderBtn');

    const searchToggle = document.getElementById('pmSearchToggle');
    const searchPanel = document.getElementById('threadSearchPanel');
    const searchInput = document.getElementById('threadSearchInput');
    const searchClose = document.getElementById('threadSearchClose');
    const searchResults = document.getElementById('threadSearchResults');
    const searchStatus = document.getElementById('threadSearchStatus');
    const searchList = document.getElementById('threadSearchList');

    const jumpToLatestBtn = document.getElementById('jumpToLatestBtn');
    const liveRegion = document.getElementById('pmLiveRegion');

    const attachmentPreview = document.getElementById('pmAttachmentPreview');
    const attachmentCount = document.getElementById('pmAttachmentCount');
    const attachmentList = document.getElementById('pmAttachmentList');

    const lightbox = document.getElementById('pmLightbox');
    const lightboxImage = document.getElementById('pmLightboxImage');
    const lightboxClose = document.getElementById('pmLightboxClose');
    const lightboxPrev = document.getElementById('pmLightboxPrev');
    const lightboxNext = document.getElementById('pmLightboxNext');
    const lightboxCounter = document.getElementById('pmLightboxCounter');
    const lightboxInner = lightbox ? lightbox.querySelector('.pm-lightbox-inner') : null;

    const POLL_MS = 4000;
    const MAX_POLL_MS = 30000;
    const RECEIPT_IDS_LIMIT = 200;
    const SEARCH_DEBOUNCE_MS = 250;
    const HIGHLIGHT_MS = 2400;
    const maxMessageLength = parseInt(messageInput && messageInput.getAttribute('maxlength'), 10) || 5000;
    const maxImages = parseInt(pmForm.getAttribute('data-max-images'), 10) || 5;
    const maxImageSizeMb = parseFloat(pmForm.getAttribute('data-max-image-size-mb')) || 5;
    const maxImageBytes = Math.round(maxImageSizeMb * 1024 * 1024);
    const reduceMotionQuery = typeof window.matchMedia === 'function'
        ? window.matchMedia('(prefers-reduced-motion: reduce)')
        : null;

    let lastId = getCurrentLastId();
    let maxKnownId = lastId;
    let catchUpTargetId = 0;
    let threadRenderEpoch = 0;
    let pollTimer = null;
    let stopped = false;
    let failureCount = 0;
    let sending = false;
    let loadingOlder = false;
    let unreadPollCount = 0;
    let liveAnnounceTimer = null;
    let highlightTimer = null;
    let highlightedBox = null;

    let editingBox = null;
    let editSaving = false;
    let confirmingBox = null;
    let confirmDeleting = false;

    let pendingImages = [];

    let searchOpen = false;
    let searchTimer = null;
    let searchAbort = null;
    let searchSeq = 0;
    let jumpingToResult = false;

    let lightboxSources = [];
    let lightboxIndex = 0;
    let lightboxReturnFocus = null;
    let lightboxActive = false;

    const boxTextMap = new WeakMap();

    function prefersReducedMotion() {
        return Boolean(reduceMotionQuery && reduceMotionQuery.matches);
    }

    function getCsrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        if (meta && meta.content) return meta.content;
        const match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : '';
    }

    function escapeHtml(value) {
        return String(value).replace(/[&<>"']/g, function (char) {
            return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char];
        });
    }

    function sameOriginPath(url) {
        if (typeof url !== 'string') return '';
        if (url.charAt(0) !== '/' || url.charAt(1) === '/') return '';
        return url;
    }

    function formatTime(iso) {
        const date = iso ? new Date(iso) : new Date();
        if (Number.isNaN(date.getTime())) return '';
        const now = new Date();
        const sameDay = date.toDateString() === now.toDateString();
        const time = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
        if (sameDay) return time;
        return date.toLocaleDateString([], { month: 'short', day: 'numeric' }) + ', ' + time;
    }

    function applyTimeElement(timeEl, iso) {
        if (!timeEl || !iso) return;
        timeEl.dateTime = iso;
        timeEl.textContent = formatTime(iso);
        const date = new Date(iso);
        if (!Number.isNaN(date.getTime())) timeEl.title = date.toLocaleString();
    }

    function localizeExistingTimes() {
        thread.querySelectorAll('.pm-time').forEach(function (el) {
            applyTimeElement(el, el.getAttribute('datetime') || el.getAttribute('data-created-at'));
        });
        document.querySelectorAll('.conversation-time').forEach(function (el) {
            applyTimeElement(el, el.getAttribute('datetime'));
        });
    }

    function setStatus(text, isError) {
        if (!statusSpan) return;
        statusSpan.textContent = text || '';
        statusSpan.classList.toggle('error', Boolean(isError));
    }

    function announceLive(text) {
        if (!liveRegion || !text) return;
        if (liveAnnounceTimer) {
            clearTimeout(liveAnnounceTimer);
            liveAnnounceTimer = null;
        }
        liveRegion.textContent = text;
    }

    function isNearBottom() {
        return thread.scrollHeight - thread.scrollTop - thread.clientHeight < 90;
    }

    function scrollToLatest() {
        thread.scrollTop = thread.scrollHeight;
    }

    function findBoxById(id) {
        return thread.querySelector('.pm-box[data-id="' + String(id) + '"]');
    }

    function isOwnBox(box) {
        return box.classList.contains('pm-sent');
    }

    function isDeletedBox(box) {
        return box.dataset.deleted === 'true' || box.classList.contains('pm-is-deleted');
    }

    function dayKey(date) {
        return date.getFullYear() + '-' + date.getMonth() + '-' + date.getDate();
    }

    function dayLabel(date) {
        const now = new Date();
        if (date.toDateString() === now.toDateString()) return 'Today';
        const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
        if (date.toDateString() === yesterday.toDateString()) return 'Yesterday';
        return date.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
    }

    function syncDaySeparators() {
        thread.querySelectorAll('.pm-day-divider').forEach(function (el) {
            el.remove();
        });
        const boxes = Array.prototype.slice.call(thread.querySelectorAll('.pm-box'));
        let previousKey = null;
        boxes.forEach(function (box) {
            const iso = box.getAttribute('data-created-at') || '';
            const date = iso ? new Date(iso) : null;
            if (!date || Number.isNaN(date.getTime())) return;
            const key = dayKey(date);
            if (key !== previousKey) {
                const divider = document.createElement('div');
                divider.className = 'pm-day-divider';
                const label = document.createElement('span');
                label.className = 'pm-day-divider-label';
                label.textContent = dayLabel(date);
                divider.appendChild(label);
                thread.insertBefore(divider, box);
                previousKey = key;
            }
        });
    }

    function getCurrentLastId() {
        let max = 0;
        thread.querySelectorAll('.pm-box').forEach(function (box) {
            const value = parseInt(box.getAttribute('data-id'), 10);
            if (!Number.isNaN(value) && value > max) max = value;
        });
        return max;
    }

    function getOldestBoxId() {
        let min = Infinity;
        thread.querySelectorAll('.pm-box').forEach(function (box) {
            const value = parseInt(box.getAttribute('data-id'), 10);
            if (!Number.isNaN(value) && value < min) min = value;
        });
        return min === Infinity ? null : min;
    }

    function syncMetaOrder(box) {
        const meta = box.querySelector('.pm-meta');
        if (!meta) return;
        ['.pm-time', '.pm-edited', '.pm-status', '.pm-actions'].forEach(function (selector) {
            const child = box.querySelector(selector);
            if (child) meta.appendChild(child);
        });
    }

    function applyEditedMarker(box, editedAt) {
        box.dataset.editedAt = editedAt || '';
        let marker = box.querySelector('.pm-edited');
        if (editedAt && !isDeletedBox(box)) {
            if (!marker) {
                marker = document.createElement('span');
                marker.className = 'pm-edited';
                marker.textContent = '(edited)';
            }
            const meta = box.querySelector('.pm-meta');
            if (meta) meta.appendChild(marker);
            const date = new Date(editedAt);
            if (!Number.isNaN(date.getTime())) marker.title = 'Edited ' + date.toLocaleString();
            else marker.removeAttribute('title');
        } else if (marker) {
            marker.remove();
        }
        syncMetaOrder(box);
    }

    function applyReceiptState(box, read, readAt) {
        box.dataset.read = read ? 'true' : 'false';
        box.dataset.readAt = readAt || '';
        if (isOwnBox(box) && !isDeletedBox(box)) {
            let statusEl = box.querySelector('.pm-status');
            if (!statusEl) {
                statusEl = document.createElement('span');
                statusEl.className = 'pm-status';
            }
            const meta = box.querySelector('.pm-meta');
            if (meta) meta.appendChild(statusEl);
            statusEl.textContent = read ? 'Seen' : 'Sent';
            const readDate = readAt ? new Date(readAt) : null;
            if (read && readDate && !Number.isNaN(readDate.getTime())) {
                statusEl.title = readDate.toLocaleString();
            } else {
                statusEl.removeAttribute('title');
            }
        }
        syncMetaOrder(box);
    }

    function applyReceipts(receipts) {
        if (!Array.isArray(receipts)) return;
        receipts.forEach(function (receipt) {
            if (!receipt || typeof receipt.id === 'undefined') return;
            const box = findBoxById(receipt.id);
            if (!box || isDeletedBox(box) || !isOwnBox(box)) return;
            applyReceiptState(box, Boolean(receipt.read), receipt.read_at || null);
        });
    }

    function ensureActions(box) {
        let actions = box.querySelector('.pm-actions');
        if (isOwnBox(box) && !isDeletedBox(box)) {
            if (!actions) {
                actions = document.createElement('div');
                actions.className = 'pm-actions';
                actions.setAttribute('role', 'group');
                actions.setAttribute('aria-label', 'Message actions');
                actions.innerHTML =
                    '<button type="button" class="pm-action-btn pm-edit-btn" data-pm-action="edit" aria-label="Edit message" title="Edit message"><i class="fas fa-pen" aria-hidden="true"></i></button>' +
                    '<button type="button" class="pm-action-btn pm-delete-btn" data-pm-action="delete" aria-label="Delete message" title="Delete message"><i class="fas fa-trash" aria-hidden="true"></i></button>';
            }
            const meta = box.querySelector('.pm-meta');
            if (meta) meta.appendChild(actions);
        } else if (actions) {
            actions.remove();
        }
        syncMetaOrder(box);
    }

    function getBoxText(box) {
        if (boxTextMap.has(box)) return boxTextMap.get(box);
        const body = box.querySelector('.pm-body');
        if (!body) return '';
        const tmp = document.createElement('div');
        tmp.innerHTML = body.innerHTML.replace(/<br\s*\/?>/gi, '\n');
        const text = tmp.textContent || '';
        boxTextMap.set(box, text);
        return text;
    }

    function setBodyContent(box, text) {
        const clean = text || '';
        let body = box.querySelector('.pm-body');
        if (clean) {
            if (!body) {
                body = document.createElement('div');
                body.className = 'pm-body';
                const anchor = box.querySelector('.pm-images') || box.querySelector('.pm-meta');
                box.insertBefore(body, anchor || null);
            }
            body.innerHTML = escapeHtml(clean).replace(/\n/g, '<br>');
        } else if (body) {
            body.remove();
        }
        boxTextMap.set(box, clean);
    }

    function previewText(pm) {
        if (pm.deleted) return 'Message deleted';
        if (pm.message) return pm.message;
        if (pm.shared_post) return 'Shared a post';
        if (pm.images && pm.images.length) return 'Photo';
        return '';
    }

    function buildSharedPost(shared) {
        if (!shared) return null;
        if (!shared.available) {
            const unavailable = document.createElement('div');
            unavailable.className = 'pm-shared-post pm-shared-unavailable';
            unavailable.textContent = 'Post unavailable';
            return unavailable;
        }
        const link = document.createElement('a');
        link.className = 'pm-shared-post';
        link.href = sameOriginPath(shared.url) || '#';
        const author = document.createElement('strong');
        author.textContent = shared.author || '';
        const text = document.createElement('span');
        text.textContent = shared.text || 'Photo post';
        link.appendChild(author);
        link.appendChild(text);
        return link;
    }

    function getConversationRow() {
        const list = document.getElementById('conversationList');
        if (!list) return null;
        return Array.from(list.querySelectorAll('.conversation-row')).find(function (candidate) {
            return candidate.dataset.username === otherUsername;
        }) || null;
    }

    function refreshSidebarPreviewIfLast(box, text) {
        const allBoxes = thread.querySelectorAll('.pm-box');
        if (!allBoxes.length || allBoxes[allBoxes.length - 1] !== box) return;
        const row = getConversationRow();
        const preview = row ? row.querySelector('.conversation-preview') : null;
        if (preview) preview.textContent = 'You: ' + text;
    }

    function updateConversationRow(pm) {
        const list = document.getElementById('conversationList');
        const empty = document.getElementById('conversationEmpty');
        if (!list) return;

        let row = getConversationRow();
        if (!row) {
            row = document.createElement('a');
            row.className = 'conversation-row active';
            row.href = inboxUrl + encodeURIComponent(otherUsername) + '/';
            row.dataset.username = otherUsername;
            row.innerHTML =
                '<span class="conversation-avatar avatar-fallback" aria-hidden="true">' +
                escapeHtml(otherUsername.slice(0, 1).toUpperCase()) +
                '</span>' +
                '<span class="conversation-copy">' +
                '<span class="conversation-top"><strong>' + escapeHtml(otherUsername) + '</strong><time></time></span>' +
                '<span class="conversation-preview"></span>' +
                '</span>';
            list.hidden = false;
            if (empty) empty.remove();
        }

        row.querySelectorAll('.conversation-unread').forEach(function (badge) {
            badge.remove();
        });
        const preview = row.querySelector('.conversation-preview');
        const time = row.querySelector('time');
        const prefix = pm.sender === currentUsername ? 'You: ' : '';
        if (preview) preview.textContent = prefix + previewText(pm);
        if (time) applyTimeElement(time, pm.created_at);
        list.insertBefore(row, list.firstChild);
    }

    function buildImageGallery(images) {
        const container = document.createElement('div');
        container.className = 'pm-images';
        const count = images.length;
        images.forEach(function (src, index) {
            const wrapper = document.createElement('div');
            wrapper.className = 'message-image';
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'pm-image-btn';
            btn.setAttribute('data-img-index', String(index));
            btn.setAttribute('aria-label', 'View image ' + (index + 1) + ' of ' + count);
            const safeSrc = sameOriginPath(src);
            if (!safeSrc) return;
            const img = document.createElement('img');
            img.src = safeSrc;
            img.alt = 'Private message image';
            img.loading = 'lazy';
            img.decoding = 'async';
            btn.appendChild(img);
            wrapper.appendChild(btn);
            container.appendChild(wrapper);
        });
        return container;
    }

    function buildMeta(pm, deleted) {
        const meta = document.createElement('div');
        meta.className = 'pm-meta';
        const time = document.createElement('time');
        time.className = 'pm-time';
        applyTimeElement(time, pm.created_at);
        meta.appendChild(time);
        return meta;
    }

    function buildBubble(pm) {
        const deleted = Boolean(pm.deleted);
        const own = pm.sender === currentUsername;
        const box = document.createElement('article');
        box.className = 'pm-box ' + (own ? 'pm-sent' : 'pm-received') + (deleted ? ' pm-is-deleted' : '');
        box.setAttribute('data-id', String(pm.id));
        box.setAttribute('data-created-at', pm.created_at || '');
        box.setAttribute('data-sender', pm.sender || '');
        box.dataset.deleted = deleted ? 'true' : 'false';
        box.dataset.read = pm.read ? 'true' : 'false';
        box.dataset.readAt = pm.read_at || '';
        box.dataset.editedAt = deleted ? '' : (pm.edited_at || '');
        boxTextMap.set(box, deleted ? '' : (pm.message || ''));

        if (deleted) {
            const placeholder = document.createElement('div');
            placeholder.className = 'pm-deleted';
            placeholder.textContent = 'Message deleted';
            box.appendChild(placeholder);
            box.appendChild(buildMeta(pm, true));
            return box;
        }

        if (pm.message) {
            const body = document.createElement('div');
            body.className = 'pm-body';
            body.innerHTML = escapeHtml(pm.message).replace(/\n/g, '<br>');
            box.appendChild(body);
        }

        const sharedCard = buildSharedPost(pm.shared_post);
        if (sharedCard) box.appendChild(sharedCard);

        if (pm.images && pm.images.length) {
            box.appendChild(buildImageGallery(pm.images));
        }

        box.appendChild(buildMeta(pm, false));
        applyEditedMarker(box, pm.edited_at || null);
        if (own) applyReceiptState(box, Boolean(pm.read), pm.read_at || null);
        ensureActions(box);
        return box;
    }

    function enhanceExistingBoxes() {
        thread.querySelectorAll('.pm-box').forEach(function (box) {
            if (!box.dataset.createdAt) {
                const timeEl = box.querySelector('.pm-time');
                box.dataset.createdAt = (timeEl && timeEl.getAttribute('datetime')) || '';
            }
            if (typeof box.dataset.deleted === 'undefined') box.dataset.deleted = 'false';
            if (isDeletedBox(box)) return;
            boxTextMap.set(box, getBoxText(box));
            applyEditedMarker(box, box.dataset.editedAt || null);
            if (isOwnBox(box)) {
                applyReceiptState(box, box.dataset.read === 'true', box.dataset.readAt || null);
            }
            ensureActions(box);
        });
    }

    function removeNewMessagesDivider() {
        thread.querySelectorAll('.pm-new-divider').forEach(function (el) {
            el.remove();
        });
    }

    function appendMessages(items, forceScroll, options) {
        const opts = options || {};
        const quietCatchUp = Boolean(opts.quietCatchUp);
        const fresh = [];
        (items || []).forEach(function (pm) {
            if (!pm || typeof pm.id === 'undefined') return;
            if (findBoxById(pm.id)) return;
            fresh.push(pm);
        });

        const wasNearBottom = isNearBottom();
        const incomingBoxes = [];

        if (fresh.length) {
            fresh.sort(function (a, b) { return Number(a.id) - Number(b.id); });
            const empty = document.getElementById('threadEmpty');
            if (empty) empty.remove();

            const fragment = document.createDocumentFragment();
            fresh.forEach(function (pm) {
                const box = buildBubble(pm);
                fragment.appendChild(box);
                if (!quietCatchUp || Number(pm.id) >= maxKnownId) updateConversationRow(pm);
                if (!pm.deleted && pm.sender !== currentUsername) incomingBoxes.push(box);
            });
            thread.appendChild(fragment);
        }

        fresh.forEach(function (pm) {
            const value = parseInt(pm.id, 10);
            if (!Number.isNaN(value) && value > maxKnownId) maxKnownId = value;
        });

        syncDaySeparators();

        if (quietCatchUp) return;

        if (forceScroll || wasNearBottom) {
            if (fresh.length || forceScroll) scrollToLatest();
            unreadPollCount = 0;
            if (jumpToLatestBtn) jumpToLatestBtn.hidden = true;
            removeNewMessagesDivider();
        } else if (incomingBoxes.length) {
            const firstIncoming = incomingBoxes[0];
            if (!thread.querySelector('.pm-new-divider') && firstIncoming.parentNode === thread) {
                const divider = document.createElement('div');
                divider.className = 'pm-new-divider';
                divider.id = 'newMessagesDivider';
                const text = document.createElement('span');
                text.textContent = 'New messages';
                divider.appendChild(text);
                thread.insertBefore(divider, firstIncoming);
            }
            unreadPollCount += incomingBoxes.length;
            if (jumpToLatestBtn) {
                jumpToLatestBtn.textContent = (unreadPollCount === 1 ? '1 new message' : unreadPollCount + ' new messages') + ' ↓';
                jumpToLatestBtn.hidden = false;
            }
        }

        if (incomingBoxes.length) {
            const otherName = otherUsername || 'contact';
            if (incomingBoxes.length === 1) {
                const pm = fresh.find(function (item) { return item.sender !== currentUsername; });
                const snippet = pm ? previewText(pm).slice(0, 80) : '';
                announceLive('New message from ' + otherName + (snippet ? ': ' + snippet : ''));
            } else {
                announceLive(incomingBoxes.length + ' new messages from ' + otherName);
            }
        }
    }

    function parseListResponse(data) {
        if (Array.isArray(data)) return { results: data, has_more: false, receipts: [] };
        if (data && Array.isArray(data.results)) {
            return {
                results: data.results,
                has_more: Boolean(data.has_more),
                receipts: Array.isArray(data.receipts) ? data.receipts : [],
            };
        }
        return { results: [], has_more: false, receipts: [] };
    }

    function collectOwnReceiptIds() {
        const boxes = Array.prototype.slice.call(thread.querySelectorAll('.pm-box.pm-sent')).filter(function (box) {
            return !isDeletedBox(box);
        });
        const threadRect = thread.getBoundingClientRect();
        const visible = [];
        const others = [];
        boxes.forEach(function (box) {
            const rect = box.getBoundingClientRect();
            if (rect.bottom >= threadRect.top && rect.top <= threadRect.bottom) visible.push(box);
            else others.push(box);
        });
        const ordered = visible.concat(others.reverse());
        const ids = [];
        const seen = new Set();
        for (let i = 0; i < ordered.length && ids.length < RECEIPT_IDS_LIMIT; i += 1) {
            const id = parseInt(ordered[i].getAttribute('data-id'), 10);
            if (!Number.isNaN(id) && id > 0 && !seen.has(id)) {
                seen.add(id);
                ids.push(id);
            }
        }
        return ids;
    }

    function schedulePoll(ms) {
        if (pollTimer) clearTimeout(pollTimer);
        pollTimer = null;
        if (!stopped && !document.hidden) {
            pollTimer = window.setTimeout(runPoll, ms);
        }
    }

    async function fetchNew() {
        const epoch = threadRenderEpoch;
        const params = new URLSearchParams({ with: otherUsername });
        if (lastId > 0) params.set('since_id', String(lastId));
        const receiptIds = collectOwnReceiptIds();
        if (receiptIds.length) params.set('receipt_ids', receiptIds.join(','));
        const res = await fetch(apiUrl + '?' + params.toString(), {
            credentials: 'same-origin',
            headers: { Accept: 'application/json' },
        });
        if (res.status === 401 || res.status === 403) {
            stopped = true;
            setStatus('Your session expired or this conversation became unavailable. Refresh the page.', true);
            return { hasMoreBacklog: false };
        }
        if (!res.ok) throw new Error('poll failed: ' + res.status);
        const raw = await res.json();
        const data = parseListResponse(raw);
        applyReceipts(data.receipts);
        if (epoch !== threadRenderEpoch) {
            return { hasMoreBacklog: false };
        }
        const isCatchUp = catchUpTargetId > 0;
        if (data.results.length) {
            appendMessages(data.results, false, { quietCatchUp: isCatchUp });
            data.results.forEach(function (item) {
                const value = parseInt(item.id, 10);
                if (!Number.isNaN(value) && value > lastId) lastId = value;
            });
        }
        if (isCatchUp && !data.has_more) {
            catchUpTargetId = 0;
            if (maxKnownId > lastId) lastId = maxKnownId;
            lastId = Math.max(lastId, getCurrentLastId());
        }
        return { hasMoreBacklog: data.has_more };
    }

    async function runPoll() {
        pollTimer = null;
        if (stopped || document.hidden) return;
        try {
            const result = await fetchNew();
            failureCount = 0;
            if (!stopped) schedulePoll(result.hasMoreBacklog ? 300 : POLL_MS);
        } catch (error) {
            failureCount += 1;
            console.error('PM poll failed', error);
            if (!stopped) {
                const delay = Math.min(POLL_MS * Math.pow(2, Math.min(failureCount - 1, 3)), MAX_POLL_MS);
                schedulePoll(delay);
            }
        }
    }

    document.addEventListener('visibilitychange', function () {
        if (document.hidden) {
            if (pollTimer) clearTimeout(pollTimer);
            pollTimer = null;
        } else if (!stopped) {
            schedulePoll(300);
        }
    });

    function autosizeTextarea(textarea, maxHeight) {
        if (!textarea) return;
        textarea.style.height = 'auto';
        textarea.style.height = Math.min(textarea.scrollHeight, maxHeight || 200) + 'px';
    }

    function closeInlineEdit(box, restoreFocus) {
        if (!box) return;
        if (editingBox === box && editSaving) return;
        const form = box.querySelector('.pm-edit-form');
        if (form) form.remove();
        box.classList.remove('pm-editing');
        if (editingBox === box) {
            editingBox = null;
            editSaving = false;
        }
        if (restoreFocus) {
            const editBtn = box.querySelector('[data-pm-action="edit"]');
            if (editBtn) editBtn.focus();
        }
    }

    function openInlineEdit(box) {
        if (!isOwnBox(box) || isDeletedBox(box)) return;
        if (editingBox === box) {
            const current = box.querySelector('.pm-edit-input');
            if (current) current.focus();
            return;
        }
        if (editingBox) closeInlineEdit(editingBox, false);
        if (confirmingBox) closeInlineConfirm(confirmingBox, false);

        editingBox = box;
        editSaving = false;
        box.classList.add('pm-editing');

        const id = box.getAttribute('data-id') || '';
        const form = document.createElement('form');
        form.className = 'pm-edit-form';
        form.noValidate = true;

        const label = document.createElement('label');
        label.className = 'sr-only';
        label.setAttribute('for', 'pmEditInput-' + id);
        label.textContent = 'Edit message';

        const textarea = document.createElement('textarea');
        textarea.className = 'pm-edit-input';
        textarea.id = 'pmEditInput-' + id;
        textarea.rows = 2;
        textarea.maxLength = maxMessageLength;
        textarea.value = getBoxText(box);

        const errorEl = document.createElement('p');
        errorEl.className = 'pm-edit-error';
        errorEl.setAttribute('role', 'alert');
        errorEl.hidden = true;

        const actions = document.createElement('div');
        actions.className = 'pm-edit-actions';
        const cancelBtn = document.createElement('button');
        cancelBtn.type = 'button';
        cancelBtn.className = 'btn btn-outline btn-sm pm-edit-cancel';
        cancelBtn.setAttribute('data-pm-action', 'edit-cancel');
        cancelBtn.textContent = 'Cancel';
        const saveBtn = document.createElement('button');
        saveBtn.type = 'submit';
        saveBtn.className = 'btn btn-primary btn-sm pm-edit-save';
        saveBtn.setAttribute('data-pm-action', 'edit-save');
        saveBtn.textContent = 'Save';
        actions.appendChild(cancelBtn);
        actions.appendChild(saveBtn);

        form.appendChild(label);
        form.appendChild(textarea);
        form.appendChild(errorEl);
        form.appendChild(actions);

        const meta = box.querySelector('.pm-meta');
        box.insertBefore(form, meta || null);

        form.addEventListener('submit', function (event) {
            event.preventDefault();
            submitInlineEdit(box);
        });
        textarea.addEventListener('input', function () {
            autosizeTextarea(textarea, 220);
        });
        textarea.addEventListener('keydown', function (event) {
            if (event.key === 'Enter' && !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey) {
                if (event.isComposing || event.keyCode === 229 || event.repeat) return;
                event.preventDefault();
                submitInlineEdit(box);
            } else if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                closeInlineEdit(box, true);
            }
        });

        autosizeTextarea(textarea, 220);
        textarea.focus();
        try {
            textarea.setSelectionRange(textarea.value.length, textarea.value.length);
        } catch (err) {
            /* selection API unsupported */
        }
    }

    async function submitInlineEdit(box) {
        if (editingBox !== box || editSaving) return;
        const form = box.querySelector('.pm-edit-form');
        if (!form) return;
        const textarea = form.querySelector('.pm-edit-input');
        const errorEl = form.querySelector('.pm-edit-error');
        const saveBtn = form.querySelector('.pm-edit-save');
        const cancelBtn = form.querySelector('.pm-edit-cancel');
        if (!textarea) return;

        const newText = textarea.value;
        if (newText.length > maxMessageLength) {
            if (errorEl) {
                errorEl.textContent = 'Message is too long (maximum ' + maxMessageLength + ' characters).';
                errorEl.hidden = false;
            }
            return;
        }

        editSaving = true;
        if (saveBtn) {
            saveBtn.disabled = true;
            saveBtn.textContent = 'Saving...';
        }
        if (cancelBtn) cancelBtn.disabled = true;
        if (errorEl) {
            errorEl.hidden = true;
            errorEl.textContent = '';
        }

        try {
            const res = await fetch(apiDetailBase + encodeURIComponent(box.getAttribute('data-id')) + '/', {
                method: 'PATCH',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': getCsrfToken(),
                    Accept: 'application/json',
                },
                body: JSON.stringify({ message: newText }),
            });
            let data = null;
            try {
                data = await res.json();
            } catch (err) {
                data = null;
            }

            if (res.ok && data && typeof data.message === 'string') {
                editSaving = false;
                setBodyContent(box, data.message);
                applyEditedMarker(box, data.edited_at || null);
                ensureActions(box);
                applyReceiptState(box, Boolean(data.read), data.read_at || null);
                refreshSidebarPreviewIfLast(box, previewText(data));
                closeInlineEdit(box, false);
                const editBtn = box.querySelector('[data-pm-action="edit"]');
                if (editBtn) editBtn.focus({ preventScroll: true });
                announceLive('Message updated');
                return;
            }

            if (errorEl) {
                errorEl.textContent = (data && data.error) || ('Could not update message (HTTP ' + res.status + ').');
                errorEl.hidden = false;
            }
        } catch (err) {
            console.error('Edit message failed', err);
            if (errorEl) {
                errorEl.textContent = 'Network error. Check your connection and try again.';
                errorEl.hidden = false;
            }
        } finally {
            if (editingBox === box) {
                editSaving = false;
                if (saveBtn) {
                    saveBtn.disabled = false;
                    saveBtn.textContent = 'Save';
                }
                if (cancelBtn) cancelBtn.disabled = false;
            }
        }
    }

    function closeInlineConfirm(box, restoreFocus) {
        if (!box) return;
        if (confirmingBox === box && confirmDeleting) return;
        const panel = box.querySelector('.pm-delete-confirm');
        if (panel) panel.remove();
        box.classList.remove('pm-confirming');
        if (confirmingBox === box) {
            confirmingBox = null;
            confirmDeleting = false;
        }
        if (restoreFocus) {
            const deleteBtn = box.querySelector('[data-pm-action="delete"]');
            if (deleteBtn) deleteBtn.focus();
        }
    }

    function openInlineConfirm(box) {
        if (!isOwnBox(box) || isDeletedBox(box)) return;
        if (confirmingBox === box) {
            const current = box.querySelector('[data-pm-action="delete-cancel"]');
            if (current) current.focus();
            return;
        }
        if (confirmingBox) closeInlineConfirm(confirmingBox, false);
        if (editingBox) closeInlineEdit(editingBox, false);

        confirmingBox = box;
        confirmDeleting = false;
        box.classList.add('pm-confirming');

        const id = box.getAttribute('data-id') || '';
        const panel = document.createElement('div');
        panel.className = 'pm-delete-confirm';
        panel.setAttribute('role', 'group');
        panel.setAttribute('aria-labelledby', 'pmDeleteQuestion-' + id);

        const question = document.createElement('p');
        question.className = 'pm-delete-question';
        question.id = 'pmDeleteQuestion-' + id;
        question.textContent = 'Delete this message? This cannot be undone.';

        const errorEl = document.createElement('p');
        errorEl.className = 'pm-delete-error';
        errorEl.setAttribute('role', 'alert');
        errorEl.hidden = true;

        const actions = document.createElement('div');
        actions.className = 'pm-delete-actions';
        const cancelBtn = document.createElement('button');
        cancelBtn.type = 'button';
        cancelBtn.className = 'btn btn-outline btn-sm pm-delete-cancel';
        cancelBtn.setAttribute('data-pm-action', 'delete-cancel');
        cancelBtn.textContent = 'Cancel';
        const confirmBtn = document.createElement('button');
        confirmBtn.type = 'button';
        confirmBtn.className = 'btn btn-outline-danger btn-sm pm-delete-confirm-btn';
        confirmBtn.setAttribute('data-pm-action', 'delete-confirm');
        confirmBtn.textContent = 'Delete';
        actions.appendChild(cancelBtn);
        actions.appendChild(confirmBtn);

        panel.appendChild(question);
        panel.appendChild(errorEl);
        panel.appendChild(actions);
        panel.addEventListener('keydown', function (event) {
            if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                closeInlineConfirm(box, true);
            }
        });

        const meta = box.querySelector('.pm-meta');
        box.insertBefore(panel, meta || null);
        cancelBtn.focus();
    }

    function renderDeletedBox(box) {
        if (editingBox === box) {
            editingBox = null;
            editSaving = false;
        }
        if (confirmingBox === box) {
            confirmingBox = null;
            confirmDeleting = false;
        }
        box.querySelectorAll(
            '.pm-body, .pm-images, .pm-edit-form, .pm-delete-confirm, .pm-deleted, .pm-edited, .pm-status, .pm-actions'
        ).forEach(function (el) {
            el.remove();
        });
        box.classList.remove('pm-editing', 'pm-confirming');
        box.classList.add('pm-is-deleted');
        box.dataset.deleted = 'true';
        box.dataset.editedAt = '';
        box.dataset.read = 'false';
        box.dataset.readAt = '';
        boxTextMap.set(box, '');

        const placeholder = document.createElement('div');
        placeholder.className = 'pm-deleted';
        placeholder.textContent = 'Message deleted';
        const meta = box.querySelector('.pm-meta');
        box.insertBefore(placeholder, meta || null);

        if (!meta) {
            const newMeta = document.createElement('div');
            newMeta.className = 'pm-meta';
            const time = document.createElement('time');
            time.className = 'pm-time';
            applyTimeElement(time, box.dataset.createdAt);
            newMeta.appendChild(time);
            box.appendChild(newMeta);
        }
    }

    async function submitInlineDelete(box) {
        if (confirmingBox !== box || confirmDeleting) return;
        const panel = box.querySelector('.pm-delete-confirm');
        if (!panel) return;
        const errorEl = panel.querySelector('.pm-delete-error');
        const cancelBtn = panel.querySelector('[data-pm-action="delete-cancel"]');
        const confirmBtn = panel.querySelector('[data-pm-action="delete-confirm"]');

        confirmDeleting = true;
        if (cancelBtn) cancelBtn.disabled = true;
        if (confirmBtn) {
            confirmBtn.disabled = true;
            confirmBtn.textContent = 'Deleting...';
        }
        if (errorEl) {
            errorEl.hidden = true;
            errorEl.textContent = '';
        }

        try {
            const res = await fetch(apiDetailBase + encodeURIComponent(box.getAttribute('data-id')) + '/', {
                method: 'DELETE',
                credentials: 'same-origin',
                headers: {
                    'X-CSRFToken': getCsrfToken(),
                    Accept: 'application/json',
                },
            });
            let data = null;
            try {
                data = await res.json();
            } catch (err) {
                data = null;
            }

            if (res.ok) {
                renderDeletedBox(box);
                refreshSidebarPreviewIfLast(box, 'Message deleted');
                box.setAttribute('tabindex', '-1');
                box.focus({ preventScroll: true });
                announceLive('Message deleted');
                return;
            }

            if (errorEl) {
                errorEl.textContent = (data && data.error) || ('Could not delete message (HTTP ' + res.status + ').');
                errorEl.hidden = false;
            }
        } catch (err) {
            console.error('Delete message failed', err);
            if (errorEl) {
                errorEl.textContent = 'Network error. Check your connection and try again.';
                errorEl.hidden = false;
            }
        } finally {
            if (confirmingBox === box) {
                confirmDeleting = false;
                if (cancelBtn) cancelBtn.disabled = false;
                if (confirmBtn) {
                    confirmBtn.disabled = false;
                    confirmBtn.textContent = 'Delete';
                }
            }
        }
    }

    function openPmLightbox(sources, startIndex, returnFocusEl) {
        if (!lightbox || !lightboxImage || !sources || !sources.length) return;
        lightboxSources = sources.slice();
        lightboxIndex = Math.max(0, Math.min(startIndex, sources.length - 1));
        lightboxReturnFocus = returnFocusEl || null;
        lightboxActive = true;
        updatePmLightbox();

        if (!lightbox.open) {
            if (typeof lightbox.showModal === 'function') {
                try {
                    lightbox.showModal();
                } catch (err) {
                    lightbox.setAttribute('open', '');
                }
            } else {
                lightbox.setAttribute('open', '');
            }
        }
        if (lightboxClose) lightboxClose.focus();
    }

    function updatePmLightbox() {
        if (!lightboxImage || !lightboxSources.length) return;
        const total = lightboxSources.length;
        const src = lightboxSources[lightboxIndex];
        lightboxImage.src = src;
        lightboxImage.alt = total > 1
            ? 'Private message image ' + (lightboxIndex + 1) + ' of ' + total
            : 'Private message image';
        const multiple = total > 1;
        if (lightboxPrev) lightboxPrev.hidden = !multiple;
        if (lightboxNext) lightboxNext.hidden = !multiple;
        if (lightboxCounter) {
            lightboxCounter.hidden = !multiple;
            lightboxCounter.textContent = multiple ? (lightboxIndex + 1) + ' / ' + total : '';
        }
    }

    function stepPmLightbox(delta) {
        if (lightboxSources.length <= 1) return;
        lightboxIndex = (lightboxIndex + delta + lightboxSources.length) % lightboxSources.length;
        updatePmLightbox();
    }

    function cleanupPmLightbox() {
        if (lightboxImage) {
            lightboxImage.removeAttribute('src');
            lightboxImage.alt = '';
        }
        lightboxSources = [];
        lightboxIndex = 0;
        const target = lightboxReturnFocus;
        lightboxReturnFocus = null;
        if (target && document.contains(target) && typeof target.focus === 'function') {
            try {
                target.focus({ preventScroll: true });
            } catch (err) {
                target.focus();
            }
        }
    }

    function closePmLightbox() {
        if (!lightbox || !lightboxActive) return;
        lightboxActive = false;
        if (lightbox.open && typeof lightbox.close === 'function') {
            lightbox.close();
        } else {
            lightbox.removeAttribute('open');
        }
        cleanupPmLightbox();
    }

    function scrollAndHighlight(box) {
        if (!box) return;
        try {
            box.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'center' });
        } catch (err) {
            thread.scrollTop = Math.max(0, box.offsetTop - thread.clientHeight / 2);
        }
        if (highlightedBox && highlightedBox !== box) highlightedBox.classList.remove('pm-highlight');
        if (highlightTimer) clearTimeout(highlightTimer);
        box.classList.remove('pm-highlight');
        void box.offsetWidth;
        box.classList.add('pm-highlight');
        highlightedBox = box;
        highlightTimer = window.setTimeout(function () {
            box.classList.remove('pm-highlight');
            if (highlightedBox === box) highlightedBox = null;
            highlightTimer = null;
        }, HIGHLIGHT_MS);
        box.setAttribute('tabindex', '-1');
        try {
            box.focus({ preventScroll: true });
        } catch (err) {
            box.focus();
        }
    }

    function buildHighlightedSnippet(text, term) {
        const fragment = document.createDocumentFragment();
        const clean = String(text || '').replace(/\s+/g, ' ').trim();
        const lowerText = clean.toLowerCase();
        const lowerTerm = term.toLowerCase();
        const firstIdx = lowerTerm ? lowerText.indexOf(lowerTerm) : -1;

        if (firstIdx === -1) {
            fragment.appendChild(document.createTextNode(clean.slice(0, 140) + (clean.length > 140 ? '…' : '')));
            return fragment;
        }

        let start = Math.max(0, firstIdx - 36);
        let end = Math.min(clean.length, Math.max(start + 140, firstIdx + term.length + 24));
        start = Math.max(0, Math.min(start, end - 140));

        if (start > 0) fragment.appendChild(document.createTextNode('…'));
        let cursor = start;
        let guard = 0;
        while (cursor < end && guard < 60) {
            guard += 1;
            const matchIdx = lowerText.indexOf(lowerTerm, cursor);
            if (matchIdx === -1 || matchIdx >= end) break;
            if (matchIdx > cursor) {
                fragment.appendChild(document.createTextNode(clean.slice(cursor, matchIdx)));
            }
            const matchEnd = Math.min(clean.length, matchIdx + term.length);
            const mark = document.createElement('mark');
            mark.className = 'pm-search-mark';
            mark.textContent = clean.slice(matchIdx, matchEnd);
            fragment.appendChild(mark);
            cursor = matchEnd;
            if (cursor > end) end = cursor;
        }
        if (end < clean.length && cursor < clean.length) {
            const tailEnd = Math.max(cursor, end);
            fragment.appendChild(document.createTextNode(clean.slice(cursor, tailEnd)));
        }
        if (end < clean.length) fragment.appendChild(document.createTextNode('…'));
        return fragment;
    }

    function openThreadSearch() {
        if (!searchPanel || !searchInput || !searchToggle) return;
        searchOpen = true;
        searchPanel.hidden = false;
        searchToggle.setAttribute('aria-expanded', 'true');
        searchInput.focus();
        if (searchInput.value.trim()) {
            scheduleSearch();
        }
    }

    function closeThreadSearch(restoreFocus) {
        if (!searchPanel || !searchToggle) return;
        searchOpen = false;
        if (searchTimer) {
            clearTimeout(searchTimer);
            searchTimer = null;
        }
        if (searchAbort) {
            searchAbort.abort();
            searchAbort = null;
        }
        searchSeq += 1;
        jumpingToResult = false;
        if (searchInput) searchInput.value = '';
        if (searchList) searchList.textContent = '';
        if (searchStatus) {
            searchStatus.textContent = '';
            searchStatus.classList.remove('error');
        }
        if (searchResults) searchResults.hidden = true;
        searchPanel.hidden = true;
        searchToggle.setAttribute('aria-expanded', 'false');
        if (restoreFocus !== false) searchToggle.focus();
    }

    function scheduleSearch() {
        if (!searchInput) return;
        if (searchTimer) clearTimeout(searchTimer);
        if (searchAbort) {
            searchAbort.abort();
            searchAbort = null;
        }
        searchSeq += 1;
        const term = searchInput.value.trim();
        if (!term) {
            if (searchResults) searchResults.hidden = true;
            if (searchList) searchList.textContent = '';
            if (searchStatus) {
                searchStatus.textContent = '';
                searchStatus.classList.remove('error');
            }
            return;
        }
        if (searchResults) searchResults.hidden = false;
        if (searchStatus) {
            searchStatus.classList.remove('error');
            searchStatus.textContent = 'Searching...';
        }
        if (searchList) searchList.textContent = '';
        searchTimer = window.setTimeout(function () {
            searchTimer = null;
            runThreadSearch(term);
        }, SEARCH_DEBOUNCE_MS);
    }

    async function runThreadSearch(term) {
        if (!searchInput || !searchStatus || !searchList || !searchResults) return;
        if (term !== searchInput.value.trim()) return;

        searchAbort = new AbortController();
        const controller = searchAbort;
        const seq = searchSeq;

        try {
            const params = new URLSearchParams({ with: otherUsername, q: term });
            const res = await fetch(apiUrl + '?' + params.toString(), {
                credentials: 'same-origin',
                headers: { Accept: 'application/json' },
                signal: controller.signal,
            });
            let data = null;
            try {
                data = await res.json();
            } catch (err) {
                data = null;
            }
            if (controller.signal.aborted || seq !== searchSeq || term !== searchInput.value.trim()) return;

            searchList.textContent = '';
            if (!res.ok) {
                searchStatus.classList.add('error');
                searchStatus.textContent = (data && data.error) || 'Search failed. Please try again.';
                return;
            }

            const results = data && Array.isArray(data.results) ? data.results : [];
            if (!results.length) {
                searchStatus.textContent = 'No messages found';
                return;
            }

            const hasMore = Boolean(data.has_more);
            searchStatus.textContent = results.length + (hasMore ? '+' : '') + ' result' + (results.length === 1 && !hasMore ? '' : 's');
            const fragment = document.createDocumentFragment();
            results.forEach(function (pm) {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'pm-search-result';
                btn.setAttribute('data-result-id', String(pm.id));

                const top = document.createElement('span');
                top.className = 'pm-search-result-top';
                const sender = document.createElement('span');
                sender.className = 'pm-search-sender';
                const senderName = pm.sender === currentUsername ? 'You' : (pm.sender || otherUsername);
                sender.textContent = senderName + ':';
                const time = document.createElement('time');
                time.className = 'pm-search-time';
                applyTimeElement(time, pm.created_at);
                top.appendChild(sender);
                top.appendChild(time);

                const snippet = document.createElement('span');
                snippet.className = 'pm-search-snippet';
                snippet.appendChild(buildHighlightedSnippet(pm.message || '', term));

                btn.appendChild(top);
                btn.appendChild(snippet);
                fragment.appendChild(btn);
            });
            searchList.appendChild(fragment);
        } catch (err) {
            if (controller.signal.aborted) return;
            console.error('Message search failed', err);
            searchList.textContent = '';
            searchStatus.classList.add('error');
            searchStatus.textContent = 'Network error. Could not search messages.';
        }
    }

    async function jumpToSearchResult(targetId) {
        if (Number.isNaN(targetId) || targetId < 1 || jumpingToResult) return;
        const existing = findBoxById(targetId);
        if (existing) {
            if (searchResults) searchResults.hidden = true;
            scrollAndHighlight(existing);
            return;
        }

        jumpingToResult = true;
        if (searchResults) searchResults.hidden = false;
        if (searchStatus) {
            searchStatus.classList.remove('error');
            searchStatus.textContent = 'Loading message...';
        }
        if (searchList) searchList.textContent = '';

        try {
            const params = new URLSearchParams({ with: otherUsername, around_id: String(targetId) });
            const res = await fetch(apiUrl + '?' + params.toString(), {
                credentials: 'same-origin',
                headers: { Accept: 'application/json' },
            });
            let raw = null;
            try {
                raw = await res.json();
            } catch (err) {
                raw = null;
            }

            if (!res.ok || !raw || !Array.isArray(raw.results)) {
                if (searchStatus) {
                    searchStatus.classList.add('error');
                    searchStatus.textContent = (raw && raw.error) || ('Could not load message (HTTP ' + res.status + ').');
                }
                return;
            }

            editingBox = null;
            editSaving = false;
            confirmingBox = null;
            confirmDeleting = false;

            const items = raw.results.slice().sort(function (a, b) { return Number(a.id) - Number(b.id); });
            thread.querySelectorAll('.pm-box, .pm-day-divider, .pm-new-divider, #threadEmpty').forEach(function (el) {
                el.remove();
            });
            const fragment = document.createDocumentFragment();
            const seen = new Set();
            items.forEach(function (pm) {
                if (!pm || seen.has(String(pm.id))) return;
                seen.add(String(pm.id));
                fragment.appendChild(buildBubble(pm));
            });
            thread.appendChild(fragment);
            syncDaySeparators();

            const hasOlder = typeof raw.has_older !== 'undefined' ? Boolean(raw.has_older) : Boolean(raw.has_more);
            if (loadOlderBtn) {
                loadOlderBtn.hidden = !hasOlder;
                const oldest = getOldestBoxId();
                loadOlderBtn.dataset.beforeId = oldest !== null ? String(oldest) : '';
            }

            unreadPollCount = 0;
            if (jumpToLatestBtn) jumpToLatestBtn.hidden = true;
            catchUpTargetId = maxKnownId;
            lastId = getCurrentLastId();
            threadRenderEpoch += 1;

            if (searchResults) searchResults.hidden = true;
            if (searchStatus) {
                searchStatus.textContent = '';
                searchStatus.classList.remove('error');
            }

            const targetBox = findBoxById(targetId);
            scrollAndHighlight(targetBox);
            schedulePoll(1200);
        } catch (err) {
            console.error('around_id load failed', err);
            if (searchStatus) {
                searchStatus.classList.add('error');
                searchStatus.textContent = 'Network error. Could not load message.';
            }
        } finally {
            jumpingToResult = false;
        }
    }

    function addPendingFiles(fileList) {
        if (!fileList || !fileList.length) return;
        const errors = [];
        const allowedTypes = ['image/png', 'image/jpeg', 'image/gif'];
        Array.prototype.forEach.call(fileList, function (originalFile) {
            if (!originalFile || !originalFile.size) return;
            let file = originalFile;
            const type = (file.type || '').toLowerCase();
            let validType = allowedTypes.indexOf(type) !== -1;
            if (!validType && !type) {
                validType = /\.(png|jpe?g|gif)$/i.test(file.name || '');
            }
            if (!validType) {
                errors.push('Only PNG, JPG, or GIF images can be attached.');
                return;
            }
            if (file.size > maxImageBytes) {
                errors.push('Each image must be ' + maxImageSizeMb + ' MB or smaller.');
                return;
            }
            if (pendingImages.length >= maxImages) {
                errors.push('Up to ' + maxImages + ' images per message.');
                return;
            }
            if (!file.name || !/\.(png|jpe?g|gif)$/i.test(file.name)) {
                const ext = type === 'image/jpeg' ? '.jpg' : (type === 'image/gif' ? '.gif' : '.png');
                try {
                    file = new File([file], 'pasted-image-' + Date.now() + '-' + (pendingImages.length + 1) + ext, {
                        type: type || 'image/png',
                        lastModified: Date.now(),
                    });
                } catch (err) {
                    /* keep original file object */
                }
            }
            pendingImages.push(file);
        });
        renderAttachmentPreviews();
        if (errors.length) {
            setStatus(errors.filter(function (msg, idx) { return errors.indexOf(msg) === idx; }).join(' '), true);
        } else if (pendingImages.length) {
            setStatus('', false);
        }
    }

    function renderAttachmentPreviews() {
        if (!attachmentPreview || !attachmentList) return;
        attachmentPreview.hidden = pendingImages.length === 0;
        if (attachmentCount) {
            attachmentCount.textContent = pendingImages.length
                ? pendingImages.length + ' of ' + maxImages + ' images selected'
                : '';
        }
        attachmentList.textContent = '';
        pendingImages.forEach(function (file, index) {
            const item = document.createElement('div');
            item.className = 'pm-attachment-item';

            const img = document.createElement('img');
            img.className = 'pm-attachment-thumb';
            img.alt = file.name ? 'Selected image: ' + file.name : 'Selected image ' + (index + 1);
            try {
                const reader = new FileReader();
                reader.onload = function () {
                    if (typeof reader.result === 'string') img.src = reader.result;
                };
                reader.readAsDataURL(file);
            } catch (err) {
                /* preview unavailable; filename still shown via alt/title */
            }
            item.title = file.name || ('Image ' + (index + 1));

            const removeBtn = document.createElement('button');
            removeBtn.type = 'button';
            removeBtn.className = 'pm-attachment-remove';
            removeBtn.setAttribute('data-remove-index', String(index));
            removeBtn.setAttribute('aria-label', 'Remove ' + (file.name || 'image ' + (index + 1)));
            removeBtn.title = 'Remove image';
            removeBtn.innerHTML = '<i class="fas fa-xmark" aria-hidden="true"></i>';

            item.appendChild(img);
            item.appendChild(removeBtn);
            attachmentList.appendChild(item);
        });
    }

    if (searchToggle) {
        searchToggle.addEventListener('click', function () {
            if (searchOpen) closeThreadSearch(true);
            else openThreadSearch();
        });
    }
    if (searchClose) {
        searchClose.addEventListener('click', function () {
            closeThreadSearch(true);
        });
    }
    if (searchPanel) {
        searchPanel.addEventListener('keydown', function (event) {
            if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                closeThreadSearch(true);
            }
        });
    }
    if (searchInput) {
        searchInput.addEventListener('input', scheduleSearch);
        searchInput.addEventListener('focus', function () {
            if (searchInput.value.trim() && searchResults && searchResults.hidden && searchList && !searchList.hasChildNodes()) {
                scheduleSearch();
            }
        });
    }
    if (searchList) {
        searchList.addEventListener('click', function (event) {
            const btn = event.target.closest('.pm-search-result');
            if (!btn || !searchList.contains(btn)) return;
            const targetId = parseInt(btn.getAttribute('data-result-id'), 10);
            jumpToSearchResult(targetId);
        });
    }

    thread.addEventListener('click', function (event) {
        const actionBtn = event.target.closest('[data-pm-action]');
        if (actionBtn && thread.contains(actionBtn)) {
            const box = actionBtn.closest('.pm-box');
            if (!box) return;
            const action = actionBtn.getAttribute('data-pm-action');
            if (action === 'edit') openInlineEdit(box);
            else if (action === 'delete') openInlineConfirm(box);
            else if (action === 'edit-cancel') closeInlineEdit(box, true);
            else if (action === 'delete-cancel') closeInlineConfirm(box, true);
            else if (action === 'delete-confirm') submitInlineDelete(box);
            return;
        }

        const trigger = event.target.closest('.pm-image-btn') || event.target.closest('.pm-images img');
        if (!trigger || !thread.contains(trigger)) return;
        const box = trigger.closest('.pm-box');
        if (!box) return;
        const imgs = Array.prototype.slice.call(box.querySelectorAll('.pm-images img'));
        if (!imgs.length) return;
        const clickedImg = trigger.tagName === 'IMG' ? trigger : trigger.querySelector('img');
        const index = Math.max(0, imgs.indexOf(clickedImg));
        const sources = imgs.map(function (img) { return img.getAttribute('src') || img.src; });
        openPmLightbox(sources, index, trigger.closest('.pm-image-btn') || trigger);
    });

    if (loadOlderBtn) {
        loadOlderBtn.addEventListener('click', async function () {
            if (loadingOlder) return;
            const beforeId = parseInt(loadOlderBtn.dataset.beforeId || '', 10);
            if (Number.isNaN(beforeId) || beforeId < 1) return;
            loadingOlder = true;
            loadOlderBtn.disabled = true;
            setStatus('');
            try {
                const params = new URLSearchParams({ with: otherUsername, before_id: String(beforeId) });
                const receiptIds = collectOwnReceiptIds();
                if (receiptIds.length) params.set('receipt_ids', receiptIds.join(','));
                const res = await fetch(apiUrl + '?' + params.toString(), {
                    credentials: 'same-origin',
                    headers: { Accept: 'application/json' },
                });
                if (!res.ok) throw new Error('load older failed: ' + res.status);
                const data = parseListResponse(await res.json());
                const anchorBox = thread.querySelector('.pm-box');
                const anchorTop = anchorBox ? anchorBox.getBoundingClientRect().top : null;
                const fragment = document.createDocumentFragment();
                let added = 0;
                data.results.forEach(function (pm) {
                    if (!findBoxById(pm.id)) {
                        fragment.appendChild(buildBubble(pm));
                        added += 1;
                    }
                });
                if (added) {
                    thread.querySelectorAll('.pm-day-divider').forEach(function (el) { el.remove(); });
                    const firstBox = thread.querySelector('.pm-box');
                    thread.insertBefore(fragment, firstBox || null);
                    syncDaySeparators();
                    if (anchorBox && anchorTop !== null) {
                        thread.scrollTop += anchorBox.getBoundingClientRect().top - anchorTop;
                    }
                }
                applyReceipts(data.receipts);
                const oldest = getOldestBoxId();
                if (oldest) loadOlderBtn.dataset.beforeId = String(oldest);
                loadOlderBtn.hidden = !data.has_more;
            } catch (error) {
                console.error('Load older failed', error);
                setStatus('Could not load older messages. Try again.', true);
            } finally {
                loadingOlder = false;
                loadOlderBtn.disabled = false;
            }
        });
    }

    thread.addEventListener('scroll', function () {
        if (isNearBottom()) {
            if (unreadPollCount !== 0 || (jumpToLatestBtn && !jumpToLatestBtn.hidden)) {
                unreadPollCount = 0;
                if (jumpToLatestBtn) jumpToLatestBtn.hidden = true;
            }
            if (thread.querySelector('.pm-new-divider')) removeNewMessagesDivider();
        }
    }, { passive: true });

    if (jumpToLatestBtn) {
        jumpToLatestBtn.addEventListener('click', function () {
            unreadPollCount = 0;
            jumpToLatestBtn.hidden = true;
            removeNewMessagesDivider();
            if (prefersReducedMotion()) {
                scrollToLatest();
            } else {
                try {
                    thread.scrollTo({ top: thread.scrollHeight, behavior: 'smooth' });
                } catch (err) {
                    scrollToLatest();
                }
            }
            const boxes = thread.querySelectorAll('.pm-box');
            const lastBox = boxes.length ? boxes[boxes.length - 1] : null;
            if (lastBox) {
                lastBox.setAttribute('tabindex', '-1');
                try {
                    lastBox.focus({ preventScroll: true });
                } catch (err) {
                    /* focus optional */
                }
            }
        });
    }

    if (lightbox) {
        if (lightboxClose) lightboxClose.addEventListener('click', closePmLightbox);
        if (lightboxPrev) lightboxPrev.addEventListener('click', function () { stepPmLightbox(-1); });
        if (lightboxNext) lightboxNext.addEventListener('click', function () { stepPmLightbox(1); });
        lightbox.addEventListener('click', function (event) {
            if (event.target === lightbox || event.target === lightboxInner) closePmLightbox();
        });
        lightbox.addEventListener('cancel', function (event) {
            event.preventDefault();
            closePmLightbox();
        });
        lightbox.addEventListener('close', function () {
            if (!lightboxActive) return;
            lightboxActive = false;
            cleanupPmLightbox();
        });
        lightbox.addEventListener('keydown', function (event) {
            if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                closePmLightbox();
            } else if (event.key === 'ArrowRight' && lightboxSources.length > 1) {
                event.preventDefault();
                stepPmLightbox(1);
            } else if (event.key === 'ArrowLeft' && lightboxSources.length > 1) {
                event.preventDefault();
                stepPmLightbox(-1);
            } else if (event.key === 'Tab') {
                const focusables = Array.prototype.slice.call(
                    lightbox.querySelectorAll('button:not(:disabled)')
                ).filter(function (btn) { return !btn.hidden; });
                if (!focusables.length) return;
                const first = focusables[0];
                const last = focusables[focusables.length - 1];
                if (event.shiftKey && (document.activeElement === first || !lightbox.contains(document.activeElement))) {
                    event.preventDefault();
                    last.focus();
                } else if (!event.shiftKey && (document.activeElement === last || !lightbox.contains(document.activeElement))) {
                    event.preventDefault();
                    first.focus();
                }
            }
        });
    }

    if (attachmentList) {
        attachmentList.addEventListener('click', function (event) {
            const btn = event.target.closest('.pm-attachment-remove');
            if (!btn) return;
            const index = parseInt(btn.getAttribute('data-remove-index'), 10);
            if (Number.isNaN(index) || index < 0 || index >= pendingImages.length) return;
            pendingImages.splice(index, 1);
            renderAttachmentPreviews();
            if (statusSpan && statusSpan.classList.contains('error')) setStatus('', false);
        });
    }

    if (imageInput) {
        imageInput.addEventListener('change', function () {
            const files = imageInput.files ? Array.from(imageInput.files) : [];
            addPendingFiles(files);
            imageInput.value = '';
        });
    }

    if (messageInput) {
        messageInput.addEventListener('keydown', function (event) {
            if (event.key !== 'Enter' || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
            if (event.isComposing || event.keyCode === 229 || event.repeat) return;
            event.preventDefault();
            pmForm.requestSubmit();
        });
        messageInput.addEventListener('input', function () {
            this.style.height = 'auto';
            this.style.height = Math.min(this.scrollHeight, 140) + 'px';
        });
        messageInput.addEventListener('paste', function (event) {
            const clipboard = event.clipboardData;
            if (!clipboard || !clipboard.items) return;
            const files = [];
            Array.prototype.forEach.call(clipboard.items, function (item) {
                if (item.kind === 'file' && item.type && item.type.indexOf('image/') === 0) {
                    const file = item.getAsFile();
                    if (file) files.push(file);
                }
            });
            if (files.length) {
                event.preventDefault();
                addPendingFiles(files);
            }
        });
    }

    pmForm.addEventListener('submit', async function (event) {
        event.preventDefault();
        if (sending) return;
        const text = messageInput && messageInput.value ? messageInput.value.trim() : '';
        const files = pendingImages.slice();
        if (!text && files.length === 0) {
            setStatus('Write a message or attach an image first.', true);
            return;
        }
        if (files.length > maxImages) {
            setStatus('Up to ' + maxImages + ' images per message.', true);
            return;
        }

        const body = new FormData();
        body.append('receiver', otherUsername);
        body.append('message', text);
        files.forEach(function (file) {
            body.append('images', file);
        });

        sending = true;
        if (submitBtn) submitBtn.disabled = true;
        setStatus('Sending...', false);
        try {
            const res = await fetch(apiUrl, {
                method: 'POST',
                headers: { 'X-CSRFToken': getCsrfToken(), Accept: 'application/json' },
                credentials: 'same-origin',
                body: body,
            });
            let data = null;
            try {
                data = await res.json();
            } catch (_) {
                data = null;
            }
            if (res.status === 201 && data) {
                appendMessages([data], true);
                const id = parseInt(data.id, 10);
                if (!Number.isNaN(id)) {
                    if (id > lastId) lastId = id;
                    if (id > maxKnownId) maxKnownId = id;
                }
                catchUpTargetId = 0;
                if (messageInput) {
                    messageInput.value = '';
                    messageInput.style.height = 'auto';
                    messageInput.focus();
                }
                if (imageInput) imageInput.value = '';
                pendingImages = [];
                renderAttachmentPreviews();
                setStatus('Sent', false);
            } else if (res.status === 401 || res.status === 403) {
                stopped = true;
                setStatus((data && data.error) || 'You are no longer allowed to send messages here. Refresh the page.', true);
            } else {
                setStatus((data && data.error) || ('Failed to send (HTTP ' + res.status + ').'), true);
            }
        } catch (error) {
            console.error('Send failed', error);
            setStatus('Network error. Check the thread before retrying.', true);
        } finally {
            sending = false;
            if (submitBtn) submitBtn.disabled = false;
        }
    });

    enhanceExistingBoxes();
    localizeExistingTimes();
    syncDaySeparators();
    const aroundId = parseInt(thread.getAttribute('data-around-id') || '', 10);
    if (!Number.isNaN(aroundId) && aroundId > 0) {
        const targetBox = findBoxById(aroundId);
        if (targetBox) scrollAndHighlight(targetBox);
        else scrollToLatest();
    } else {
        scrollToLatest();
    }
    schedulePoll(800);
});

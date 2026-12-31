document.addEventListener('DOMContentLoaded', function () {
    const thread = document.getElementById('threadMessages');
    const pmForm = document.getElementById('pmForm');
    if (!thread || !pmForm) return;

    const currentUsername = thread.getAttribute('data-username') || '';
    const otherUsername = thread.getAttribute('data-other') || '';
    const apiUrl = thread.getAttribute('data-api-url') || '/api/private-messages/';
    const rawInboxUrl = thread.getAttribute('data-inbox-url') || '/inbox/';
    const inboxUrl = rawInboxUrl.endsWith('/') ? rawInboxUrl : rawInboxUrl + '/';

    const messageInput = document.getElementById('pmMessage');
    const imageInput = document.getElementById('pm_images');
    const statusSpan = document.getElementById('submitStatus');
    const submitBtn = document.getElementById('submitBtn');
    const loadOlderBtn = document.getElementById('loadOlderBtn');
    const POLL_MS = 4000;
    const MAX_POLL_MS = 30000;

    let lastId = getCurrentLastId();
    let pollTimer = null;
    let stopped = false;
    let failureCount = 0;
    let sending = false;
    let loadingOlder = false;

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
            applyTimeElement(el, el.getAttribute('datetime'));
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

    function isNearBottom() {
        return thread.scrollHeight - thread.scrollTop - thread.clientHeight < 90;
    }

    function scrollToLatest() {
        thread.scrollTop = thread.scrollHeight;
    }

    function previewText(pm) {
        if (pm.message) return pm.message;
        if (pm.images && pm.images.length) return 'Photo';
        return '';
    }

    function updateConversationRow(pm) {
        const list = document.getElementById('conversationList');
        const empty = document.getElementById('conversationEmpty');
        if (!list) return;

        let row = Array.from(list.querySelectorAll('.conversation-row')).find(function (candidate) {
            return candidate.dataset.username === otherUsername;
        });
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

    function buildBubble(pm) {
        const box = document.createElement('article');
        box.className = 'pm-box ' + (pm.sender === currentUsername ? 'pm-sent' : 'pm-received');
        box.setAttribute('data-id', String(pm.id));

        if (pm.message) {
            const body = document.createElement('div');
            body.className = 'pm-body';
            body.innerHTML = escapeHtml(pm.message).replace(/\n/g, '<br>');
            box.appendChild(body);
        }

        if (pm.images && pm.images.length) {
            const images = document.createElement('div');
            images.className = 'pm-images';
            pm.images.forEach(function (src) {
                const wrapper = document.createElement('div');
                wrapper.className = 'message-image';
                const img = document.createElement('img');
                img.src = src;
                img.alt = 'Private message image';
                img.loading = 'lazy';
                wrapper.appendChild(img);
                images.appendChild(wrapper);
            });
            box.appendChild(images);
        }

        const time = document.createElement('time');
        time.className = 'pm-time';
        applyTimeElement(time, pm.created_at);
        box.appendChild(time);
        return box;
    }

    function appendMessages(items, forceScroll) {
        if (!items.length) return;
        const empty = document.getElementById('threadEmpty');
        if (empty) empty.remove();
        const shouldScroll = forceScroll || isNearBottom();
        let appendedAny = false;
        items.forEach(function (pm) {
            if (thread.querySelector('.pm-box[data-id="' + pm.id + '"]')) return;
            thread.appendChild(buildBubble(pm));
            updateConversationRow(pm);
            appendedAny = true;
        });
        if (appendedAny && shouldScroll) scrollToLatest();
    }

    function parseListResponse(data) {
        if (Array.isArray(data)) return { results: data, has_more: false };
        if (data && Array.isArray(data.results)) {
            return { results: data.results, has_more: Boolean(data.has_more) };
        }
        return { results: [], has_more: false };
    }

    function schedulePoll(ms) {
        if (pollTimer) clearTimeout(pollTimer);
        pollTimer = null;
        if (!stopped && !document.hidden) {
            pollTimer = window.setTimeout(runPoll, ms);
        }
    }

    async function fetchNew() {
        const params = new URLSearchParams({ with: otherUsername });
        if (lastId > 0) params.set('since_id', String(lastId));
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
        const data = parseListResponse(await res.json());
        if (data.results.length) {
            appendMessages(data.results, false);
            data.results.forEach(function (item) {
                const value = parseInt(item.id, 10);
                if (!Number.isNaN(value) && value > lastId) lastId = value;
            });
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
                const res = await fetch(apiUrl + '?' + params.toString(), {
                    credentials: 'same-origin',
                    headers: { Accept: 'application/json' },
                });
                if (!res.ok) throw new Error('load older failed: ' + res.status);
                const data = parseListResponse(await res.json());
                const oldHeight = thread.scrollHeight;
                const oldTop = thread.scrollTop;
                const fragment = document.createDocumentFragment();
                let added = 0;
                data.results.forEach(function (pm) {
                    if (!thread.querySelector('.pm-box[data-id="' + pm.id + '"]')) {
                        fragment.appendChild(buildBubble(pm));
                        added += 1;
                    }
                });
                if (added) {
                    const firstBox = thread.querySelector('.pm-box');
                    thread.insertBefore(fragment, firstBox || null);
                    thread.scrollTop = thread.scrollHeight - oldHeight + oldTop;
                }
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

    localizeExistingTimes();
    scrollToLatest();
    schedulePoll(800);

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
    }

    pmForm.addEventListener('submit', async function (event) {
        event.preventDefault();
        if (sending) return;
        const text = messageInput && messageInput.value ? messageInput.value.trim() : '';
        const files = imageInput && imageInput.files
            ? Array.from(imageInput.files).filter(function (f) { return f && f.name && f.size > 0; })
            : [];
        if (!text && files.length === 0) {
            setStatus('Write a message or attach an image first.', true);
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
                if (!Number.isNaN(id) && id > lastId) lastId = id;
                if (messageInput) {
                    messageInput.value = '';
                    messageInput.style.height = 'auto';
                    messageInput.focus();
                }
                if (imageInput) imageInput.value = '';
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
});

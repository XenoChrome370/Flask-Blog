document.addEventListener('DOMContentLoaded', function () {
    const thread = document.getElementById('threadMessages');
    const pmForm = document.getElementById('pmForm');
    if (!thread || !pmForm) return;

    const currentUsername = thread.getAttribute('data-username') || '';
    const otherUsername = thread.getAttribute('data-other') || '';
    const messageInput = document.getElementById('pmMessage');
    const imageInput = document.getElementById('pm_images');
    const statusSpan = document.getElementById('submitStatus');
    const POLL_MS = 4000;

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
        return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
    }

    function getCurrentLastId() {
        let max = 0;
        thread.querySelectorAll('.pm-box').forEach(function (box) {
            const value = parseInt(box.getAttribute('data-id'), 10);
            if (!Number.isNaN(value) && value > max) max = value;
        });
        return max;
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

        let row = list.querySelector('.conversation-row[data-username="' + otherUsername + '"]');
        if (!row) {
            row = document.createElement('a');
            row.className = 'conversation-row active';
            row.href = '/inbox/' + encodeURIComponent(otherUsername) + '/';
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

        const preview = row.querySelector('.conversation-preview');
        const time = row.querySelector('time');
        const prefix = pm.sender === currentUsername ? 'You: ' : '';
        if (preview) preview.textContent = prefix + previewText(pm);
        if (time) {
            time.dateTime = pm.created_at || '';
            time.textContent = formatTime(pm.created_at);
        }
        const unread = row.querySelector('.conversation-unread');
        if (unread) unread.remove();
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
        time.dateTime = pm.created_at || '';
        time.textContent = formatTime(pm.created_at);
        box.appendChild(time);
        return box;
    }

    function appendMessages(items, forceScroll) {
        if (!items.length) return;
        const empty = document.getElementById('threadEmpty');
        if (empty) empty.remove();
        const shouldScroll = forceScroll || isNearBottom();
        items.forEach(function (pm) {
            if (thread.querySelector('.pm-box[data-id="' + pm.id + '"]')) return;
            thread.appendChild(buildBubble(pm));
            updateConversationRow(pm);
        });
        if (shouldScroll) scrollToLatest();
    }

    let lastId = getCurrentLastId();
    scrollToLatest();

    async function fetchNew() {
        try {
            const params = new URLSearchParams({ with: otherUsername });
            if (lastId > 0) params.set('since_id', String(lastId));
            const res = await fetch('/api/private-messages/?' + params.toString(), {
                credentials: 'same-origin',
            });
            if (!res.ok) return;
            const data = await res.json();
            if (!Array.isArray(data) || data.length === 0) return;
            appendMessages(data, false);
            const ids = data.map(function (item) { return parseInt(item.id, 10); }).filter(function (n) { return !Number.isNaN(n); });
            if (ids.length) lastId = Math.max(lastId, Math.max.apply(null, ids));
        } catch (error) {
            console.error('PM poll failed', error);
        }
    }

    setTimeout(fetchNew, 800);
    setInterval(fetchNew, POLL_MS);

    if (messageInput) {
        messageInput.addEventListener('keydown', function (event) {
            if (event.key !== 'Enter' || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
            event.preventDefault();
            if (event.isComposing || event.keyCode === 229 || event.repeat) return;
            pmForm.requestSubmit();
        });
        messageInput.addEventListener('input', function () {
            this.style.height = 'auto';
            this.style.height = Math.min(this.scrollHeight, 140) + 'px';
        });
    }

    pmForm.addEventListener('submit', async function (event) {
        event.preventDefault();
        const text = (messageInput && messageInput.value ? messageInput.value : '').trim();
        const files = imageInput && imageInput.files ? imageInput.files : [];
        if (!text && (!files || files.length === 0)) return;

        const body = new FormData();
        body.append('receiver', otherUsername);
        body.append('message', text);
        Array.from(files).forEach(function (file) {
            body.append('pm_images', file);
        });

        try {
            if (statusSpan) statusSpan.textContent = 'Sending...';
            const res = await fetch('/api/private-messages/', {
                method: 'POST',
                headers: { 'X-CSRFToken': getCsrfToken() },
                credentials: 'same-origin',
                body: body,
            });
            const data = await res.json();
            if (res.status === 201) {
                appendMessages([data], true);
                lastId = Math.max(lastId, parseInt(data.id, 10) || lastId);
                if (messageInput) {
                    messageInput.value = '';
                    messageInput.style.height = 'auto';
                    messageInput.focus();
                }
                if (imageInput) imageInput.value = '';
                if (statusSpan) statusSpan.textContent = 'Sent';
            } else if (statusSpan) {
                statusSpan.textContent = data.error || 'Failed to send';
            }
        } catch (error) {
            console.error('Send failed', error);
            if (statusSpan) statusSpan.textContent = 'Failed to send';
        }
    });
});

document.addEventListener('DOMContentLoaded', function () {
    const shell = document.querySelector('.inbox-shell[data-conversations-url]');
    if (!shell) return;

    const apiUrl = shell.getAttribute('data-conversations-url');
    const inboxUrl = shell.getAttribute('data-inbox-url') || '/inbox/';
    const POLL_MS = 4000;
    const MAX_POLL_MS = 30000;
    let timer = null;
    let stopped = false;
    let failureCount = 0;

    function updateNavBadge(count) {
        const link = document.querySelector('a.navbar-item[aria-label^="Messages"]');
        if (!link) return;
        link.setAttribute('aria-label', count ? 'Messages, ' + count + ' unread' : 'Messages');
        let badge = link.querySelector('.nav-unread-count');
        if (count > 0) {
            if (!badge) {
                badge = document.createElement('span');
                badge.className = 'nav-unread-count';
                badge.setAttribute('aria-hidden', 'true');
                link.appendChild(badge);
            }
            badge.textContent = String(count);
        } else if (badge) {
            badge.remove();
        }
    }

    function conversationList() {
        let list = document.getElementById('conversationList');
        if (list) return list;
        const empty = document.getElementById('conversationEmpty');
        list = document.createElement('div');
        list.className = 'conversation-list';
        list.id = 'conversationList';
        if (empty && empty.parentNode) {
            empty.parentNode.insertBefore(list, empty.nextSibling);
        } else {
            shell.querySelector('.inbox-list').appendChild(list);
        }
        return list;
    }

    function previewFor(conv) {
        return conv.preview || '';
    }

    function upsertRow(conv) {
        const list = conversationList();
        let row = list.querySelector('.conversation-row[data-username="' + conv.username.replace(/"/g, '') + '"]');
        if (!row) {
            row = document.createElement('a');
            row.className = 'conversation-row';
            row.dataset.username = conv.username;
            row.href = inboxUrl.replace(/\/?$/, '/') + encodeURIComponent(conv.username) + '/';
            const avatar = document.createElement('span');
            avatar.className = 'conversation-avatar avatar-fallback';
            avatar.setAttribute('aria-hidden', 'true');
            avatar.textContent = (conv.username || '?').slice(0, 1).toUpperCase();
            const copy = document.createElement('span');
            copy.className = 'conversation-copy';
            const top = document.createElement('span');
            top.className = 'conversation-top';
            const name = document.createElement('strong');
            name.textContent = conv.username;
            top.appendChild(name);
            const preview = document.createElement('span');
            preview.className = 'conversation-preview';
            copy.appendChild(top);
            copy.appendChild(preview);
            row.appendChild(avatar);
            row.appendChild(copy);
            list.appendChild(row);
            const empty = document.getElementById('conversationEmpty');
            if (empty) empty.hidden = true;
            list.hidden = false;
        }
        const preview = row.querySelector('.conversation-preview');
        if (preview) preview.textContent = previewFor(conv);
        let unread = row.querySelector('.conversation-unread');
        if (conv.unread_count) {
            if (!unread) {
                unread = document.createElement('span');
                unread.className = 'conversation-unread';
                row.appendChild(unread);
            }
            unread.textContent = String(conv.unread_count);
            unread.setAttribute('aria-label', conv.unread_count + ' unread');
        } else if (unread) {
            unread.remove();
        }
        return row;
    }

    function applyConversations(payload) {
        updateNavBadge(payload.unread_count || 0);
        const list = document.getElementById('conversationList');
        const seen = {};
        (payload.conversations || []).forEach(function (conv) {
            seen[conv.username] = true;
            upsertRow(conv);
        });
        if (list) {
            list.querySelectorAll('.conversation-row').forEach(function (row) {
                if (!seen[row.dataset.username]) row.remove();
            });
            const rows = Array.from(list.querySelectorAll('.conversation-row'));
            (payload.conversations || []).forEach(function (conv) {
                const row = rows.find(function (item) { return item.dataset.username === conv.username; });
                if (row) list.appendChild(row);
            });
        }
    }

    function schedule(ms) {
        if (timer) clearTimeout(timer);
        timer = null;
        if (!stopped && !document.hidden) {
            timer = window.setTimeout(poll, ms);
        }
    }

    async function poll() {
        timer = null;
        if (stopped || document.hidden) return;
        try {
            const res = await fetch(apiUrl, {
                credentials: 'same-origin',
                headers: { Accept: 'application/json' },
            });
            if (res.status === 401 || res.status === 403) {
                stopped = true;
                return;
            }
            if (!res.ok) throw new Error('inbox poll failed');
            applyConversations(await res.json());
            failureCount = 0;
            schedule(POLL_MS);
        } catch (err) {
            failureCount += 1;
            schedule(Math.min(POLL_MS * Math.pow(2, Math.min(failureCount - 1, 3)), MAX_POLL_MS));
        }
    }

    document.addEventListener('visibilitychange', function () {
        if (document.hidden) {
            if (timer) clearTimeout(timer);
            timer = null;
        } else if (!stopped) {
            schedule(300);
        }
    });

    schedule(POLL_MS);
});

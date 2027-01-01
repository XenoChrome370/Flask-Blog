document.addEventListener('DOMContentLoaded', function () {
    const toggleBtn = document.getElementById('toggleAdvancedSettings');
    const advancedSettings = document.getElementById('advancedSettings');
    if (toggleBtn && advancedSettings) {
        toggleBtn.addEventListener('click', function () {
            const willOpen = advancedSettings.hidden;
            advancedSettings.hidden = !willOpen;
            toggleBtn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
        });
    }

    const messageForm = document.getElementById('messageForm');
    const messageInput = messageForm ? messageForm.querySelector('textarea[name="text"]') : null;
    const mentionList = document.getElementById('mentionList');
    if (!messageInput || !mentionList) return;

    let tokenRange = null;
    let activeIndex = -1;

    function getVisibleItems() {
        return Array.from(mentionList.querySelectorAll('.mentionItem')).filter(function (item) {
            return !item.hidden;
        });
    }

    function setActiveItem(index) {
        const items = getVisibleItems();
        items.forEach(function (item) {
            item.classList.remove('active');
            item.setAttribute('aria-selected', 'false');
        });
        if (!items.length || index < 0) {
            activeIndex = -1;
            return;
        }
        activeIndex = ((index % items.length) + items.length) % items.length;
        items[activeIndex].classList.add('active');
        items[activeIndex].setAttribute('aria-selected', 'true');
        if (items[activeIndex].id) messageInput.setAttribute('aria-activedescendant', items[activeIndex].id);
        items[activeIndex].scrollIntoView({ block: 'nearest' });
    }

    function closeMentions() {
        mentionList.hidden = true;
        messageInput.setAttribute('aria-expanded', 'false');
        messageInput.removeAttribute('aria-activedescendant');
        activeIndex = -1;
        tokenRange = null;
        mentionList.querySelectorAll('.mentionItem').forEach(function (item) {
            item.classList.remove('active');
            item.setAttribute('aria-selected', 'false');
        });
    }

    function findMentionAtCursor() {
        const pos = messageInput.selectionStart;
        if (pos !== messageInput.selectionEnd) return null;
        const before = messageInput.value.slice(0, pos);
        const match = before.match(/(?:^|[^\w@])@([\w.+-]*)$/u);
        if (!match) return null;
        const start = pos - match[1].length - 1;
        return { start: start, end: pos, query: match[1].toLowerCase() };
    }

    function renderMentionItems(users) {
        mentionList.replaceChildren();
        users.forEach(function (user) {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'mentionItem';
            button.dataset.username = user.username;
            button.setAttribute('role', 'option');
            button.id = 'mention-option-' + user.username;
            button.textContent = user.username;
            mentionList.appendChild(button);
        });
    }

    function updateMentionSuggestions() {
        const found = findMentionAtCursor();
        if (!found) {
            closeMentions();
            return;
        }
        tokenRange = { start: found.start, end: found.end };
        const search = window.MessageBoardUserSearch;
        if (!search) {
            closeMentions();
            return;
        }
        search.fetchUsers(found.query, 8).then(function (users) {
            if (!tokenRange) return;
            renderMentionItems(users);
            if (!users.length) {
                closeMentions();
                return;
            }
            mentionList.hidden = false;
            messageInput.setAttribute('aria-expanded', 'true');
            setActiveItem(0);
        }).catch(function () {
            closeMentions();
        });
    }

    function applyMention(username) {
        if (!tokenRange) return;
        const value = messageInput.value;
        const insertion = '@' + username + ' ';
        messageInput.value = value.slice(0, tokenRange.start) + insertion + value.slice(tokenRange.end);
        const caret = tokenRange.start + insertion.length;
        messageInput.selectionStart = messageInput.selectionEnd = caret;
        closeMentions();
        messageInput.focus();
    }

    mentionList.addEventListener('pointerdown', function (event) {
        event.preventDefault();
    });

    mentionList.addEventListener('click', function (event) {
        const item = event.target.closest('.mentionItem');
        if (!item || item.hidden) return;
        applyMention(item.dataset.username || '');
    });

    messageInput.addEventListener('input', updateMentionSuggestions);
    messageInput.addEventListener('click', updateMentionSuggestions);
    messageInput.addEventListener('blur', function () {
        window.setTimeout(function () {
            if (document.activeElement !== messageInput && !mentionList.contains(document.activeElement)) {
                closeMentions();
            }
        }, 100);
    });

    messageInput.addEventListener('keydown', function (event) {
        if (event.isComposing || event.keyCode === 229) return;

        if (!mentionList.hidden) {
            if (event.key === 'ArrowDown') {
                event.preventDefault();
                setActiveItem(activeIndex + 1);
                return;
            }
            if (event.key === 'ArrowUp') {
                event.preventDefault();
                setActiveItem(activeIndex - 1);
                return;
            }
            if (event.key === 'Escape') {
                event.preventDefault();
                closeMentions();
                return;
            }
            if (event.key === 'Enter' && !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey) {
                const items = getVisibleItems();
                if (items.length) {
                    event.preventDefault();
                    applyMention(items[activeIndex >= 0 ? activeIndex : 0].dataset.username || '');
                    return;
                }
            }
        }

        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
            event.preventDefault();
            closeMentions();
            messageForm.requestSubmit();
        }
    });
});

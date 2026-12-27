document.addEventListener('DOMContentLoaded', function () {
    const hideFromSearch = document.getElementById('hideFromSearch');
    const hideFromSelect = document.getElementById('hiddenFrom');

    if (hideFromSearch && hideFromSelect) {
        hideFromSearch.addEventListener('input', function () {
            const searchTerm = this.value.toLowerCase().trim();
            hideFromSelect.querySelectorAll('option').forEach(function (option) {
                const text = option.textContent.toLowerCase();
                option.style.display = (text.includes(searchTerm) || option.value === '') ? 'block' : 'none';
            });
        });
    }

    const messageForm = document.getElementById('messageForm');
    if (!messageForm) return;

    const messageInput = messageForm.querySelector('textarea[name="message"]');
    const mentionList = document.getElementById('mentionList');
    if (!messageInput || !mentionList) return;

    // Enter inserts a newline (Ctrl/Cmd + Enter submits)
    messageInput.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' && !(event.ctrlKey || event.metaKey)) {
            event.preventDefault();
            const start = this.selectionStart;
            const end = this.selectionEnd;
            this.value = this.value.substring(0, start) + '\n' + this.value.substring(end);
            this.selectionStart = this.selectionEnd = start + 1;
        }
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
            event.preventDefault();
            messageForm.submit();
        }
    });

    // Detect mentions
    messageInput.addEventListener('input', function () {
        const lastWord = this.value.split(/\s/).pop();
        if (lastWord.startsWith('@')) {
            mentionList.style.display = 'block';
            const searchTerm = lastWord.substring(1).toLowerCase();
            document.querySelectorAll('.mentionItem').forEach(function (item) {
                const username = item.dataset.username.toLowerCase();
                item.style.display = username.includes(searchTerm) ? 'block' : 'none';
            });
        } else {
            mentionList.style.display = 'none';
        }
    });

    mentionList.addEventListener('click', function (event) {
        const item = event.target.closest('.mentionItem');
        if (!item) return;
        const username = item.dataset.username;
        const lastWord = messageInput.value.split(/\s/).pop();
        messageInput.value = messageInput.value.replace(lastWord, '@' + username + ' ');
        mentionList.style.display = 'none';
        messageInput.focus();
    });
});

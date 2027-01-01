document.addEventListener('DOMContentLoaded', function () {
    const conversationSearch = document.getElementById('conversationSearch');
    const conversationList = document.getElementById('conversationList');
    const newChatToggle = document.getElementById('newChatToggle');
    const newChatPanel = document.getElementById('newChatPanel');
    const userSearchInput = document.getElementById('userSearchInput');
    const userList = document.getElementById('userList');

    if (conversationSearch && conversationList) {
        conversationSearch.addEventListener('input', function () {
            const searchTerm = this.value.toLowerCase().trim();
            conversationList.querySelectorAll('.conversation-row').forEach(function (row) {
                const username = (row.dataset.username || '').toLowerCase();
                row.hidden = searchTerm !== '' && !username.includes(searchTerm);
            });
        });
    }

    if (newChatToggle && newChatPanel) {
        newChatToggle.addEventListener('click', function () {
            const open = newChatPanel.hidden;
            newChatPanel.hidden = !open;
            newChatToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
            if (open && userSearchInput) userSearchInput.focus();
        });
    }

    if (userSearchInput && userList && !userList.getAttribute('data-user-search-url')) {
        userSearchInput.addEventListener('input', function () {
            const searchTerm = this.value.toLowerCase().trim();
            userList.querySelectorAll('.new-chat-user').forEach(function (item) {
                const username = (item.dataset.username || '').toLowerCase();
                item.hidden = searchTerm !== '' && !username.includes(searchTerm);
            });
        });
    }
});

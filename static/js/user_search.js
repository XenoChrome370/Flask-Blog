(function () {
    'use strict';

    function searchUrl() {
        var node = document.querySelector('[data-user-search-url]');
        return (node && node.getAttribute('data-user-search-url')) || '/api/users/';
    }

    function fetchUsers(query, limit) {
        var params = new URLSearchParams();
        if (query) params.set('q', query);
        params.set('limit', String(limit || 8));
        return fetch(searchUrl() + '?' + params.toString(), {
            credentials: 'same-origin',
            headers: { Accept: 'application/json' },
        }).then(function (res) {
            if (!res.ok) throw new Error('user search failed');
            return res.json();
        }).then(function (data) {
            return data.results || [];
        });
    }

    function clearChildren(node) {
        while (node.firstChild) node.removeChild(node.firstChild);
    }

    window.MessageBoardUserSearch = {
        fetchUsers: fetchUsers,
        clearChildren: clearChildren,
    };

    document.addEventListener('DOMContentLoaded', function () {
        var hideSearch = document.getElementById('hideFromSearch');
        var hideResults = document.getElementById('hideFromResults');
        var hideSelected = document.getElementById('hideFromSelected');
        if (hideSearch && hideResults && hideSelected) {
            var hideTimer = null;
            function selectedIds() {
                return Array.from(hideSelected.querySelectorAll('input[name="hidden_from"]')).map(function (input) {
                    return input.value;
                });
            }
            function addHiddenUser(user) {
                if (selectedIds().indexOf(String(user.id)) !== -1) return;
                var chip = document.createElement('span');
                chip.className = 'hide-from-chip';
                chip.dataset.userId = String(user.id);
                chip.dataset.username = user.username;
                chip.appendChild(document.createTextNode(user.username + ' '));
                var remove = document.createElement('button');
                remove.type = 'button';
                remove.className = 'hide-from-remove';
                remove.setAttribute('aria-label', 'Stop hiding from ' + user.username);
                remove.textContent = 'Remove';
                var hidden = document.createElement('input');
                hidden.type = 'hidden';
                hidden.name = 'hidden_from';
                hidden.value = String(user.id);
                chip.appendChild(remove);
                chip.appendChild(hidden);
                hideSelected.appendChild(chip);
            }
            hideSelected.addEventListener('click', function (event) {
                var btn = event.target.closest('.hide-from-remove');
                if (!btn) return;
                var chip = btn.closest('.hide-from-chip');
                if (chip) chip.remove();
            });
            hideSearch.addEventListener('input', function () {
                var query = hideSearch.value.trim();
                window.clearTimeout(hideTimer);
                hideTimer = window.setTimeout(function () {
                    fetchUsers(query, 8).then(function (users) {
                        clearChildren(hideResults);
                        users.forEach(function (user) {
                            var btn = document.createElement('button');
                            btn.type = 'button';
                            btn.className = 'mentionItem';
                            btn.setAttribute('role', 'option');
                            btn.dataset.userId = String(user.id);
                            btn.dataset.username = user.username;
                            btn.textContent = user.username;
                            hideResults.appendChild(btn);
                        });
                        hideResults.hidden = users.length === 0;
                    }).catch(function () {
                        hideResults.hidden = true;
                    });
                }, 150);
            });
            hideResults.addEventListener('click', function (event) {
                var item = event.target.closest('.mentionItem');
                if (!item) return;
                addHiddenUser({ id: item.dataset.userId, username: item.dataset.username });
                hideResults.hidden = true;
                hideSearch.value = '';
            });
        }

        var shareInput = document.getElementById('share-receiver');
        var shareResults = document.getElementById('shareReceiverResults');
        if (shareInput && shareResults) {
            var shareTimer = null;
            shareInput.addEventListener('input', function () {
                var query = shareInput.value.trim();
                window.clearTimeout(shareTimer);
                shareTimer = window.setTimeout(function () {
                    fetchUsers(query, 8).then(function (users) {
                        clearChildren(shareResults);
                        users.forEach(function (user) {
                            var btn = document.createElement('button');
                            btn.type = 'button';
                            btn.className = 'mentionItem';
                            btn.setAttribute('role', 'option');
                            btn.dataset.username = user.username;
                            btn.textContent = user.username;
                            shareResults.appendChild(btn);
                        });
                        shareResults.hidden = users.length === 0;
                    }).catch(function () {
                        shareResults.hidden = true;
                    });
                }, 150);
            });
            shareResults.addEventListener('click', function (event) {
                var item = event.target.closest('.mentionItem');
                if (!item) return;
                shareInput.value = item.dataset.username || '';
                shareResults.hidden = true;
            });
        }

        var userSearchInput = document.getElementById('userSearchInput');
        var userList = document.getElementById('userList');
        if (userSearchInput && userList) {
            var inboxUrl = userList.getAttribute('data-inbox-url') || '/inbox/';
            function renderPeople(users) {
                clearChildren(userList);
                users.forEach(function (user) {
                    var link = document.createElement('a');
                    link.href = inboxUrl.replace(/\/?$/, '/') + encodeURIComponent(user.username) + '/';
                    link.className = 'new-chat-user';
                    link.dataset.username = user.username;
                    link.setAttribute('role', 'option');
                    var avatar = document.createElement('span');
                    avatar.className = 'conversation-avatar avatar-fallback';
                    avatar.setAttribute('aria-hidden', 'true');
                    avatar.textContent = (user.username || '?').slice(0, 1).toUpperCase();
                    var name = document.createElement('span');
                    name.textContent = user.username;
                    link.appendChild(avatar);
                    link.appendChild(name);
                    userList.appendChild(link);
                });
            }
            function loadPeople() {
                fetchUsers(userSearchInput.value.trim(), 20).then(renderPeople).catch(function () {
                    clearChildren(userList);
                });
            }
            userSearchInput.addEventListener('input', loadPeople);
            var toggle = document.getElementById('newChatToggle');
            if (toggle) {
                toggle.addEventListener('click', function () {
                    if (!document.getElementById('newChatPanel').hidden) loadPeople();
                });
            }
        }
    });
})();

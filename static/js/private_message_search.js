document.addEventListener('DOMContentLoaded', function () {
    const userSearchInput = document.getElementById('userSearchInput');
    const userList = document.getElementById('userList');
    const selectedReceiver = document.getElementById('selectedReceiver');
    const selectedUsername = document.getElementById('selectedUsername');
    const clearSearch = document.getElementById('clearSearch');

    if (!userSearchInput || !userList || !selectedReceiver || !selectedUsername) return;

    let selectedUser = null;

    function updateSelectedUserDisplay() {
        selectedUsername.textContent = selectedUser ? 'To: ' + selectedUser : '';
    }

    userList.addEventListener('click', function (event) {
        const item = event.target.closest('.userItem');
        if (!item || !userList.contains(item)) return;

        const prevSelected = userList.querySelector('.userItem.selected');
        if (prevSelected) {
            prevSelected.classList.remove('selected');
            prevSelected.setAttribute('aria-selected', 'false');
        }

        selectedUser = item.dataset.username;
        selectedReceiver.value = selectedUser;
        item.classList.add('selected');
        item.setAttribute('aria-selected', 'true');
        updateSelectedUserDisplay();
    });

    userSearchInput.addEventListener('input', function () {
        const searchTerm = this.value.toLowerCase();
        userList.querySelectorAll('.userItem').forEach(function (userItem) {
            const username = userItem.dataset.username.toLowerCase();
            userItem.style.display = username.includes(searchTerm) ? '' : 'none';
        });
    });

    userList.querySelectorAll('.userItem').forEach(function (userItem) {
        userItem.style.display = '';
    });

    if (clearSearch) {
        clearSearch.addEventListener('click', function () {
            userSearchInput.value = '';
            userList.querySelectorAll('.userItem').forEach(function (userItem) {
                userItem.style.display = '';
            });
            userSearchInput.focus();
        });
    }
});

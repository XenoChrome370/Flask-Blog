document.addEventListener('DOMContentLoaded', function () {
    const searchBtn = document.getElementById('searchBtn');
    const searchBox = document.getElementById('searchBox');
    const searchInput = document.getElementById('searchInput');
    const clearSearch = document.getElementById('clearSearch');

    if (!searchBtn || !searchBox || !searchInput) return;

    let searchActive = false;

    function applyFilter() {
        const searchTerm = searchInput.value.toLowerCase().trim();
        document.querySelectorAll('.message').forEach(function (message) {
            const matches = searchTerm === '' || message.textContent.toLowerCase().includes(searchTerm);
            message.classList.toggle('hidden', !matches);
        });
    }

    function removeFilter() {
        document.querySelectorAll('.message').forEach(function (message) {
            message.classList.remove('hidden');
        });
    }

    function openSearch() {
        searchActive = true;
        searchBox.style.display = 'block';
        searchBtn.setAttribute('aria-expanded', 'true');
        searchInput.focus();
        applyFilter();
    }

    function closeSearch() {
        searchActive = false;
        searchBox.style.display = 'none';
        searchBtn.setAttribute('aria-expanded', 'false');
        searchInput.value = '';
        removeFilter();
    }

    searchBtn.addEventListener('click', function () {
        if (searchActive) {
            closeSearch();
        } else {
            openSearch();
        }
    });

    searchInput.addEventListener('input', function () {
        if (searchActive) applyFilter();
    });

    if (clearSearch) {
        clearSearch.addEventListener('click', function () {
            searchInput.value = '';
            searchInput.focus();
            applyFilter();
        });
    }

    // Close search box when clicking outside
    document.addEventListener('click', function (event) {
        if (searchActive && !searchBtn.contains(event.target) && !searchBox.contains(event.target)) {
            closeSearch();
        }
    });

    // Close on Escape
    document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && searchActive) closeSearch();
    });
});

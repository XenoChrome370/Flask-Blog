(function () {
    'use strict';

    function formatLocalDateTime(iso) {
        var date = new Date(iso);
        if (Number.isNaN(date.getTime())) return null;
        var options = {
            month: 'short',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit',
        };
        if (date.getFullYear() !== new Date().getFullYear()) {
            options.year = 'numeric';
        }
        return date.toLocaleString([], options);
    }

    function localizeTimestamps(root) {
        root.querySelectorAll('time[data-localize]').forEach(function (el) {
            var iso = el.getAttribute('datetime');
            if (!iso) return;
            var formatted = formatLocalDateTime(iso);
            if (formatted) el.textContent = formatted;
        });
    }

    document.addEventListener('submit', function (event) {
        var form = event.target;
        if (!form || form.nodeType !== 1) return;
        var message = form.getAttribute('data-confirm');
        if (message && !window.confirm(message)) {
            event.preventDefault();
            event.stopPropagation();
        }
    }, true);

    localizeTimestamps(document);

    var errorSummary = document.querySelector('[data-error-summary]');
    if (errorSummary) {
        errorSummary.focus();
    }
})();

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

    function formatRelativeTime(iso) {
        var date = new Date(iso);
        if (Number.isNaN(date.getTime())) return null;
        var delta = Math.round((Date.now() - date.getTime()) / 1000);
        if (delta < 45) return 'just now';
        if (delta < 3600) return Math.max(1, Math.round(delta / 60)) + 'm ago';
        if (delta < 86400) return Math.max(1, Math.round(delta / 3600)) + 'h ago';
        if (delta < 86400 * 7) return Math.max(1, Math.round(delta / 86400)) + 'd ago';
        return formatLocalDateTime(iso);
    }

    function localizeTimestamps(root) {
        root.querySelectorAll('time[data-localize]').forEach(function (el) {
            var iso = el.getAttribute('datetime');
            if (!iso) return;
            var formatted = formatLocalDateTime(iso);
            var relative = formatRelativeTime(iso);
            if (relative) el.textContent = relative;
            if (formatted) el.title = formatted;
        });
    }

    var confirmDialog = document.getElementById('confirmDialog');
    var confirmMessage = document.getElementById('confirmDialogMessage');
    var pendingForm = null;

    function askConfirm(message, form) {
        if (confirmDialog && confirmMessage && typeof confirmDialog.showModal === 'function') {
            pendingForm = form;
            confirmMessage.textContent = message;
            confirmDialog.showModal();
            return;
        }
        if (window.confirm(message)) {
            form.setAttribute('data-confirmed', '1');
            form.requestSubmit();
        }
    }

    if (confirmDialog) {
        confirmDialog.addEventListener('close', function () {
            var form = pendingForm;
            pendingForm = null;
            if (!form) return;
            if (confirmDialog.returnValue === 'ok') {
                form.setAttribute('data-confirmed', '1');
                form.requestSubmit();
            }
        });
    }

    document.addEventListener('submit', function (event) {
        var form = event.target;
        if (!form || form.nodeType !== 1) return;
        var message = form.getAttribute('data-confirm');
        if (!message) return;
        if (form.getAttribute('data-confirmed') === '1') {
            form.removeAttribute('data-confirmed');
            return;
        }
        event.preventDefault();
        event.stopPropagation();
        askConfirm(message, form);
    }, true);

    localizeTimestamps(document);

    var errorSummary = document.querySelector('[data-error-summary]');
    if (errorSummary) {
        errorSummary.focus();
    }
})();

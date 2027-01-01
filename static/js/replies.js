document.addEventListener('DOMContentLoaded', function () {
    document.addEventListener('click', function (event) {
        var button = event.target.closest('[data-reply-to]');
        if (!button) return;
        var formId = button.getAttribute('data-reply-form');
        var form = formId ? document.getElementById(formId) : null;
        if (!form) return;
        var parentInput = form.querySelector('[data-reply-parent]');
        var label = form.querySelector('[data-replying-label]');
        var textarea = form.querySelector('textarea[name="text"]');
        if (parentInput) parentInput.value = button.getAttribute('data-reply-to') || '';
        if (label) {
            label.hidden = false;
            label.textContent = 'Replying to ' + (button.getAttribute('data-reply-author') || 'reply');
        }
        if (textarea) textarea.focus();
    });
});

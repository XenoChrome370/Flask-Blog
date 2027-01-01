document.addEventListener('DOMContentLoaded', function () {
    var username = document.body.getAttribute('data-username') || '';
    if (!username) return;
    var key = 'mb-draft:' + username;
    var forms = document.querySelectorAll('#messageForm');
    if (!forms.length) return;

    function readDraft() {
        try {
            return window.localStorage.getItem(key) || '';
        } catch (err) {
            return '';
        }
    }

    function writeDraft(value) {
        try {
            if (value) window.localStorage.setItem(key, value);
            else window.localStorage.removeItem(key);
        } catch (err) {
            /* ignore quota / private mode */
        }
    }

    var draft = readDraft();
    forms.forEach(function (form) {
        var input = form.querySelector('textarea[name="text"]');
        if (!input) return;
        if (draft && !input.value) {
            input.value = draft;
            input.dispatchEvent(new Event('input', { bubbles: true }));
        }
        input.addEventListener('input', function () {
            writeDraft(input.value);
        });
        form.addEventListener('submit', function () {
            writeDraft('');
        });
    });
});

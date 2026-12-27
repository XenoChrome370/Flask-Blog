// Advanced settings toggle
document.addEventListener('DOMContentLoaded', function () {
    const toggleBtn = document.getElementById('toggleAdvancedSettings');
    const advancedSettings = document.getElementById('advancedSettings');

    if (toggleBtn && advancedSettings) {
        toggleBtn.addEventListener('click', function () {
            const isOpen = advancedSettings.style.display === 'none' || advancedSettings.style.display === '';
            advancedSettings.style.display = isOpen ? 'block' : 'none';
            toggleBtn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
        });
    }
});

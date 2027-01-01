document.addEventListener('DOMContentLoaded', function () {
    const lightbox = document.getElementById('pmLightbox');
    const lightboxImage = document.getElementById('pmLightboxImage');
    const lightboxClose = document.getElementById('pmLightboxClose');
    const lightboxPrev = document.getElementById('pmLightboxPrev');
    const lightboxNext = document.getElementById('pmLightboxNext');
    const lightboxCounter = document.getElementById('pmLightboxCounter');
    const lightboxInner = lightbox ? lightbox.querySelector('.pm-lightbox-inner') : null;
    if (!lightbox || !lightboxImage) return;

    let sources = [];
    let index = 0;
    let returnFocus = null;
    let active = false;

    function update() {
        if (!sources.length) return;
        const total = sources.length;
        lightboxImage.src = sources[index];
        lightboxImage.alt = total > 1
            ? 'Private message image ' + (index + 1) + ' of ' + total
            : 'Private message image';
        const multiple = total > 1;
        if (lightboxPrev) lightboxPrev.hidden = !multiple;
        if (lightboxNext) lightboxNext.hidden = !multiple;
        if (lightboxCounter) {
            lightboxCounter.hidden = !multiple;
            lightboxCounter.textContent = multiple ? (index + 1) + ' / ' + total : '';
        }
    }

    function cleanup() {
        lightboxImage.removeAttribute('src');
        lightboxImage.alt = '';
        sources = [];
        index = 0;
        const target = returnFocus;
        returnFocus = null;
        if (target && document.contains(target) && typeof target.focus === 'function') {
            try {
                target.focus({ preventScroll: true });
            } catch (err) {
                target.focus();
            }
        }
    }

    function close() {
        if (!active) return;
        active = false;
        if (lightbox.open && typeof lightbox.close === 'function') {
            lightbox.close();
        } else {
            lightbox.removeAttribute('open');
        }
        cleanup();
    }

    function step(delta) {
        if (sources.length <= 1) return;
        index = (index + delta + sources.length) % sources.length;
        update();
    }

    function open(nextSources, startIndex, returnFocusEl) {
        if (!nextSources || !nextSources.length) return;
        sources = nextSources.slice();
        index = Math.max(0, Math.min(startIndex, sources.length - 1));
        returnFocus = returnFocusEl || null;
        active = true;
        update();
        if (!lightbox.open) {
            if (typeof lightbox.showModal === 'function') {
                try {
                    lightbox.showModal();
                } catch (err) {
                    lightbox.setAttribute('open', '');
                }
            } else {
                lightbox.setAttribute('open', '');
            }
        }
        if (lightboxClose) lightboxClose.focus();
    }

    if (lightboxClose) lightboxClose.addEventListener('click', close);
    if (lightboxPrev) lightboxPrev.addEventListener('click', function () { step(-1); });
    if (lightboxNext) lightboxNext.addEventListener('click', function () { step(1); });
    lightbox.addEventListener('click', function (event) {
        if (event.target === lightbox || event.target === lightboxInner) close();
    });
    lightbox.addEventListener('cancel', function (event) {
        event.preventDefault();
        close();
    });
    lightbox.addEventListener('close', function () {
        if (!active) return;
        active = false;
        cleanup();
    });
    lightbox.addEventListener('keydown', function (event) {
        if (event.key === 'Escape') {
            event.preventDefault();
            event.stopPropagation();
            close();
        } else if (event.key === 'ArrowRight' && sources.length > 1) {
            event.preventDefault();
            step(1);
        } else if (event.key === 'ArrowLeft' && sources.length > 1) {
            event.preventDefault();
            step(-1);
        } else if (event.key === 'Tab') {
            const focusables = Array.prototype.slice.call(
                lightbox.querySelectorAll('button:not(:disabled)')
            ).filter(function (btn) { return !btn.hidden; });
            if (!focusables.length) return;
            const first = focusables[0];
            const last = focusables[focusables.length - 1];
            if (event.shiftKey && (document.activeElement === first || !lightbox.contains(document.activeElement))) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && (document.activeElement === last || !lightbox.contains(document.activeElement))) {
                event.preventDefault();
                first.focus();
            }
        }
    });

    window.PMLightbox = { open: open, close: close };
});

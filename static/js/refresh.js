(function () {
    'use strict';

    document.documentElement.classList.add('js');

    var reduceMotion = window.matchMedia &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    /* ------------------------------------------------------------------
       Toasts
       ------------------------------------------------------------------ */
    var toastRegion = document.getElementById('toastRegion');

    function toast(message, iconClass) {
        if (!toastRegion) return;
        var el = document.createElement('div');
        el.className = 'toast';
        var icon = document.createElement('i');
        icon.className = iconClass || 'fas fa-circle-check';
        icon.setAttribute('aria-hidden', 'true');
        var span = document.createElement('span');
        span.textContent = message;
        el.appendChild(icon);
        el.appendChild(span);
        toastRegion.appendChild(el);
        window.setTimeout(function () {
            el.classList.add('is-leaving');
            window.setTimeout(function () {
                if (el.parentNode) el.parentNode.removeChild(el);
            }, 220);
        }, 2400);
    }

    /* ------------------------------------------------------------------
       Sticky topbar state
       ------------------------------------------------------------------ */
    var topbar = document.querySelector('.topbar');
    if (topbar) {
        var onScroll = function () {
            topbar.classList.toggle('is-scrolled', window.scrollY > 8);
        };
        onScroll();
        window.addEventListener('scroll', onScroll, { passive: true });
    }

    /* ------------------------------------------------------------------
       Scroll reveal
       ------------------------------------------------------------------ */
    var revealEls = Array.prototype.slice.call(document.querySelectorAll('.reveal'));
    if (revealEls.length) {
        if (reduceMotion || !('IntersectionObserver' in window) || document.visibilityState === 'hidden') {
            revealEls.forEach(function (el) { el.classList.add('is-visible'); });
        } else {
            var observer = new IntersectionObserver(function (entries) {
                entries.forEach(function (entry) {
                    if (!entry.isIntersecting) return;
                    var el = entry.target;
                    el.classList.add('is-visible');
                    observer.unobserve(el);
                });
            }, { rootMargin: '0px 0px -8% 0px', threshold: 0.04 });

            var batch = 0;
            revealEls.forEach(function (el) {
                if (el.classList.contains('message')) {
                    el.style.transitionDelay = (Math.min(batch, 5) * 55) + 'ms';
                    batch += 1;
                }
                observer.observe(el);
            });
        }
    }

    /* ------------------------------------------------------------------
       Count-up stat numbers
       ------------------------------------------------------------------ */
    var countEls = Array.prototype.slice.call(document.querySelectorAll('[data-count-to]'));
    function animateCount(el) {
        var target = parseInt(el.getAttribute('data-count-to'), 10);
        if (isNaN(target) || reduceMotion || target <= 0 || document.visibilityState === 'hidden') {
            el.textContent = target || 0;
            return;
        }
        var start = null;
        var duration = 700;
        function step(ts) {
            if (start === null) start = ts;
            var progress = Math.min((ts - start) / duration, 1);
            var eased = 1 - Math.pow(1 - progress, 3);
            el.textContent = Math.round(target * eased);
            if (progress < 1) window.requestAnimationFrame(step);
            else el.textContent = target;
        }
        window.requestAnimationFrame(step);
    }
    if (countEls.length) {
        if ('IntersectionObserver' in window) {
            var countObserver = new IntersectionObserver(function (entries) {
                entries.forEach(function (entry) {
                    if (!entry.isIntersecting) return;
                    animateCount(entry.target);
                    countObserver.unobserve(entry.target);
                });
            }, { threshold: 0.4 });
            countEls.forEach(function (el) { countObserver.observe(el); });
        } else {
            countEls.forEach(animateCount);
        }
    }

    /* ------------------------------------------------------------------
       AJAX like / favorite
       ------------------------------------------------------------------ */
    function getCsrfToken(form) {
        var input = form.querySelector('input[name="csrfmiddlewaretoken"]');
        if (input) return input.value;
        var meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.content : '';
    }

    function swapFavoriteAction(form, nowFavorited) {
        var action = form.getAttribute('action') || '';
        if (nowFavorited) {
            action = action.replace(/\/favorite\/$/, '/unfavorite/');
        } else {
            action = action.replace(/\/unfavorite\/$/, '/favorite/');
        }
        form.setAttribute('action', action);
    }

    document.addEventListener('submit', function (event) {
        var form = event.target;
        if (!form || form.nodeType !== 1) return;
        var actionType = form.getAttribute('data-ajax-action');
        if (!actionType) return;
        if (reduceMotion === null) return;

        event.preventDefault();
        var button = form.querySelector('button[type="submit"]');
        if (!button || button.disabled) return;
        button.disabled = true;

        fetch(form.action, {
            method: 'POST',
            body: new FormData(form),
            credentials: 'same-origin',
            headers: {
                'X-Requested-With': 'XMLHttpRequest',
                'X-CSRFToken': getCsrfToken(form),
                'Accept': 'application/json',
            },
        })
            .then(function (response) {
                if (!response.ok) throw new Error('Request failed');
                return response.json();
            })
            .then(function (data) {
                if (actionType === 'like') {
                    var liked = !!data.liked;
                    button.setAttribute('aria-pressed', liked ? 'true' : 'false');
                    var likeKind = button.classList.contains('reply-like-btn') ? 'reply' : 'post';
                    button.setAttribute('aria-label', (liked ? 'Unlike ' : 'Like ') + likeKind);
                    var count = button.querySelector('.like-count');
                    if (count && typeof data.likes_count === 'number') {
                        count.textContent = data.likes_count;
                    }
                    var icon = button.querySelector('i');
                    if (button.classList.contains('reply-like-btn')) {
                        button.classList.toggle('liked', liked);
                        if (icon) icon.className = (liked ? 'fas' : 'far') + ' fa-heart';
                    } else {
                        button.classList.toggle('btn-success', liked);
                        button.classList.toggle('btn-outline-success', !liked);
                        if (icon) {
                            icon.classList.remove('is-popping');
                            void icon.offsetWidth;
                            icon.classList.add('is-popping');
                            window.setTimeout(function () {
                                icon.classList.remove('is-popping');
                            }, 460);
                        }
                    }
                    toast(liked ? 'Liked' : 'Like removed', liked ? 'fas fa-heart' : 'far fa-heart');
                } else if (actionType === 'favorite') {
                    var favorited = !!data.favorited;
                    button.classList.toggle('favorited', favorited);
                    button.setAttribute('aria-pressed', favorited ? 'true' : 'false');
                    var label = button.querySelector('.favorite-label');
                    if (label) label.textContent = favorited ? 'Saved' : 'Save';
                    var star = button.querySelector('i');
                    if (star) star.className = (favorited ? 'fas' : 'far') + ' fa-star';
                    swapFavoriteAction(form, favorited);
                    toast(favorited ? 'Saved to favorites' : 'Removed from favorites', favorited ? 'fas fa-star' : 'far fa-star');
                }
            })
            .catch(function () {
                form.submit();
            })
            .finally(function () {
                button.disabled = false;
            });
    });

    /* ------------------------------------------------------------------
       Copy link buttons
       ------------------------------------------------------------------ */
    function legacyCopy(text) {
        var area = document.createElement('textarea');
        area.value = text;
        area.setAttribute('readonly', '');
        area.style.position = 'fixed';
        area.style.opacity = '0';
        document.body.appendChild(area);
        area.select();
        var ok = false;
        try {
            ok = document.execCommand('copy');
        } catch (err) {
            ok = false;
        }
        document.body.removeChild(area);
        return ok;
    }

    function copyText(text) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
            return navigator.clipboard.writeText(text).catch(function () {
                if (!legacyCopy(text)) throw new Error('copy failed');
            });
        }
        return new Promise(function (resolve, reject) {
            if (legacyCopy(text)) resolve();
            else reject(new Error('copy failed'));
        });
    }

    document.addEventListener('click', function (event) {
        var btn = event.target.closest('[data-copy-link]');
        if (!btn) return;
        var url = btn.getAttribute('data-copy-link');
        copyText(url).then(function () {
            toast('Link copied to clipboard', 'fas fa-link');
        }).catch(function () {
            toast('Could not copy link', 'fas fa-circle-exclamation');
        });
    });

    /* ------------------------------------------------------------------
       Reply shortcut & auto-growing textareas
       ------------------------------------------------------------------ */
    function autoGrow(textarea) {
        textarea.style.height = 'auto';
        var max = textarea.classList.contains('reply-textarea') || textarea.closest('.reply-form') ? 160 : 320;
        textarea.style.height = Math.min(textarea.scrollHeight, max) + 'px';
    }

    document.querySelectorAll('.reply-form textarea, #messageInput').forEach(function (area) {
        autoGrow(area);
        area.addEventListener('input', function () { autoGrow(area); });
    });

    document.addEventListener('click', function (event) {
        var btn = event.target.closest('[data-reply-focus]');
        if (!btn) return;
        var target = document.getElementById(btn.getAttribute('data-reply-focus'));
        if (!target) return;
        target.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'center' });
        window.setTimeout(function () { target.focus(); }, reduceMotion ? 0 : 220);
    });

    /* ------------------------------------------------------------------
       Composer: character counter, image previews, drag & drop
       ------------------------------------------------------------------ */
    var messageForm = document.getElementById('messageForm');
    if (messageForm) {
        var messageInput = messageForm.querySelector('#messageInput');
        var charCounter = document.getElementById('charCounter');
        var charCount = document.getElementById('charCount');
        var maxLength = messageInput ? parseInt(messageInput.getAttribute('maxlength'), 10) : 0;

        if (messageInput && charCount && charCounter && maxLength) {
            var updateCounter = function () {
                var length = messageInput.value.length;
                charCount.textContent = length;
                charCounter.classList.toggle('is-near', length >= maxLength * 0.9 && length < maxLength);
                charCounter.classList.toggle('is-limit', length >= maxLength);
            };
            updateCounter();
            messageInput.addEventListener('input', updateCounter);
        }

        var imagesInput = messageForm.querySelector('#images');
        var previewBox = document.getElementById('imagePreview');
        var maxImages = parseInt(messageForm.getAttribute('data-max-images'), 10) || 5;
        var accumulated = [];

        function renderPreviews() {
            if (!previewBox) return;
            previewBox.innerHTML = '';
            previewBox.hidden = accumulated.length === 0;
            accumulated.forEach(function (file, index) {
                var item = document.createElement('div');
                item.className = 'image-preview-item';
                var img = document.createElement('img');
                img.alt = 'Selected image: ' + file.name;
                var reader = new FileReader();
                reader.onload = function () { img.src = reader.result; };
                reader.readAsDataURL(file);
                var remove = document.createElement('button');
                remove.type = 'button';
                remove.className = 'image-preview-remove';
                remove.setAttribute('aria-label', 'Remove ' + file.name);
                remove.innerHTML = '<i class="fas fa-xmark" aria-hidden="true"></i>';
                remove.addEventListener('click', function () {
                    accumulated.splice(index, 1);
                    syncInput();
                });
                item.appendChild(img);
                item.appendChild(remove);
                previewBox.appendChild(item);
            });
        }

        function syncInput() {
            try {
                var dt = new DataTransfer();
                accumulated.forEach(function (file) { dt.items.add(file); });
                imagesInput.files = dt.files;
            } catch (err) {
                /* Fallback: leave the native input untouched */
            }
            renderPreviews();
        }

        function addFiles(fileList) {
            if (!fileList || !fileList.length) return;
            var existing = accumulated.map(function (f) { return f.name + ':' + f.size + ':' + f.lastModified; });
            Array.prototype.forEach.call(fileList, function (file) {
                var key = file.name + ':' + file.size + ':' + file.lastModified;
                if (existing.indexOf(key) !== -1) return;
                if (accumulated.length >= maxImages) {
                    toast('Up to ' + maxImages + ' images per post', 'fas fa-circle-exclamation');
                    return;
                }
                if (!/^image\/(png|jpeg|gif)$/.test(file.type)) {
                    toast('Only PNG, JPG, or GIF images are supported', 'fas fa-circle-exclamation');
                    return;
                }
                accumulated.push(file);
                existing.push(key);
            });
            syncInput();
        }

        if (imagesInput && previewBox) {
            imagesInput.addEventListener('change', function () {
                addFiles(imagesInput.files);
            });

            var composer = messageForm.closest('.composer');
            var dragDepth = 0;
            if (composer) {
                composer.addEventListener('dragenter', function (event) {
                    if (!event.dataTransfer || !event.dataTransfer.types) return;
                    if (Array.prototype.indexOf.call(event.dataTransfer.types, 'Files') === -1) return;
                    event.preventDefault();
                    dragDepth += 1;
                    composer.classList.add('is-dragover');
                });
                composer.addEventListener('dragover', function (event) {
                    if (event.dataTransfer && Array.prototype.indexOf.call(event.dataTransfer.types, 'Files') !== -1) {
                        event.preventDefault();
                        event.dataTransfer.dropEffect = 'copy';
                    }
                });
                composer.addEventListener('dragleave', function () {
                    dragDepth = Math.max(0, dragDepth - 1);
                    if (!dragDepth) composer.classList.remove('is-dragover');
                });
                composer.addEventListener('drop', function (event) {
                    if (!event.dataTransfer || !event.dataTransfer.files.length) return;
                    event.preventDefault();
                    dragDepth = 0;
                    composer.classList.remove('is-dragover');
                    addFiles(event.dataTransfer.files);
                    if (messageInput) messageInput.focus();
                });
            }
        }
    }

    /* ------------------------------------------------------------------
       Users directory live filter
       ------------------------------------------------------------------ */
    var userFilter = document.getElementById('userFilter');
    if (userFilter) {
        var cards = Array.prototype.slice.call(document.querySelectorAll('.user-card'));
        var filterCount = document.getElementById('userFilterCount');
        var emptyNote = document.getElementById('directoryEmpty');
        var applyFilter = function () {
            var term = userFilter.value.toLowerCase().trim();
            var visible = 0;
            cards.forEach(function (card) {
                var haystack = (card.getAttribute('data-filter-text') || '').toLowerCase();
                var match = !term || haystack.indexOf(term) !== -1;
                card.hidden = !match;
                if (match) visible += 1;
            });
            if (filterCount) {
                filterCount.textContent = visible + ' ' + (visible === 1 ? 'person' : 'people');
            }
            if (emptyNote) emptyNote.hidden = visible !== 0;
        };
        userFilter.addEventListener('input', applyFilter);
    }

    /* ------------------------------------------------------------------
       Image lightbox
       ------------------------------------------------------------------ */
    var lightbox = document.getElementById('lightbox');
    var lightboxImage = document.getElementById('lightboxImage');
    var lightboxClose = document.getElementById('lightboxClose');
    var lastFocused = null;

    if (lightbox && lightboxImage && typeof lightbox.showModal === 'function') {
        document.addEventListener('click', function (event) {
            var link = event.target.closest('a.post-image-link[data-lightbox]');
            if (!link) return;
            var source = link.querySelector('img');
            if (!source) return;
            event.preventDefault();
            lastFocused = link;
            lightboxImage.src = link.getAttribute('href');
            lightboxImage.alt = source.getAttribute('alt') || '';
            lightbox.showModal();
        });

        var closeLightbox = function () {
            if (lightbox.open) lightbox.close();
        };

        if (lightboxClose) lightboxClose.addEventListener('click', closeLightbox);

        lightbox.addEventListener('click', function (event) {
            if (event.target === lightbox) closeLightbox();
        });

        lightbox.addEventListener('close', function () {
            lightboxImage.removeAttribute('src');
            if (lastFocused && typeof lastFocused.focus === 'function') lastFocused.focus();
        });
    }

    /* Focus the composer when arriving via the #composer link */
    if (window.location.hash === '#composer') {
        var hashComposer = document.getElementById('messageInput');
        if (hashComposer) {
            window.setTimeout(function () {
                hashComposer.scrollIntoView({ behavior: 'auto', block: 'center' });
                hashComposer.focus({ preventScroll: true });
            }, 80);
        }
    }

    /* ------------------------------------------------------------------
       Keyboard shortcuts
       ------------------------------------------------------------------ */
    function isTypingTarget(target) {
        if (!target || !target.tagName) return false;
        var tag = target.tagName.toLowerCase();
        return tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable;
    }

    document.addEventListener('keydown', function (event) {
        if (event.metaKey || event.ctrlKey || event.altKey) return;
        if (isTypingTarget(event.target)) return;

        if (event.key === '/') {
            var search = document.getElementById('feedSearchInput');
            if (search) {
                event.preventDefault();
                search.focus();
                search.select();
            }
        } else if (event.key === 'n' || event.key === 'N') {
            var composerInput = document.getElementById('messageInput');
            if (composerInput) {
                event.preventDefault();
                composerInput.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'center' });
                composerInput.focus();
            } else {
                var composeLink = document.querySelector('.nav-compose');
                if (composeLink) {
                    event.preventDefault();
                    window.location.href = composeLink.href;
                }
            }
        }
    });
})();

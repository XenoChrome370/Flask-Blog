(function () {
    'use strict';

    var hasWAAPI = typeof Element !== 'undefined' && typeof Element.prototype.animate === 'function';
    if (hasWAAPI) {
        document.documentElement.classList.add('lg-waapi');
    }

    var motionQuery = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
    var finePointerQuery = window.matchMedia ? window.matchMedia('(hover: hover) and (pointer: fine)') : null;
    var reduceMotion = motionQuery ? motionQuery.matches : false;

    function readSpringVar(name, fallback) {
        var val = '';
        try {
            val = window.getComputedStyle(document.documentElement).getPropertyValue(name).trim();
        } catch (err) {
            val = '';
        }
        return val.indexOf('linear(') === 0 ? val : fallback;
    }

    var SPRING_EASING = readSpringVar('--lg-spring', 'cubic-bezier(0.34, 1.32, 0.64, 1)');
    var SPRING_SOFT_EASING = readSpringVar('--lg-spring-soft', 'cubic-bezier(0.22, 1, 0.36, 1)');

    var activeAnims = [];
    function trackAnim(anim) {
        if (!anim) return anim;
        activeAnims.push(anim);
        var cleanup = function () {
            var idx = activeAnims.indexOf(anim);
            if (idx !== -1) activeAnims.splice(idx, 1);
        };
        if (anim.finished && typeof anim.finished.then === 'function') {
            anim.finished.then(cleanup, cleanup);
        }
        return anim;
    }

    function runWAAPI(el, keyframes, options) {
        if (!hasWAAPI || !el || typeof el.animate !== 'function') return null;
        try {
            return trackAnim(el.animate(keyframes, options));
        } catch (err) {
            return null;
        }
    }

    function tabVisible() {
        return document.visibilityState !== 'hidden';
    }

    /* ------------------------------------------------------------------
       1. Liquid morphing indicator pills (.feed-tabs & .navbar)
       ------------------------------------------------------------------ */
    function initLiquidPill(container, itemSelector, activeSelector) {
        if (!container) return null;
        container.classList.add('lg-pill-host');

        var pill = document.createElement('span');
        pill.className = 'lg-glass-pill';
        pill.setAttribute('aria-hidden', 'true');
        container.appendChild(pill);

        var currentItem = null;

        function getActiveItem() {
            var items = container.querySelectorAll(itemSelector);
            for (var i = 0; i < items.length; i += 1) {
                if (items[i].matches(activeSelector) && items[i].offsetWidth > 0) {
                    return items[i];
                }
            }
            return null;
        }

        function applyTo(item, instant) {
            if (!item || item.offsetWidth === 0) {
                pill.style.opacity = '0';
                container.classList.remove('lg-pill-active');
                return;
            }
            if (instant) pill.classList.add('lg-no-anim');

            pill.style.width = item.offsetWidth + 'px';
            pill.style.height = item.offsetHeight + 'px';
            pill.style.transform = 'translate3d(' + item.offsetLeft + 'px, ' + item.offsetTop + 'px, 0)';
            pill.style.opacity = '1';
            container.classList.add('lg-pill-active');
            currentItem = item;

            if (instant) {
                void pill.offsetWidth;
                pill.classList.remove('lg-no-anim');
            }
        }

        function sync(instant) {
            applyTo(getActiveItem(), !!instant);
        }

        container.addEventListener('pointerdown', function (event) {
            if (event.button !== 0) return;
            var item = event.target.closest(itemSelector);
            if (item && container.contains(item) && !reduceMotion) {
                applyTo(item, false);
            }
        });

        container.addEventListener('focusin', function (event) {
            var item = event.target.closest(itemSelector);
            if (item && container.contains(item)) {
                applyTo(item, false);
            }
        });

        container.addEventListener('focusout', function () {
            window.setTimeout(function () {
                if (!container.contains(document.activeElement)) sync(false);
            }, 120);
        });

        if (typeof MutationObserver === 'function') {
            var mo = new MutationObserver(function (mutations) {
                for (var i = 0; i < mutations.length; i += 1) {
                    if (mutations[i].target !== container) {
                        sync(false);
                        return;
                    }
                }
            });
            mo.observe(container, { attributes: true, subtree: true, attributeFilter: ['class'] });
        }

        if (typeof ResizeObserver === 'function') {
            var ro = new ResizeObserver(function () { sync(true); });
            ro.observe(container);
        }

        window.addEventListener('resize', function () { sync(true); }, { passive: true });
        window.addEventListener('pageshow', function () { sync(true); });
        document.addEventListener('visibilitychange', function () {
            if (tabVisible()) sync(true);
        });

        if (document.fonts && document.fonts.ready) {
            document.fonts.ready.then(function () { sync(true); });
        }

        sync(true);
        return { sync: sync, pill: pill, container: container, getCurrentItem: function () { return currentItem; } };
    }

    var pills = [];
    var feedTabs = document.querySelector('.feed-tabs');
    if (feedTabs) pills.push(initLiquidPill(feedTabs, '.feed-tab', '.feed-tab.active'));

    var navbar = document.querySelector('.app-shell > .navbar');
    if (navbar) pills.push(initLiquidPill(navbar, '.navbar-item', '.navbar-item.active'));

    /* ------------------------------------------------------------------
       2. Pointer-tracked specular sheen (fine pointers, rAF-throttled)
       ------------------------------------------------------------------ */
    var SHEEN_SELECTOR = '.message, .composer, .rail-card, .user-card, .feature-card, .auth-split .auth-card, .profile-hero';
    var sheenPrepared = typeof WeakSet === 'function' ? new WeakSet() : null;
    var sheenCard = null;
    var sheenX = 0;
    var sheenY = 0;
    var sheenRaf = 0;

    function applySheenFrame() {
        sheenRaf = 0;
        if (!sheenCard || reduceMotion || !finePointerQuery || !finePointerQuery.matches || !tabVisible()) return;
        var rect = sheenCard.getBoundingClientRect();
        sheenCard.style.setProperty('--lg-x', (sheenX - rect.left).toFixed(1) + 'px');
        sheenCard.style.setProperty('--lg-y', (sheenY - rect.top).toFixed(1) + 'px');
    }

    document.addEventListener('pointermove', function (event) {
        if (reduceMotion || (finePointerQuery && !finePointerQuery.matches) || !tabVisible()) return;
        var target = event.target;
        if (!target || !target.closest) return;
        var card = target.closest(SHEEN_SELECTOR);
        if (!card) {
            sheenCard = null;
            return;
        }
        if (!card.classList.contains('lg-surface-host')) {
            card.classList.add('lg-surface-host');
        }
        if ((!sheenPrepared || !sheenPrepared.has(card)) && !card.querySelector(':scope > .lg-sheen')) {
            var sheen = document.createElement('span');
            sheen.className = 'lg-sheen';
            sheen.setAttribute('aria-hidden', 'true');
            card.appendChild(sheen);
            if (sheenPrepared) sheenPrepared.add(card);
        } else if (sheenPrepared) {
            sheenPrepared.add(card);
        }
        sheenCard = card;
        sheenX = event.clientX;
        sheenY = event.clientY;
        if (!sheenRaf) sheenRaf = window.requestAnimationFrame(applySheenFrame);
    }, { passive: true });

    /* ------------------------------------------------------------------
       3. Liquid ripple on press & spring icon pops on like/save
       ------------------------------------------------------------------ */
    document.addEventListener('pointerdown', function (event) {
        if (reduceMotion || !tabVisible() || (event.button !== undefined && event.button !== 0)) return;
        if (!event.target || !event.target.closest) return;
        var btn = event.target.closest('.btn-primary, .nav-compose, .like-btn, .favorite-btn, .btn-follow, .btn-unfollow');
        if (!btn || btn.disabled) return;

        var rect = btn.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        var ripple = document.createElement('span');
        ripple.className = 'lg-ripple';
        ripple.setAttribute('aria-hidden', 'true');
        ripple.style.setProperty('--rx', (event.clientX - rect.left).toFixed(1) + 'px');
        ripple.style.setProperty('--ry', (event.clientY - rect.top).toFixed(1) + 'px');
        btn.appendChild(ripple);
        window.setTimeout(function () {
            if (ripple.parentNode) ripple.parentNode.removeChild(ripple);
        }, 680);
    });

    var lastPressedState = typeof WeakMap === 'function' ? new WeakMap() : null;

    function popIcon(btn) {
        var icon = btn.querySelector('i');
        if (!icon || reduceMotion || !tabVisible()) return;

        var pressed = btn.getAttribute('aria-pressed') === 'true';
        var anim = null;
        if (pressed) {
            anim = runWAAPI(icon, [
                { transform: 'scale(1) rotate(0deg)' },
                { transform: 'scale(1.48) rotate(-12deg)', offset: 0.32 },
                { transform: 'scale(0.88) rotate(6deg)', offset: 0.58 },
                { transform: 'scale(1.1) rotate(-2deg)', offset: 0.8 },
                { transform: 'scale(1) rotate(0deg)' }
            ], { duration: 520, easing: SPRING_SOFT_EASING });

            if (!icon._lgBurstTimer) icon._lgBurstTimer = 0;
            if (icon._lgBurst && icon._lgBurst.parentNode) {
                icon._lgBurst.parentNode.removeChild(icon._lgBurst);
            }
            var burst = document.createElement('span');
            burst.className = 'lg-burst';
            burst.setAttribute('aria-hidden', 'true');
            icon.appendChild(burst);
            icon._lgBurst = burst;
            window.setTimeout(function () {
                if (burst.parentNode) burst.parentNode.removeChild(burst);
                if (icon._lgBurst === burst) icon._lgBurst = null;
            }, 560);
        } else {
            anim = runWAAPI(icon, [
                { transform: 'scale(1)' },
                { transform: 'scale(0.88)' },
                { transform: 'scale(1)' }
            ], { duration: 280, easing: SPRING_EASING });
        }
        icon._lgAnim = anim;
    }

    document.querySelectorAll('.like-btn[aria-pressed], .favorite-btn[aria-pressed]').forEach(function (btn) {
        if (lastPressedState) lastPressedState.set(btn, btn.getAttribute('aria-pressed'));
    });

    if (typeof MutationObserver === 'function') {
        var pressObserver = new MutationObserver(function (mutations) {
            for (var i = 0; i < mutations.length; i += 1) {
                var btn = mutations[i].target;
                if (!btn || !btn.matches || !btn.matches('.like-btn, .favorite-btn')) continue;
                var nowVal = btn.getAttribute('aria-pressed');
                var prevVal = lastPressedState ? lastPressedState.get(btn) : undefined;
                if (nowVal === prevVal) continue;
                if (lastPressedState) lastPressedState.set(btn, nowVal);
                popIcon(btn);
            }
        });
        pressObserver.observe(document.body, {
            attributes: true,
            attributeFilter: ['aria-pressed'],
            subtree: true,
        });
    }

    /* ------------------------------------------------------------------
       4. Morphing popovers / panels & dismissible flash cards
       ------------------------------------------------------------------ */
    function animatePanelOpen(el, origin) {
        if (reduceMotion || !tabVisible() || !hasWAAPI) return;
        if (el._lgPanelAnims) {
            el._lgPanelAnims.forEach(function (a) { if (a) a.cancel(); });
        }
        el.style.transformOrigin = origin || 'top left';
        var moveAnim = runWAAPI(el, [
            { transform: 'translateY(-12px) scale(0.92)' },
            { transform: 'translateY(0) scale(1)' }
        ], { duration: 440, easing: SPRING_EASING });
        var fadeAnim = runWAAPI(el, [
            { opacity: 0 },
            { opacity: 1 }
        ], { duration: 220, easing: 'ease-out' });
        el._lgPanelAnims = [moveAnim, fadeAnim];
    }

    var panelOrigins = {
        advancedSettings: 'top left',
        newChatPanel: 'top right',
        mentionList: 'top left',
    };

    Object.keys(panelOrigins).forEach(function (id) {
        var el = document.getElementById(id);
        if (!el || typeof MutationObserver !== 'function') return;
        var mo = new MutationObserver(function () {
            if (!el.hidden) animatePanelOpen(el, panelOrigins[id]);
        });
        mo.observe(el, { attributes: true, attributeFilter: ['hidden'] });
    });

    document.querySelectorAll('.flashes .flash').forEach(function (flash) {
        if (flash.querySelector('.flash-close')) return;
        var closeBtn = document.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'flash-close';
        closeBtn.setAttribute('aria-label', 'Dismiss notification');
        var icon = document.createElement('i');
        icon.className = 'fas fa-xmark';
        icon.setAttribute('aria-hidden', 'true');
        closeBtn.appendChild(icon);
        closeBtn.addEventListener('click', function () {
            if (flash._lgClosing) return;
            flash._lgClosing = true;
            var done = false;
            var exitAnim = null;
            function finish() {
                if (done) return;
                done = true;
                flash.hidden = true;
                if (exitAnim) exitAnim.cancel();
            }
            if (!reduceMotion && hasWAAPI) {
                exitAnim = runWAAPI(flash, [
                    { opacity: 1, transform: 'translateY(0) scale(1)' },
                    { opacity: 0, transform: 'translateY(-10px) scale(0.95)' }
                ], { duration: 175, easing: 'cubic-bezier(0.4, 0, 1, 1)', fill: 'forwards' });
            }
            if (exitAnim && exitAnim.finished) {
                exitAnim.finished.then(finish, finish);
            }
            window.setTimeout(finish, 210);
        });
        flash.appendChild(closeBtn);
    });

    /* ------------------------------------------------------------------
       5. iMessage-style bubble sprout & new conversation rows
       ------------------------------------------------------------------ */
    var thread = document.getElementById('threadMessages');
    if (thread && typeof MutationObserver === 'function') {
        var boxes = thread.querySelectorAll('.pm-box');
        var lastSeenBox = boxes.length ? boxes[boxes.length - 1] : null;
        var convList = document.getElementById('conversationList');

        var threadObserver = new MutationObserver(function () {
            if (lastSeenBox && !thread.contains(lastSeenBox)) {
                var remaining = thread.querySelectorAll('.pm-box');
                lastSeenBox = remaining.length ? remaining[remaining.length - 1] : null;
            }
            var allBoxes = Array.prototype.slice.call(thread.querySelectorAll('.pm-box'));
            // New bubbles appended after the previous tail are fresh messages;
            // older-history prepends land before lastSeenBox and are excluded.
            var fresh = lastSeenBox ? allBoxes.slice(allBoxes.indexOf(lastSeenBox) + 1) : allBoxes;
            lastSeenBox = allBoxes.length ? allBoxes[allBoxes.length - 1] : lastSeenBox;

            if (!fresh.length) return;
            fresh.forEach(function (box, idx) {
                if (reduceMotion || !tabVisible()) return;
                box.style.transformOrigin = box.classList.contains('pm-sent') ? 'right bottom' : 'left bottom';
                runWAAPI(box, [
                    { opacity: 0, transform: 'translateY(14px) scale(0.88)' },
                    { opacity: 1, transform: 'translateY(0) scale(1)' }
                ], {
                    duration: 440,
                    delay: Math.min(idx * 28, 120),
                    easing: SPRING_EASING,
                    fill: 'backwards',
                });
            });
        });
        threadObserver.observe(thread, { childList: true });

        if (convList) {
            var knownRows = typeof WeakSet === 'function' ? new WeakSet() : null;
            Array.prototype.forEach.call(convList.querySelectorAll('.conversation-row'), function (row) {
                if (knownRows) knownRows.add(row);
            });
            var rowObserver = new MutationObserver(function (mutations) {
                mutations.forEach(function (m) {
                    Array.prototype.forEach.call(m.addedNodes, function (node) {
                        if (node.nodeType !== 1 || !node.classList || !node.classList.contains('conversation-row')) return;
                        if (knownRows && knownRows.has(node)) return;
                        if (knownRows) knownRows.add(node);
                        if (reduceMotion || !tabVisible()) return;
                        runWAAPI(node, [
                            { opacity: 0, transform: 'translateX(-10px) scale(0.97)' },
                            { opacity: 1, transform: 'translateX(0) scale(1)' }
                        ], { duration: 380, easing: SPRING_SOFT_EASING });
                    });
                });
            });
            rowObserver.observe(convList, { childList: true });
        }
    }

    /* ------------------------------------------------------------------
       6. Shared-element liquid zoom lightbox
       ------------------------------------------------------------------ */
    var lightbox = document.getElementById('lightbox');
    var lightboxImage = document.getElementById('lightboxImage');
    var lightboxClose = document.getElementById('lightboxClose');
    var lbSourceLink = null;
    var lbSourceThumb = null;
    var lbOpenAnim = null;
    var lbClosing = false;

    function openLiquidLightbox(link, source) {
        if (lightbox.open) return;
        lbSourceLink = link;
        lbSourceThumb = source;
        lbClosing = false;

        lightboxImage.src = link.getAttribute('href');
        lightboxImage.alt = source.getAttribute('alt') || '';
        lightbox.showModal();
        lightbox.classList.add('lg-open');

        var startRect = source.getBoundingClientRect();
        var started = false;

        function startZoom() {
            if (started || !lightbox.open || lbClosing) return;
            started = true;
            var endRect = lightboxImage.getBoundingClientRect();
            if (!endRect.width || !endRect.height || reduceMotion || !hasWAAPI) return;

            var dx = (startRect.left + startRect.width / 2) - (endRect.left + endRect.width / 2);
            var dy = (startRect.top + startRect.height / 2) - (endRect.top + endRect.height / 2);
            var sx = startRect.width / endRect.width;
            var sy = startRect.height / endRect.height;

            if (lbOpenAnim) lbOpenAnim.cancel();
            lbOpenAnim = runWAAPI(lightboxImage, [
                { transform: 'translate(' + dx.toFixed(1) + 'px, ' + dy.toFixed(1) + 'px) scale(' + sx.toFixed(4) + ', ' + sy.toFixed(4) + ')', opacity: 0.6 },
                { transform: 'translate(0px, 0px) scale(1, 1)', opacity: 1 }
            ], { duration: 420, easing: SPRING_SOFT_EASING });
        }

        if (lightboxImage.complete && lightboxImage.naturalWidth > 0) {
            window.requestAnimationFrame(startZoom);
        } else {
            lightboxImage.addEventListener('load', startZoom, { once: true });
            window.setTimeout(startZoom, 140);
        }
    }

    function closeLiquidLightbox() {
        if (!lightbox || !lightbox.open || lbClosing) return;
        lbClosing = true;
        if (lbOpenAnim) {
            lbOpenAnim.cancel();
            lbOpenAnim = null;
        }

        var done = false;
        var exitAnim = null;
        function finishClose() {
            if (done) return;
            done = true;
            if (lightbox.open) lightbox.close();
            if (exitAnim) exitAnim.cancel();
            lbClosing = false;
        }

        var canZoomOut = !reduceMotion && hasWAAPI && lbSourceThumb && document.contains(lbSourceThumb);
        if (canZoomOut) {
            var endRect = lightboxImage.getBoundingClientRect();
            var tRect = lbSourceThumb.getBoundingClientRect();
            if (endRect.width && endRect.height && tRect.width && tRect.height) {
                var dx = (tRect.left + tRect.width / 2) - (endRect.left + endRect.width / 2);
                var dy = (tRect.top + tRect.height / 2) - (endRect.top + endRect.height / 2);
                var sx = tRect.width / endRect.width;
                var sy = tRect.height / endRect.height;
                exitAnim = runWAAPI(lightboxImage, [
                    { transform: 'translate(0px, 0px) scale(1, 1)', opacity: 1 },
                    { transform: 'translate(' + dx.toFixed(1) + 'px, ' + dy.toFixed(1) + 'px) scale(' + sx.toFixed(4) + ', ' + sy.toFixed(4) + ')', opacity: 0 }
                ], { duration: 190, easing: 'cubic-bezier(0.4, 0, 1, 1)', fill: 'forwards' });
            }
        }

        if (exitAnim && exitAnim.finished) {
            exitAnim.finished.then(finishClose, finishClose);
        }
        window.setTimeout(finishClose, canZoomOut && exitAnim ? 230 : 20);
    }

    if (lightbox && lightboxImage && typeof lightbox.showModal === 'function') {
        document.addEventListener('click', function (event) {
            if (reduceMotion || lightbox.open) return;
            var link = event.target.closest && event.target.closest('a.post-image-link[data-lightbox]');
            if (!link) return;
            var source = link.querySelector('img');
            if (!source) return;
            event.preventDefault();
            event.stopPropagation();
            openLiquidLightbox(link, source);
        }, true);

        if (lightboxClose) {
            lightboxClose.addEventListener('click', function (event) {
                if (lbClosing || !lightbox.open) return;
                event.preventDefault();
                event.stopImmediatePropagation();
                closeLiquidLightbox();
            }, true);
        }

        lightbox.addEventListener('click', function (event) {
            if (event.target === lightbox && lightbox.open) {
                event.preventDefault();
                event.stopImmediatePropagation();
                closeLiquidLightbox();
            }
        }, true);

        lightbox.addEventListener('cancel', function (event) {
            if (reduceMotion) return;
            event.preventDefault();
            closeLiquidLightbox();
        });

        lightbox.addEventListener('close', function () {
            lbClosing = false;
            lightbox.classList.remove('lg-open');
            if (lbOpenAnim) {
                lbOpenAnim.cancel();
                lbOpenAnim = null;
            }
            if (lbSourceLink && typeof lbSourceLink.focus === 'function') {
                try { lbSourceLink.focus({ preventScroll: true }); } catch (err) { lbSourceLink.focus(); }
            }
        });
    }

    /* ------------------------------------------------------------------
       7. Reply shortcut highlight pulse
       ------------------------------------------------------------------ */
    document.addEventListener('click', function (event) {
        var btn = event.target.closest && event.target.closest('[data-reply-focus]');
        if (!btn) return;
        var target = document.getElementById(btn.getAttribute('data-reply-focus'));
        if (!target) return;
        var form = target.closest('.reply-form') || target;
        form.classList.remove('lg-flash-focus');
        void form.offsetWidth;
        form.classList.add('lg-flash-focus');
        window.setTimeout(function () { form.classList.remove('lg-flash-focus'); }, 1150);
    });

    /* ------------------------------------------------------------------
       8. Reveal resilience & runtime reduced-motion changes
       ------------------------------------------------------------------ */
    function revealInViewport() {
        var vh = window.innerHeight || document.documentElement.clientHeight;
        document.querySelectorAll('.reveal:not(.is-visible)').forEach(function (el) {
            var rect = el.getBoundingClientRect();
            if (rect.top < vh * 0.96 && rect.bottom > 0) {
                el.classList.add('is-visible');
            }
        });
    }

    window.addEventListener('pageshow', function (event) {
        if (event.persisted) revealInViewport();
    });
    document.addEventListener('visibilitychange', function () {
        if (tabVisible()) revealInViewport();
    });

    function onMotionPreferenceChange(event) {
        reduceMotion = event.matches;
        if (reduceMotion) {
            activeAnims.slice().forEach(function (a) { a.cancel(); });
            activeAnims = [];
            document.querySelectorAll('.lg-burst').forEach(function (b) {
                if (b.parentNode) b.parentNode.removeChild(b);
            });
            if (lightbox && lightbox.open) {
                if (lbOpenAnim) { lbOpenAnim.cancel(); lbOpenAnim = null; }
                lbClosing = false;
                if (lightbox.open) lightbox.close();
            }
            document.querySelectorAll('.reveal').forEach(function (el) {
                el.classList.add('is-visible');
            });
        }
        pills.forEach(function (p) { if (p) p.sync(true); });
    }

    if (motionQuery) {
        if (typeof motionQuery.addEventListener === 'function') {
            motionQuery.addEventListener('change', onMotionPreferenceChange);
        } else if (typeof motionQuery.addListener === 'function') {
            motionQuery.addListener(onMotionPreferenceChange);
        }
    }

    /* ------------------------------------------------------------------
       9. Composer ready state, follow press flash, hidden-tab calm
       ------------------------------------------------------------------ */
    var composer = document.querySelector('.composer');
    var composerInput = document.getElementById('messageInput');
    if (composer && composerInput) {
        var syncComposerReady = function () {
            composer.classList.toggle('is-ready', composerInput.value.trim().length > 0);
        };
        composerInput.addEventListener('input', syncComposerReady);
        syncComposerReady();
    }

    function clearPressing() {
        document.querySelectorAll('.btn-follow.is-pressing, .btn-unfollow.is-pressing').forEach(function (btn) {
            btn.classList.remove('is-pressing');
        });
    }

    document.addEventListener('pointerdown', function (event) {
        if (event.button !== undefined && event.button !== 0) return;
        if (!event.target || !event.target.closest) return;
        var followBtn = event.target.closest('.btn-follow, .btn-unfollow');
        if (!followBtn || followBtn.disabled) return;
        followBtn.classList.add('is-pressing');
    });
    document.addEventListener('pointerup', clearPressing);
    document.addEventListener('pointercancel', clearPressing);

    if (!tabVisible()) {
        document.documentElement.classList.add('lg-tab-hidden');
    }
    document.addEventListener('visibilitychange', function () {
        document.documentElement.classList.toggle('lg-tab-hidden', !tabVisible());
    });
})();

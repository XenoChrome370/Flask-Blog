(function () {
    'use strict';

    var root = document.getElementById('lostDispatch');
    var canvas = document.getElementById('lostDispatchCanvas');
    if (!root || !canvas || !canvas.getContext) return;

    var ctx = canvas.getContext('2d');
    var scoreEl = document.getElementById('lostDispatchScore');
    var bestEl = document.getElementById('lostDispatchBest');
    var livesEl = document.getElementById('lostDispatchLives');
    var statusEl = document.getElementById('lostDispatchStatus');
    var startBtn = document.getElementById('lostDispatchStart');
    var startLabel = document.getElementById('lostDispatchStartLabel');
    var pauseBtn = document.getElementById('lostDispatchPause');
    var leftBtn = document.getElementById('lostDispatchLeft');
    var rightBtn = document.getElementById('lostDispatchRight');
    var overlay = document.getElementById('lostDispatchOverlay');
    var overlayKicker = document.getElementById('lostDispatchOverlayKicker');
    var overlayTitle = document.getElementById('lostDispatchOverlayTitle');
    var overlayCopy = document.getElementById('lostDispatchOverlayCopy');

    var BEST_KEY = 'mb-lost-dispatch-best';
    var reduceMotion = window.matchMedia &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    var state = 'idle';
    var score = 0;
    var lives = 3;
    var best = readBest();
    var beatBest = false;
    var items = [];
    var sparks = [];
    var trayX = 0.5;
    var trayTarget = 0.5;
    var spawnIn = 0;
    var elapsed = 0;
    var lastTs = 0;
    var rafId = 0;
    var leftHeld = false;
    var rightHeld = false;
    var dragging = false;
    var width = 640;
    var height = 320;

    function readBest() {
        try {
            var raw = window.localStorage.getItem(BEST_KEY);
            var value = parseInt(raw, 10);
            return Number.isFinite(value) && value > 0 ? value : 0;
        } catch (err) {
            return 0;
        }
    }

    function writeBest(value) {
        try {
            window.localStorage.setItem(BEST_KEY, String(value));
        } catch (err) {
            /* ignore quota / private mode */
        }
    }

    function setStatus(message) {
        if (statusEl) statusEl.textContent = message;
    }

    function setHud() {
        if (scoreEl) scoreEl.textContent = String(score);
        if (bestEl) bestEl.textContent = String(best);
        if (livesEl) livesEl.textContent = String(lives);
    }

    function setOverlay(visible, kicker, title, copy) {
        if (!overlay) return;
        overlay.hidden = !visible;
        if (overlayKicker) overlayKicker.textContent = kicker || '';
        if (overlayTitle) overlayTitle.textContent = title || '';
        if (overlayCopy) overlayCopy.textContent = copy || '';
    }

    function setControls() {
        var playing = state === 'playing';
        var paused = state === 'paused';
        if (startBtn) startBtn.disabled = false;
        if (startLabel) {
            startLabel.textContent = state === 'over' ? 'Play again' : (playing || paused ? 'Restart' : 'Start game');
        }
        if (pauseBtn) {
            pauseBtn.disabled = !(playing || paused);
            var pauseLabel = pauseBtn.querySelector('span');
            var pauseIcon = pauseBtn.querySelector('i');
            if (pauseLabel) pauseLabel.textContent = paused ? 'Resume' : 'Pause';
            if (pauseIcon) pauseIcon.className = paused ? 'fas fa-play' : 'fas fa-pause';
        }
    }

    function resizeCanvas() {
        var rect = canvas.getBoundingClientRect();
        var cssWidth = Math.max(280, Math.round(rect.width) || 640);
        var cssHeight = Math.max(180, Math.round(cssWidth / 2));
        var dpr = Math.min(window.devicePixelRatio || 1, 2);
        width = cssWidth;
        height = cssHeight;
        canvas.width = Math.round(cssWidth * dpr);
        canvas.height = Math.round(cssHeight * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        draw();
    }

    function trayWidth() {
        return Math.max(84, width * 0.22);
    }

    function trayHeight() {
        return 16;
    }

    function trayY() {
        return height - 28;
    }

    function clampTray(value) {
        var half = (trayWidth() / 2) / width;
        return Math.min(1 - half, Math.max(half, value));
    }

    function spawnItem() {
        var broken = score >= 3 && Math.random() < 0.22;
        var size = broken ? 22 : 28 + Math.random() * 8;
        items.push({
            x: 0.12 + Math.random() * 0.76,
            y: -size,
            size: size,
            speed: (reduceMotion ? 70 : 92) + Math.min(score, 18) * (reduceMotion ? 2.1 : 3.4) + Math.random() * 14,
            broken: broken,
            spin: (Math.random() - 0.5) * (reduceMotion ? 0.4 : 1.4),
            angle: (Math.random() - 0.5) * 0.4,
        });
    }

    function burst(x, y, color) {
        if (reduceMotion) return;
        for (var i = 0; i < 8; i += 1) {
            sparks.push({
                x: x,
                y: y,
                vx: (Math.random() - 0.5) * 140,
                vy: -40 - Math.random() * 90,
                life: 0.35 + Math.random() * 0.2,
                color: color,
            });
        }
    }

    function loseLife(reason) {
        lives -= 1;
        setHud();
        if (lives <= 0) {
            endGame();
            return;
        }
        setStatus(reason + ' ' + lives + (lives === 1 ? ' life left.' : ' lives left.'));
    }

    function catchItem(item) {
        if (item.broken) {
            burst(item.x * width, trayY(), '#f87171');
            loseLife('Broken link caught.');
            return;
        }
        score += 1;
        if (score > best) {
            best = score;
            beatBest = true;
            writeBest(best);
        }
        burst(item.x * width, trayY(), '#e6c15a');
        setHud();
        setStatus('Caught a post. Score ' + score + '.');
    }

    function stopLoop() {
        if (rafId) {
            window.cancelAnimationFrame(rafId);
            rafId = 0;
        }
        lastTs = 0;
    }

    function startGame() {
        stopLoop();
        state = 'playing';
        score = 0;
        lives = 3;
        items = [];
        sparks = [];
        trayX = 0.5;
        trayTarget = 0.5;
        spawnIn = 0.45;
        elapsed = 0;
        lastTs = 0;
        beatBest = false;
        setHud();
        setControls();
        setOverlay(false);
        setStatus('Game started. Catch the gold posts.');
        canvas.focus();
        loop(0);
    }

    function pauseGame() {
        if (state !== 'playing') return;
        state = 'paused';
        stopLoop();
        setControls();
        setOverlay(true, 'Paused', 'Take a breath', 'Press Resume, or Space, to keep catching.');
        setStatus('Game paused.');
        draw();
    }

    function resumeGame() {
        if (state !== 'paused') return;
        stopLoop();
        state = 'playing';
        setControls();
        setOverlay(false);
        setStatus('Game resumed.');
        canvas.focus();
        loop(0);
    }

    function endGame() {
        state = 'over';
        stopLoop();
        items = [];
        sparks = [];
        if (score > best) {
            best = score;
            beatBest = true;
            writeBest(best);
        }
        setHud();
        setControls();
        setOverlay(true, 'Game over', 'Score ' + score, beatBest ? 'New best. Play again?' : 'The posts slipped away. Try another run.');
        setStatus('Game over. Score ' + score + '. Best ' + best + '.');
        draw();
    }

    function update(dt) {
        elapsed += dt;
        var move = 0;
        if (leftHeld) move -= 1;
        if (rightHeld) move += 1;
        if (move) trayTarget = clampTray(trayTarget + move * dt * 1.35);
        trayX += (trayTarget - trayX) * Math.min(1, dt * 14);
        trayX = clampTray(trayX);

        spawnIn -= dt;
        if (spawnIn <= 0) {
            spawnItem();
            spawnIn = Math.max(0.48, (reduceMotion ? 1.12 : 0.94) - score * 0.022);
        }

        var trayLeft = trayX * width - trayWidth() / 2;
        var trayRight = trayLeft + trayWidth();
        var catchTop = trayY() - 8;
        var catchBottom = trayY() + trayHeight() + 10;

        for (var i = items.length - 1; i >= 0; i -= 1) {
            var item = items[i];
            item.y += item.speed * dt;
            item.angle += item.spin * dt;
            var itemX = item.x * width;
            var hitTray = item.y + item.size >= catchTop && item.y <= catchBottom &&
                itemX + item.size * 0.35 >= trayLeft && itemX - item.size * 0.35 <= trayRight;
            if (hitTray) {
                items.splice(i, 1);
                catchItem(item);
                if (state !== 'playing') return;
                continue;
            }
            if (item.y > height + 8) {
                items.splice(i, 1);
                if (!item.broken) {
                    loseLife('A post slipped past.');
                    if (state !== 'playing') return;
                }
            }
        }

        for (var s = sparks.length - 1; s >= 0; s -= 1) {
            var spark = sparks[s];
            spark.life -= dt;
            spark.x += spark.vx * dt;
            spark.y += spark.vy * dt;
            spark.vy += 220 * dt;
            if (spark.life <= 0) sparks.splice(s, 1);
        }
    }

    function roundRect(x, y, w, h, r) {
        var radius = Math.min(r, w / 2, h / 2);
        ctx.beginPath();
        ctx.moveTo(x + radius, y);
        ctx.arcTo(x + w, y, x + w, y + h, radius);
        ctx.arcTo(x + w, y + h, x, y + h, radius);
        ctx.arcTo(x, y + h, x, y, radius);
        ctx.arcTo(x, y, x + w, y, radius);
        ctx.closePath();
    }

    function drawCard(item) {
        var x = item.x * width;
        var y = item.y;
        var size = item.size;
        ctx.save();
        ctx.translate(x, y + size / 2);
        ctx.rotate(item.angle);
        if (item.broken) {
            ctx.fillStyle = '#2a2118';
            ctx.strokeStyle = 'rgba(248, 113, 113, 0.85)';
            ctx.lineWidth = 1.5;
            roundRect(-size / 2, -size / 2, size, size * 0.78, 5);
            ctx.fill();
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(-size * 0.22, -size * 0.16);
            ctx.lineTo(size * 0.22, size * 0.18);
            ctx.moveTo(size * 0.22, -size * 0.16);
            ctx.lineTo(-size * 0.22, size * 0.18);
            ctx.stroke();
        } else {
            var gradient = ctx.createLinearGradient(-size / 2, -size / 2, size / 2, size / 2);
            gradient.addColorStop(0, '#f6e4ae');
            gradient.addColorStop(0.5, '#e6c15a');
            gradient.addColorStop(1, '#a9761a');
            ctx.fillStyle = gradient;
            roundRect(-size / 2, -size / 2, size * 0.78, size, 5);
            ctx.fill();
            ctx.fillStyle = 'rgba(27, 19, 4, 0.28)';
            ctx.fillRect(-size * 0.22, -size * 0.12, size * 0.38, 2);
            ctx.fillRect(-size * 0.22, size * 0.02, size * 0.28, 2);
            ctx.fillStyle = '#f8e3a1';
            ctx.beginPath();
            ctx.moveTo(size * 0.08, -size / 2);
            ctx.lineTo(size * 0.28, -size / 2);
            ctx.lineTo(size * 0.28, -size * 0.28);
            ctx.closePath();
            ctx.fill();
        }
        ctx.restore();
    }

    function drawTray() {
        var w = trayWidth();
        var h = trayHeight();
        var x = trayX * width - w / 2;
        var y = trayY();
        var gradient = ctx.createLinearGradient(x, y, x + w, y + h);
        gradient.addColorStop(0, '#f1dc9a');
        gradient.addColorStop(0.55, '#e6c15a');
        gradient.addColorStop(1, '#a9761a');
        ctx.fillStyle = gradient;
        roundRect(x, y, w, h, 8);
        ctx.fill();
        ctx.fillStyle = 'rgba(27, 19, 4, 0.28)';
        roundRect(x + 10, y + 5, w - 20, 4, 2);
        ctx.fill();
    }

    function draw() {
        ctx.clearRect(0, 0, width, height);
        ctx.fillStyle = '#0b0907';
        ctx.fillRect(0, 0, width, height);

        ctx.strokeStyle = 'rgba(214, 178, 82, 0.08)';
        ctx.lineWidth = 1;
        for (var gx = 24; gx < width; gx += 32) {
            ctx.beginPath();
            ctx.moveTo(gx, 0);
            ctx.lineTo(gx, height);
            ctx.stroke();
        }

        ctx.fillStyle = 'rgba(230, 193, 90, 0.08)';
        ctx.fillRect(0, height - 18, width, 18);

        for (var i = 0; i < items.length; i += 1) drawCard(items[i]);
        for (var s = 0; s < sparks.length; s += 1) {
            ctx.globalAlpha = Math.max(0, sparks[s].life * 2);
            ctx.fillStyle = sparks[s].color;
            ctx.beginPath();
            ctx.arc(sparks[s].x, sparks[s].y, 2.2, 0, Math.PI * 2);
            ctx.fill();
            ctx.globalAlpha = 1;
        }
        drawTray();
    }

    function loop(ts) {
        if (state !== 'playing') return;
        if (document.visibilityState === 'hidden') {
            pauseGame();
            return;
        }
        if (!lastTs) lastTs = ts || performance.now();
        var now = ts || performance.now();
        var dt = Math.min(0.033, Math.max(0.001, (now - lastTs) / 1000));
        lastTs = now;
        update(dt);
        draw();
        if (state === 'playing') rafId = window.requestAnimationFrame(loop);
    }

    function pointerToTray(event) {
        var rect = canvas.getBoundingClientRect();
        var x = (event.clientX - rect.left) / rect.width;
        trayTarget = clampTray(x);
        if (state !== 'playing') trayX = trayTarget;
    }

    function onKey(event, down) {
        var key = event.key;
        var gameKey = key === 'ArrowLeft' || key === 'ArrowRight' || key === 'a' || key === 'A' ||
            key === 'd' || key === 'D' || key === ' ' || key === 'Spacebar' || key === 'p' || key === 'P' ||
            key === 'Escape';
        if (!gameKey) return;
        var tag = (event.target && event.target.tagName) || '';
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
        var inGame = event.target === canvas || (event.target && root.contains(event.target));
        if (!inGame && document.activeElement !== canvas) return;
        if (key === 'ArrowLeft' || key === 'a' || key === 'A') {
            leftHeld = down;
            event.preventDefault();
        } else if (key === 'ArrowRight' || key === 'd' || key === 'D') {
            rightHeld = down;
            event.preventDefault();
        } else if (tag === 'BUTTON' || tag === 'A') {
            return;
        } else if (down && (key === ' ' || key === 'Spacebar')) {
            event.preventDefault();
            if (state === 'idle' || state === 'over') startGame();
            else if (state === 'playing') pauseGame();
            else if (state === 'paused') resumeGame();
        } else if (down && (key === 'p' || key === 'P' || key === 'Escape')) {
            if (state === 'playing') {
                event.preventDefault();
                pauseGame();
            } else if (state === 'paused') {
                event.preventDefault();
                resumeGame();
            }
        }
    }

    function bindHold(button, setter) {
        if (!button) return;
        var start = function (event) {
            event.preventDefault();
            setter(true);
        };
        var end = function () { setter(false); };
        button.addEventListener('pointerdown', start);
        button.addEventListener('pointerup', end);
        button.addEventListener('pointerleave', end);
        button.addEventListener('pointercancel', end);
        button.addEventListener('keydown', function (event) {
            if (event.key === ' ' || event.key === 'Enter') setter(true);
        });
        button.addEventListener('keyup', function (event) {
            if (event.key === ' ' || event.key === 'Enter') setter(false);
        });
    }

    if (startBtn) {
        startBtn.addEventListener('click', function () {
            startGame();
        });
    }
    if (pauseBtn) {
        pauseBtn.addEventListener('click', function () {
            if (state === 'playing') pauseGame();
            else if (state === 'paused') resumeGame();
        });
    }

    bindHold(leftBtn, function (value) { leftHeld = value; });
    bindHold(rightBtn, function (value) { rightHeld = value; });

    canvas.addEventListener('pointerdown', function (event) {
        dragging = true;
        canvas.setPointerCapture(event.pointerId);
        pointerToTray(event);
        if (state === 'idle' || state === 'over') startGame();
    });
    canvas.addEventListener('pointermove', function (event) {
        if (!dragging && event.pointerType === 'mouse' && state === 'playing') {
            pointerToTray(event);
            return;
        }
        if (dragging) pointerToTray(event);
    });
    canvas.addEventListener('pointerup', function () { dragging = false; });
    canvas.addEventListener('pointercancel', function () { dragging = false; });

    window.addEventListener('keydown', function (event) { onKey(event, true); });
    window.addEventListener('keyup', function (event) { onKey(event, false); });
    window.addEventListener('resize', resizeCanvas);
    document.addEventListener('visibilitychange', function () {
        if (document.visibilityState === 'hidden' && state === 'playing') pauseGame();
    });

    setHud();
    setControls();
    setOverlay(true, 'Ready', 'Catch the missing posts', 'Use arrow keys, A and D, or drag the tray.');
    resizeCanvas();
    draw();
})();

'use strict';

document.addEventListener('click', (event) => {
    const button = event.target.closest('button[data-event]');
    if (!button || button.disabled || !window.Shiny) return;
    Shiny.setInputValue(button.dataset.event, {
        action: button.dataset.action,
        value: button.dataset.value
    }, {priority: 'event'});
});

function connectChart(canvas) {
    const series = JSON.parse(canvas.dataset.series);
    const toMillis = (value) => Date.parse(value + 'T00:00:00Z');
    const start = toMillis(series.start);
    const end = toMillis(series.end);
    const duration = Math.max(end - start, 86400000);
    const total = series.total || 1;
    const changes = Object.entries(series.dates).map(([day, increment]) => [toMillis(day), increment]).sort((a, b) => a[0] - b[0]);
    const tooltip = canvas.nextElementSibling;
    const ctx = canvas.getContext('2d');
    const date = new Intl.DateTimeFormat('ru-RU', {day: '2-digit', month: '2-digit', timeZone: 'UTC'});
    const pct = new Intl.NumberFormat('ru-RU', {maximumFractionDigits: 1});
    let plot = null;
    function paint() {
        const width = canvas.clientWidth;
        const height = canvas.clientHeight;
        if (!width || !height) return;
        const density = window.devicePixelRatio || 1;
        canvas.width = width * density;
        canvas.height = height * density;
        ctx.scale(density, density);
        const left = 43, right = width - 15, top = 9, bottom = height - 31;
        const x = (t) => left + (t - start) / duration * (right - left);
        const y = (n) => bottom - n / total * (bottom - top);
        plot = {left, right};
        ctx.font = '11px system-ui, sans-serif';
        ctx.textBaseline = 'middle';
        for (const tick of [0, 25, 50, 75, 100]) {
            const py = y(total * tick / 100);
            ctx.fillStyle = '#526d60';
            ctx.textAlign = 'right';
            ctx.fillText(tick + '%', left - 7, py);
            ctx.strokeStyle = '#dde8e1';
            ctx.beginPath(); ctx.moveTo(left, py); ctx.lineTo(right, py); ctx.stroke();
        }
        const until = end > start ? end : start + duration;
        const path = new Path2D();
        path.moveTo(left, bottom);
        let cumulative = 0;
        for (const [at, increment] of changes) {
            path.lineTo(x(at), y(cumulative));
            cumulative += increment;
            path.lineTo(x(at), y(cumulative));
        }
        path.lineTo(x(until), y(cumulative));
        const fill = new Path2D(path);
        fill.lineTo(x(until), bottom); fill.closePath();
        ctx.fillStyle = '#e5f1e9'; ctx.fill(fill);
        ctx.strokeStyle = '#267155'; ctx.lineWidth = 2.3; ctx.stroke(path);
        ctx.fillStyle = '#267155'; ctx.beginPath();
        ctx.arc(x(until), y(cumulative), 3.1, 0, 2 * Math.PI); ctx.fill();
        ctx.fillStyle = '#526d60';
        const ticks = end > start ? 4 : 0;
        for (let i = 0; i <= ticks; i++) {
            const t = ticks ? start + (end - start) * i / ticks : start;
            ctx.textAlign = i === 0 ? 'left' : i === ticks ? 'right' : 'center';
            ctx.fillText(date.format(t), x(t), bottom + 17);
        }
    }
    new ResizeObserver(paint).observe(canvas);
    canvas.addEventListener('pointermove', (event) => {
        if (!plot) return;
        const fraction = Math.max(0, Math.min(1, (event.offsetX - plot.left) / (plot.right - plot.left)));
        const hovered = start + Math.round((end - start) * fraction / 86400000) * 86400000;
        const value = changes.reduce((n, [at, increment]) => at <= hovered ? n + increment : n, 0);
        tooltip.textContent = date.format(hovered) + ' · ' + pct.format(100 * value / total) + '% · ' + value + ' из ' + total;
        tooltip.hidden = false;
    });
    canvas.addEventListener('pointerleave', () => { tooltip.hidden = true; });
    paint();
}

const activeCharts = new WeakSet();
function attachCharts() {
    for (const canvas of document.querySelectorAll('canvas.trajectory[data-series]')) {
        if (!activeCharts.has(canvas)) {
            activeCharts.add(canvas);
            connectChart(canvas);
        }
    }
}
new MutationObserver(attachCharts).observe(document.body, {childList: true, subtree: true});
attachCharts();

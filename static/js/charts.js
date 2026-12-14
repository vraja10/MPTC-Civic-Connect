(function () {
    const chartRegistry = [];

    function setupCanvas(canvas) {
        const dpr = window.devicePixelRatio || 1;
        const parent = canvas.parentElement;
        const width = Math.max(parent ? parent.clientWidth : 320, 240);
        const height = Number(canvas.getAttribute("height")) || 240;
        canvas.width = width * dpr;
        canvas.height = height * dpr;
        canvas.style.width = width + "px";
        canvas.style.height = height + "px";
        const ctx = canvas.getContext("2d");
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        return { ctx, width, height };
    }

    function drawEmptyState(ctx, width, height, text) {
        ctx.clearRect(0, 0, width, height);
        ctx.fillStyle = "#64748b";
        ctx.font = "600 13px 'Segoe UI', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(text || "No data available yet", width / 2, height / 2);
    }

    function truncateLabel(text, maxLen) {
        const str = String(text || "");
        return str.length > maxLen ? str.slice(0, maxLen - 1) + "…" : str;
    }

    function renderBarChart(canvasId, data, options) {
        const canvas = document.getElementById(canvasId);
        if (!canvas || !data || !data.labels) return;

        const opts = Object.assign({ horizontal: false }, options);
        const draw = () => {
            const { ctx, width, height } = setupCanvas(canvas);
            const labels = data.labels;
            const values = data.values || [];
            const total = values.reduce((acc, v) => acc + Number(v || 0), 0);

            if (!labels.length || total === 0 && opts.hideAllZero) {
                drawEmptyState(ctx, width, height, "No issues reported yet");
                return;
            }

            ctx.clearRect(0, 0, width, height);
            const maxVal = Math.max(1, ...values.map((v) => Number(v || 0)));

            if (opts.horizontal) {
                const leftPad = 128;
                const rightPad = 36;
                const topPad = 12;
                const bottomPad = 12;
                const plotW = Math.max(60, width - leftPad - rightPad);
                const plotH = Math.max(80, height - topPad - bottomPad);
                const rowH = plotH / labels.length;
                const barH = Math.min(20, rowH * 0.62);

                labels.forEach((label, idx) => {
                    const val = Number(values[idx] || 0);
                    const yCenter = topPad + idx * rowH + rowH / 2;
                    const barW = (val / maxVal) * plotW;
                    const color = Array.isArray(data.colors)
                        ? data.colors[idx % data.colors.length]
                        : (data.colors || "#2F5C2F");

                    ctx.fillStyle = "#162416";
                    ctx.font = "600 12px 'Segoe UI', sans-serif";
                    ctx.textAlign = "right";
                    ctx.textBaseline = "middle";
                    ctx.fillText(truncateLabel(label, 18), leftPad - 10, yCenter);

                    ctx.fillStyle = "#f2f6f2";
                    ctx.fillRect(leftPad, yCenter - barH / 2, plotW, barH);

                    const drawnW = Math.max(barW, val > 0 ? 4 : 0);
                    ctx.fillStyle = color;
                    ctx.fillRect(leftPad, yCenter - barH / 2, drawnW, barH);
                    if (String(color).toUpperCase() === "#FFFF00" && drawnW > 0) {
                        ctx.strokeStyle = "#2F5C2F";
                        ctx.lineWidth = 1;
                        ctx.strokeRect(leftPad, yCenter - barH / 2, drawnW, barH);
                    }

                    ctx.fillStyle = "#162416";
                    ctx.font = "700 12px 'Segoe UI', sans-serif";
                    ctx.textAlign = "left";
                    ctx.fillText(String(val), leftPad + barW + 8, yCenter);
                });
            } else {
                const leftPad = 34;
                const rightPad = 14;
                const topPad = 24;
                const bottomPad = 42;
                const plotW = Math.max(80, width - leftPad - rightPad);
                const plotH = Math.max(80, height - topPad - bottomPad);
                const slotW = plotW / labels.length;
                const barW = Math.min(36, slotW * 0.56);

                // Grid lines
                ctx.strokeStyle = "#e2e8f0";
                ctx.lineWidth = 1;
                for (let s = 0; s <= 4; s++) {
                    const gy = topPad + (plotH * s) / 4;
                    ctx.beginPath();
                    ctx.moveTo(leftPad, gy);
                    ctx.lineTo(width - rightPad, gy);
                    ctx.stroke();
                }

                labels.forEach((label, idx) => {
                    const val = Number(values[idx] || 0);
                    const barH = (val / maxVal) * plotH;
                    const x = leftPad + idx * slotW + (slotW - barW) / 2;
                    const y = topPad + plotH - barH;
                    const color = Array.isArray(data.colors)
                        ? data.colors[idx % data.colors.length]
                        : (data.colors || "#2F5C2F");

                    ctx.fillStyle = color;
                    ctx.fillRect(x, y, barW, barH);
                    if (String(color).toUpperCase() === "#FFFF00" && barH > 0) {
                        ctx.strokeStyle = "#2F5C2F";
                        ctx.lineWidth = 1;
                        ctx.strokeRect(x, y, barW, barH);
                    }

                    ctx.fillStyle = "#162416";
                    ctx.font = "700 11px 'Segoe UI', sans-serif";
                    ctx.textAlign = "center";
                    ctx.textBaseline = "bottom";
                    ctx.fillText(String(val), x + barW / 2, y - 4);

                    ctx.fillStyle = "#475569";
                    ctx.font = "600 11px 'Segoe UI', sans-serif";
                    ctx.textBaseline = "top";
                    ctx.fillText(truncateLabel(label, 12), x + barW / 2, topPad + plotH + 8);
                });
            }
        };

        draw();
        chartRegistry.push(draw);
    }

    function renderDonutChart(canvasId, data) {
        const canvas = document.getElementById(canvasId);
        if (!canvas || !data || !data.labels) return;

        const draw = () => {
            const { ctx, width, height } = setupCanvas(canvas);
            const labels = data.labels;
            const values = data.values || [];
            const colors = data.colors || ["#DA3925", "#FFFF00", "#2F5C2F"];
            const total = values.reduce((acc, v) => acc + Number(v || 0), 0);

            if (!total) {
                drawEmptyState(ctx, width, height, "No status data yet");
                return;
            }

            ctx.clearRect(0, 0, width, height);
            const radius = Math.min(width * 0.28, height * 0.36);
            const cx = width * 0.33;
            const cy = height * 0.5;
            let startAngle = -Math.PI / 2;

            values.forEach((val, idx) => {
                const slice = (Number(val || 0) / total) * Math.PI * 2;
                if (slice <= 0) return;
                ctx.beginPath();
                ctx.moveTo(cx, cy);
                ctx.arc(cx, cy, radius, startAngle, startAngle + slice);
                ctx.closePath();
                ctx.fillStyle = colors[idx % colors.length];
                ctx.fill();
                if (String(colors[idx % colors.length]).toUpperCase() === "#FFFF00") {
                    ctx.strokeStyle = "#2F5C2F";
                    ctx.lineWidth = 1;
                    ctx.stroke();
                }
                startAngle += slice;
            });

            // Inner hole
            ctx.beginPath();
            ctx.arc(cx, cy, radius * 0.56, 0, Math.PI * 2);
            ctx.fillStyle = "#ffffff";
            ctx.fill();

            ctx.fillStyle = "#0f172a";
            ctx.font = "700 18px 'Segoe UI', sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(String(total), cx, cy - 6);
            ctx.fillStyle = "#64748b";
            ctx.font = "600 11px 'Segoe UI', sans-serif";
            ctx.fillText("Total", cx, cy + 12);

            // Legend
            const legendX = width * 0.62;
            const startY = Math.max(24, cy - (labels.length * 24) / 2);
            labels.forEach((label, idx) => {
                const ly = startY + idx * 28;
                const val = Number(values[idx] || 0);
                const pct = Math.round((val / total) * 100);

                ctx.fillStyle = colors[idx % colors.length];
                ctx.fillRect(legendX, ly - 6, 12, 12);

                ctx.fillStyle = "#0f172a";
                ctx.font = "600 12px 'Segoe UI', sans-serif";
                ctx.textAlign = "left";
                ctx.textBaseline = "middle";
                ctx.fillText(`${label}: ${val} (${pct}%)`, legendX + 18, ly);
            });
        };

        draw();
        chartRegistry.push(draw);
    }

    window.renderBarChart = renderBarChart;
    window.renderDonutChart = renderDonutChart;

    let resizeTimer;
    window.addEventListener("resize", () => {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(() => {
            chartRegistry.forEach((fn) => fn());
        }, 120);
    });
})();

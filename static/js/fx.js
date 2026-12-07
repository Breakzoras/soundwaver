/* Soundwaver: theme switch and the moving sound-wave background.
   The background is drawn by the graphics card (a small WebGL shader).
   It pauses when the tab is hidden, runs at about 30 frames a second,
   and shows one still frame when the system asks for reduced motion. */
(function () {
    'use strict';

    // ── Theme (dark by default, remembered in this browser) ──
    const root = document.documentElement;
    let redraw = function () {};
    function setTheme(t) {
        root.setAttribute('data-theme', t);
        try { localStorage.setItem('sw-theme', t); } catch (e) { /* private mode */ }
        redraw();
    }
    const themeBtn = document.getElementById('btn-theme');
    if (themeBtn) {
        themeBtn.addEventListener('click', function () {
            setTheme(root.getAttribute('data-theme') === 'light' ? 'dark' : 'light');
        });
    }

    // ── Background waves ──
    const canvas = document.getElementById('fx-bg');
    if (!canvas) return;
    const gl = canvas.getContext('webgl', { antialias: false, alpha: false });
    if (!gl) { canvas.remove(); return; }   // no graphics support: plain colour stays

    const VS = 'attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}';
    const FS = [
        'precision mediump float;',
        'uniform vec2 r; uniform float t; uniform vec3 bg,c1,c2,c3; uniform float k;',
        'void main(){',
        ' vec2 uv=gl_FragCoord.xy/r; vec2 p=uv; p.x*=r.x/r.y; vec3 col=bg;',
        ' for(int i=0;i<7;i++){ float fi=float(i);',
        '  float y=.58+.10*sin(p.x*2.2+t*.45+fi*.8)*sin(t*.21+fi*1.3)+(fi-3.)*.03;',
        '  float d=abs(uv.y-y);',
        '  col=mix(col,mix(c1,c2,fi/6.),clamp(.0026/d*k,0.,1.)*.8); }',
        ' col=mix(col,c3,smoothstep(.8,0.,length((uv-vec2(.5,.58))*vec2(.8,1.6)))*.10*k);',
        ' gl_FragColor=vec4(col,1.);',
        '}'
    ].join('\n');

    function shader(type, src) {
        const s = gl.createShader(type);
        gl.shaderSource(s, src);
        gl.compileShader(s);
        return s;
    }
    const prog = gl.createProgram();
    gl.attachShader(prog, shader(gl.VERTEX_SHADER, VS));
    gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { canvas.remove(); return; }
    gl.useProgram(prog);

    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, 'a');
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const U = {};
    ['r', 't', 'bg', 'c1', 'c2', 'c3', 'k'].forEach(function (n) { U[n] = gl.getUniformLocation(prog, n); });

    const PALETTE = {
        dark:  { bg: '#0c0c0c', c1: '#ffb020', c2: '#ff6a3d', c3: '#ffd27a', k: 1.0 },
        light: { bg: '#faf7f2', c1: '#f0b35a', c2: '#e8835f', c3: '#f6d9a8', k: 0.8 }
    };
    const hex = function (h) { return [1, 3, 5].map(function (i) { return parseInt(h.slice(i, i + 2), 16) / 255; }); };
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const start = performance.now();

    function draw(seconds) {
        const pal = PALETTE[root.getAttribute('data-theme') === 'light' ? 'light' : 'dark'];
        const w = Math.round(canvas.clientWidth), h = Math.round(canvas.clientHeight);
        if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
        gl.viewport(0, 0, w, h);
        gl.uniform2f(U.r, w, h);
        gl.uniform1f(U.t, seconds);
        gl.uniform1f(U.k, pal.k);
        gl.uniform3fv(U.bg, hex(pal.bg));
        gl.uniform3fv(U.c1, hex(pal.c1));
        gl.uniform3fv(U.c2, hex(pal.c2));
        gl.uniform3fv(U.c3, hex(pal.c3));
        gl.drawArrays(gl.TRIANGLES, 0, 3);
    }
    function drawOnce() { draw(reduce ? 12 : (performance.now() - start) / 1000); }

    let last = 0;
    function loop(now) {
        if (!document.hidden && now - last > 33) {   // about 30 frames a second
            last = now;
            draw((now - start) / 1000);
        }
        requestAnimationFrame(loop);
    }

    redraw = drawOnce;
    window.addEventListener('resize', drawOnce);
    if (reduce) drawOnce(); else requestAnimationFrame(loop);
})();

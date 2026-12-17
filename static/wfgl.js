"use strict";
// WebGL2 waterfalls (WATERFALL SETTINGS › WEBGL), one module for every waterfall of the app.
// A waterfall keeps its 2D canvas as the store of its picture (the source of truth: everything that reads or redraws
// the picture keeps working on it), but a new row no longer moves the whole picture down by a row (a copy of the whole
// canvas per row, most of the waterfall's browser CPU): the rows go into the canvas as a ring (WfRing), one line each,
// and a WebGL2 canvas in its place shows the ring from its newest line down (WfGL: the ring as a texture on the graphics
// card, one texture line uploaded per row, the picture drawn in one quad). Rare changes of the whole picture (zoom,
// a moved section, a new height, a replay) call flat() first: the ring is turned back so the newest row is on top again
// (two copies, once), the 2D code does its work as before, and the next frame uploads the whole picture once.
// Without WebGL2, or with WEBGL off, the waterfalls draw as before (2D, the picture moved down per row).
// Cost: on, per row one line of the 2D canvas and of the texture (~0.02 ms); per frame with new rows one quad drawn on
// the graphics card. Memory: the texture = the size of the 2D canvas (RGBA, e.g. 2048 × 550 = 4.5 MB of video memory).

(() => {
  let on = recall("wfGl") !== "0";
  const all = [];                                  // the waterfalls using the module: { setOn(b) }

  /** A 2D canvas used as a ring of rows: line `head` holds the newest row, the older ones follow below it (wrapping). */
  class WfRing {
    constructor(cv) { this.cv = cv; this.ctx = cv.getContext("2d"); this.head = 0; this.tmp = null; }
    /** h lines of a one-line ImageData on top of the ring (the oldest h lines dropped). */
    put(row, h, line) {
      const H = this.cv.height;
      for (let y = 0; y < h; y++) {
        this.head = (this.head - 1 + H) % H;
        this.ctx.putImageData(row, 0, this.head);
        if (line) line(this.head);
      }
    }
    /** Turns the ring back so the newest row is line 0 again (before any other work on the picture). */
    flat() {
      if (!this.head) return false;
      const cv = this.cv, W = cv.width, H = cv.height, k = this.head;
      this.head = 0;
      if (k >= H) return true;                      // the canvas got smaller (cleared): nothing to keep
      const t = this.tmp || (this.tmp = document.createElement("canvas"));
      if (t.width !== W || t.height !== H) { t.width = W; t.height = H; }
      const tc = t.getContext("2d");
      tc.drawImage(cv, 0, k, W, H - k, 0, 0, W, H - k);
      tc.drawImage(cv, 0, 0, W, k, 0, H - k, W, k);
      this.ctx.drawImage(t, 0, 0);
      return true;
    }
  }

  const VS = `#version 300 es
  in vec2 aP;
  void main() { gl_Position = vec4(aP, 0.0, 1.0); }`;
  const FS = `#version 300 es
  precision highp float;
  uniform sampler2D uTex; uniform int uHead; uniform int uH;
  out vec4 o;
  void main() {
    ivec2 p = ivec2(gl_FragCoord.xy);
    int y = (uH - 1 - p.y + uHead) % uH;           // screen line from the top -> ring line
    o = texelFetch(uTex, ivec2(p.x, y), 0);
  }`;

  /** A waterfall shown by WebGL2: the 2D canvas `src` stays the store (as a ring), a GL canvas is shown in its place. */
  class WfGL {
    constructor(src) {
      this.src = src;
      this.ring = new WfRing(src);
      this.cv = null; this.gl = null; this.ok = false;
      this.full = true; this.texW = 0; this.texH = 0; this.raf = 0;
      this.frame = () => { this.raf = 0; this.draw(); };
      all.push(this);
      this.setOn(on);
    }
    setOn(b) {
      if (!b) {
        this.ring.flat();                           // the 2D path draws on a picture with the newest row on top
        if (this.cv) this.cv.style.display = "none";
        this.src.style.display = "";
        this.ok = false;
        return;
      }
      if (!this.cv) {
        const cv = this.cv = document.createElement("canvas");
        cv.id = this.src.id ? this.src.id + "Gl" : "";
        cv.className = this.src.className;
        cv.style.cssText = this.src.style.cssText;
        this.src.after(cv);
        cv.addEventListener("webglcontextlost", (e) => { e.preventDefault(); this.ok = false; });
        cv.addEventListener("webglcontextrestored", () => { this.init(); this.later(); });
      }
      this.init();
      if (!this.ok) { this.setOn(false); return; }  // no WebGL2: the 2D path
      this.cv.style.display = "";
      this.src.style.display = "none";
      this.full = true;
      this.later();
    }
    init() {
      this.ok = false;
      const gl = this.gl = this.gl || this.cv.getContext("webgl2", { alpha: false, antialias: false, depth: false, preserveDrawingBuffer: true });
      if (!gl || gl.isContextLost()) return;
      const sh = (type, s) => {
        const o = gl.createShader(type);
        gl.shaderSource(o, s); gl.compileShader(o);
        if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(o));
        return o;
      };
      try {
        const p = gl.createProgram();
        gl.attachShader(p, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FS));
        gl.bindAttribLocation(p, 0, "aP");
        gl.linkProgram(p);
        if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
        gl.useProgram(p);
        this.uHead = gl.getUniformLocation(p, "uHead"); this.uH = gl.getUniformLocation(p, "uH");
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        this.tex = gl.createTexture();
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, this.tex);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
        this.texW = this.texH = 0;
        this.full = true;
        this.ok = true;
      } catch (e) {
        console.warn("wfgl: WebGL2 waterfall off:", e.message);
      }
    }
    /** Is the waterfall drawn by WebGL now (else the caller draws in 2D as before)? */
    on() { return this.ok; }
    /** A new row (one-line ImageData) h lines high on top of the waterfall. false: not drawn here (2D path). */
    put(row, h) {
      if (!this.ok) return false;
      const gl = this.gl, sub = !this.full && this.texW === this.src.width && this.texH === this.src.height;
      this.ring.put(row, h, sub ? (y) => gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, y, row.width, 1, gl.RGBA, gl.UNSIGNED_BYTE, row.data) : null);
      this.later();
      return true;
    }
    /** Before any other work on the 2D picture: the newest row back on top; the whole picture uploaded in the next frame. */
    flat() {
      if (!this.ok) return;
      this.ring.flat();
      this.full = true;
      this.later();
    }
    later() { if (!this.raf && this.ok) this.raf = requestAnimationFrame(this.frame); }
    draw() {
      if (!this.ok) return;
      const gl = this.gl, s = this.src, W = s.width, H = s.height;
      if (!W || !H) return;
      if (this.full || this.texW !== W || this.texH !== H) {
        if (this.ring.head >= H) this.ring.head = 0;
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, W, H, 0, gl.RGBA, gl.UNSIGNED_BYTE, s);
        this.texW = W; this.texH = H; this.full = false;
      }
      if (this.cv.width !== W || this.cv.height !== H) { this.cv.width = W; this.cv.height = H; }
      gl.viewport(0, 0, W, H);
      gl.uniform1i(this.uHead, this.ring.head);
      gl.uniform1i(this.uH, H);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }
  }
  window.WfRing = WfRing;
  window.WfGL = WfGL;
  window.wfGlWanted = () => on;

  // ---------- the switch in WATERFALL SETTINGS (for all waterfalls) ----------
  $("wfCfg").querySelector(".wf-cfg-panel").insertAdjacentHTML("beforeend",
    `<label class="wf-cfg-row" title="WEBGL: the waterfalls are drawn by the graphics card (WebGL2): a new row no longer moves the whole picture, so they need less CPU of the browser. Off: the 2D drawing as before (for comparison, or if the graphics card makes trouble). For all waterfalls of this browser"><span><input type="checkbox" id="wfGlOn"> WEBGL</span><span id="wfGlNote" class="value"></span></label>`);
  const note = () => {
    const w = all[0];
    $("wfGlNote").textContent = !on ? "2D" : w && !w.ok ? "no WebGL2" : "GPU";
  };
  $("wfGlOn").checked = on;
  $("wfGlOn").addEventListener("change", (e) => {
    on = e.target.checked;
    store("wfGl", on ? "1" : "0");
    for (const w of all) w.setOn(on);
    if (typeof wfFullRing === "function") wfFullRing(on);
    note();
  });

  // the main waterfall (app.js draws its rows through window.wfGl)
  window.wfGl = new WfGL(wfCanvas);
  note();
})();

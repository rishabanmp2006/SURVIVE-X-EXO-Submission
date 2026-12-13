"use strict";

let stopAtlas = () => {};

async function atlas(instance) {
  const sites = await api("/api/atlas");
  if (!sites.length) throw Error("Lunar catalogue unavailable");
  if (!display(heading("EXO ATLAS", "Moon · 1,737.4 km mean radius · East-positive longitude") +
    '<div class="atlas-layout"><canvas id="globe" width="800" height="600" aria-label="Lunar globe"></canvas>' +
    panel("Surface finder", '<label>Location<select id="site">' +
      sites.map((s,i) => `<option value="${i}">${escape(s.name)}</option>`).join("") +
      '</select></label><p id="facts"></p><button id="center">Center site</button>' +
      '<label>Zoom<input id="zoom" type="range" min="0.6" max="4" value="0.9" step=".01"></label>' +
      '<label>Sun longitude<input id="sun" type="range" min="-180" max="180" value="35"></label>' +
      '<button id="spin" aria-pressed="false">Auto-rotate</button> <button id="reset">Reset</button>' +
      '<p class="muted">Drag to rotate. The amber ring marks the selected site when visible. Lighting is illustrative.</p>' +
      '<small>NASA SVS · LROC / LOLA · USGS / IAU</small>') + '</div>', instance)) return;
  const canvas = $("#globe"), select = $("#site"), zoom = $("#zoom"), sun = $("#sun");
  let east = 0, latitude = 0, spin = false, drag, frame = 0, last = 0;
  let draw = () => {}, gl;
  function choose() {
    const s = sites[select.selectedIndex];
    $("#facts").textContent = `${s.kind} · ${s.detail} · ${s.lat.toFixed(4)}° N, ${s.lon.toFixed(4)}° E`;
    rotate(false);
    east = s.lon;
    latitude = s.lat;
  }
  select.onchange = $("#center").onclick = choose;
  choose();
  const image = new Image();
  image.src = "/assets/lunar-albedo.jpg";
  const shader = async ext => {
    const response = await fetch("/assets/atlas." + ext);
    if (!response.ok) throw Error("ATLAS shader unavailable");
    return response.text();
  };
  const [vs, fs] = await Promise.all([shader("vert"), shader("frag"), image.decode()]);
  if (instance !== epoch) return;
  gl = canvas.getContext("webgl2", {alpha:false, antialias:false});
  if (!gl) {
    canvas.replaceWith(image);
    notice("WebGL 2 unavailable. Showing the global albedo map.");
    for (const node of view.querySelectorAll("button,input")) node.disabled = true;
    return;
  }
  stopAtlas = () => {
    cancelAnimationFrame(frame);
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    stopAtlas = () => {};
  };
  const program = gl.createProgram();
  for (const [type,source] of [[gl.VERTEX_SHADER,vs],[gl.FRAGMENT_SHADER,fs]]) {
    const stage = gl.createShader(type);
    gl.shaderSource(stage,source);
    gl.compileShader(stage);
    if (!gl.getShaderParameter(stage,gl.COMPILE_STATUS)) {
      stopAtlas();
      throw Error("ATLAS shader compilation failed");
    }
    gl.attachShader(program,stage);
    gl.deleteShader(stage);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) {
    stopAtlas();
    throw Error("ATLAS shader link failed");
  }
  gl.useProgram(program);
  const uv = [], indices = [];
  for (let y=0; y<=64; y++) for (let x=0; x<=128; x++) {
    uv.push(x/128,y/64);
    const i = y*129+x;
    if (x && y) indices.push(i-130,i-129,i,i-130,i,i-1);
  }
  function upload(target,data) {
    gl.bindBuffer(target,gl.createBuffer());
    gl.bufferData(target,data,gl.STATIC_DRAW);
  }
  upload(gl.ARRAY_BUFFER,new Float32Array(uv));
  gl.vertexAttribPointer(0,2,gl.FLOAT,false,0,0);
  gl.enableVertexAttribArray(0);
  upload(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array(indices));
  gl.bindTexture(gl.TEXTURE_2D,gl.createTexture());
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);
  gl.generateMipmap(gl.TEXTURE_2D);
  gl.enable(gl.DEPTH_TEST);
  gl.clearColor(.015,.025,.045,1);
  const loc = key => gl.getUniformLocation(program,key);
  gl.uniform1f(loc("aspect"),canvas.width/canvas.height);
  const camera = loc("camera"), light = loc("sun"), site = loc("site"), rad = Math.PI/180;
  function paint(now) {
    frame = 0;
    if (instance !== epoch || gl.isContextLost()) return;
    if (now-last < 1000/30-1) return draw();
    if (spin) east = (east+Math.min(100,now-last)*.008)%360;
    last = now;
    const s = sites[select.selectedIndex], a = s.lon*rad, b = s.lat*rad;
    gl.uniform3f(camera,east*rad,latitude*rad,+zoom.value);
    gl.uniform3f(light,Math.sin(sun.value*rad),0,Math.cos(sun.value*rad));
    gl.uniform3f(site,Math.sin(a)*Math.cos(b),Math.sin(b),Math.cos(a)*Math.cos(b));
    gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    gl.drawElements(gl.TRIANGLES,indices.length,gl.UNSIGNED_SHORT,0);
    if (spin) draw();
  }
  draw = () => { if (!frame) frame = requestAnimationFrame(paint); };
  function rotate(enabled) {
    spin = enabled;
    $("#spin").setAttribute("aria-pressed",String(spin));
    $("#spin").textContent = spin ? "Pause rotation" : "Auto-rotate";
    draw();
  }
  $("#spin").onclick = () => rotate(!spin);
  $("#reset").onclick = () => {
    east = latitude = 0;
    zoom.value = .9;
    sun.value = 35;
    rotate(false);
  };
  zoom.oninput = sun.oninput = draw;
  canvas.onpointerdown = e => {
    canvas.setPointerCapture(e.pointerId);
    drag = e;
    rotate(false);
  };
  canvas.onlostpointercapture = () => { drag = null; };
  canvas.onpointermove = e => {
    if (drag?.pointerId !== e.pointerId) return;
    const scale = 115 / (canvas.clientHeight * zoom.value);
    east = (east-(e.clientX-drag.clientX)*scale)%360;
    latitude = Math.max(-90,Math.min(90,latitude+(e.clientY-drag.clientY)*scale));
    drag = e;
    draw();
  };
  draw();
}

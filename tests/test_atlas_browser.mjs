// Exercise the production WebGL path with inline offline fixtures and a disposable profile.
import {readFileSync, writeFileSync, mkdtempSync, rmSync} from "node:fs";
import {execFileSync} from "node:child_process";
import {tmpdir} from "node:os";
import {join} from "node:path";
import assert from "node:assert/strict";

const asset = (name, encoding="utf8") => readFileSync(new URL("../mission_control/"+name,import.meta.url),encoding);
const folder = mkdtempSync(join(tmpdir(),"atlas-chrome-"));
try {
  const page = join(folder,"test.html");
  writeFileSync(page,`<!doctype html><body><main></main><script>
  const view=document.querySelector("main"), $=s=>document.querySelector(s), epoch=1;
  const heading=()=>"", panel=(title,html)=>html, display=html=>{view.innerHTML=html;return true};
  const api=async()=>[{name:"Apollo",lat:0,lon:23},{name:"Tycho",lat:-43,lon:-11}];
  const fetch=async path=>({ok:true,text:()=>path.endsWith("vert")?${JSON.stringify(asset("atlas.vert"))}:${JSON.stringify(asset("atlas.frag"))}});
  const notice=msg=>{throw Error(msg)};
  const raf=window.requestAnimationFrame;
  let paints=0;
  window.requestAnimationFrame=fn=>setTimeout(()=>{paints++;fn(performance.now())},40);
  ${asset("atlas.js").replace("/assets/lunar-albedo.jpg","data:image/jpeg;base64,"+asset("lunar-albedo.jpg","base64"))}
  (async()=>{
    await atlas(1);
    const gl=$("#globe").getContext("webgl2");
    const pixel=new Uint8Array(4);
    const original=gl.drawElements.bind(gl);
    gl.drawElements=(...args)=>{original(...args);gl.readPixels(400,300,1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel)};
    await new Promise(resolve=>setTimeout(resolve,150));
    if (!pixel[0] || gl.getError()) throw Error("blank globe");
    $("#site").selectedIndex=1; $("#site").onchange();
    if (!$("#facts").textContent.includes("43.0000")) throw Error("selection");
    $("#spin").click();
    await new Promise(resolve=>setTimeout(resolve,200));
    if (paints<3) throw Error("rotation");
    $("#reset").click(); stopAtlas();
    document.body.dataset.result="passed";
  })().catch(e=>document.body.dataset.result=e.message);
  </script>`);
  const result=execFileSync(process.env.CHROME_BIN||"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ["--headless","--no-first-run","--disable-background-networking","--enable-unsafe-swiftshader",
     "--user-data-dir="+folder,"--virtual-time-budget=5000","--dump-dom","file://"+page],
    {encoding:"utf8",timeout:30000,maxBuffer:4000000,stdio:["ignore","pipe","pipe"]});
  assert.equal(result.match(/<body data-result="([^"]+)"/)?.[1],"passed");
  console.log("PASS offline WebGL globe, selection, spin, reset and teardown");
} finally {
  rmSync(folder,{recursive:true,force:true});
}

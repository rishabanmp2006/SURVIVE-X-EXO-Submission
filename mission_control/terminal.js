"use strict";
const $ = id => document.getElementById(id);
const node = (tag,text) => Object.assign(document.createElement(tag),{textContent:text});
const date = t => t == null ? "Unknown" : new Date(t*1000).toLocaleString();
async function api(path,body){
  const response=await fetch(path,body===undefined?{}:{method:"POST",headers:{"X-EXO-Request":"1","Content-Type":"application/json"},body:JSON.stringify(body)});
  const result=await response.json();if(!response.ok){const error=Error(result.detail);error.status=response.status;throw error;}return result;
}
const form=$("compose"), f=form.elements;
let user, preview, destination, offset=0, interval=5, busy=false, outboxKey;
const outbox=()=>JSON.parse(localStorage.getItem(outboxKey)||"[]");
const notice=msg=>$("notice").textContent=msg;
function bind(id,fn){$(id).onclick=async()=>{try{await fn();}catch(e){notice(e.message);}};}
async function sync(){
  if(busy)return;busy=true;
  try{
    const c=await api("/api/echo/contact",{});interval=c.heartbeat;
    for(const entry of outbox()){
      notice("Transmitting queued packet");
      try {await api(entry.path,entry.body);}
      catch(e){
        if(![400,403,404,413].includes(e.status))throw e;
        const failedKey=outboxKey+"-failed";
        const failed=JSON.parse(localStorage.getItem(failedKey)||"[]");
        failed.push({...entry,reason:e.message});
        localStorage.setItem(failedKey,JSON.stringify(failed));
      }
      localStorage.setItem(outboxKey,JSON.stringify(outbox().filter(x=>x.body.id!==entry.body.id)));
    }
    $("contact").textContent=c.state+" · last contact "+date(c.last_contact)+" · last receipt "+date(c.last_ack)+" · "+c.pending+" reports pending";
    if(c.outage)$("contact").textContent+=" · blackout "+date(c.outage.started)+" · restored "+date(c.outage.restored);
    $("timeline").replaceChildren(...c.timeline.map(e=>{
      const li=node("li",date(e.at)+" · "+e.detail);
      li.className=e.detail.includes("acknowledgement")?"receipt":e.detail.includes("Emergency")?"emergency":"pending";
      return li;
    }));
    if(!f.category.length)for(const name of c.categories)f.category.add(new Option(name,name));
    const data=await api("/api/echo?offset="+offset), list=$("messages"), ids=[];
    list.replaceChildren();
    for(const m of data.messages){
      const item=m.packet?echoReportCard(m.packet):node("article",m.body);
      const received=m.sender!==user.id;
      const status=node("p",(received?"From "+m.channel+" · "+(m.sender_name || m.sender):"To "+m.recipient)+" · "+(m.acknowledged?"Delivered and acknowledged":m.attempted_at?"Sent · awaiting acknowledgement":"Queued"));
      status.className=m.acknowledged?"receipt":"pending";item.append(status);
      if(received&&!m.acknowledged){ids.push(m.id);const button=node("button","Acknowledge receipt");
        button.onclick=async()=>{try{await api("/api/echo/"+m.id+"/ack",{});await sync();}catch(e){notice(e.message);}};item.append(button);}
      list.append(item);
    }
    for(const failed of JSON.parse(localStorage.getItem(outboxKey+"-failed")||"[]")){
      list.append(node("p","Failed · "+failed.body.id+" · "+failed.reason));
    }
    if(!list.childElementCount)list.append(node("p","No messages yet."));
    if(ids.length)await api("/api/echo/received",{ids});
    $("older").disabled=!data.more;$("newer").disabled=!offset;
    notice("Connected to EXO");
  }catch(e){notice("Retry pending · "+e.message+". Join the handheld’s hotspot and check peer access.");}
  finally{busy=false;}
}
function save(path,body){localStorage.setItem(outboxKey,JSON.stringify([...outbox(),{path,body}]));}
function resetPreview(){preview=null;$("preview").replaceChildren();$("confirm").hidden=true;}
form.oninput=()=>{resetPreview();$("crew").hidden=f.type.value==="Message";$("category").hidden=f.type.value!=="Emergency";
  $("prepare").textContent=f.type.value==="Message"?"Send or queue":"Preview report";};
form.onsubmit=async e=>{e.preventDefault();try{
  destination=f.recipient.value;
  if(f.type.value==="Message"){
    if(!f.notes.value.trim())return notice("Enter a message.");
    const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,"0")).join("");
    save("/api/echo",{id,recipient:destination,body:f.notes.value,channel:user.channel});f.notes.value="";await sync();
  }else{preview=await api("/api/echo/preview",{type:f.type.value,category:f.type.value==="Emergency"?f.category.value:null,crew:f.crew.value,notes:f.notes.value});
    $("preview").replaceChildren(echoReportCard(preview));$("confirm").hidden=false;}
}catch(err){notice(err.message);}};
bind("confirm",async()=>{if(preview){save("/api/echo/queue",{id:preview.id,recipient:destination});resetPreview();await sync();}});
bind("older",async()=>{offset+=50;await sync();});bind("newer",async()=>{offset=Math.max(0,offset-50);await sync();});
(async()=>{try{
  const openEmergency=new URLSearchParams(location.search).get("packet")==="emergency";
  const key=location.hash.slice(1);history.replaceState(null,"","/e");
  try{user=await api("/api/session");}catch(e){if(!key)throw e;user=await api("/api/invite",{key});}
  outboxKey="exo-terminal-"+user.id;$("identity").textContent=(user.channel==="control"?"Mission Control":"Crew")+" · "+user.name;
  for(const r of ["control","crew","handheld"].filter(x=>x!==user.channel))f.recipient.add(new Option(r==="control"?"Mission Control":r,r));
  if(openEmergency){$("composer").open=true;f.type.value="Emergency";form.oninput();}
  $("workspace").hidden=false;
  async function poll(){await sync();setTimeout(poll,interval*1000);}await poll();
}catch(e){notice(e.message+" Open Quick Connect on the handheld and scan a fresh invitation on the same hotspot.");}})();

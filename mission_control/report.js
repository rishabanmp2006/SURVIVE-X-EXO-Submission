function echoReportCard(p) {
  const node = (tag,text) => Object.assign(document.createElement(tag),{textContent:text});
  const date = t => new Date(t*1000).toLocaleString();
  const el = document.createElement("article");
  el.className = p.type === "Emergency" ? "incident-card" : "report-card";
  el.append(node("h3",p.type+" · "+p.mission),node("small",date(p.created)+" · "+p.id));
  function field(label,value) { el.append(node("p",label+" · "+(value ?? "Unknown"))); }
  field("Mission",p.name+" · revision "+p.revision); field("Phase",p.phase);
  field("Crew (manual)",p.crew_manual); if(p.notes)field("Notes",p.notes);
  if(p.category)field("Incident category",p.category);
  for(const [k,v] of Object.entries(p.resources.readings)){
    field(k,(v.quantity ?? "Unknown")+" "+v.unit+" · "+(v.source || "No reading")+" · "+v.status+
      (v.at ? " · "+date(v.at) : ""));
  }
  field("Endurance",p.resources.hours==null?null:p.resources.hours.toFixed(2)+" h · "+p.resources.limiting);
  field("Position",p.position ? [p.position.lat,p.position.lon,p.position.source,p.position.validity,date(p.position.at)].join(" · ") : null);
  field("Navigation target",p.target?.name);
  if(p.guidance)field("Guidance",Math.round(p.guidance.distance_m)+" m · "+(p.guidance.bearing_deg?.toFixed(1) ?? "unknown")+"°");
  if(p.incident)field("Active contingency",p.incident.id+" · "+(p.incident.procedure?.contingency_id ?? "No linked procedure"));
  field("Warnings",p.warnings.join(", ") || "None recorded"); field("At creation",p.communication);
  const detail=document.createElement("details");detail.append(node("summary","Mission tasks ("+p.tasks.length+")"));
  for(const t of p.tasks)detail.append(node("p",t.id+" · "+t.state));
  el.append(detail);
  if(p.events){field("Outage",date(p.started)+" – "+date(p.restored));field("Duration",p.duration_seconds==null?"Clock uncertain":Math.round(p.duration_seconds)+" s");
    if(!p.history_complete)field("Event history","Incomplete · restart, retention limit or clock uncertainty");
    if(p.event_counts)field("Recorded activity",Object.entries(p.event_counts).map(([kind,n])=>kind+" "+n).join(" · "));
    for(const e of p.events)el.append(node("p",date(e.at)+" · "+e.detail));}
  return el;
}

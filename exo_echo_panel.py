"""Echo Link handheld views. All actions reuse the shared local service."""
from exo_connectivity import draw_dashboard_qr
from exo_echo import CATEGORIES, optical_pages, utc

def render(p, display, back, row, button, line):
    page = p.page
    if page in (1, 2, 16):
        return False
    server = p.ui.mission_control
    if page == 0:
        back("Echo Link")
        status=server.echo_link.status() if server else {"state":"Service unavailable","pending":0}
        line(33,status["state"],"small")
        line(51,f"{status['pending']} pending reports" if server else "Pending count unavailable","small")
        for i,(label,page_id) in enumerate((("Inbox / Outbox",2),("Connection",8),("Incident reports",6))):
            button(5,75+i*53,310,44,label,("exo_page",page_id))
        return True
    if not server:
        back("Echo Link")
        line(55,"Local communication service unavailable.")
        return True
    link = server.echo_link
    if page in (3,5):
        status = link.status()
        back("Communication Status" if page==3 else "Blackout Recovery")
        line(33,status['state'])
        line(52,"Local endpoint monitor · timeout "+str(link.timeout)+"s")
        outage = status["outage"]
        line(73,"Last contact "+(utc(status["last_contact"]) if status["last_contact"] else "unknown"))
        if outage:
            import time
            seconds = (outage['restored'] or time.time())-outage['started']
            line(93,f"Outage {seconds:.0f}s" if seconds>=0 else "Outage duration uncertain")
        line(111,f"Pending reports {status['pending']}")
        line(130,"Last receipt "+(utc(status["last_ack"]) if status["last_ack"] else "unknown"),"small")
        row(147,[("Timeline",("exo_page",12)),("Preview recovery","exo_recovery")],36)
        if page==5:
            row(191,[("Retry pending recovery","exo_retry_recovery")],34)
    elif page==14:
        back("Attach report")
        row(37,[("Mission status",("exo_preview","Mission status",None))],42)
        if link.recovery():
            row(86,[("Recovery summary","exo_attach_recovery")],42)
        incident=p.ui.systems.get("incident")
        if incident and not incident.get("closed_at"):
            row(135,[("Active incident",("exo_preview","Emergency","Other incident"))],40)
        line(195,"Review before sending.","small")
    elif page in (13,15):
        back("Report details")
        pkt=p.echo_packet
        pos=pkt["position"]
        details=[pkt["name"],"Revision "+str(pkt["revision"])+" · "+str(pkt["phase"] or "Phase unknown"),
                 "Crew (manual): "+(pkt["crew_manual"] or "unreported"),"Notes: "+(pkt["notes"] or "none"),
                 "Position: "+(f"{pos['lat']:.4f} {pos['lon']:.4f} {pos['source']} {pos['validity']}" if pos else "unknown"),
                 "Target: "+(pkt["target"] or {}).get("name","unknown"),pkt["communication"]]
        if pkt.get("category"):details.insert(1,pkt["category"])
        for kind,reading in pkt["resources"]["readings"].items():
            details.append(f"{kind}: {reading.get('quantity','?')} {reading['unit']} {reading.get('source','')} {reading['status']}")
        if pkt.get("outage_id"):
            duration=pkt.get("duration_seconds")
            details.insert(1,f"Recovered after {duration:.0f}s" if duration is not None else "Recovery · duration uncertain")
            if not pkt["history_complete"]:details.insert(2,"Event history incomplete")
        if pkt.get("incident"):
            details.append("Incident "+pkt["incident"]["id"])
        details.extend(f"{t['id']} {t['state']}" for t in pkt["tasks"])
        if pkt.get("events"):
            details.extend(utc(e["at"])+" "+e["detail"] for e in pkt["events"])
        lines=[part for detail in details for part in display.wrap_text(detail,300,"small")]
        i=min(p.exo_index,max(0,len(lines)-8))
        for j,part in enumerate(lines[i:i+8]):line(36+j*18,part,"small")
        row(194,[("Previous",("exo_offset",max(0,i-8))),("Next",("exo_offset",i+8)),(("Message",("exo_page",1)) if page==15 else ("Preview",("exo_page",9)))],32)
    elif page==12:
        back("Communication timeline")
        events = p.ui.systems.events("Echo Link",100)
        for i,e in enumerate(events[p.exo_index:p.exo_index+4]):
            line(34+i*37,utc(e['at']),"small")
            detail=e["detail"]
            color=(66,211,146) if "acknowledgement" in detail else (255,85,75) if "Emergency" in detail else (255,181,71)
            line(49+i*37,detail,"small",color)
        row(193,[("Previous",("exo_offset",max(0,p.exo_index-4))),("Next",("exo_offset",min(max(0,len(events)-1),p.exo_index+4)))],34)
    elif page in (4,6,7):
        back({4:"Mission Status Report",6:"Emergency Beacon",7:"Offline QR Transfer"}[page])
        if page==6:
            for i in range(3):
                row(40+i*51,[(c,("exo_preview","Emergency",c)) for c in CATEGORIES[2*i:2*i+2]],42)
            line(206,"Priority local incident report","small")
        else:
            line(45,"Capture current mission, resources and position.")
            row(80,[("Preview mission status",("exo_preview","Mission status",None))],42)
            if page==7:
                row(145,[("Emergency packet",("exo_page",6))],38)
    elif page in (9,10):
        packet=p.echo_packet
        back(packet['type']+" preview" if page==9 else "Public optical transfer")
        if page==10:
            pages=p.echo_optical_pages if getattr(p,"echo_optical_id",None)==packet["id"] else optical_pages(packet)
            p.echo_optical_id,p.echo_optical_pages=packet["id"],pages
            i=p.exo_index % len(pages)
            if not draw_dashboard_qr(display,pages[i],92,32,packet=True):
                line(70,"QR exceeds display capacity")
            stamp=utc(packet["created"])
            line(37,packet["type"],"small",x=183,width=134)
            line(58,stamp[:10],"small",x=183,width=134)
            line(74,stamp[11:],"small",x=183,width=134)
            line(97,packet["mission"],"small",x=183,width=134)
            for j,(kind,r) in enumerate(packet["resources"]["readings"].items()):
                line(119+18*j,f"{kind} {r.get('quantity','?')}{r['unit']}","small",x=183,width=134)
            line(192,pages[i].splitlines()[-1],"small")
            row(210,[(f"Page {i+1}/{len(pages)} · Next",("exo_offset",(i+1)%len(pages)))],26)
        else:
            line(31,utc(packet['created'])+" · "+packet['mission'],"small")
            line(47,packet.get('category') or packet['name'],"small")
            readings=packet['resources']['readings']
            for i,(k,r) in enumerate(readings.items()):
                line(65+i*16,f"{k}: {r.get('quantity','?')} {r['unit']} · {r.get('source','')} {r['status']}","small")
            if packet['type']=="Recovery" and not packet.get("attached_report"):
                line(116,f"{len(packet['events'])} events · {packet['duration_seconds']}s","small")
            else:
                row(115,[("Crew status",("exo_edit","crew")),("Notes",("exo_edit","notes"))],27)
                dest=getattr(p,"echo_peer","control") if getattr(p,"echo_origin",0)==14 else "control"
                row(148,[("Confirm to "+dest.title(),("exo_queue",dest))],30)
            row(193,[("Details",("exo_page",13)),("Show public data QR",("exo_page",10))],35)
    elif page in (8,11):
        back("Quick Connect")
        addr=server.dashboard_address()
        if page==11 and addr:
            url=addr+"/e#"+p.echo_key
            if not draw_dashboard_qr(display,url,160,29,packet=True):
                line(45,"Open "+addr+"/e")
            line(200,"One use · expires after 2 minutes","small")
        else:
            line(38,"Join the same mobile hotspot.")
            line(60,addr+"/e" if addr else "Waiting for a Wi-Fi address")
            line(90,"If unreachable, check hotspot peer access.","small")
            if addr:
                row(115,[("Invite Control",("exo_invite","control")),("Invite Crew",("exo_invite","crew"))],44)
            row(177,[("Offline data QR",("exo_page",7))],40)
    return True


def activate(p, command, args):
    if command not in ("exo_preview","exo_queue","exo_invite","exo_recovery","exo_retry_recovery","exo_beacon","exo_attach_recovery"):
        return False
    if command=="exo_beacon":
        p.go(p.screens.ECHO_LINK)
        p.page=6
        return True
    server=p.ui.mission_control
    if not server:
        raise ValueError("Local service unavailable.")
    link=server.echo_link
    if command=="exo_invite":
        p.echo_key=server.pairing.invite(args[0])
        p.page=11
    elif command=="exo_attach_recovery":
        p.echo_origin,p.echo_packet,p.page=14,link.attach_recovery(),9
    elif command=="exo_preview":
        p.echo_origin=p.page
        p.echo_packet=link.preview("handheld",args[0],category=args[1])
        p.page=9
    elif command=="exo_queue":
        link.queue("handheld","handheld",p.echo_packet["id"],args[0])
        p.ui.set_notification("Queued for "+args[0])
        p.echo_peer=args[0]
        p.page=2
    else:
        packet=link.resend() if command=="exo_retry_recovery" else link.recovery()
        if not packet:
            raise ValueError("No recorded recovery yet.")
        p.echo_packet,p.page=packet,9
    p.focus=p.exo_index=0
    return True

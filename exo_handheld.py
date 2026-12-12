"""Native mission-system panels using the existing TFT controls and keyboard."""
import uuid
import exo_echo_panel
import exo_radar_panel

from exo_systems import RESOURCES, landmarks, resource_reading

SCREENS = {"LUNAR_NAV", "RESOURCE_GUARD", "ECHO_LINK", "BLACK_BOX", "CONTINGENCY", "PAIR_DEVICE"}


def link_label(caps):
    state = str(caps.get("echo","")).upper()
    if "OFFLINE" in state or "BLACKOUT" in state:
        return "Offline"
    if "NOT PAIRED" in state:
        return "Not paired"
    return "Online" if "CONNECTED" in state or "ENABLED" in state else "Unknown"


def render(panel, display, back, row, button, line):
    ui = panel.ui
    drill = getattr(ui,"exercise",None) if ui.current_screen.name in ("CONTINGENCY","RESOURCE_GUARD","BLACK_BOX","ECHO_LINK") else None
    owner = drill or ui
    store = owner.systems
    mission = ui.mission_mgr.package
    mid = mission["mission_id"]
    screen = ui.current_screen.name
    page = panel.page
    panel.exercise_context = drill
    if drill:
        header = back
        def back(title, **kwargs):
            header("SIM / "+title,**kwargs)
    if screen == "LUNAR_NAV":
        exo_radar_panel.render(panel,display,back,row,button,line)
    elif screen == "RESOURCE_GUARD":
        back("Resources")
        snapshot = store.resources(mid, history=5 if page else 0, config=mission.get("resource_config"))
        if page:
            kind = tuple(RESOURCES)[page - 1]
            reading = snapshot["readings"][kind]
            hours = reading['hours']
            line(35, f"{kind.title()} - {hours:.2f} h left" if hours is not None else f"{kind.title()} - Estimate unavailable")
            for i, entry in enumerate(reading.get("history", [])):
                src_lbl = "Manual entry" if entry["source"] == "Manual" else "Simulated"
                line(56 + i * 22, display.fit_text(f"{entry['quantity']:g} {entry['unit']} ({entry['rate']:g}/h) - {src_lbl}", 304, "small"))
            levels=reading.get("configuration",reading)
            warn,crit = levels.get("warning",25),levels.get("critical",10)
            if drill and kind=="oxygen":
                line(162,f"Warn {warn*reading['capacity']/100:g} / critical {crit*reading['capacity']/100:g} units","small")
            else:
                line(162,f"Warn {warn:.1f}% / critical {crit:.1f}%","small")
            if drill:
                line(193,"Training values via Mission Control","small")
                return
            row(184, [("Enter Reading", ("exo_edit", "reading", kind, "Manual")),
                      ("Simulate", ("exo_edit", "reading", kind, "Simulated"))], 45)
        else:
            for i, (kind, reading) in enumerate(snapshot["readings"].items()):
                y = 33 + i * 43
                qty = "Not recorded" if "quantity" not in reading else (
                    f"{reading['quantity']:g}/{reading['capacity']:g} {reading['unit']} ({reading['rate']:g}/h)")
                button(5, y, 91, 37, kind.title(), ("exo_page", i + 1))
                panel.targets[-1]=(5,y,310,37,("exo_page",i+1))
                line(y + 1, display.fit_text(qty, 210, "small"), "small", x=101, width=212)
                src = reading.get("source")
                src_txt = "Manual entry" if src == "Manual" else ("Simulated" if src == "Simulated" else src)
                line(y + 15, display.fit_text(" - ".join(filter(None, (src_txt, reading["status"]))), 210, "small"),
                     "small", x=101, width=212)
                if "percent" in reading:
                    display.draw_rect(101, y + 32, 208, 3, (77, 70, 61))
                    width = int(208 * reading["percent"] / 100)
                    if width:
                        color = {"Critical": (255, 69, 69), "Warning": (245, 139, 54)}.get(reading["status"], (255, 181, 71))
                        display.draw_rect(101, y + 32, width, 3, color)
            duration = snapshot["hours"]
            line(170, display.fit_text(f"Est. time left: {duration:.2f} h ({snapshot['limiting']})" if duration is not None else "Endurance estimate unavailable", 304, "small"))
            line(194, "Note: Uses manual or simulated readings", "small")
            line(213, "Select a resource to update or view history.", "small")
    elif screen == "ECHO_LINK":
        if drill:
            back("ECHO outbox")
            line(38,"Blackout" if drill.simulator.sim_blackout else "Exercise link enabled")
            line(68, owner.aegis.evaluate().get("echo_state") or "No report", "small")
            for i,msg in enumerate(store.conversation("control")[:3]):
                line(96+i*22,display.fit_text(msg["body"],300,"small"),"small")
            row(182,[("Incident","contingency"),("History","exo_black_box")],36)
            return
        original_back=back
        def echo_back(title, **kwargs):
            server=ui.mission_control
            if server and page:
                status=server.echo_link.status()
                online=status["state"].startswith("Mission Control connected") and not (
                    getattr(ui, "simulator", None) and ui.simulator.sim_blackout
                )
                label=("Online" if online else "Waiting for connection")+f" | {status['pending']} waiting"
                kwargs["badges"]=[(label,(70,200,145) if online else (255,183,76))]
            original_back(title,**kwargs)
        back=echo_back
        if exo_echo_panel.render(panel,display,back,row,button,line):
            return
        back("Messages")
        peer=getattr(panel,"echo_peer","control")
        messages=store.conversation(peer,panel.exo_index if page==2 else getattr(panel,"echo_list_offset",0))
        server = ui.mission_control
        link_online = bool(server and server.echo_link.status()["state"].startswith("Mission Control connected")
                           and not (getattr(ui, "simulator", None) and ui.simulator.sim_blackout))
        if page == 16:
            back("Quick replies")
            replies = ("Copy / All good", "Need assistance", "Returning to base", "Holding position")
            for i, text in enumerate(replies):
                button(5, 36 + i * 44, 310, 38, text, ("exo_quick", text))
            return
        if page == 1 and messages:
            from exo_echo import utc
            item = next((msg for msg in messages if msg["id"] == panel.exo_selected), None)
            if item is None:
                return
            incoming = item["recipient"] == "handheld" and item["sender"] != "handheld"
            prio_lbl = "EMERGENCY" if item.get("priority") == "Emergency" or item.get("packet") else "Message"
            sender_lbl = "You" if item["sender"] == "handheld" else item["sender"].title()
            stamp = utc(item.get("at") or item.get("created") or 0)[11:16] + " UTC"
            line(31, f"{'Inbox' if incoming else 'Outbox'} · {sender_lbl} · {stamp} · {prio_lbl}", "small")
            if item.get("packet"):
                panel.echo_packet=item["packet"]
                row(149,[("Read structured report",("exo_page",15))],26)
            parts = display.wrap_text(item["body"], 298, "small")
            offset = min(panel.exo_index, max(0, len(parts) - 6))
            for i, part in enumerate(parts[offset:offset + 6]):
                line(50 + i * 16, part, "small")
            row(177, [("Previous", ("exo_offset", max(0, offset - 6))),
                      ("Next", ("exo_offset", offset + 6))], 25)
            if incoming and not item["acknowledged"]:
                row(205, [("Confirm Received", ("exo_ack", item["id"]))], 29)
            else:
                if item["acknowledged"]:
                    st_txt = "Receiver-acknowledged (local shared backend)"
                elif item.get("attempted_at"):
                    st_txt = "Transmitted · awaiting receiver ack"
                else:
                    st_txt = "Queued · sending" if link_online else "Queued · waiting for connection"
                line(212, st_txt, "small")
        else:
            from exo_echo import utc
            row(32,[("Control"+(" *" if peer=="control" else ""),("exo_peer","control")),
                    ("Crew"+(" *" if peer=="crew" else ""),("exo_peer","crew"))],27)
            for i,msg in enumerate(messages[:3]):
                outgoing=msg["sender"]=="handheld"
                if msg["acknowledged"]:
                    status = "Acknowledged"
                elif outgoing:
                    status = "Awaiting ACK" if msg.get("attempted_at") else "Queued locally"
                else:
                    status = "Inbox"
                sender_lbl = "You" if outgoing else msg["sender"].title()
                stamp = utc(msg.get("at") or msg.get("created") or 0)[11:16]
                is_emg = msg.get("priority") == "Emergency" or bool(msg.get("packet"))
                prefix = "[EMG] " if is_emg else ""
                title=msg["packet"]["type"]+" report" if msg["packet"] else msg["body"]
                button(5,65+i*33,310,30,display.fit_text(f"{status} · {sender_lbl} {stamp} · {prefix}{title}", 294, "small"),("exo_message",msg["id"]))
            if not messages:line(85,"No messages yet. Compose, send quick reply, or attach report.","small")
            row(167,[("Newer",("exo_offset",max(0,panel.exo_index-3))),
                     ("Older",("exo_offset",panel.exo_index+(3 if len(messages)>3 else 0)))],26)
            row(199,[("Compose",("exo_edit","message",peer)),("Quick",("exo_page",16)),("Report",("exo_page",14))],34)
    elif screen == "BLACK_BOX":
        cat_labels = {
            "Navigation": "Position Update",
            "Echo Link": "Communications",
            "Contingency": "Emergency Response",
            "AEGIS": "Emergency Response",
            "Mission": "Mission Progress",
            "Resources": "Life Support",
            "Procedure": "Checklist",
        }
        next_pg = 1 if page == 0 else (2 if page == 1 else 0)
        act_lbl = "Comms Log" if page == 0 else ("Raw Log" if page == 1 else "Readable")
        back("Mission History", action=(act_lbl, ("exo_page", next_pg)))
        aegis_tl = owner.aegis.reconstruct() if hasattr(ui, "aegis") else {"event_count": 0}
        events = store.events("Echo Link" if page == 1 else None, limit=2000)
        if page == 0 and aegis_tl.get("events"):
            from exo_echo import utc
            events = [dict(category=utc(e["at"])[11:19]+" "+("SIM " if drill or e.get("is_simulated") else "")+
                           e["kind"].replace("_"," ").title(),detail=e["detail"]) for e in aegis_tl["events"]]
        y_off = 33
        if aegis_tl.get("incident_id") and aegis_tl.get("event_count"):
            line(31, display.fit_text(f" {aegis_tl.get('state') or 'Recorded'} / {aegis_tl.get('echo_state') or 'No report'}", 304, "small"), "small")
            y_off = 47
        if not events:
            line(y_off + 10, "No mission history recorded yet.")
        shown = 4 if y_off > 33 else 5
        for i, event in enumerate(events[panel.exo_index:panel.exo_index + shown]):
            if page == 2:
                line(y_off + i * 31, display.fit_text(f"#{event['id']} - {event['category']}", 304, "small"))
                line(y_off + 14 + i * 31, display.fit_text(event["detail"], 304, "small"), "small")
            else:
                readable_cat = cat_labels.get(event["category"], event["category"])
                detail = event["detail"]
                if detail.startswith("[") and "]" in detail:
                    detail = detail.split("]", 1)[1].strip()
                line(y_off + i * 31, display.fit_text(readable_cat, 304, "small"))
                line(y_off + 14 + i * 31, display.fit_text(detail, 304, "small"), "small")
        row(201, [("Previous", ("exo_offset", max(0, panel.exo_index - shown))),
                  ("Next", ("exo_offset", panel.exo_index + shown if panel.exo_index + shown < len(events) else panel.exo_index))], 30)
    elif screen == "CONTINGENCY":
        aegis_st = owner.aegis.evaluate() if hasattr(ui, "aegis") else None
        incident = store.get("incident")
        active = bool(aegis_st and aegis_st.get("incident_id") and aegis_st.get("state") != "Resolved")
        if not active and incident and not incident.get("closed_at"):
            active = True
        back("AEGIS Emergency", action=("Timeline", ("exo_page", 3)) if active else None)
        if active and page == 6:
            packet = aegis_st.get("report_packet") or {}
            line(36,display.fit_text(str(packet.get("mission"))+" / "+str(packet.get("severity")),300,"small"),"small")
            for i,part in enumerate(display.wrap_text(packet.get("observed_fault") or "Fault unavailable",296,"small")[:5]):
                line(58+16*i,part,"small")
            line(146,display.fit_text(packet.get("communication") or "Link unknown",300,"small"),"small")
            row(184,[("Cancel",("exo_page",0)),("Approve queue","exo_aegis_queue")],40)
        elif active and page == 1:
            proc = (aegis_st or {}).get("procedure") or (incident or {}).get("procedure")
            checklist = (aegis_st or {}).get("checklist") or []
            steps = [c["step"] for c in checklist] if checklist else (proc.get("steps", []) if proc else [])
            if steps and proc:
                index = min(panel.exo_index, len(steps) - 1)
                done_flag = checklist[index]["done"] if index < len(checklist) else False
                line(30, display.fit_text(f"{proc.get('contingency_id','?')} - {str(proc.get('source') or 'Unverified')[:16]}", 304, "small"), "small")
                line(45, f"Step {index + 1}/{len(steps)} {'[CONFIRMED]' if done_flag else '[PENDING]'}", "small")
                for i, part in enumerate(display.wrap_text(steps[index], 296, "small")[:6]):
                    line(62 + i * 15, part, "small")
                if drill and index == 4:
                    packet = aegis_st.get("report_packet") or {}
                    for j,part in enumerate(display.wrap_text(packet.get("observed_fault") or "No report yet",296,"small")[:3]):
                        line(100+j*15,part,"small")
                if drill and index==6:
                    line(125,aegis_st.get("echo_state","Pending"),"small")
                label = "Approve queue" if drill and index==5 else "Confirm Step"
                controls = [(label, ("exo_aegis_step", index))]
                if not drill:
                    controls.append(("Select Proc", ("exo_page", 4)))
                row(156, controls, 32)
                row(194, [("Previous", ("exo_offset", max(0, index - 1))),
                          ("Next", ("exo_offset", min(len(steps) - 1, index + 1))),
                          ("Dashboard", ("exo_page", 0))], 34)
            else:
                line(45, "No procedure selected yet.")
                button(8, 82, 304, 34, "Select Approved Procedure", ("exo_page", 4), prominent=True)
        elif active and page == 3:
            tl = owner.aegis.reconstruct() if hasattr(ui, "aegis") else {"events": []}
            evs = tl.get("events", [])
            line(30, f"Incident {str(tl.get('incident_id',''))[:8]} - {len(evs)} events", "small")
            for i, ev in enumerate(evs[panel.exo_index:panel.exo_index + 4]):
                sim = " [SIM]" if ev.get("is_simulated") else ""
                line(48 + i * 34, f"{ev['kind']}{sim}", "small")
                line(62 + i * 34, ev["detail"], "small")
            if not evs:
                line(60, "No timeline events recorded yet.")
            row(194, [("Previous", ("exo_offset", max(0, panel.exo_index - 4))),
                      ("Next", ("exo_offset", panel.exo_index + 4 if panel.exo_index + 4 < len(evs) else panel.exo_index)),
                      ("Dashboard", ("exo_page", 0))], 34)
        elif active and page == 4:
            procs = (aegis_st or {}).get("alternatives") or ui.mission_mgr.emergency_procedures()
            line(30, "Select approved procedure:", "small")
            for i, proc in enumerate(procs[panel.exo_index:panel.exo_index + 3]):
                button(6, 48 + i * 44, 308, 38, display.fit_text(f"{proc['contingency_id']} - {proc['title']}", 296, "small"), ("exo_aegis_select", proc["contingency_id"]))
            nav_row = [("Dashboard", ("exo_page", 0))]
            if len(procs) > 3:
                nav_row = [
                    ("Previous", ("exo_offset", max(0, panel.exo_index - 3))),
                    ("Next", ("exo_offset", panel.exo_index + 3 if panel.exo_index + 3 < len(procs) else panel.exo_index)),
                    ("Dashboard", ("exo_page", 0)),
                ]
            row(194, nav_row, 34)
        elif active and page == 2:
            caps = (aegis_st or {}).get("capabilities", {})
            proc = (aegis_st or {}).get("procedure") or (incident or {}).get("procedure")
            unc = (aegis_st or {}).get("uncertainty") or []
            anoms = (aegis_st or {}).get("anomalies") or []
            what = anoms[0].get("detail", "Active incident") if anoms else "Active incident"
            line(30, display.fit_text(f"Event: {what}", 304, "small"), "small")
            line(48, display.fit_text(f"Position: {exo_radar_panel.handheld_aegis_nav_label(caps.get('navigation'))} | Comms: {caps.get('echo','?')}", 304, "small"), "small")
            line(66, display.fit_text(f"Resources: {caps.get('resources','?')} | Return: {caps.get('return_to_base','?')}", 304, "small"), "small")
            line(84, display.fit_text(f"Procedure: {proc.get('title','Unknown') if proc else 'Not selected'}", 304, "small"), "small")
            line(102, display.fit_text(f"Report: {(aegis_st or {}).get('echo_state','Not prepared')}", 304, "small"), "small")
            line(120, display.fit_text(f"Note: {unc[0] if unc else 'No further details'}", 304, "small"), "small")
            row(154, [("Change Procedure", ("exo_page", 4)), ("Mission History", "exo_black_box")], 34)
            row(196, [("Back to Guide", ("exo_page", 0))], 34)
        elif active and page == 5:
            procedures = ui.mission_mgr.emergency_procedures()
            line(30, "Approved Contingency Procedures:", "small")
            for i, proc in enumerate(procedures[panel.exo_index:panel.exo_index + 3]):
                button(5, 50 + i * 38, 310, 34, display.fit_text(proc["title"], 294, "small"), ("exo_incident", proc["contingency_id"]))
            row(172, [("Previous", ("exo_offset", max(0, panel.exo_index - 3))),
                      ("Next", ("exo_offset", panel.exo_index + 3 if panel.exo_index + 3 < len(procedures) else panel.exo_index)),
                      ("Back", ("exo_page", 0))], 34)
        elif active:
            caps = (aegis_st or {}).get("capabilities", {})
            proc = (aegis_st or {}).get("procedure") or (incident or {}).get("procedure")
            sev = (aegis_st or {}).get("severity") or "HIGH"
            inc_name = (aegis_st or {}).get("title") or (proc or {}).get("title") or "Active Incident"
            st_lbl = (aegis_st or {}).get("state") or "Active"
            anoms = (aegis_st or {}).get("anomalies") or []
            brief = anoms[0].get("detail", "") if anoms else (aegis_st or {}).get("recommended_action", "")
            pos_txt = exo_radar_panel.handheld_aegis_nav_label(caps.get("navigation"))
            comm_txt = link_label(caps)
            done_n, tot_n = (aegis_st or {}).get("checklist_done", 0), (aegis_st or {}).get("checklist_total", 0)
            echo_st = (aegis_st or {}).get("echo_state", "Not prepared")
            display.draw_text(8, 28, display.fit_text(f"{sev}: {inc_name}", 304, "med"), size="med", color=(255, 181, 71))
            line(46, display.fit_text(brief, 304, "small"), "small")
            line(60, display.fit_text(f"Position: {pos_txt} | Comms: {comm_txt}", 304, "small"), "small")
            line(74, display.fit_text(f"Checklist: {done_n}/{tot_n} | Report: {echo_st}", 304, "small"), "small")
            line(88, display.fit_text(f"Stage: {st_lbl}", 304, "small"), "small")
            if not (aegis_st or {}).get("verified_at"):
                next_lbl, next_cmd = "1. Verify Incident", "exo_aegis_verify"
            elif not proc and ((aegis_st or {}).get("alternatives") or (ui.mission_mgr.emergency_procedures() and not (getattr(ui.mission_mgr,"bundle",None) or {}).get("training_signature"))):
                next_lbl, next_cmd = "2. Select Procedure", ("exo_page", 4)
            elif tot_n > 0 and done_n < tot_n:
                next_lbl, next_cmd = f"3. Checklist ({done_n}/{tot_n})", ("exo_page", 1)
            elif not (aegis_st or {}).get("report_id"):
                next_lbl, next_cmd = "4. Prepare Report", "exo_aegis_prepare"
            elif echo_st == "Draft":
                next_lbl, next_cmd = "5. Review report", (("exo_page",6) if getattr(ui,"live_start",False) else "exo_aegis_queue")
            elif echo_st != "Delivered / Acknowledged":
                next_lbl, next_cmd = "6. Awaiting Ack (Details)", ("exo_page", 2)
            else:
                next_lbl, next_cmd = "7. Review & Resolve", "exo_aegis_resolve"
            button(6, 112, 308, 42, display.fit_text(f"Next: {next_lbl}", 294, "med"), next_cmd, prominent=True)
            row(164, [("Details", ("exo_page", 2)), ("Timeline", ("exo_page", 3)), ("Back", "back")], 34)
            if drill:
                live = ui.systems.get("aegis:state") or {}
                if live.get("incident_id") and live.get("state")!="Resolved":
                    line(207,"Live alert - exit training to review","small")
        else:
            caps = (aegis_st or {}).get("capabilities", {})
            pos_txt = exo_radar_panel.handheld_aegis_nav_label(caps.get("navigation"))
            comm_txt = link_label(caps)
            line(30, display.fit_text(f"AEGIS Nominal | Position: {pos_txt} | Comms: {comm_txt}", 304, "small"), "small")
            line(46, display.fit_text(f"Resources: {caps.get('resources','?')} | Return: {caps.get('return_to_base','?')}", 304, "small"), "small")
            if not ui.mission_mgr.emergency_procedures() or (getattr(ui.mission_mgr,"bundle",None) or {}).get("training_signature"):
                line(87,"No active emergency", "med")
                row(142,[("Black Box","exo_black_box")],36)
            elif page == 5:
                procedures = ui.mission_mgr.emergency_procedures()
                for i, proc in enumerate(procedures[panel.exo_index:panel.exo_index + 3]):
                    button(5, 66 + i * 36, 310, 32, display.fit_text(proc["title"], 294, "small"), ("exo_incident", proc["contingency_id"]))
                row(180, [("Previous", ("exo_offset", max(0, panel.exo_index - 3))),
                          ("Next", ("exo_offset", panel.exo_index + 3 if panel.exo_index + 3 < len(procedures) else panel.exo_index)),
                          ("Back", ("exo_page", 0))], 32)
            else:
                button(6, 74, 308, 42, "Review Contingency Procedures", ("exo_page", 5), prominent=True)
                if drill or getattr(ui,"live_start",False):
                    row(128,[("Black Box","exo_black_box")],36)
                    line(167,"No active emergency","small")
                else:
                    row(128, [("Flag Anomaly", "exo_aegis_flag"), ("Black Box", "exo_black_box")], 36)
                row(174, [("Back", "back")], 34)
    elif screen == "PAIR_DEVICE":
        from exo_connectivity import draw_dashboard_qr
        server = ui.mission_control
        title = {0: "Connectivity", 1: "Authorize browser", 2: "Optional hotspot", 3: "Dashboard QR"}.get(page, "Connectivity")
        back(title)
        if server is None:
            line(48, "Mission Control is offline.")
            return
        address = server.dashboard_address()
        stable = server.stable_address()
        password, result, profile = server.wifi_panel()
        if page == 3:
            if address and draw_dashboard_qr(display, address, 160, 32):
                line(208, address, x=8)
            else:
                line(64, "QR unavailable. Use the displayed URL.")
                line(90, address or "Waiting for Wi-Fi IPv4")
        elif page == 1:
            code = server.pairing.current_code()
            line(38, "Enter this one-time code in the browser.")
            if code:
                display.draw_text(80, 84, code, size="large", color=(255, 181, 71))
                scope = "Includes mission management" if server.pairing.channel == "control" else "Echo Link access"
                line(126, scope)
            else:
                line(84, "Code expired or used.")
            row(170, [("New code", "exo_pair_code"),
                      ("Management code", ("exo_pair_code", "control"))], 44)
        elif page == 2:
            line(34, profile or "Wi-Fi profile unavailable")
            line(55, address or "Waiting for Wi-Fi IPv4")
            line(76, "Fallback SSID: SURVIVE-X-EXO")
            if password:
                line(103, password)
                line(122, "Password hides after 25 seconds.", "small")
            elif result:
                line(103, result, "small")
            row(148, [("Start fallback", ("exo_wifi", "start")), ("Restore Wi-Fi", ("exo_wifi", "stop"))], 36)
            row(192, [("Show fallback password", ("exo_wifi", "credentials"))], 38)
        else:
            line(37, profile or "Waiting for saved Wi-Fi")
            line(66, address or "Waiting for Wi-Fi IPv4")
            if stable:
                line(92, "Stable address on compatible browsers", "small")
                line(110, stable, "small")
            line(135, "Join the same Wi-Fi on the browser.", "small")
            row(157, [("Dashboard QR", ("exo_page", 3)), ("Authorize browser", "exo_pair_code")], 37)
            row(199, [("Optional hotspot fallback", ("exo_page", 2))], 32)


def activate(panel, command, args):
    ui = panel.ui
    drill = getattr(ui,"exercise",None) if ui.current_screen.name in ("CONTINGENCY","RESOURCE_GUARD","BLACK_BOX","ECHO_LINK") else None
    owner = drill or ui
    store = owner.systems
    mission = ui.mission_mgr.package
    mid = mission["mission_id"]
    try:
        if getattr(panel,"exercise_context",drill) is not drill:
            panel.page,panel.focus,panel.exo_index = 0,0,0
            raise ValueError("Exercise changed. Review current screen.")
        if exo_echo_panel.activate(panel,command,args):
            return True
        if command.startswith("exo_r_"):
            exo_radar_panel.activate(panel,command[6:],args)
        elif command == "exo_page":
            panel.page, panel.focus, panel.exo_index = args[0], 0, 0
        elif command == "exo_offset":
            panel.exo_index, panel.focus = args[0], 0
        elif command == "exo_edit":
            panel.exo_edit = args
            ui.exo_input = ""
            panel.edit("exo_input")
            if args[0] in {"manual", "simulated", "reading"}:
                panel.page = 2
        elif command == "exo_submit":
            kind, *options = panel.exo_edit
            value = ui.exo_input
            if kind == "radar_search":
                panel.exo_results = ui.radar.snapshot(value)["results"]
                panel.radar_search_results = True
                panel.exo_list_title = "Search Results"
                panel.exo_empty_msg = None
                panel.exo_index = 0
                page = 1
            elif kind == "radar_position":
                lat,lon = map(float,value.replace(","," ").split())
                ui.radar.change("position",dict(lat=lat,lon=lon,body="Earth",source="Manual"))
                page=0
            elif kind == "radar_moon":
                lat,lon = map(float,value.replace(","," ").split())
                ui.radar.change("position",dict(name="Manual Moon Pos",lat=lat,lon=lon,body="Moon",source="Manual"))
                page=0
            elif kind in ("notes","crew"):
                old=panel.echo_packet
                panel.echo_packet=ui.mission_control.echo_link.preview("handheld",old["type"],category=old["category"],
                    notes=value if kind=="notes" else old["notes"],crew=value if kind=="crew" else old["crew_manual"] or "")
                page=9
            elif kind == "reading":
                resource, source = options
                fields = list(map(float, value.split()))
                if len(fields) not in (3, 5):
                    raise ValueError("Enter quantity, capacity and hourly rate. Optional: warning and critical %.")
                previous = store.resources(mid, config=mission.get("resource_config"))["readings"][resource]
                levels = previous.get("configuration", previous)
                thresholds = fields[3:] or [levels.get("warning", 25), levels.get("critical", 10)]
                store.record(mid, resource, resource_reading(resource, *fields[:3], RESOURCES[resource][0], source, *thresholds))
                page = tuple(RESOURCES).index(resource) + 1
            else:
                store.send(uuid.uuid4().hex, "handheld", "handheld", options[0], value)
                page = 2
            panel.editor, panel.page, panel.focus = None, page, 0
        elif command == "exo_peer":
            panel.echo_peer,panel.exo_index=args[0],0
        elif command == "exo_message":
            panel.echo_list_offset=panel.exo_index
            panel.exo_selected, panel.page, panel.exo_index, panel.focus = args[0], 1, 0, 0
        elif command == "exo_ack":
            store.acknowledge(args[0], "handheld", "handheld")
        elif command == "exo_report":
            message = "Operator requested priority contact." if args[0] == "Emergency" else "Operator check-in."
            store.send(uuid.uuid4().hex, "handheld", "handheld", getattr(panel,"echo_peer","control"), message, args[0])
        elif command == "exo_quick":
            store.send(uuid.uuid4().hex, "handheld", "handheld", getattr(panel,"echo_peer","control"), args[0], "Normal")
            panel.page = 2
        elif command == "exo_incident":
            store.set_incident(mission, args[0])
            if hasattr(ui, "aegis"):
                owner.aegis.evaluate()
                if args[0]:
                    owner.aegis.select_procedure(args[0])
            panel.page, panel.exo_index, panel.focus = 0, 0, 0
        elif command == "exo_close_incident":
            if hasattr(ui, "aegis"):
                owner.aegis.resolve_incident()
            else:
                store.set_incident(mission, close=True)
            panel.page, panel.exo_index, panel.focus = 0, 0, 0
        elif command == "exo_aegis_verify":
            owner.aegis.verify_incident()
        elif command == "exo_aegis_select":
            owner.aegis.select_procedure(args[0])
            panel.page, panel.exo_index, panel.focus = 0, 0, 0
        elif command == "exo_aegis_step":
            updated = owner.aegis.confirm_step(args[0] if args else None)
            if not drill and getattr(ui,"live_start",False) and updated.get("checklist_done")==updated.get("checklist_total") and not updated.get("report_id"):
                owner.aegis.prepare_report()
                panel.page,panel.focus = 0,0
            if drill:
                panel.exo_index = updated["checklist_done"]
                panel.focus = 0
                if panel.exo_index == updated["checklist_total"]:
                    panel.page,panel.exo_index = 0,0
        elif command == "exo_aegis_prepare":
            owner.aegis.prepare_report()
        elif command == "exo_aegis_queue":
            owner.aegis.queue_report()
            panel.page,panel.focus = 0,0
        elif command == "exo_aegis_resolve":
            if drill and (drill.simulator.sim_blackout or store.resources(mid)["readings"]["oxygen"]["status"]!="Current"):
                raise ValueError("Restore link and simulated resources first.")
            owner.aegis.resolve_incident()
            panel.page, panel.exo_index, panel.focus = 0, 0, 0
        elif command == "exo_aegis_flag":
            owner.aegis.flag_anomaly("EQUIPMENT_FAULT", "Simulated SXP-01 sensor anomaly", severity="HIGH", is_simulated=True)
            panel.page, panel.exo_index, panel.focus = 0, 0, 0
        elif command == "exo_pair_code" and getattr(ui, "pairing", None):
            ui.pairing.issue(args[0] if args else "crew")
            panel.page, panel.focus = 1, 0
        elif command == "exo_wifi" and ui.mission_control:
            ui.mission_control.set_wifi(args[0])
        else:
            return False
    except (ValueError, OverflowError) as exc:
        ui.set_notification(str(exc))
    return True


def input_label(panel):
    kind, *options = panel.exo_edit
    labels = {"radar_search": "Search place or site", "radar_position": "Earth lat lon",
              "radar_moon": "Lunar lat lon", "search": "Find lunar landmark", "manual": "Manual LAT LON",
              "simulated": "Simulated LAT LON", "message": "Echo Link message", "notes": "Report notes",
              "crew": "Manual crew status"}
    if kind == "reading":
        return f"Qty Cap Rate ({RESOURCES[options[0]][0]}/h)"
    return labels[kind]

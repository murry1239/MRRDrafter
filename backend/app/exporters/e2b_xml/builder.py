"""ICH E2B(R3) HL7 v3 ICSR XML Builder (MCCI_IN200100UV01 / PORR_IN049016UV).

Every populated element is followed immediately by an inline XML comment
identifying its official ICH E2B(R3) element code and description
(e.g. `<!--G.k.2.2: Medicinal Product Name as Reported by the Primary Source-->`),
making the exported XML fully self-documenting for PV reviewers while remaining
100% compliant with HL7 v3 / SafetyDB parsers.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import uuid4

from lxml import etree

from app.schemas.case import CaseRecord


HL7_NS = "urn:hl7-org:v3"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
NSMAP = {None: HL7_NS, "xsi": XSI_NS}
KST = timezone(timedelta(hours=9))

# Standard ICH E2B(R3) OIDs
OID_MESSAGE_ID = "2.16.840.1.113883.3.989.2.1.3.1"
OID_BATCH_ID = "2.16.840.1.113883.3.989.2.1.3.22"
OID_BATCH_SENDER = "2.16.840.1.113883.3.989.2.1.3.13"
OID_BATCH_RECEIVER = "2.16.840.1.113883.3.989.2.1.3.14"
OID_SENDER_CASE_ID = "2.16.840.1.113883.3.989.2.1.3.1"
OID_WW_CASE_ID = "2.16.840.1.113883.3.989.2.1.3.2"
OID_REPORT_TYPE = "2.16.840.1.113883.3.989.2.1.1.2"
OID_OBSERVATION_CODE = "2.16.840.1.113883.3.989.2.1.1.19"
OID_MEDDRA = "2.16.840.1.113883.6.163"
OID_SEX_ISO5218 = "1.0.5218"
OID_QUALIFICATION = "2.16.840.1.113883.3.989.2.1.1.6"
OID_OUTCOME = "2.16.840.1.113883.3.989.2.1.1.11"
OID_DRUG_ROLE = "2.16.840.1.113883.3.989.2.1.1.13"
OID_ROUTE_ICH = "0.4.0.127.0.16.1.1.2.6"
OID_ACTION_TAKEN = "2.16.840.1.113883.3.989.2.1.1.15"
OID_RECHALLENGE = "2.16.840.1.113883.3.989.2.1.1.16"
OID_STUDY_TYPE = "2.16.840.1.113883.3.989.2.1.1.8"


def _el(
    parent: etree._Element,
    tag: str,
    attrib: dict[str, str] | None = None,
    text: str | None = None,
    *,
    e2b_note: str | None = None,
) -> etree._Element:
    elem = etree.SubElement(parent, f"{{{HL7_NS}}}{tag}", attrib or {})
    if text is not None:
        elem.text = text
    if e2b_note:
        parent.append(etree.Comment(e2b_note))
    return elem


def _cmt(parent: etree._Element, note: str) -> None:
    parent.append(etree.Comment(note))


def _clean_e2b_date(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip()
    if "uk" in s.lower():
        parts = [p for p in s.replace("/", "-").split("-") if p]
        out = ""
        for p in parts:
            if p.lower() == "uk" or not p.isdigit():
                break
            out += p
        return out if len(out) in (4, 6, 8) else None
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) in (4, 6, 8, 12, 14):
        return digits
    return None


def _compute_duration_days(start_yyyymmdd: str | None, end_yyyymmdd: str | None) -> Optional[int]:
    if not start_yyyymmdd or not end_yyyymmdd or len(start_yyyymmdd) != 8 or len(end_yyyymmdd) != 8:
        return None
    try:
        d1 = datetime.strptime(start_yyyymmdd, "%Y%m%d")
        d2 = datetime.strptime(end_yyyymmdd, "%Y%m%d")
        delta = (d2 - d1).days + 1
        return delta if delta >= 1 else None
    except ValueError:
        return None


def _rechallenge_code(val: str | None) -> Optional[str]:
    if not val:
        return None
    low = val.lower()
    if "예" in val or "yes" in low or "recur" in low:
        return "1"
    if "아니" in val or "no" in low:
        return "2"
    if "모름" in val or "unk" in low:
        return "3"
    return None


def build_e2b_r3_xml(case: CaseRecord) -> bytes:
    """Serialize CaseRecord into annotated ICH E2B(R3) HL7 v3 ICSR XML bytes."""
    e2b = case.e2b
    sr = e2b.safety_report
    now_kst = datetime.now(KST).strftime("%Y%m%d%H%M%S+0900")
    creation_date = _clean_e2b_date(sr.c_1_2_creation_date) or datetime.now(KST).strftime("%Y%m%d")
    case_uid = sr.management_no or sr.c_1_1_sender_case_id or case.case_id
    sender_org = sr.sender_organization or "ILDONG"
    receiver_org = sr.receiver_organization or "MFDS"

    # Root Batch Wrapper: MCCI_IN200100UV01
    root = etree.Element(
        f"{{{HL7_NS}}}MCCI_IN200100UV01",
        nsmap=NSMAP,
        attrib={"ITSVersion": "XML_1.0"},
    )
    _el(
        root,
        "id",
        {"root": OID_BATCH_ID, "extension": f"BATCH-{case.case_id}-{uuid4().hex[:6].upper()}"},
        e2b_note="N.1.2: Batch Number",
    )
    _el(root, "creationTime", {"value": now_kst}, e2b_note="N.1.5: Date of Batch Transmission")
    _el(root, "responseModeCode", {"code": "D"})
    _el(root, "interactionId", {"root": "2.16.840.1.113883.1.6", "extension": "MCCI_IN200100UV01"})

    # Nested ICSR Message: PORR_IN049016UV
    msg = _el(root, "PORR_IN049016UV")
    _el(msg, "id", {"root": OID_MESSAGE_ID, "extension": case_uid}, e2b_note="N.2.r.1: Message Identifier")
    _el(msg, "creationTime", {"value": now_kst}, e2b_note="N.2.r.4: Date of Message Creation")
    _el(msg, "interactionId", {"root": "2.16.840.1.113883.1.6", "extension": "PORR_IN049016UV"})
    _el(msg, "processingCode", {"code": "P"})
    _el(msg, "processingModeCode", {"code": "I"})
    _el(msg, "acceptAckCode", {"code": "AL"})

    receiver = _el(msg, "receiver", {"typeCode": "RCV"})
    rcv_dev = _el(receiver, "device", {"classCode": "DEV", "determinerCode": "INSTANCE"})
    _el(
        rcv_dev,
        "id",
        {"root": OID_BATCH_RECEIVER, "extension": receiver_org},
        e2b_note="N.2.r.3: Message Receiver Identifier",
    )

    sender = _el(msg, "sender", {"typeCode": "SND"})
    snd_dev = _el(sender, "device", {"classCode": "DEV", "determinerCode": "INSTANCE"})
    _el(
        snd_dev,
        "id",
        {"root": OID_BATCH_SENDER, "extension": sender_org},
        e2b_note="N.2.r.2: Message Sender Identifier",
    )

    # ControlActProcess -> InvestigationEvent (Core ICSR)
    cap = _el(msg, "controlActProcess", {"classCode": "CACT", "moodCode": "EVN"})
    _el(cap, "code", {"code": "PORR_TE049016UV", "codeSystem": "2.16.840.1.113883.1.18"})
    _el(cap, "effectiveTime", {"value": creation_date}, e2b_note="C.1.2: Date of Creation")

    subj = _el(cap, "subject", {"typeCode": "SUBJ"})
    inv = _el(subj, "investigationEvent", {"classCode": "INVSTG", "moodCode": "EVN"})

    # C.1.1 & C.1.8.1 Case Identifiers
    _el(
        inv,
        "id",
        {"root": OID_SENDER_CASE_ID, "extension": case_uid},
        e2b_note="C.1.1: Sender's (case) Safety Report Unique Identifier",
    )
    _el(
        inv,
        "id",
        {"root": OID_WW_CASE_ID, "extension": sr.c_1_8_1_worldwide_unique_case_id or case_uid},
        e2b_note="C.1.8.1: Worldwide Unique Case Identification",
    )
    _el(inv, "code", {"code": "PAT_ADV_EVNT", "codeSystem": "2.16.840.1.113883.5.4"})

    # H.1 Case Narrative
    narr_parts = [p for p in (case.narratives.h_1_case_narrative_en.strip(), case.narratives.case_narrative_ko.strip()) if p]
    if narr_parts:
        _el(
            inv,
            "text",
            text="\n\n".join(narr_parts),
            e2b_note="H.1: Case Narrative Including Clinical Course, Therapeutic Measures, Outcome and Additional Relevant Information",
        )
    else:
        _el(inv, "text", {"nullFlavor": "NI"}, e2b_note="H.1: Case Narrative (Not Information)")

    _el(inv, "statusCode", {"code": "active"})

    # C.1.4 & C.1.5 Dates
    first_dt = _clean_e2b_date(sr.c_1_4_first_received_date or sr.investigator_awareness_date)
    _el(
        inv,
        "effectiveTime",
        {"value": first_dt} if first_dt else {"nullFlavor": "NI"},
        e2b_note="C.1.4: Date Report Was First Received from Source",
    )

    recent_dt = _clean_e2b_date(sr.c_1_5_most_recent_info_date or sr.sponsor_awareness_date or first_dt)
    _el(
        inv,
        "availabilityTime",
        {"value": recent_dt} if recent_dt else {"nullFlavor": "NI"},
        e2b_note="C.1.5: Date of Most Recent Information for This Report",
    )

    # Adverse Event Assessment Component
    comp = _el(inv, "component", {"typeCode": "COMP"})
    aea = _el(comp, "adverseEventAssessment", {"classCode": "INVSTG", "moodCode": "EVN"})

    # Section D — Patient
    subj1 = _el(aea, "subject1", {"typeCode": "SBJ"})
    primary_role = _el(subj1, "primaryRole", {"classCode": "PAT"})
    pt = e2b.patient
    if pt.d_1_patient_id:
        _el(
            primary_role,
            "id",
            {"root": "2.16.840.1.113883.3.989.2.1.3.7", "extension": pt.d_1_patient_id},
            e2b_note="D.1.1.4: Patient Investigation Number / Subject ID",
        )
    else:
        _el(primary_role, "id", {"nullFlavor": "MSK"}, e2b_note="D.1.1.4: Patient ID (Masked)")

    player1 = _el(primary_role, "player1", {"classCode": "PSN", "determinerCode": "INSTANCE"})
    if pt.d_1_patient_id:
        _el(player1, "name", text=pt.d_1_patient_id, e2b_note="D.1: Patient (name or initials)")
    else:
        _el(player1, "name", {"nullFlavor": "MSK"}, e2b_note="D.1: Patient (name or initials)")

    if pt.d_5_sex in ("1", "2"):
        _el(
            player1,
            "administrativeGenderCode",
            {"code": pt.d_5_sex, "codeSystem": OID_SEX_ISO5218},
            e2b_note="D.5: Sex (1=Male, 2=Female)",
        )
    else:
        _el(player1, "administrativeGenderCode", {"nullFlavor": "UNK"}, e2b_note="D.5: Sex (Unknown)")

    bdate = _clean_e2b_date(pt.d_2_1_birth_date or pt.d_2_1_birth_date_raw)
    _el(
        player1,
        "birthTime",
        {"value": bdate} if bdate else {"nullFlavor": "NI"},
        e2b_note="D.2.1: Date of Birth",
    )

    if pt.d_9_death.d_9_1_date_of_death:
        dd = _clean_e2b_date(pt.d_9_death.d_9_1_date_of_death)
        if dd:
            _el(player1, "deceasedTime", {"value": dd}, e2b_note="D.9.1: Date of Death")

    # D.2.2 Age, D.3 Weight, D.4 Height
    if pt.d_2_2a_age_value is not None:
        s_age = _el(primary_role, "subjectOf2", {"typeCode": "SBJ"})
        obs = _el(s_age, "observation", {"classCode": "OBS", "moodCode": "EVN"})
        _el(obs, "code", {"code": "3", "codeSystem": OID_OBSERVATION_CODE, "displayName": "age"})
        age_str = str(int(pt.d_2_2a_age_value)) if pt.d_2_2a_age_value.is_integer() else str(pt.d_2_2a_age_value)
        _el(
            obs,
            "value",
            {f"{{{XSI_NS}}}type": "PQ", "value": age_str, "unit": pt.d_2_2b_age_unit or "a"},
            e2b_note="D.2.2a/D.2.2b: Age at Time of Onset of Reaction / Event (number & unit)",
        )

    if pt.d_3_body_weight_kg is not None:
        s_wt = _el(primary_role, "subjectOf2", {"typeCode": "SBJ"})
        obs = _el(s_wt, "observation", {"classCode": "OBS", "moodCode": "EVN"})
        _el(obs, "code", {"code": "7", "codeSystem": OID_OBSERVATION_CODE, "displayName": "bodyWeight"})
        _el(
            obs,
            "value",
            {f"{{{XSI_NS}}}type": "PQ", "value": str(pt.d_3_body_weight_kg), "unit": "kg"},
            e2b_note="D.3: Body Weight (kg)",
        )

    if pt.d_4_height_cm is not None:
        s_ht = _el(primary_role, "subjectOf2", {"typeCode": "SBJ"})
        obs = _el(s_ht, "observation", {"classCode": "OBS", "moodCode": "EVN"})
        _el(obs, "code", {"code": "17", "codeSystem": OID_OBSERVATION_CODE, "displayName": "height"})
        _el(
            obs,
            "value",
            {f"{{{XSI_NS}}}type": "PQ", "value": str(pt.d_4_height_cm), "unit": "cm"},
            e2b_note="D.4: Height (cm)",
        )

    # D.7.1.r Medical History Organizer
    if pt.d_7_1_r_medical_history:
        s_mh = _el(primary_role, "subjectOf2", {"typeCode": "SBJ"})
        org_mh = _el(s_mh, "organizer", {"classCode": "CATEGORY", "moodCode": "EVN"})
        _el(org_mh, "code", {"code": "1", "codeSystem": "2.16.840.1.113883.3.989.2.1.1.20", "displayName": "relevantMedicalHistoryAndConcurrentConditions"})
        for mh in pt.d_7_1_r_medical_history:
            c_mh = _el(org_mh, "component", {"typeCode": "COMP"})
            obs = _el(c_mh, "observation", {"classCode": "OBS", "moodCode": "EVN"})
            mh_code = mh.meddra_llt_code or mh.meddra_pt_code
            if mh_code:
                mh_attrib = {"code": mh_code, "codeSystem": OID_MEDDRA}
                if mh.meddra_version:
                    mh_attrib["codeSystemVersion"] = mh.meddra_version
                if mh.meddra_llt_name or mh.meddra_pt_name:
                    mh_attrib["displayName"] = mh.meddra_llt_name or mh.meddra_pt_name or ""
                code_el = _el(obs, "code", mh_attrib)
            else:
                code_el = _el(obs, "code", {"nullFlavor": "NI"})
            mh_text = mh.condition_en or mh.condition_ko or mh.condition_verbatim
            if mh_text:
                _el(code_el, "originalText", text=mh_text)
            _cmt(obs, "D.7.1.r.1a/D.7.1.r.1b: MedDRA Version & Code for Relevant Medical History")

            eff = _el(obs, "effectiveTime", {f"{{{XSI_NS}}}type": "IVL_TS"})
            st_d = _clean_e2b_date(mh.start_date or mh.start_date_raw)
            en_d = _clean_e2b_date(mh.end_date or mh.end_date_raw)
            if st_d:
                _el(eff, "low", {"value": st_d}, e2b_note="D.7.1.r.2: Start Date")
            if en_d:
                _el(eff, "high", {"value": en_d}, e2b_note="D.7.1.r.4: End Date")

            if mh.continuing is not None:
                inb_c = _el(obs, "inboundRelationship", {"typeCode": "REFR"})
                c_obs = _el(inb_c, "observation", {"classCode": "OBS", "moodCode": "EVN"})
                _el(c_obs, "code", {"code": "13", "codeSystem": OID_OBSERVATION_CODE, "displayName": "continuing"})
                _el(
                    c_obs,
                    "value",
                    {f"{{{XSI_NS}}}type": "BL", "value": "true" if mh.continuing else "false"},
                    e2b_note="D.7.1.r.3: Continuing",
                )
            if mh.comment:
                _el(obs, "text", text=mh.comment, e2b_note="D.7.1.r.5: Comments")

    # F.r Laboratory & Diagnostic Tests Organizer
    if e2b.tests_and_procedures:
        s_lab = _el(primary_role, "subjectOf2", {"typeCode": "SBJ"})
        org_lab = _el(s_lab, "organizer", {"classCode": "CATEGORY", "moodCode": "EVN"})
        _el(org_lab, "code", {"code": "3", "codeSystem": "2.16.840.1.113883.3.989.2.1.1.20", "displayName": "testsAndProceduresRelevantToTheInvestigation"})
        for lb in e2b.tests_and_procedures:
            c_lb = _el(org_lab, "component", {"typeCode": "COMP"})
            obs = _el(c_lb, "observation", {"classCode": "OBS", "moodCode": "EVN"})
            lb_code = lb.meddra_llt_code or lb.meddra_pt_code
            if lb_code:
                lb_attrib = {"code": lb_code, "codeSystem": OID_MEDDRA}
                if lb.meddra_version:
                    lb_attrib["codeSystemVersion"] = lb.meddra_version
                if lb.meddra_llt_name or lb.meddra_pt_name:
                    lb_attrib["displayName"] = lb.meddra_llt_name or lb.meddra_pt_name or ""
                code_el = _el(obs, "code", lb_attrib)
            else:
                code_el = _el(obs, "code", {"nullFlavor": "NI"})
            if lb.f_r_2_1_test_name:
                _el(code_el, "originalText", text=lb.f_r_2_1_test_name, e2b_note="F.r.2.1: Test Name (free text)")
            _cmt(obs, "F.r.2.2a/F.r.2.2b: MedDRA Version & Code for Test Name")

            td = _clean_e2b_date(lb.f_r_1_test_date)
            if td:
                _el(obs, "effectiveTime", {"value": td}, e2b_note="F.r.1: Test Date")

            if lb.f_r_3_2_result_value:
                val_attrib = {f"{{{XSI_NS}}}type": "PQ", "value": lb.f_r_3_2_result_value}
                if lb.f_r_3_3_result_unit:
                    val_attrib["unit"] = lb.f_r_3_3_result_unit
                _el(obs, "value", val_attrib, e2b_note="F.r.3.2/F.r.3.3: Test Result (value / unit)")
            elif lb.f_r_3_4_unstructured_result and lb.f_r_3_4_unstructured_result != "-":
                _el(
                    obs,
                    "value",
                    {f"{{{XSI_NS}}}type": "ST"},
                    text=lb.f_r_3_4_unstructured_result,
                    e2b_note="F.r.3.4: Result Unstructured Data (free text)",
                )
            else:
                _el(obs, "value", {"nullFlavor": "NI"}, e2b_note="F.r.3.2: Test Result (Not Information)")

            if lb.f_r_4_normal_low or lb.f_r_5_normal_high:
                rr = _el(obs, "referenceRange", {"typeCode": "REFV"})
                rr_obs = _el(rr, "observationRange", {"classCode": "OBS", "moodCode": "EVN.CRT"})
                rr_val = _el(rr_obs, "value", {f"{{{XSI_NS}}}type": "IVL_PQ"})
                if lb.f_r_4_normal_low:
                    low_a = {"value": lb.f_r_4_normal_low}
                    if lb.f_r_3_3_result_unit:
                        low_a["unit"] = lb.f_r_3_3_result_unit
                    _el(rr_val, "low", low_a, e2b_note="F.r.4: Normal Low Value")
                if lb.f_r_5_normal_high:
                    high_a = {"value": lb.f_r_5_normal_high}
                    if lb.f_r_3_3_result_unit:
                        high_a["unit"] = lb.f_r_3_3_result_unit
                    _el(rr_val, "high", high_a, e2b_note="F.r.5: Normal High Value")
            if lb.f_r_6_comments:
                _el(obs, "text", text=lb.f_r_6_comments, e2b_note="F.r.6: Comments (free text)")

    # E.i Reactions / Adverse Events
    reaction_id_map: dict[str, str] = {}
    for rx in e2b.reactions:
        rx_uuid = str(uuid4())
        reaction_id_map[rx.id] = rx_uuid
        s_rx = _el(primary_role, "subjectOf2", {"typeCode": "SBJ"})
        obs = _el(s_rx, "observation", {"classCode": "OBS", "moodCode": "EVN"})
        _el(obs, "id", {"root": rx_uuid}, e2b_note="E.i: Reaction / Event Identifier")
        _el(obs, "code", {"code": "29", "codeSystem": OID_OBSERVATION_CODE, "displayName": "reaction"})

        eff = _el(obs, "effectiveTime", {f"{{{XSI_NS}}}type": "IVL_TS"})
        start_d = _clean_e2b_date(rx.e_i_4_start_date)
        end_d = _clean_e2b_date(rx.e_i_5_end_date)
        _el(
            eff,
            "low",
            {"value": start_d} if start_d else {"nullFlavor": "NI"},
            e2b_note="E.i.4: Date of Start of Reaction / Event",
        )
        _el(
            eff,
            "high",
            {"value": end_d} if end_d else {"nullFlavor": "NI"},
            e2b_note="E.i.5: Date of End of Reaction / Event",
        )

        med_code = rx.meddra.selected_llt_code or rx.meddra.selected_pt_code
        if med_code:
            val_attrib = {f"{{{XSI_NS}}}type": "CE", "code": med_code, "codeSystem": OID_MEDDRA}
            if rx.meddra.version:
                val_attrib["codeSystemVersion"] = rx.meddra.version
            if rx.meddra.selected_llt_name or rx.meddra.selected_pt_name:
                val_attrib["displayName"] = rx.meddra.selected_llt_name or rx.meddra.selected_pt_name or ""
            val_el = _el(obs, "value", val_attrib)
        else:
            val_el = _el(obs, "value", {f"{{{XSI_NS}}}type": "CE", "nullFlavor": "NI"})

        orig_text = rx.e_i_1_1a_verbatim_term or rx.term_en or rx.meddra.selected_pt_name
        if orig_text:
            _el(
                val_el,
                "originalText",
                {"language": rx.e_i_1_1b_language or "ko"},
                text=orig_text,
                e2b_note="E.i.1.1a: Reaction / Event as Reported by the Primary Source",
            )
        _cmt(obs, "E.i.2.1a/E.i.2.1b: Reaction / Event (MedDRA Version & LLT Code)")

        # E.i.3.2a-f Seriousness Criteria
        ser = rx.e_i_3_2_seriousness
        seriousness_map = [
            ("34", "resultsInDeath", "E.i.3.2a: Results in Death", ser.death),
            ("21", "isLifeThreatening", "E.i.3.2b: Life Threatening", ser.life_threatening),
            ("33", "requiresInpatientHospitalization", "E.i.3.2c: Caused / Prolonged Hospitalisation", ser.hospitalization),
            ("35", "resultsInPersistentOrSignificantDisability", "E.i.3.2d: Disabling / Incapacitating", ser.disability),
            ("12", "congenitalAnomalyBirthDefect", "E.i.3.2e: Congenital Anomaly / Birth Defect", ser.congenital_anomaly),
            ("26", "otherMedicallyImportantCondition", "E.i.3.2f: Other Medically Important Condition", ser.other_medically_important),
        ]
        for s_code, s_name, s_note, s_flag in seriousness_map:
            ob_rel = _el(obs, "outboundRelationship2", {"typeCode": "PERT"})
            s_obs = _el(ob_rel, "observation", {"classCode": "OBS", "moodCode": "EVN"})
            _el(s_obs, "code", {"code": s_code, "codeSystem": OID_OBSERVATION_CODE, "displayName": s_name})
            if s_flag is True:
                _el(s_obs, "value", {f"{{{XSI_NS}}}type": "BL", "value": "true"}, e2b_note=s_note)
            else:
                _el(s_obs, "value", {f"{{{XSI_NS}}}type": "BL", "nullFlavor": "NI"}, e2b_note=s_note)

        # E.i.7 Outcome
        out_rel = _el(obs, "outboundRelationship2", {"typeCode": "PERT"})
        out_obs = _el(out_rel, "observation", {"classCode": "OBS", "moodCode": "EVN"})
        _el(out_obs, "code", {"code": "27", "codeSystem": OID_OBSERVATION_CODE, "displayName": "outcome"})
        if rx.e_i_7_outcome:
            _el(
                out_obs,
                "value",
                {f"{{{XSI_NS}}}type": "CE", "code": rx.e_i_7_outcome, "codeSystem": OID_OUTCOME},
                e2b_note="E.i.7: Outcome of Reaction / Event at the Time of Last Observation",
            )
        else:
            _el(
                out_obs,
                "value",
                {f"{{{XSI_NS}}}type": "CE", "nullFlavor": "UNK"},
                e2b_note="E.i.7: Outcome of Reaction / Event (Unknown)",
            )

    # G.k Drugs (Active Suspect / Concomitant only)
    drug_id_map: dict[str, str] = {}
    if e2b.drugs:
        s_drg = _el(primary_role, "subjectOf2", {"typeCode": "SBJ"})
        org_drg = _el(s_drg, "organizer", {"classCode": "CATEGORY", "moodCode": "EVN"})
        _el(org_drg, "code", {"code": "4", "codeSystem": "2.16.840.1.113883.3.989.2.1.1.20", "displayName": "drugInformation"})

        for drug in e2b.drugs:
            drug_uuid = str(uuid4())
            drug_id_map[drug.id] = drug_uuid
            c_drg = _el(org_drg, "component", {"typeCode": "COMP"})
            sadm = _el(c_drg, "substanceAdministration", {"classCode": "SBADM", "moodCode": "EVN"})
            _el(sadm, "id", {"root": drug_uuid}, e2b_note="G.k.1.2: Drug Identifier")

            consumable = _el(sadm, "consumable", {"typeCode": "CSM"})
            inst = _el(consumable, "instanceOfKind", {"classCode": "INST"})
            kind = _el(inst, "kindOfProduct", {"classCode": "MMAT", "determinerCode": "KIND"})
            _cmt(kind, "G.k.2.1.2b: Pharmaceutical Product Identifier (PhPID)")
            _el(
                kind,
                "name",
                text=drug.g_k_2_2_medicinal_product_name or "Unknown Product",
                e2b_note="G.k.2.2: Medicinal Product Name as Reported by the Primary Source",
            )

            # G.k.2.3.r Active Substances
            for sub in drug.g_k_2_3_r_substances:
                if not sub.substance_name:
                    continue
                ing = _el(kind, "ingredient", {"classCode": "ACTI"})
                if sub.strength_value:
                    qty = _el(ing, "quantity")
                    num_attrib = {"value": sub.strength_value}
                    if sub.strength_unit:
                        num_attrib["unit"] = sub.strength_unit
                    _el(qty, "numerator", num_attrib, e2b_note="G.k.2.3.r.3a/3b: Strength (number / unit)")
                    _el(qty, "denominator", {"value": "1"})
                else:
                    _cmt(ing, "G.k.2.3.r.3b: Strength (unit)")
                ing_sub = _el(ing, "ingredientSubstance", {"classCode": "MMAT", "determinerCode": "KIND"})
                _cmt(ing_sub, "G.k.2.3.r.2b: Substance / Specified Substance TermID")
                _el(ing_sub, "name", text=sub.substance_name.upper())
                _cmt(ing, "G.k.2.3.r.1: Substance / Specified Substance Name")

            # G.k.4.r Dosage (using SXPR_TS with duration width + start/end dates + routeCode + doseQuantity)
            for dos in drug.g_k_4_r_dosage:
                rel_d = _el(sadm, "outboundRelationship2", {"typeCode": "COMP"})
                sub_adm = _el(rel_d, "substanceAdministration", {"classCode": "SBADM", "moodCode": "EVN"})
                if dos.dosage_text:
                    _el(sub_adm, "text", text=dos.dosage_text, e2b_note="G.k.4.r.8: Dosage Text")

                sd_d = _clean_e2b_date(dos.start_date)
                ed_d = _clean_e2b_date(dos.end_date)
                dur_days = _compute_duration_days(sd_d, ed_d)
                if sd_d or ed_d or dur_days:
                    eff = _el(sub_adm, "effectiveTime", {f"{{{XSI_NS}}}type": "SXPR_TS"})
                    if dur_days:
                        c_dur = _el(eff, "comp", {"operator": "A", f"{{{XSI_NS}}}type": "IVL_TS"})
                        _el(c_dur, "width", {"unit": "d", "value": str(dur_days)})
                        _cmt(eff, "G.k.4.r.6a/6b: Duration of Drug Administration (number / unit)")
                    c_dates = _el(eff, "comp", {"operator": "A", f"{{{XSI_NS}}}type": "IVL_TS"})
                    if sd_d:
                        _el(c_dates, "low", {"value": sd_d}, e2b_note="G.k.4.r.4: Date and Time of Start of Drug")
                    if ed_d:
                        _el(c_dates, "high", {"value": ed_d}, e2b_note="G.k.4.r.5: Date and Time of Last Administration")

                if dos.route_e2b_code:
                    rc = _el(sub_adm, "routeCode", {"code": dos.route_e2b_code, "codeSystem": OID_ROUTE_ICH})
                    if dos.route:
                        _el(rc, "originalText", text=dos.route, e2b_note="G.k.4.r.10.1: Route of Administration (free text)")
                    _cmt(sub_adm, "G.k.4.r.10.2b: Route of Administration TermID")
                elif dos.route:
                    rc = _el(sub_adm, "routeCode", {"nullFlavor": "NI"})
                    _el(rc, "originalText", text=dos.route, e2b_note="G.k.4.r.10.1: Route of Administration (free text)")

                if dos.dose_value:
                    dq_attrib = {"value": dos.dose_value}
                    if dos.dose_unit:
                        dq_attrib["unit"] = dos.dose_unit
                    _el(sub_adm, "doseQuantity", dq_attrib, e2b_note="G.k.4.r.1a/1b: Dose (number / unit)")

            # G.k.7.r Cleaned Indications (+ MedDRA G.k.7.r.2a/b)
            for ind in drug.g_k_7_r_indications:
                ind_txt = ind.indication_en or ind.indication_ko or ind.verbatim or ind.meddra_llt_name or ind.meddra_pt_name
                ind_code = ind.meddra_llt_code or ind.meddra_pt_code
                if not ind_txt and not ind_code:
                    continue
                inb = _el(sadm, "inboundRelationship", {"typeCode": "RSON"})
                ind_obs = _el(inb, "observation", {"classCode": "OBS", "moodCode": "EVN"})
                _el(ind_obs, "code", {"code": "19", "codeSystem": OID_OBSERVATION_CODE, "displayName": "indication"})
                if ind_code:
                    ind_attrib = {f"{{{XSI_NS}}}type": "CE", "code": ind_code, "codeSystem": OID_MEDDRA}
                    if ind.meddra_version:
                        ind_attrib["codeSystemVersion"] = ind.meddra_version
                    if ind.meddra_llt_name or ind.meddra_pt_name:
                        ind_attrib["displayName"] = ind.meddra_llt_name or ind.meddra_pt_name or ""
                    val_el = _el(ind_obs, "value", ind_attrib)
                else:
                    val_el = _el(ind_obs, "value", {f"{{{XSI_NS}}}type": "CE", "nullFlavor": "NI"})
                if ind_txt:
                    _el(
                        val_el,
                        "originalText",
                        text=ind_txt,
                        e2b_note="G.k.7.r.1: Indication as Reported by the Primary Source",
                    )
                _cmt(ind_obs, "G.k.7.r.2a/G.k.7.r.2b: MedDRA Version & Code for Indication")

            # G.k.8 Action Taken
            if drug.g_k_8_action_taken:
                inb_act = _el(sadm, "inboundRelationship", {"typeCode": "CAUS"})
                act = _el(inb_act, "act", {"classCode": "ACT", "moodCode": "EVN"})
                _el(
                    act,
                    "code",
                    {"code": drug.g_k_8_action_taken, "codeSystem": OID_ACTION_TAKEN},
                    e2b_note="G.k.8: Action(s) Taken with Drug",
                )

            # G.k.9.i.4 Rechallenge
            re_code = _rechallenge_code(drug.rechallenge_result)
            if re_code and e2b.reactions:
                inb_re = _el(sadm, "outboundRelationship2", {"typeCode": "PERT"})
                re_obs = _el(inb_re, "observation", {"classCode": "OBS", "moodCode": "EVN"})
                _el(re_obs, "code", {"code": "31", "codeSystem": OID_OBSERVATION_CODE, "displayName": "recurrenceOfReaction"})
                _el(
                    re_obs,
                    "value",
                    {f"{{{XSI_NS}}}type": "CE", "code": re_code, "codeSystem": OID_RECHALLENGE},
                    e2b_note="G.k.9.i.4: Did Reaction Recur on Re-administration?",
                )

    # G.k.1 & G.k.9.i.2.r Causality Assessment Matrix
    for drug in e2b.drugs:
        drug_uuid = drug_id_map.get(drug.id)
        if not drug_uuid:
            continue
        comp_c = _el(aea, "component", {"typeCode": "COMP"})
        ca = _el(comp_c, "causalityAssessment", {"classCode": "OBS", "moodCode": "EVN"})
        _el(ca, "code", {"code": "20", "codeSystem": OID_OBSERVATION_CODE, "displayName": "interventionCharacterization"})
        _el(
            ca,
            "value",
            {f"{{{XSI_NS}}}type": "CE", "code": drug.g_k_1_characterization, "codeSystem": OID_DRUG_ROLE},
            e2b_note="G.k.1: Characterisation of Drug Role (1=Suspect, 2=Concomitant, 3=Interacting)",
        )
        s_ca = _el(ca, "subject2", {"typeCode": "SUBJ"})
        pu = _el(s_ca, "productUseReference", {"classCode": "SBADM", "moodCode": "EVN"})
        _el(pu, "id", {"root": drug_uuid})

        if drug.g_k_1_characterization == "1" and e2b.reactions:
            rx0 = e2b.reactions[0]
            rx_uuid = reaction_id_map.get(rx0.id)
            if rx_uuid:
                sponsor_who = case.medical_assessment.section_b_review.who_umc_category or case.medical_assessment.relatedness.who_umc_category
                sponsor_bin = case.medical_assessment.section_b_review.binary_category or case.medical_assessment.relatedness.binary_category
                # (G.k.9.i.2.r.1 평가자, r.2 평가방법, r.3 평가결과) — 사용자가 2단계에서 편집한 매트릭스를 우선 반영
                assessments: list[tuple[str, str, Optional[str]]] = []
                for m in drug.g_k_9_i_drug_reaction_matrix:
                    res = (m.result_of_assessment or m.reporter_causality or rx0.investigator_causality_who_umc or "").strip()
                    if not res:
                        continue
                    assessments.append((
                        (m.source_of_assessment or "").strip() or "연구자(Investigator)",
                        (m.method_of_assessment or "").strip() or "WHO-UMC",
                        res,
                    ))
                if not assessments and rx0.investigator_causality_who_umc:
                    assessments.append(("연구자(Investigator)", "WHO-UMC", rx0.investigator_causality_who_umc))
                assessments += [
                    ("Sponsor", "WHO-UMC", sponsor_who),
                    ("Sponsor", "ClinicalTrialBinary", sponsor_bin),
                ]
                for source_label, method_name, result_val in assessments:
                    if not result_val:
                        continue
                    c_rel = _el(aea, "component", {"typeCode": "COMP"})
                    ca_rel = _el(c_rel, "causalityAssessment", {"classCode": "OBS", "moodCode": "EVN"})
                    _el(ca_rel, "code", {"code": "39", "codeSystem": OID_OBSERVATION_CODE, "displayName": "causality"})
                    _el(
                        ca_rel,
                        "value",
                        {f"{{{XSI_NS}}}type": "ST"},
                        text=result_val,
                        e2b_note="G.k.9.i.2.r.3: Result of Assessment",
                    )
                    _el(
                        ca_rel,
                        "methodCode",
                        {"code": method_name, "codeSystem": "2.16.840.1.113883.3.989.2.1.1.22"},
                        e2b_note="G.k.9.i.2.r.2: Method of Assessment",
                    )
                    auth_c = _el(ca_rel, "author", {"typeCode": "AUT"})
                    ae_c = _el(auth_c, "assignedEntity", {"classCode": "ASSIGNED"})
                    _el(
                        ae_c,
                        "code",
                        {"code": source_label, "codeSystem": "2.16.840.1.113883.3.989.2.1.1.21"},
                        e2b_note="G.k.9.i.2.r.1: Source of Assessment",
                    )
                    s1 = _el(ca_rel, "subject1", {"typeCode": "SUBJ"})
                    ae_ref = _el(s1, "adverseEffectReference", {"classCode": "OBS", "moodCode": "EVN"})
                    _el(ae_ref, "id", {"root": rx_uuid})
                    s2 = _el(ca_rel, "subject2", {"typeCode": "SUBJ"})
                    pu_ref = _el(s2, "productUseReference", {"classCode": "SBADM", "moodCode": "EVN"})
                    _el(pu_ref, "id", {"root": drug_uuid})

    # H.2 Reporter Comments & H.4 Sender Comments
    h2_text = case.narratives.h_2_reporter_comments or (e2b.reactions[0].investigator_opinion if e2b.reactions else None)
    if h2_text:
        s_h2 = _el(aea, "component1", {"typeCode": "COMP"})
        obs_h2 = _el(s_h2, "observationEvent", {"classCode": "OBS", "moodCode": "EVN"})
        _el(obs_h2, "code", {"code": "10", "codeSystem": OID_OBSERVATION_CODE, "displayName": "comment"})
        _el(obs_h2, "value", {f"{{{XSI_NS}}}type": "ED"}, text=h2_text, e2b_note="H.2: Reporter's Comments")

    sender_text = case.narratives.h_4_sender_comments or (
        f"[Causality] {case.medical_assessment.relatedness.rationale} | "
        f"[Expectedness] {case.medical_assessment.expectedness.rationale}"
    )
    if sender_text.strip():
        s_h4 = _el(aea, "component1", {"typeCode": "COMP"})
        obs_h4 = _el(s_h4, "observationEvent", {"classCode": "OBS", "moodCode": "EVN"})
        _el(obs_h4, "code", {"code": "10", "codeSystem": OID_OBSERVATION_CODE, "displayName": "senderComment"})
        _el(obs_h4, "value", {f"{{{XSI_NS}}}type": "ED"}, text=sender_text, e2b_note="H.4: Sender's Comments")

    # C.1.3 Type of Report
    subj_rt = _el(inv, "subjectOf2", {"typeCode": "SUBJ"})
    ic = _el(subj_rt, "investigationCharacteristic", {"classCode": "OBS", "moodCode": "EVN"})
    _el(ic, "code", {"code": "1", "codeSystem": "2.16.840.1.113883.3.989.2.1.1.23", "displayName": "ichReportType"})
    if sr.c_1_3_report_type:
        _el(
            ic,
            "value",
            {f"{{{XSI_NS}}}type": "CE", "code": sr.c_1_3_report_type, "codeSystem": OID_REPORT_TYPE},
            e2b_note="C.1.3: Type of Report (1=Spontaneous, 2=Report from study)",
        )
    else:
        _el(ic, "value", {f"{{{XSI_NS}}}type": "CE", "nullFlavor": "NI"}, e2b_note="C.1.3: Type of Report")

    # C.2.r Primary Source / Reporters
    for rep in e2b.reporters:
        ob_rep = _el(inv, "outboundRelationship", {"typeCode": "SPRT"})
        rel_inv = _el(ob_rep, "relatedInvestigation", {"classCode": "INVSTG", "moodCode": "EVN"})
        _el(rel_inv, "code", {"code": "2", "codeSystem": "2.16.840.1.113883.3.989.2.1.1.22", "displayName": "sourceReport"})
        s_rep = _el(rel_inv, "subjectOf2", {"typeCode": "SUBJ"})
        ce = _el(s_rep, "controlActEvent", {"classCode": "CACT", "moodCode": "EVN"})
        auth = _el(ce, "author", {"typeCode": "AUT"})
        ae_ent = _el(auth, "assignedEntity", {"classCode": "ASSIGNED"})
        if rep.c_2_r_4_qualification:
            _el(
                ae_ent,
                "code",
                {"code": rep.c_2_r_4_qualification, "codeSystem": OID_QUALIFICATION},
                e2b_note="C.2.r.4: Qualification (1=Physician)",
            )
        if rep.c_2_r_3_country_code:
            addr = _el(ae_ent, "addr")
            _el(addr, "country", text=rep.c_2_r_3_country_code.upper(), e2b_note="C.2.r.3: Reporter's Country Code")
        if rep.phone:
            _el(ae_ent, "telecom", {"value": f"tel:{rep.phone}"}, e2b_note="C.2.r.2.7: Reporter's Telephone")
        if rep.email:
            _el(ae_ent, "telecom", {"value": f"mailto:{rep.email}"}, e2b_note="C.2.r.2.7: Reporter's Email")
        person = _el(ae_ent, "assignedPerson", {"classCode": "PSN", "determinerCode": "INSTANCE"})
        if rep.c_2_r_1_2_given_name or rep.c_2_r_1_4_family_name:
            name_el = _el(person, "name")
            if rep.c_2_r_1_2_given_name:
                _el(name_el, "given", text=rep.c_2_r_1_2_given_name, e2b_note="C.2.r.1.2: Reporter's Given Name")
            if rep.c_2_r_1_4_family_name:
                _el(name_el, "family", text=rep.c_2_r_1_4_family_name, e2b_note="C.2.r.1.4: Reporter's Family Name")
        if rep.c_2_r_2_1_organization:
            org = _el(ae_ent, "representedOrganization", {"classCode": "ORG", "determinerCode": "INSTANCE"})
            _el(org, "name", text=rep.c_2_r_2_1_organization, e2b_note="C.2.r.2.1: Reporter's Organisation")

    # C.5 Study Identification
    st = e2b.study
    if st.c_5_2_study_name or st.c_5_3_sponsor_study_number:
        s_st = _el(inv, "subjectOf1", {"typeCode": "SUBJ"})
        rs = _el(s_st, "researchStudy", {"classCode": "CLNTRL", "moodCode": "EVN"})
        if st.c_5_3_sponsor_study_number:
            _el(
                rs,
                "id",
                {"root": "2.16.840.1.113883.3.989.2.1.3.5", "extension": st.c_5_3_sponsor_study_number},
                e2b_note="C.5.3: Sponsor Study Number",
            )
        if st.c_5_4_study_type:
            _el(
                rs,
                "code",
                {"code": st.c_5_4_study_type, "codeSystem": OID_STUDY_TYPE},
                e2b_note="C.5.4: Study Type Where Reaction(s) / Event(s) Were Observed",
            )
        if st.c_5_2_study_name:
            _el(rs, "title", text=st.c_5_2_study_name, e2b_note="C.5.2: Study Name")

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)

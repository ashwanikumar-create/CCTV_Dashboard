import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Response, HTTPException, Depends, Cookie
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import requests
from requests.auth import HTTPDigestAuth
import xmltodict
import time
from concurrent.futures import ThreadPoolExecutor

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
if ENV_FILE.exists():
    for line_number, line in enumerate(ENV_FILE.read_text().splitlines(), start=1):
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        key, separator, value = entry.partition("=")
        if not separator or not key.strip():
            raise RuntimeError(f"Invalid .env entry on line {line_number}")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ[key.strip()] = value


def load_nvrs():
    raw_nvrs = os.getenv("CCTV_NVRS_JSON")
    if not raw_nvrs:
        raise RuntimeError("CCTV_NVRS_JSON is missing from .env")
    try:
        nvrs = json.loads(raw_nvrs)
    except json.JSONDecodeError as exc:
        raise RuntimeError("CCTV_NVRS_JSON must contain valid JSON") from exc
    required_fields = ("name", "ip", "user", "pass")
    if not isinstance(nvrs, list) or not nvrs or any(
        not isinstance(nvr, dict)
        or any(
            not isinstance(nvr.get(field), str) or not nvr[field].strip()
            for field in required_fields
        )
        for nvr in nvrs
    ):
        raise RuntimeError(
            "CCTV_NVRS_JSON must be a non-empty array of NVR objects with name, ip, user, and pass strings"
        )
    return nvrs


app = FastAPI()

FRONTEND_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:3002,http://127.0.0.1:3002",
    ).split(",")
    if origin.strip()
]
SESSION_COOKIE = "cctv_session"
SESSION_LIFETIME = timedelta(hours=12)
sessions = {}

app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["Content-Type"],
)


class LoginRequest(BaseModel):
    username: str
    password: str


def require_authenticated_user(
    session_id: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE),
):
    expires_at = sessions.get(session_id) if session_id else None
    if expires_at is None or expires_at <= datetime.now(timezone.utc):
        if session_id:
            sessions.pop(session_id, None)
        raise HTTPException(status_code=401, detail="Authentication required")


@app.post("/api/login")
def login(credentials: LoginRequest, response: Response):
    expected_username = os.getenv("CCTV_LOGIN_USERNAME")
    expected_password = os.getenv("CCTV_LOGIN_PASSWORD")
    if not expected_username or not expected_password:
        raise HTTPException(status_code=503, detail="Dashboard login is not configured")

    username_matches = hmac.compare_digest(
        credentials.username.encode("utf-8"), expected_username.encode("utf-8")
    )
    password_matches = hmac.compare_digest(
        credentials.password.encode("utf-8"), expected_password.encode("utf-8")
    )
    if not (username_matches and password_matches):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    session_id = secrets.token_urlsafe(32)
    sessions[session_id] = datetime.now(timezone.utc) + SESSION_LIFETIME
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        secure=os.getenv("CCTV_COOKIE_SECURE", "").lower() == "true",
        samesite="strict",
        path="/api",
    )
    return {"authenticated": True}


@app.get("/api/auth/session")
def check_session(_: None = Depends(require_authenticated_user)):
    return {"authenticated": True}


@app.post("/api/logout")
def logout(
    response: Response,
    session_id: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE),
):
    if session_id:
        sessions.pop(session_id, None)
    response.delete_cookie(
        key=SESSION_COOKIE,
        httponly=True,
        secure=os.getenv("CCTV_COOKIE_SECURE", "").lower() == "true",
        samesite="strict",
        path="/api",
    )
    return {"authenticated": False}


NVRS = load_nvrs()
GAP_THRESHOLD_MIN = 5



def fetch_isapi(ip, user, password, endpoint):
    try:
        res = requests.get(
            f"http://{ip}{endpoint}",
            auth=HTTPDigestAuth(user, password),
            timeout=4,
        )
        if res.status_code == 200:
            return xmltodict.parse(res.text)
    except Exception:
        return None
    return None


def ensure_list(data):
    if not data:
        return []
    return data if isinstance(data, list) else [data]


def parse_utc(ts_str):
    return datetime.strptime(ts_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def fmt_local(dt_obj):
    return dt_obj.astimezone().strftime("%d %b, %I:%M %p")


def fmt_time_only(dt_obj):
    return dt_obj.astimezone().strftime("%I:%M %p")


def analyze_playback(ip, user, password, ch_id, hours=24):
    """Checks playback status, detects Motion vs Continuous mode, and finds gaps."""
    now = datetime.now(timezone.utc)
    start_window = now - timedelta(hours=hours)
    track_id = f"{ch_id}01"

    payload = f"""<?xml version="1.0" encoding="utf-8"?>
    <CMSearchDescription>
        <searchID>12345678-1234-1234-1234-123456789012</searchID>
        <trackList>
            <trackID>{track_id}</trackID>
        </trackList>
        <timeSpanList>
            <timeSpan>
                <startTime>{start_window.strftime("%Y-%m-%dT%H:%M:%SZ")}</startTime>
                <endTime>{now.strftime("%Y-%m-%dT%H:%M:%SZ")}</endTime>
            </timeSpan>
        </timeSpanList>
        <maxResults>100</maxResults>
        <searchResultPostion>0</searchResultPostion>
        <metadataList>
            <metadataDescriptor>//recordType.meta.std-cgi.com</metadataDescriptor>
        </metadataList>
    </CMSearchDescription>"""

    try:
        res = requests.post(
            f"http://{ip}/ISAPI/ContentMgmt/search",
            data=payload,
            headers={"Content-Type": "application/xml"},
            auth=HTTPDigestAuth(user, password),
            timeout=5,
        )
        if res.status_code != 200:
            return {
                "recording": False, "alert": True, "record_mode": "continuous",
                "gaps": ["API Error"], "segments": [], "last_motion": "N/A", "clip_count": 0
            }

        parsed = xmltodict.parse(res.text)
        result = parsed.get("CMSearchResult", {})
        items = ensure_list(result.get("matchList", {}).get("searchMatchItem"))

        if not items:
            return {
                "recording": False, "alert": True, "record_mode": "continuous",
                "gaps": [f"No footage in last {hours}h"], "segments": [],
                "last_motion": "None", "clip_count": 0
            }

        raw_segments = []
        has_timing = False
        has_motion = False

        for item in items:
            ts = item.get("timeSpan", {})
            if ts.get("startTime") and ts.get("endTime"):
                raw_segments.append((parse_utc(ts["startTime"]), parse_utc(ts["endTime"])))

            meta_list = ensure_list(item.get("metadataMatches", {}).get("metadataDescriptor"))
            for m in meta_list:
                m_str = str(m).lower()
                if "timing" in m_str:
                    has_timing = True
                if "motion" in m_str or "event" in m_str or "vca" in m_str:
                    has_motion = True

        raw_segments.sort(key=lambda x: x[0])
        record_mode = "motion" if (has_motion and not has_timing) else "continuous"

        formatted_segments = [
            {
                "start": fmt_local(s),
                "end": fmt_local(e),
                "duration_min": max(1, int((e - s).total_seconds() // 60)),
            }
            for s, e in reversed(raw_segments)
        ]

        last_end = raw_segments[-1][1]

        if record_mode == "motion":
            return {
                "recording": True,
                "alert": False,
                "record_mode": "motion",
                "gaps": [],
                "segments": formatted_segments,
                "last_motion": fmt_local(last_end),
                "clip_count": len(raw_segments),
            }

        gaps = []
        threshold = timedelta(minutes=GAP_THRESHOLD_MIN)

        for i in range(len(raw_segments) - 1):
            prev_end = raw_segments[i][1]
            next_start = raw_segments[i + 1][0]
            diff = next_start - prev_end
            if diff >= threshold:
                mins = int(diff.total_seconds() // 60)
                gaps.append(f"{fmt_time_only(prev_end)} - {fmt_time_only(next_start)} ({mins}m)")

        since_last = now - last_end
        is_stopped = since_last >= threshold

        if is_stopped:
            mins = int(since_last.total_seconds() // 60)
            gaps.append(f"STOPPED since {fmt_time_only(last_end)} ({mins}m ago)")

        return {
            "recording": not is_stopped,
            "alert": is_stopped,
            "record_mode": "continuous",
            "gaps": gaps,
            "segments": formatted_segments,
            "last_motion": "N/A",
            "clip_count": len(raw_segments),
        }
    except Exception:
        return {
            "recording": False, "alert": True, "record_mode": "continuous",
            "gaps": ["Check failed"], "segments": [], "last_motion": "N/A", "clip_count": 0
        }


def poll_single_nvr(idx, nvr, hours):
    """Polls one NVR and returns its status + alerts."""
    ip, user, pwd = nvr["ip"], nvr["user"], nvr["pass"]
    nvr_alerts = []

    cam_data = fetch_isapi(ip, user, pwd, "/ISAPI/ContentMgmt/InputProxy/channels/status")
    cam_info = fetch_isapi(ip, user, pwd, "/ISAPI/ContentMgmt/InputProxy/channels")
    hdd_data = fetch_isapi(ip, user, pwd, "/ISAPI/ContentMgmt/Storage/hdd")
    stream_data = fetch_isapi(ip, user, pwd, "/ISAPI/Streaming/channels")

    if not cam_data and not hdd_data:
        nvr_alerts.append(f"NVR OFFLINE: {nvr['name']} ({ip})")
        return {
            "nvr_index": idx, "name": nvr["name"], "ip": ip,
            "online": False, "cameras": [], "hdds": [], "issue_count": 1
        }, nvr_alerts

    name_map = {}
    if cam_info:
        for ch in ensure_list(cam_info.get("InputProxyChannelList", {}).get("InputProxyChannel")):
            cid = str(ch.get("id", ""))
            if cid and ch.get("name"):
                name_map[cid] = str(ch.get("name")).strip()

    audio_map = {}
    if stream_data:
        for s in ensure_list(stream_data.get("StreamingChannelList", {}).get("StreamingChannel")):
            sid = str(s.get("id", ""))
            if sid.endswith("01"):
                ch_num = sid[:-2]
                audio_map[ch_num] = str(s.get("Audio", {}).get("enabled", "false")).lower() == "true"
                if ch_num not in name_map and s.get("channelName"):
                    name_map[ch_num] = str(s.get("channelName")).strip()

    cameras = []
    if cam_data:
        cams = ensure_list(cam_data.get("InputProxyChannelStatusList", {}).get("InputProxyChannelStatus"))
        ch_ids = [str(c.get("id", "")) for c in cams]

        with ThreadPoolExecutor(max_workers=8) as executor:
            pb_results = list(
                executor.map(lambda cid: analyze_playback(ip, user, pwd, cid, hours), ch_ids)
            )
        pb_map = dict(zip(ch_ids, pb_results))

        for c in cams:
            ch_id = str(c.get("id", ""))
            cam_name = name_map.get(ch_id, f"Camera {ch_id}")
            pb = pb_map.get(ch_id, {
                "recording": False, "alert": True, "record_mode": "continuous",
                "gaps": [], "last_motion": "N/A", "clip_count": 0
            })
            is_online = str(c.get("online", "false")).lower() == "true"

            if not is_online:
                nvr_alerts.append(f"{nvr['name']} - CH {ch_id} ({cam_name}): Camera OFFLINE")
            elif pb["alert"]:
                nvr_alerts.append(f"{nvr['name']} - CH {ch_id} ({cam_name}): Playback STOPPED")

            cameras.append({
                "id": ch_id,
                "channel": f"CH {ch_id}",
                "name": cam_name,
                "ip": c.get("sourceInputPortDescriptor", {}).get("ipAddress", "N/A"),
                "online": is_online,
                "recording": pb["recording"],
                "record_mode": pb["record_mode"],
                "gaps": pb["gaps"],
                "last_motion": pb["last_motion"],
                "clip_count": pb["clip_count"],
                "audio": audio_map.get(ch_id, False),
            })

    hdds = []
    if hdd_data:
        for h in ensure_list(hdd_data.get("hddList", {}).get("hdd")):
            cap_gb = round(int(h.get("capacity", 0)) / 1024, 1)
            free_gb = round(int(h.get("freeSpace", 0)) / 1024, 1)
            used_pct = round(((cap_gb - free_gb) / cap_gb) * 100, 1) if cap_gb > 0 else 0
            status = str(h.get("status", "unknown")).upper()
            if status != "OK":
                nvr_alerts.append(f"{nvr['name']} - HDD {h.get('id')} Error: {status}")
            hdds.append({
                "id": h.get("id"),
                "status": status,
                "total_gb": cap_gb,
                "free_gb": free_gb,
                "used_pct": used_pct,
            })

    return {
        "nvr_index": idx,
        "name": nvr["name"],
        "ip": ip,
        "online": True,
        "cameras": cameras,
        "hdds": hdds,
        "issue_count": len(nvr_alerts),
    }, nvr_alerts


@app.get("/api/status")
def get_nvr_status(hours: int = 24, _: None = Depends(require_authenticated_user)):
    """Polls all configured NVRs in parallel."""
    results = []
    all_alerts = []

    with ThreadPoolExecutor(max_workers=max(1, len(NVRS))) as executor:
        futures = [executor.submit(poll_single_nvr, idx, nvr, hours) for idx, nvr in enumerate(NVRS)]
        for f in futures:
            nvr_res, nvr_alerts = f.result()
            results.append(nvr_res)
            all_alerts.extend(nvr_alerts)

    return {"nvrs": results, "alerts": all_alerts, "hours": hours}


@app.get("/api/playback/{nvr_index}/{ch_id}")
def get_channel_playback(
    nvr_index: int,
    ch_id: str,
    hours: int = 24,
    _: None = Depends(require_authenticated_user),
):
    if nvr_index < 0 or nvr_index >= len(NVRS):
        raise HTTPException(status_code=404, detail="NVR not found")
    nvr = NVRS[nvr_index]
    return analyze_playback(nvr["ip"], nvr["user"], nvr["pass"], ch_id, hours)


@app.get("/api/snapshot/{nvr_index}/{ch_id}")
def get_channel_snapshot(
    nvr_index: int, ch_id: str, _: None = Depends(require_authenticated_user)
):
    if nvr_index < 0 or nvr_index >= len(NVRS):
        raise HTTPException(status_code=404, detail="NVR not found")
    nvr = NVRS[nvr_index]
    url = f"http://{nvr['ip']}/ISAPI/Streaming/channels/{ch_id}01/picture"
    try:
        res = requests.get(url, auth=HTTPDigestAuth(nvr["user"], nvr["pass"]), timeout=5)
        if res.status_code == 200:
            return Response(content=res.content, media_type="image/jpeg")
        raise HTTPException(status_code=res.status_code, detail="Snapshot unavailable")
    except Exception:
        raise HTTPException(status_code=502, detail="Failed to fetch snapshot from NVR")


@app.post("/api/ptz/{nvr_index}/{ch_id}")
def control_ptz(
    nvr_index: int,
    ch_id: str,
    pan: int = 0,
    tilt: int = 0,
    zoom: int = 0,
    _: None = Depends(require_authenticated_user),
):
    """Nudges a PTZ camera in the requested direction and stops automatically."""
    if nvr_index < 0 or nvr_index >= len(NVRS):
        raise HTTPException(status_code=404, detail="NVR not found")
    nvr = NVRS[nvr_index]
    auth = HTTPDigestAuth(nvr["user"], nvr["pass"])
    headers = {"Content-Type": "application/xml"}

    def send_ptz(p, t, z):
        xml_body = f"""<?xml version="1.0" encoding="UTF-8"?>
        <PTZData>
            <pan>{p}</pan>
            <tilt>{t}</tilt>
            <zoom>{z}</zoom>
        </PTZData>"""
        for target_id in (ch_id, f"{ch_id}01"):
            url = f"http://{nvr['ip']}/ISAPI/PTZCtrl/channels/{target_id}/continuous"
            res = requests.put(url, data=xml_body, headers=headers, auth=auth, timeout=3)
            if res.status_code == 200:
                return True
        return False

    try:
        moved = send_ptz(pan, tilt, zoom)
        if not moved:
            raise HTTPException(status_code=400, detail="Camera does not support PTZ or rejected command")
        if pan != 0 or tilt != 0 or zoom != 0:
            time.sleep(0.45)
            send_ptz(0, 0, 0)
        return {"status": "ok"}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=502, detail="Failed to send PTZ command to NVR")
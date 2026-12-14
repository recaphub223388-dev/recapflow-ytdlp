import os
import re
import glob
import html
import shutil
import tempfile
import urllib.request
import urllib.parse
from flask import Flask, request, send_file, jsonify, after_this_request
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": "*"}})

COMMON_HEADERS = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def normalize_url(raw_url: str) -> str:
    url = raw_url.strip()
    # Unwrap rednote.com/login?redirectPath=... and convert rednote.com -> xiaohongshu.com for yt-dlp
    try:
        req = urllib.request.Request(url, headers=COMMON_HEADERS)
        with urllib.request.urlopen(req, timeout=12) as resp:
            final_url = resp.geturl()
    except Exception:
        final_url = url

    parsed = urllib.parse.urlparse(final_url)
    if "rednote.com" in parsed.netloc and "login" in parsed.path:
        qs = urllib.parse.parse_qs(parsed.query)
        redir = qs.get("redirectPath", [""])[0]
        if redir:
            final_url = urllib.parse.unquote(redir)

    final_url = re.sub(r"https?://(?:www\.)?rednote\.com", "https://www.xiaohongshu.com", final_url)
    return final_url


def fallback_extract_mp4(url: str):
    """Fallback HTML extractor for Rednote/Xiaohongshu/Douyin pages when yt-dlp hits login/redirect."""
    req = urllib.request.Request(url, headers=COMMON_HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        page = resp.read().decode("utf-8", "ignore")

    for pat in [
        r'<meta[^>]+property=["\']og:video["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+name=["\']og:video["\'][^>]+content=["\']([^"\']+)["\']',
        r'"masterUrl"\s*:\s*"([^"]+)"',
        r'"originVideoKey"\s*:\s*"([^"]+)"',
        r'(https?:\\?/\\?/[^"\'\s<>]+\.mp4[^"\'\s<>]*)',
    ]:
        m = re.search(pat, page)
        if m:
            candidate = html.unescape(m.group(1)).replace("\\u002F", "/").replace("\\/", "/")
            if not candidate.startswith("http") and "originVideoKey" in pat:
                candidate = "https://sns-video-bd.xhscdn.com/" + candidate.lstrip("/")
            if candidate.startswith("http"):
                return candidate
    return None


@app.route("/", methods=["GET"])
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "recapflow-ytdlp"})


@app.route("/download", methods=["GET", "POST", "OPTIONS"])
def download():
    if request.method == "OPTIONS":
        return ("", 204)

    raw_url = (request.args.get("url") or "").strip()
    if not raw_url and request.is_json:
        data = request.get_json(silent=True) or {}
        raw_url = (data.get("url") or "").strip()

    if not raw_url:
        return jsonify({"error": "Missing url parameter"}), 400

    url = normalize_url(raw_url)
    tmp_dir = tempfile.mkdtemp(prefix="rf_dl_")

    @after_this_request
    def cleanup(response):
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return response

    ydl_opts = {
        "outtmpl": os.path.join(tmp_dir, "%(id).60s.%(ext)s"),
        "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "http_headers": COMMON_HEADERS,
        "socket_timeout": 30,
        "retries": 3,
    }

    try:
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                title = (info.get("title") or "video")[:60]
        except Exception as ydl_err:
            direct_mp4 = fallback_extract_mp4(url)
            if not direct_mp4:
                raise ydl_err
            out_path = os.path.join(tmp_dir, "video.mp4")
            req = urllib.request.Request(direct_mp4, headers={**COMMON_HEADERS, "Referer": url})
            with urllib.request.urlopen(req, timeout=60) as r, open(out_path, "wb") as f:
                shutil.copyfileobj(r, f)
            title = "video"

        files = [f for f in glob.glob(os.path.join(tmp_dir, "*")) if os.path.isfile(f)]
        if not files:
            return jsonify({"error": "Video file not produced"}), 500

        target = max(files, key=os.path.getsize)
        safe_name = "".join(c for c in title if c.isalnum() or c in " -_").strip() or "video"
        ext = os.path.splitext(target)[1] or ".mp4"
        return send_file(
            target,
            as_attachment=True,
            download_name=f"{safe_name}{ext}",
            mimetype="video/mp4" if ext == ".mp4" else "application/octet-stream",
        )
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return jsonify({"error": str(exc)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
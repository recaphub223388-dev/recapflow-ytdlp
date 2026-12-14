import os
import glob
import shutil
import tempfile
from flask import Flask, request, send_file, jsonify, after_this_request
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": "*"}})

COMMON_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}


@app.route("/", methods=["GET"])
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "recapflow-ytdlp"})


@app.route("/download", methods=["GET", "POST", "OPTIONS"])
def download():
    if request.method == "OPTIONS":
        return ("", 204)

    url = (request.args.get("url") or "").strip()
    if not url and request.is_json:
        data = request.get_json(silent=True) or {}
        url = (data.get("url") or "").strip()

    if not url:
        return jsonify({"error": "Missing url parameter"}), 400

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
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = (info.get("title") or "video")[:60]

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

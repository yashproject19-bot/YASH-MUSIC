# YASH VIDEO API

Standalone non-music YouTube video downloader for Yash Project. Downloads directly with yt-dlp and FFmpeg; it does not call the earlier third-party MP3/MP4 APIs.

## Live verification result

On 2026-12-28, the deployed Render service accepted a download job for the non-musical speech clip `jNQXAC9IVRw` and failed with `upstream_verification_required`. No media file was produced. The API service and its 12 automated tests run, but live YouTube downloading is **not verified working** on this host.

## Use

`POST /v1/downloads` with JSON `{"url":"https://www.youtube.com/watch?v=VIDEO_ID"}` returns HTTP 202 with a job ID and `status_url`. Poll that URL. Only a `ready` job has a `download_url`; fetching it returns the validated MP4 file. A failed job reports an error code rather than a false download link.

`GET /download?url=ENCODED_YOUTUBE_URL` is a convenience route: it waits up to 20 seconds, then redirects to a completed file or returns the job status for polling. `GET /health` tests the HTTP server and job worker, not YouTube download availability.

Non-music videos only. Live streams and videos over one hour are rejected. Maximum output is 128 MiB, one active download, and eight retained/queued jobs. Files expire after 15 minutes of inactivity and are lost on a free-service restart or sleep. This is a bounded hobby deployment, not an unlimited storage service.

The downloader uses no account cookies, private credentials or third-party proxy. YouTube can reject cloud servers. `upstream_verification_required` or `upstream_failed` means no playable file was produced; a healthy `/health` response is not proof of a successful YouTube download.

## Run

Python 3.11, Node.js 24, FFmpeg and FFprobe are installed by the Dockerfile. Dependencies include the published yt-dlp JavaScript support package.

```sh
pip install -r requirements.txt
python -m unittest discover -s tests -v
python app.py
```

The API listens on `PORT` (default 10000). `DOWNLOAD_DIR` optionally selects temporary storage. `API_SYSTEM_CERTS=1` selects the system certificate trust store for an environment with a configured trusted certificate authority; certificate verification stays enabled.

Automated tests use silent video fixtures and a fake YouTube transfer, then exercise real FFprobe validation and HTTP file/range delivery. A separate deployed speech-video download is required to establish live YouTube availability.

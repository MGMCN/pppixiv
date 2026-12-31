import json
import threading
import time
from typing import Any, Dict, Tuple

from flask import Blueprint, Response, jsonify, render_template, request, stream_with_context

from auth_helper import create_pkce_session, exchange_pkce_code
from .base import BaseRouter


def pack_json_data(items: Any, success: bool, message: str, **extra) -> Dict[str, Any]:
    if success:
        payload: Dict[str, Any] = {"status": 1, "message": f"Get success! {message}", "list": items}
    else:
        payload = {"status": 0, "message": f"Get error... {message}", "list": []}
    payload.update(extra)
    return payload


def _get_param(name: str, default: Any = None) -> Any:
    if request.is_json:
        body = request.get_json(silent=True) or {}
        if name in body:
            return body[name]
    if name in request.form:
        return request.form[name]
    if name in request.args:
        return request.args[name]
    return default


def _get_int_param(name: str, default: int = 0) -> int:
    raw = _get_param(name, default)
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


class pixivServiceRouter(BaseRouter):
    def __init__(self, router_name: str, service_api):
        super().__init__(router_name=router_name)
        self.router = Blueprint(router_name, __name__)
        self.service_api = service_api
        self._pkce_lock = threading.Lock()
        self._pkce_sessions: Dict[str, Tuple[str, float]] = {}
        self.register_routes()

    def _cleanup_pkce(self) -> None:
        now = time.time()
        expired = [k for k, (_, ts) in self._pkce_sessions.items() if now - ts > 600]
        for k in expired:
            self._pkce_sessions.pop(k, None)

    def register_routes(self) -> None:
        api = self.service_api

        @self.router.route("/health", methods=["GET"])
        def health():
            return jsonify({"status": "ok", "authenticated": api.authenticated})

        @self.router.route("/dashboard", methods=["GET"])
        def get_dashboard():
            return render_template("html/index.html")

        @self.router.route("/api/status", methods=["GET"])
        def api_status():
            return jsonify(api.get_status())

        @self.router.route("/api/auth/pkce/start", methods=["POST"])
        def pkce_start():
            session = create_pkce_session()
            with self._pkce_lock:
                self._cleanup_pkce()
                self._pkce_sessions[session["code_challenge"]] = (session["code_verifier"], time.time())
            return jsonify({
                "status": 1,
                "login_url": session["login_url"],
                "session_id": session["code_challenge"],
            })

        @self.router.route("/api/auth/pkce/exchange", methods=["POST"])
        def pkce_exchange():
            code_or_url = _get_param("code", "")
            session_id = _get_param("session_id", "")
            with self._pkce_lock:
                self._cleanup_pkce()
                entry = self._pkce_sessions.pop(session_id, None)
            if not entry:
                return jsonify({"status": 0, "message": "PKCE session expired or invalid. Generate a new login URL."}), 400
            verifier, _ = entry
            try:
                tokens = exchange_pkce_code(code_or_url, verifier, proxies=api.proxies or None)
            except Exception as exc:
                return jsonify({"status": 0, "message": str(exc)}), 400
            ok, msg = api.set_refresh_token(tokens["refresh_token"], persist=True)
            return jsonify({"status": 1 if ok else 0, "message": msg, "auth": api.get_status()}), (200 if ok else 400)

        @self.router.route("/api/auth/token", methods=["POST"])
        def set_token():
            token = _get_param("refresh_token", "")
            persist = str(_get_param("persist", "true")).lower() not in ("false", "0", "no")
            ok, msg = api.set_refresh_token(token, persist=persist)
            return jsonify({"status": 1 if ok else 0, "message": msg, "auth": api.get_status()}), (200 if ok else 400)

        @self.router.route("/getIllustListByUid", methods=["POST"])
        def get_illust_list_by_uid():
            uid = _get_param("uid", "")
            offset = _get_int_param("offset", 0)
            fetch_all = str(_get_param("fetch_all", "true")).lower() not in ("false", "0", "no")
            items, success, message, next_offset = api.get_illust_list_by_uid(uid=uid, offset=offset, fetch_all=fetch_all)
            return jsonify(pack_json_data(items, success, message, next_offset=next_offset))

        @self.router.route("/getTrendingTags", methods=["GET"])
        def get_trending_tags():
            items, success, message = api.get_trending_tags()
            return jsonify(pack_json_data(items, success, message))

        @self.router.route("/getIllustRanking", methods=["POST"])
        def get_illust_ranking():
            mode = _get_param("mode", "day")
            offset = _get_int_param("offset", 0)
            items, success, message, next_offset = api.get_illust_ranking(mode=mode, offset=offset)
            return jsonify(pack_json_data(items, success, message, next_offset=next_offset))

        @self.router.route("/searchIllust", methods=["POST"])
        def search_illust():
            word = _get_param("word", "") or _get_param("keyword", "")
            search_target = _get_param("search_target", "partial_match_for_tags")
            sort = _get_param("sort", "date_desc")
            duration = _get_param("duration", None)
            ai_raw = _get_param("search_ai_type", None)
            search_ai_type = int(ai_raw) if str(ai_raw) in ("0", "1") else None
            offset = _get_int_param("offset", 0)
            items, success, message, next_offset = api.search_illust(
                word=word,
                search_target=search_target,
                sort=sort,
                duration=duration,
                search_ai_type=search_ai_type,
                offset=offset,
            )
            return jsonify(pack_json_data(items, success, message, next_offset=next_offset))

        @self.router.route("/getUserBookmarks", methods=["POST"])
        def get_user_bookmarks():
            uid = _get_param("uid", None)
            restrict = _get_param("restrict", "public")
            tag = _get_param("tag", None)
            max_bookmark_id = _get_param("max_bookmark_id", None)
            items, success, message, next_max_id = api.get_user_bookmarks(
                uid=uid,
                restrict=restrict,
                tag=tag,
                max_bookmark_id=max_bookmark_id,
            )
            return jsonify(pack_json_data(items, success, message, next_max_bookmark_id=next_max_id))

        @self.router.route("/getUserFollowing", methods=["POST"])
        def get_user_following():
            restrict = _get_param("restrict", "public")
            offset = _get_int_param("offset", 0)
            items, success, message, next_offset = api.get_user_following(restrict=restrict, offset=offset)
            return jsonify(pack_json_data(items, success, message, next_offset=next_offset))

        @self.router.route("/getIllustDownloadUrl", methods=["POST"])
        def get_illust_download_url():
            illust_id = _get_param("illust_id", "")
            items, success, message = api.get_illust_download_url(illust_id=illust_id)
            return jsonify(pack_json_data(items, success, message))

        @self.router.route("/download", methods=["POST"])
        def download_illust():
            iid = _get_param("id", "")
            url = _get_param("download_url", "")
            title = _get_param("title", "")
            success, msg = api.download_illust(iid=iid, url=url, file_name=title)
            return jsonify(pack_json_data([], success, msg))

        @self.router.route("/api/proxyImage", methods=["GET"])
        def proxy_image():
            url = request.args.get("url", "")
            try:
                data, content_type = api.fetch_pximg(url)
            except ValueError as exc:
                return jsonify({"status": 0, "message": str(exc)}), 400
            except Exception as exc:
                return jsonify({"status": 0, "message": str(exc)}), 502
            return Response(
                data,
                status=200,
                mimetype=content_type.split(";")[0].strip(),
                headers={
                    "Cache-Control": "public, max-age=86400",
                    "X-Content-Type-Options": "nosniff",
                },
            )

        @self.router.route("/api/downloadBatch", methods=["POST"])
        def download_batch():
            body = request.get_json(silent=True) or {}
            items = body.get("items") or []
            force = bool(body.get("force", False))
            if not isinstance(items, list) or not items:
                return jsonify({"status": 0, "message": "Provide a non-empty 'items' list."}), 400
            try:
                task = api.downloader.enqueue_batch(items, force=force)
            except Exception as exc:
                return jsonify({"status": 0, "message": str(exc)}), 400
            return jsonify({"status": 1, "task": task}), 202

        @self.router.route("/api/tasks", methods=["GET"])
        def list_tasks():
            return jsonify({"status": 1, "tasks": api.downloader.list_tasks()})

        @self.router.route("/api/tasks/<task_id>", methods=["GET"])
        def get_task(task_id: str):
            task = api.downloader.get_task(task_id)
            if not task:
                return jsonify({"status": 0, "message": "Task not found."}), 404
            return jsonify({"status": 1, "task": task})

        @self.router.route("/api/tasks/<task_id>/cancel", methods=["POST"])
        def cancel_task(task_id: str):
            ok = api.downloader.cancel_task(task_id)
            if not ok:
                return jsonify({"status": 0, "message": "Task not found."}), 404
            return jsonify({"status": 1, "message": "Cancellation requested."})

        @self.router.route("/api/tasks/<task_id>/stream", methods=["GET"])
        def stream_task(task_id: str):
            if not api.downloader.get_task(task_id):
                return jsonify({"status": 0, "message": "Task not found."}), 404

            def event_gen():
                for event_name, payload in api.downloader.subscribe(task_id):
                    yield f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

            return Response(
                stream_with_context(event_gen()),
                mimetype="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

        @self.router.route("/api/history", methods=["GET"])
        def get_history():
            query = request.args.get("q", "")
            author_raw = request.args.get("author_id", "")
            author_id = int(author_raw) if author_raw.isdigit() else None
            limit = _get_int_param("limit", 60)
            offset = _get_int_param("offset", 0)
            res = api.storage.list_history(query=query, author_id=author_id, limit=limit, offset=offset)
            return jsonify({"status": 1, **res, "stats": api.storage.get_stats()})

        @self.router.route("/api/history/<int:illust_id>", methods=["DELETE"])
        def delete_history(illust_id: int):
            delete_files = str(request.args.get("delete_files", "false")).lower() in ("true", "1", "yes")
            ok = api.delete_history_entry(illust_id, delete_files=delete_files)
            if not ok:
                return jsonify({"status": 0, "message": "Record not found."}), 404
            return jsonify({"status": 1, "message": "Deleted.", "stats": api.storage.get_stats()})

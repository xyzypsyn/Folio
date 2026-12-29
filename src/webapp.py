import difflib
import hmac
import json
import queue
import secrets
import tempfile
import threading
import webbrowser
from dataclasses import replace
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from jinja2 import select_autoescape
from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    stream_with_context,
    url_for,
)
from werkzeug.exceptions import HTTPException
from werkzeug.serving import make_server

from .authoring import (
    RevisionConflict,
    audit_media,
    create_post,
    delete_post,
    get_post_editor_record,
    get_post_history,
    get_post_record,
    restore_post_revision,
    set_post_status,
    update_post,
)
from .builder import build
from .config import load_config, output_directory
from .deployment import deploy_pages, deploy_pages_stream, list_pages_projects
from .d1_setup import create_and_initialize_d1, wrangler_status
from .frontmatter import SourceError
from .contacts import contact_database, export_contact, list_contact, mark_contact_handled
from .guestbook import guestbook_database, list_guestbook, export_guestbook, update_guestbook_entry
from .image_import import SUPPORTED_UPLOAD_EXTENSIONS, normalize_image
from .limits import MAX_DEPLOYED_FILE_BYTES
from .parser import (
    DOCUMENT_EXTENSIONS,
    HTML_DOCUMENT_EXTENSIONS,
    MEDIA_FILENAME_PATTERN,
    RENDERED_DOCUMENT_EXTENSIONS,
    parse_post,
    render_markdown,
    sanitize_document_html,
)
from .project_lock import project_mutation_lock
from .site_settings import create_and_configure_pages_project, project_settings, save_project_settings, save_site_dark_mode
from .site_branding import LOGO_SOURCE, save_logo
from .site_clear import clear_site
from .site_links import SOCIAL_PLATFORMS
from .submissions import list_submissions, stream_submissions, submission_database, export_submissions, mark_submission_handled
from .workspaces import APPLICATION_ROOT
from .youtube import extract_youtube_video_id


DESKTOP_POST_PAGE_SIZE = 30
DESKTOP_STREAM_PAGE_SIZE = 8


class BuiltSitePreviewServer:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._directory: Path | None = None
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def open(self, directory: Path) -> str:
        with self._lock:
            self._directory = directory.resolve()
            if (
                self._server is None
                or self._thread is None
                or not self._thread.is_alive()
            ):
                self._start()
            port = self._server.server_address[1]
        return f"http://127.0.0.1:{port}/index.html"

    def stop(self) -> None:
        with self._lock:
            server = self._server
            self._server = None
            self._thread = None
            self._directory = None
        if server is not None:
            server.shutdown()
            server.server_close()


    def _start(self) -> None:
        preview = self

        class PreviewHandler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                directory = preview._directory
                if directory is None:
                    raise RuntimeError("Built-site preview directory is not configured")
                super().__init__(*args, directory=str(directory), **kwargs)

            def end_headers(self) -> None:
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; frame-src 'self' "
                    "https://www.youtube-nocookie.com; script-src 'self' "
                    "https://www.youtube.com; object-src 'none'; "
                    "base-uri 'self'; frame-ancestors 'self'",
                )
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "SAMEORIGIN")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cache-Control", "no-cache")
                super().end_headers()

            def log_request(self, code="-", size="-") -> None:
                return

        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            PreviewHandler,
        )
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        try:
            thread.start()
        except RuntimeError:
            server.server_close()
            raise
        self._server = server
        self._thread = thread


def build_published_site(project_root: Path) -> tuple[int, int, Path]:
    """Build a published site and return counts plus its output directory."""
    published, drafts = build(project_root)
    output_dir = output_directory(project_root, load_config(project_root))
    return published, drafts, output_dir


def create_app(project_root: Path) -> Flask:
    project_root = project_root.resolve()
    app = Flask(
        __name__,
        template_folder=str(APPLICATION_ROOT / "templates"),
        static_folder=str(APPLICATION_ROOT / "authoring_static"),
        static_url_path="/authoring-static",
    )
    app.jinja_env.autoescape = select_autoescape(("html", "htm", "xml", "xhtml", "svg", "jinja"))
    app.secret_key = secrets.token_bytes(32)
    app.config.update(
        TRUSTED_HOSTS=["127.0.0.1", "localhost"],
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    built_site_preview = BuiltSitePreviewServer()
    app.extensions["author_built_site_preview"] = built_site_preview

    @app.context_processor
    def image_import_capabilities() -> dict[str, bool]:
        return {"dng_upload_supported": ".dng" in SUPPORTED_UPLOAD_EXTENSIONS}

    preview_dir = project_root / ".author-preview"
    project_config = load_config(project_root)
    posts_dir = project_root / project_config.get("paths", {}).get(
        "posts", "content/posts"
    )
    media_dir = project_root / project_config.get("paths", {}).get(
        "media", "content/media/vv"
    )

    def desktop_post_page(
        offset: int = 0,
        query: str = "",
        limit: int = DESKTOP_POST_PAGE_SIZE,
    ) -> tuple[list[dict[str, str]], int]:
        matching: list[dict[str, str]] = []
        needle = query.strip().casefold()
        for source in posts_dir.glob("*.txt"):
            try:
                post = parse_post(source)
            except (SourceError, OSError, UnicodeError):
                continue
            title = post.title or f"Untitled — {post.slug}"
            if needle and needle not in f"{title} {post.slug} {post.summary}".casefold():
                continue
            matching.append({
                "slug": post.slug,
                "title": title,
                "status": post.status,
                "timestamp": post.timestamp.isoformat(),
                "display_timestamp": post.timestamp.strftime("%b %d, %Y %H:%M UTC"),
                "summary": post.summary,
            })
        matching.sort(key=lambda item: (item["timestamp"], item["slug"]), reverse=True)
        total = len(matching)
        return matching[offset:offset + limit], total

    @app.context_processor
    def desktop_workspace_context():
        """Expose the same project index to desktop navigation on each route."""
        desktop_mode = request.args.get("desktop") == "1"
        desktop_posts = []
        desktop_posts_next = None
        if desktop_mode:
            desktop_posts, total = desktop_post_page()
            selected_slug = (request.view_args or {}).get("slug")
            if selected_slug:
                try:
                    selected = get_post_record(project_root, selected_slug)
                    selected_header = {
                        "slug": selected_slug,
                        "title": selected["title"] or f"Untitled — {selected_slug}",
                        "status": selected["status"],
                        "timestamp": selected["timestamp"],
                        "display_timestamp": datetime.fromisoformat(
                            selected["timestamp"].replace("Z", "+00:00")
                        ).strftime("%b %d, %Y %H:%M UTC"),
                    }
                    desktop_posts = [
                        post for post in desktop_posts if post["slug"] != selected_slug
                    ]
                    desktop_posts.insert(0, selected_header)
                except (SourceError, OSError, UnicodeError):
                    pass
            if total > DESKTOP_POST_PAGE_SIZE:
                desktop_posts_next = DESKTOP_POST_PAGE_SIZE
        return {
            "desktop_mode": desktop_mode,
            "desktop_posts": desktop_posts,
            "desktop_posts_next": desktop_posts_next,
            "desktop_project_name": project_root.name or str(project_root),
        }

    @app.get("/api/desktop/posts")
    def desktop_posts_api():
        try:
            offset = int(request.args.get("offset", "0"))
            if offset < 0 or offset > 1_000_000:
                raise ValueError
        except ValueError:
            abort(400)
        try:
            limit = int(request.args.get("limit", str(DESKTOP_POST_PAGE_SIZE)))
            if limit < 1 or limit > DESKTOP_POST_PAGE_SIZE:
                raise ValueError
        except ValueError:
            abort(400)
        posts, total = desktop_post_page(offset, request.args.get("q", ""), limit)
        next_offset = offset + len(posts) if offset + len(posts) < total else None
        return jsonify(posts=posts, total=total, next_offset=next_offset)

    @app.get("/api/desktop/posts/<slug>")
    def desktop_post_metadata_api(slug: str):
        try:
            post = get_post_record(project_root, slug)
        except (SourceError, OSError, UnicodeError) as exc:
            return jsonify(error=str(exc)), 404
        return jsonify(post={
            "slug": slug,
            "title": post["title"] or f"Untitled — {slug}",
            "status": post["status"],
            "timestamp": post["timestamp"],
            "display_timestamp": datetime.fromisoformat(
                post["timestamp"].replace("Z", "+00:00")
            ).strftime("%b %d, %Y %H:%M UTC"),
            "summary": post.get("summary", ""),
        })

    def author_deployment_context() -> dict[str, object]:
        settings = project_settings(project_root)
        configured = (
            settings["pages_enabled"]
            and bool(settings["project_name"])
            and bool(settings["branch"])
        )
        return {
            "site_title": settings["site_title"],
            "pages_deploy_configured": configured,
            "pages_project_name": settings["project_name"],
            "pages_branch": settings["branch"],
            "blog_dark_mode": settings["dark_mode"],
            "suggest_filename_labels": settings["suggest_filename_labels"],
            "use_image_filename_as_alt": settings["use_image_filename_as_alt"],
        }

    def author_output_summary() -> dict[str, object]:
        config = load_config(project_root)
        output_dir = output_directory(project_root, config)
        try:
            output_display = output_dir.relative_to(project_root).as_posix()
        except ValueError:
            output_display = str(output_dir)

        index_path = output_dir / "index.html"
        index_exists = index_path.is_file()
        output_stale = not index_exists
        if index_exists:
            source_paths = [
                project_root / "config.toml",
                posts_dir,
                media_dir,
                project_root / config.get("paths", {}).get(
                    "media_manifest", "content/media/manifest.json"
                ),
                project_root / config.get("paths", {}).get("templates", "templates"),
                project_root / config.get("paths", {}).get("static", "static"),
            ]
            try:
                output_mtime = output_dir.stat().st_mtime_ns
            except OSError:
                output_stale = True
            else:
                output_stale = False
                for source in source_paths:
                    candidates = [source]
                    if source.is_dir():
                        candidates.extend(
                            path for path in source.rglob("*") if path.is_file()
                        )
                    for candidate in candidates:
                        try:
                            if (
                                candidate.exists()
                                and candidate.stat().st_mtime_ns > output_mtime
                            ):
                                output_stale = True
                                break
                        except OSError:
                            output_stale = True
                            break
                    if output_stale:
                        break
        output_file_count = (
            sum(1 for path in output_dir.rglob("*") if path.is_file())
            if output_dir.is_dir()
            else 0
        )

        published_count = 0
        draft_count = 0
        if posts_dir.is_dir():
            for source in sorted(posts_dir.glob("*.txt")):
                try:
                    post = parse_post(source)
                except (SourceError, OSError, UnicodeError):
                    continue
                if post.status == "published":
                    published_count += 1
                else:
                    draft_count += 1

        return {
            "output_dir": str(output_dir),
            "output_dir_display": output_display,
            "index_exists": index_exists,
            "output_stale": output_stale,
            "output_file_count": output_file_count,
            "published_count": published_count,
            "draft_count": draft_count,
        }

    def require_local_csrf() -> None:
        origin = request.headers.get("Origin")
        if origin:
            origin_url = urlsplit(origin)
            if (
                origin_url.netloc != request.host
                or origin_url.scheme != request.scheme
            ):
                abort(403)
            return

        expected_token = session.get("csrf_token", "")
        supplied_token = request.form.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
            abort(403)

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify(error=str(error.name)), error.code
        return error

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' blob:; "
            "frame-src 'self' https://www.youtube-nocookie.com; "
            "script-src 'self' https://www.youtube.com; object-src 'none'; "
            "base-uri 'self'; frame-ancestors 'self'",
        )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.get("/")
    def authoring_page():
        if request.args.get("desktop") == "1":
            return redirect(url_for("posts_page", desktop="1"))
        token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
        try:
            deployment = author_deployment_context()
            summary = author_output_summary()
        except SourceError as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        return render_template(
            "author.html.jinja",
            csrf_token=token,
            project_root=project_root,
            editing=False,
            edit_slug="",
            initial_post=None,
            **deployment,
            **summary,
        )

    @app.get("/edit/<slug>")
    def edit_post_page(slug: str):
        if request.args.get("desktop") == "1":
            return redirect(url_for("posts_page", desktop="1", focus=slug))
        token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
        try:
            initial_post = get_post_editor_record(project_root, slug)
            deployment = author_deployment_context()
            summary = author_output_summary()
        except SourceError as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        return render_template(
            "author.html.jinja",
            csrf_token=token,
            project_root=project_root,
            editing=True,
            edit_slug=slug,
            initial_post=initial_post,
            **deployment,
            **summary,
        )

    @app.get("/desktop/editor/new")
    def desktop_new_post_editor():
        token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
        try:
            deployment = author_deployment_context()
            summary = author_output_summary()
        except SourceError as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        return render_template(
            "author.html.jinja",
            csrf_token=token,
            project_root=project_root,
            editing=False,
            edit_slug="",
            initial_post=None,
            stream_item=True,
            **deployment,
            **summary,
        )

    @app.get("/desktop/editor/<slug>")
    def desktop_existing_post_editor(slug: str):
        token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
        try:
            initial_post = get_post_editor_record(project_root, slug)
            deployment = author_deployment_context()
            summary = author_output_summary()
        except SourceError as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        return render_template(
            "author.html.jinja",
            csrf_token=token,
            project_root=project_root,
            editing=True,
            edit_slug=slug,
            initial_post=initial_post,
            stream_item=True,
            **deployment,
            **summary,
        )

    @app.get("/preview-build")
    def preview_build_page():
        if request.args.get("desktop") != "1":
            return redirect(url_for("authoring_page"))
        token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
        try:
            deployment = author_deployment_context()
            summary = author_output_summary()
        except SourceError as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        return render_template(
            "preview_build.html.jinja",
            csrf_token=token,
            project_root=project_root,
            **deployment,
            **summary,
        )

    @app.get("/settings")
    def settings_page():
        token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
        desktop_mode = request.args.get("desktop") == "1"
        try:
            settings = project_settings(project_root)
        except SourceError as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        return render_template(
            "settings.html.jinja",
            csrf_token=token,
            project_root=project_root,
            settings=settings,
            social_platforms=SOCIAL_PLATFORMS,
            desktop_mode=desktop_mode,
        )

    @app.get("/submissions")
    def submissions_page():
        try:
            page = int(request.args.get("page", "1"))
            if page < 1 or page > 10000:
                raise ValueError
        except ValueError:
            abort(400)
        try:
            database_name = submission_database(project_root)
            desktop_mode = request.args.get("desktop") == "1"
            if desktop_mode:
                records, has_next = [], False
            else:
                records, has_next = list_submissions(project_root, page)
            error = None
        except SourceError as exc:
            database_name = ""
            records, has_next, error = [], False, str(exc)
        return render_template(
            "submissions.html.jinja",
            project_root=project_root,
            database_name=database_name,
            records=records,
            page=page,
            has_next=has_next,
            error=error,
            csrf_token=session.setdefault("csrf_token", secrets.token_urlsafe(32)),
        )

    @app.post("/submissions/export")
    def submissions_export():
        require_local_csrf()
        try:
            records = export_submissions(project_root)
        except SourceError as exc:
            return jsonify(error=str(exc)), 400
        response = Response(json.dumps(records, ensure_ascii=False, indent=2) + "\n",
                            mimetype="application/json")
        response.headers["Content-Disposition"] = "attachment; filename=folio-submissions-export.json"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/submissions/handled")
    def submissions_handled():
        require_local_csrf()
        if request.form.get("confirm") != "yes":
            abort(400)
        try:
            mark_submission_handled(project_root, request.form.get("id", ""))
        except SourceError as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 400
        return redirect("/submissions" + ("?desktop=1" if request.form.get("desktop") == "1" else ""))

    @app.get("/guestbook-inbox")
    def guestbook_inbox():
        try:
            page = int(request.args.get("page", "1"))
            if page < 1 or page > 10000:
                raise ValueError
        except ValueError:
            abort(400)
        desktop_mode = request.args.get("desktop") == "1"
        token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
        try:
            database_name = guestbook_database(project_root)
            if desktop_mode:
                entries, has_next = [], False
            else:
                entries, has_next = list_guestbook(project_root, page)
            error = None
        except SourceError as exc:
            database_name = ""
            entries, has_next, error = [], False, str(exc)
        return render_template(
            "guestbook_inbox.html.jinja", project_root=project_root,
            database_name=database_name, entries=entries, has_next=has_next,
            page=page, error=error, csrf_token=token, desktop_mode=desktop_mode,
        )

    @app.get("/contact-inbox")
    def contact_inbox():
        try:
            page = int(request.args.get("page", "1"))
            if page < 1 or page > 10000:
                raise ValueError
        except ValueError:
            abort(400)
        desktop_mode = request.args.get("desktop") == "1"
        token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
        try:
            database_name = contact_database(project_root)
            if desktop_mode:
                entries, has_next = [], False
            else:
                entries, has_next = list_contact(project_root, page)
            error = None
        except SourceError as exc:
            database_name = ""
            entries, has_next, error = [], False, str(exc)
        return render_template(
            "contact_inbox.html.jinja", project_root=project_root,
            database_name=database_name, entries=entries, has_next=has_next,
            page=page, error=error, csrf_token=token, desktop_mode=desktop_mode,
        )

    @app.get("/api/contact-inbox")
    def contact_inbox_records():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        try:
            page = int(request.args.get("page", "1"))
            if page < 1 or page > 10000:
                raise ValueError
        except ValueError:
            abort(400)
        try:
            entries, has_next = list_contact(project_root, page)
        except SourceError as exc:
            return jsonify(error=str(exc)), 503
        response = jsonify(entries=entries, has_next=has_next)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/contact-inbox/handled")
    def contact_inbox_handled():
        require_local_csrf()
        if request.form.get("confirm") != "yes":
            abort(400)
        try:
            mark_contact_handled(project_root, request.form.get("id", ""))
        except SourceError as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 400
        return redirect("/contact-inbox" + ("?desktop=1" if request.form.get("desktop") == "1" else ""))

    @app.post("/contact-inbox/export")
    def contact_inbox_export():
        require_local_csrf()
        try:
            records = export_contact(project_root)
        except SourceError as exc:
            return jsonify(error=str(exc)), 400
        response = Response(json.dumps(records, ensure_ascii=False, indent=2) + "\n",
                            mimetype="application/json")
        response.headers["Content-Disposition"] = "attachment; filename=folio-contact-export.json"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/guestbook-inbox")
    def guestbook_inbox_records():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        try:
            page = int(request.args.get("page", "1"))
            if page < 1 or page > 10000:
                raise ValueError
        except ValueError:
            abort(400)
        try:
            entries, has_next = list_guestbook(project_root, page)
        except SourceError as exc:
            return jsonify(error=str(exc)), 503
        response = jsonify(entries=entries, has_next=has_next)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/guestbook-inbox/action")
    def guestbook_inbox_action():
        require_local_csrf()
        action = request.form.get("action", "")
        if action == "handled" and request.form.get("confirm") != "yes":
            abort(400)
        try:
            update_guestbook_entry(project_root, request.form.get("id", ""), action)
        except SourceError as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 400
        return redirect("/guestbook-inbox" + ("?desktop=1" if request.form.get("desktop") == "1" else ""))

    @app.post("/guestbook-inbox/export")
    def guestbook_inbox_export():
        require_local_csrf()
        try:
            records = export_guestbook(project_root)
        except SourceError as exc:
            return jsonify(error=str(exc)), 400
        response = Response(json.dumps(records, ensure_ascii=False, indent=2) + "\n",
                            mimetype="application/json")
        response.headers["Content-Disposition"] = "attachment; filename=folio-guestbook-export.json"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/submissions/stream")
    def submissions_stream():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        try:
            page = int(request.args.get("page", "1"))
            if page < 1 or page > 10000:
                raise ValueError
        except ValueError:
            abort(400)

        def events():
            try:
                for event_name, data in stream_submissions(project_root, page):
                    yield f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
            except SourceError as exc:
                yield f"event: error\ndata: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"

        response = Response(stream_with_context(events()), mimetype="text/event-stream")
        response.headers["Cache-Control"] = "no-cache"
        response.headers["X-Accel-Buffering"] = "no"
        return response

    @app.post("/api/settings/pages-projects")
    def refresh_pages_projects():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        expected_token = session.get("csrf_token", "")
        supplied_token = request.form.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
            abort(403)
        try:
            projects = list_pages_projects(project_root)
        except SourceError as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(projects=projects)

    @app.post("/api/settings/pages-projects/create")
    def create_cloudflare_pages_project():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        expected_token = session.get("csrf_token", "")
        supplied_token = request.form.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
            abort(403)
        if request.form.get("confirm") != "yes":
            return jsonify(error="Confirm project creation before continuing"), 400
        try:
            created = create_and_configure_pages_project(
                project_root,
                request.form.get("project_name", ""),
                request.form.get("branch", "main"),
            )
        except (SourceError, OSError, ValueError) as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(project=created, settings=project_settings(project_root))

    @app.post("/api/settings/wrangler-status")
    def settings_wrangler_status():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        expected_token = session.get("csrf_token", "")
        supplied_token = request.form.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
            abort(403)
        try:
            return jsonify(wrangler_status(project_root))
        except (SourceError, OSError, ValueError) as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/settings/d1/create")
    def settings_create_d1():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        expected_token = session.get("csrf_token", "")
        supplied_token = request.form.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
            abort(403)
        if request.form.get("confirm") != "yes":
            return jsonify(error="Confirm D1 creation before continuing."), 400
        try:
            result = create_and_initialize_d1(
                project_root,
                request.form.get("feature", ""),
                request.form.get("database_name", ""),
            )
        except (SourceError, OSError, ValueError) as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(setup=True, **result)

    @app.put("/api/settings")
    def save_settings():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        expected_token = session.get("csrf_token", "")
        supplied_token = request.form.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
            abort(403)
        try:
            if "dark_mode_submitted" in request.form or "dark_mode" in request.form:
                dark_mode: bool | None = request.form.get("dark_mode") in {"on", "true", "1"}
            else:
                dark_mode = None
            if "monospace_font_submitted" in request.form or "monospace_font" in request.form:
                monospace_font: bool | None = request.form.get("monospace_font") in {"on", "true", "1"}
            else:
                monospace_font = None
            if "show_submit_link_submitted" in request.form or "show_submit_link" in request.form:
                show_submit_link: bool | None = request.form.get("show_submit_link") in {"on", "true", "1"}
            else:
                show_submit_link = None
            if "show_guestbook_link_submitted" in request.form or "show_guestbook_link" in request.form:
                show_guestbook_link: bool | None = request.form.get("show_guestbook_link") in {"on", "true", "1"}
            else:
                show_guestbook_link = None
            if "show_contact_link_submitted" in request.form or "show_contact_link" in request.form:
                show_contact_link: bool | None = request.form.get("show_contact_link") in {"on", "true", "1"}
            else:
                show_contact_link = None
            if "rss_enabled_submitted" in request.form or "rss_enabled" in request.form:
                rss_enabled: bool | None = request.form.get("rss_enabled") in {"on", "true", "1"}
            else:
                rss_enabled = None
            if "suggest_filename_labels_submitted" in request.form or "suggest_filename_labels" in request.form:
                suggest_filename_labels: bool | None = request.form.get("suggest_filename_labels") in {"on", "true", "1"}
            else:
                suggest_filename_labels = None
            if "use_image_filename_as_alt_submitted" in request.form or "use_image_filename_as_alt" in request.form:
                use_image_filename_as_alt: bool | None = request.form.get("use_image_filename_as_alt") in {"on", "true", "1"}
            else:
                use_image_filename_as_alt = None
            settings = save_project_settings(
                project_root,
                output=request.form.get("output", ""),
                pages_enabled=request.form.get("pages_enabled") == "on",
                project_name=request.form.get("project_name", ""),
                branch=request.form.get("branch", ""),
                site_title=request.form.get("site_title"),
                email=request.form.get("email"),
                phone=request.form.get("phone"),
                social_links={key: request.form.get(f"social_{key}", "") for key, _label in SOCIAL_PLATFORMS}
                if "social_links_submitted" in request.form else None,
                dark_mode=dark_mode,
                monospace_font=monospace_font,
                show_submit_link=show_submit_link,
                show_guestbook_link=show_guestbook_link,
                show_contact_link=show_contact_link,
                rss_enabled=rss_enabled,
                suggest_filename_labels=suggest_filename_labels,
                use_image_filename_as_alt=use_image_filename_as_alt,
                submissions_database=request.form.get("submissions_database"),
                guestbook_database=request.form.get("guestbook_database"),
                contact_database=request.form.get("contact_database"),
            )
            logo_upload = request.files.get("logo")
            if logo_upload and logo_upload.filename:
                save_logo(project_root, logo_upload.stream)
            elif request.form.get("remove_logo") == "on":
                (project_root / LOGO_SOURCE).unlink(missing_ok=True)
            settings = project_settings(project_root)
        except (SourceError, OSError, ValueError) as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(saved=True, settings=settings)

    @app.post("/api/site/empty")
    def empty_site_api():
        require_local_csrf()
        if request.form.get("confirm") != "yes":
            return jsonify(error="Confirm clearing the site before continuing."), 400
        message = request.form.get("message", "")
        if len(message) > 2000:
            return jsonify(error="The empty-site message must be 2000 characters or fewer."), 400
        try:
            result = clear_site(
                project_root,
                keep_data=request.form.get("keep_data", "yes").lower()
                not in {"off", "false", "0", "no"},
                message=message if message else None,
            )
        except (SourceError, FileNotFoundError, OSError, ValueError) as exc:
            return jsonify(error=f"Unable to clear the site: {exc}"), 400
        return jsonify(cleared=True, **result)

    @app.put("/api/settings/theme")
    def save_theme_setting():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        expected_token = session.get("csrf_token", "")
        supplied_token = request.form.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
            abort(403)
        try:
            dark_mode = request.form.get("dark_mode") in {"on", "true", "1"}
            settings = save_site_dark_mode(project_root, dark_mode)
            build(project_root, include_drafts=True)
            summary = author_output_summary()
        except (SourceError, FileNotFoundError, OSError, ValueError) as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(
            saved=True,
            dark_mode=settings["dark_mode"],
            published=summary["published_count"],
            drafts=summary["draft_count"],
            output=summary["output_dir"],
            output_display=summary["output_dir_display"],
            index_exists=summary["index_exists"],
            output_stale=summary["output_stale"],
            output_file_count=summary["output_file_count"],
        )

    @app.post("/api/markdown-preview")
    def markdown_preview_api():
        require_local_csrf()
        source = request.form.get("text", "")
        if len(source) > 200_000:
            return jsonify(error="Text preview is limited to 200,000 characters."), 413
        return jsonify(html=render_markdown(source))

    @app.get("/history/<slug>")
    def post_history_page(slug: str):
        token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
        try:
            revisions = get_post_history(project_root, slug)
            compare_id = request.args.get("compare", "")
            revision_diff = None
            if compare_id:
                selected_revision = next(
                    (item for item in revisions if item["revision"] == compare_id),
                    None,
                )
                if selected_revision is None:
                    abort(404)
                snapshot = (
                    project_root / ".author-history" / compare_id
                    / selected_revision["post_file"]
                ).read_text(encoding="utf-8")
                current_source = None
                for source in posts_dir.glob("*.txt"):
                    try:
                        if parse_post(source).slug == slug:
                            current_source = source
                            break
                    except (SourceError, OSError, UnicodeError):
                        continue
                if current_source is None:
                    raise SourceError(f"Post '{slug}' no longer exists.")
                current = current_source.read_text(encoding="utf-8")
                revision_diff = "\n".join(difflib.unified_diff(
                    snapshot.splitlines(),
                    current.splitlines(),
                    fromfile=f"{compare_id} (saved revision)",
                    tofile="current post",
                    lineterm="",
                )) or "No changes from this revision."
        except SourceError as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        return render_template(
            "history.html.jinja",
            csrf_token=token,
            project_root=project_root,
            slug=slug,
            revisions=revisions,
            revision_diff=revision_diff,
            compared_revision=request.args.get("compare", ""),
        )

    @app.get("/media")
    def media_audit_page():
        try:
            findings = audit_media(project_root)
        except (SourceError, OSError, UnicodeError) as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        return render_template(
            "media.html.jinja",
            project_root=project_root,
            findings=findings,
        )

    @app.post("/history/<slug>/<revision>")
    def restore_history_page(slug: str, revision: str):
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        expected_token = session.get("csrf_token", "")
        supplied_token = request.form.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(
            expected_token, supplied_token
        ):
            abort(403)
        if request.form.get("confirm") != "yes":
            abort(400)
        try:
            restore_post_revision(project_root, slug=slug, revision=revision)
        except (SourceError, OSError) as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        try:
            build(project_root, include_drafts=True)
        except (SourceError, OSError, UnicodeError) as exc:
            return (
                render_template(
                    "author_error.html.jinja",
                    message=f"Revision restored, but refreshing the local preview failed: {exc}",
                ),
                422,
            )
        return redirect(
            f"/edit/{slug}?desktop=1" if request.args.get("desktop") == "1"
            else f"/edit/{slug}"
        )

    @app.get("/posts")
    def posts_page():
        token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
        desktop_mode = request.args.get("desktop") == "1"
        if desktop_mode:
            desktop_stream_posts, total = desktop_post_page(
                0, limit=DESKTOP_STREAM_PAGE_SIZE
            )
            return render_template(
                "desktop_posts.html.jinja",
                csrf_token=token,
                project_root=project_root,
                desktop_stream_posts=desktop_stream_posts,
                desktop_stream_next=(
                    len(desktop_stream_posts) if len(desktop_stream_posts) < total else None
                ),
                desktop_stream_total=total,
                focus_slug=request.args.get("focus", ""),
                create_new=request.args.get("new") == "1",
            )
        query = request.args.get("q", "").strip()
        status_filter = request.args.get("status", "all")
        if status_filter not in {"all", "published", "draft"}:
            abort(400)

        posts = []
        parse_errors = []
        for source in sorted(posts_dir.glob("*.txt")):
            try:
                post = parse_post(source)
                subitems = []
                for item in post.subitems:
                    if (
                        item.kind == "document"
                        and Path(item.filename).suffix.lower() in RENDERED_DOCUMENT_EXTENSIONS
                    ):
                        item = replace(
                            item,
                            text_html=render_markdown(
                                (media_dir / item.filename).read_text(encoding="utf-8")
                            ),
                        )
                    elif (
                        item.kind == "document"
                        and Path(item.filename).suffix.lower() in HTML_DOCUMENT_EXTENSIONS
                    ):
                        item = replace(
                            item,
                            text_html=sanitize_document_html(
                                (media_dir / item.filename).read_text(encoding="utf-8")
                            ),
                        )
                    subitems.append(item)
                posts.append(replace(post, subitems=tuple(subitems)))
            except (SourceError, OSError, UnicodeError) as exc:
                parse_errors.append(str(exc))

        posts.sort(key=lambda post: (post.timestamp, post.slug), reverse=True)
        normalized_query = query.casefold()
        filtered_posts = [
            post
            for post in posts
            if (status_filter == "all" or post.status == status_filter)
            and (
                not normalized_query
                or normalized_query in post.title.casefold()
                or normalized_query in post.slug.casefold()
                or normalized_query in post.summary.casefold()
            )
        ]
        return render_template(
            "posts.html.jinja",
            posts=filtered_posts,
            query=query,
            status_filter=status_filter,
            parse_errors=parse_errors,
            project_root=project_root,
            csrf_token=token,
            media_prefix="/preview/vv/",
        )

    @app.post("/build")
    def build_site_page():
        require_local_csrf()
        return_to = request.form.get("return_to")
        destination = return_to if return_to in {"/", "/posts"} else "/"
        try:
            published, drafts, output_dir = build_published_site(project_root)
        except (SourceError, OSError, UnicodeError, ValueError) as exc:
            flash(f"Build failed: {exc}", "error")
        else:
            flash(
                f"Built {published} published post(s), skipped {drafts} draft(s), "
                f"to {output_dir}.",
                "success",
            )
        return redirect(destination)

    @app.post("/api/build")
    def build_site_api():
        require_local_csrf()
        try:
            published, drafts, _output_dir = build_published_site(project_root)
            summary = author_output_summary()
        except (SourceError, OSError, UnicodeError, ValueError) as exc:
            return jsonify(error=f"Build failed: {exc}"), 400
        return jsonify(
            built=True,
            published=published,
            drafts=drafts,
            output=summary["output_dir"],
            output_display=summary["output_dir_display"],
            index_exists=summary["index_exists"],
            output_stale=summary["output_stale"],
            output_file_count=summary["output_file_count"],
        )

    @app.post("/api/posts/<slug>/status", endpoint="post_status_api")
    @app.post("/posts/<slug>/status")
    def set_post_status_page(slug: str):
        api_request = request.path.startswith("/api/")
        require_local_csrf()
        target_status = request.form.get("status", "")
        if target_status not in {"published", "draft"}:
            if api_request:
                return jsonify(error="Status must be 'published' or 'draft'."), 400
            abort(400)

        try:
            set_post_status(project_root, slug=slug, status=target_status)
        except (SourceError, RevisionConflict, OSError, UnicodeError) as exc:
            if api_request:
                return jsonify(error=f"Status update failed: {exc}"), 400
            flash(f"Status update failed: {exc}", "error")
            return redirect("/posts")

        action_label = "Published" if target_status == "published" else "Reverted to draft"
        try:
            build(project_root, include_drafts=True)
            summary = author_output_summary()
        except (SourceError, OSError, UnicodeError, ValueError) as exc:
            if api_request:
                return jsonify(
                    error=f"{action_label} '{slug}', but refreshing the local preview failed: {exc}"
                ), 422
            flash(
                f"{action_label} '{slug}', but refreshing the local preview failed: {exc}",
                "error",
            )
            return redirect("/posts")

        if api_request:
            return jsonify(
                updated=True,
                slug=slug,
                status=target_status,
                published=summary["published_count"],
                drafts=summary["draft_count"],
                output=summary["output_dir"],
                output_display=summary["output_dir_display"],
                index_exists=summary["index_exists"],
                output_stale=summary["output_stale"],
            )
        flash(
            f"{action_label} '{slug}'. Build {summary['output_dir_display']}/ "
            "to update the published site. Nothing was deployed.",
            "success",
        )
        return redirect("/posts")

    @app.post("/api/posts/<slug>/delete", endpoint="delete_post_api")
    @app.post("/posts/<slug>/delete")
    def delete_post_page(slug: str):
        api_request = request.path.startswith("/api/")
        require_local_csrf()
        if request.form.get("confirm") != "yes":
            abort(400)
        try:
            _, media_count = delete_post(project_root, slug=slug)
        except (SourceError, OSError, UnicodeError) as exc:
            if api_request:
                return jsonify(error=f"Delete failed: {exc}"), 400
            flash(f"Delete failed: {exc}", "error")
            return redirect("/posts")

        media_summary = (
            f"{media_count} owned media asset(s)"
            if media_count
            else "no owned media assets"
        )
        flash(
            f"Deleted '{slug}' and {media_summary}. Build the published site "
            "to update its output; nothing was deployed.",
            "success",
        )
        if api_request:
            return jsonify(deleted=True)
        return redirect("/posts")

    @app.post("/api/posts")
    @app.put("/api/posts/<slug>")
    def save_post(slug: str | None = None):
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)

        expected_token = session.get("csrf_token", "")
        supplied_token = request.form.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
            abort(403)

        try:
            payload = json.loads(request.form["payload"])
            if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                raise SourceError("The submitted post must include an items list.")
            if not payload["items"]:
                raise SourceError("Add at least one content item.")
            if slug is not None and payload.get("slug") != slug:
                raise SourceError("The post slug cannot be changed while editing.")

            with tempfile.TemporaryDirectory(prefix="site-author-") as temporary:
                temporary_dir = Path(temporary)
                normalized_items = []
                upload_index = 0

                def get_upload(file_key: str, kind: str) -> Path:
                    nonlocal upload_index
                    if not isinstance(file_key, str) or not file_key:
                        raise SourceError("A selected file is missing from the upload.")
                    upload = request.files.get(file_key)
                    if upload is None or not upload.filename:
                        raise SourceError("A selected file is missing from the upload.")
                    suffix = Path(upload.filename).suffix.lower()
                    if not suffix:
                        raise SourceError(f"{upload.filename}: file extension is required.")

                    path = temporary_dir / f"upload-{upload_index}{suffix}"
                    upload_index += 1
                    upload.save(path)
                    if kind == "image":
                        try:
                            return normalize_image(path, temporary_dir)
                        except SourceError as exc:
                            raise SourceError(
                                str(exc).replace(str(path), upload.filename, 1)
                            ) from exc
                    if path.stat().st_size > MAX_DEPLOYED_FILE_BYTES:
                        raise SourceError(
                            f"{upload.filename}: file exceeds the "
                            f"{MAX_DEPLOYED_FILE_BYTES}-byte deployment limit."
                        )
                    if kind == "audio" and suffix != ".mp3":
                        raise SourceError(f"{upload.filename}: audio must be an MP3.")
                    if kind == "document" and suffix not in DOCUMENT_EXTENSIONS:
                        raise SourceError(
                            f"{upload.filename}: unsupported document type '{suffix}'."
                        )
                    return path

                for item in payload["items"]:
                    if not isinstance(item, dict):
                        raise SourceError("Every content item must be an object.")
                    item_type = item.get("type")
                    title = item.get("title", "")
                    if title is None:
                        title = ""
                    if not isinstance(title, str):
                        raise SourceError("Item titles must be text.")

                    if item_type == "text":
                        has_text = "text" in item
                        has_html = "html" in item
                        if has_text == has_html:
                            raise SourceError(
                                "Text items require exactly one of 'text' or 'html'."
                            )
                        content_key = "text" if has_text else "html"
                        content = item[content_key]
                        if not isinstance(content, str) or not content.strip():
                            raise SourceError("Text items cannot be empty.")
                        normalized_items.append({
                            "type": "text",
                            "title": title,
                            content_key: content,
                        })
                    elif item_type == "gallery":
                        media = item.get("media")
                        if not isinstance(media, list) or not media:
                            raise SourceError("Choose at least one image for each gallery.")
                        normalized_media = []
                        for image in media:
                            if not isinstance(image, dict):
                                raise SourceError("Gallery images must be objects.")
                            alt = image.get("alt", "")
                            if not isinstance(alt, str):
                                raise SourceError("Image alt text must be text.")
                            if isinstance(image.get("file"), str) and "file_key" not in image:
                                normalized_media.append(
                                    {"file": image["file"], "alt": alt}
                                )
                            else:
                                normalized_media.append(
                                    {
                                        "path": get_upload(image.get("file_key"), "image"),
                                        "alt": alt,
                                    }
                                )
                        normalized_items.append(
                            {"type": "gallery", "title": title, "media": normalized_media}
                        )
                    elif item_type == "audio":
                        raw_media = item.get("media")
                        if raw_media is None:
                            raw_media = [{
                                "file": item.get("file"),
                                "file_key": item.get("file_key"),
                                "title": title,
                            }]
                            group_title = ""
                        else:
                            group_title = title
                        if not isinstance(raw_media, list) or not raw_media:
                            raise SourceError("Choose at least one MP3 for each audio item.")
                        normalized_media = []
                        for track in raw_media:
                            if not isinstance(track, dict):
                                raise SourceError("Audio tracks must be objects.")
                            track_title = track.get("title", "")
                            if track_title is None:
                                track_title = ""
                            if not isinstance(track_title, str):
                                raise SourceError("Audio track labels must be text.")
                            if isinstance(track.get("file"), str) and "file_key" not in track:
                                normalized_track = {"file": track["file"]}
                            else:
                                normalized_track = {
                                    "path": get_upload(track.get("file_key"), "audio")
                                }
                            if track_title.strip():
                                normalized_track["title"] = track_title.strip()
                            normalized_media.append(normalized_track)
                        normalized_audio = {"type": "audio", "media": normalized_media}
                        if group_title:
                            normalized_audio["title"] = group_title
                        normalized_items.append(normalized_audio)
                    elif item_type == "document":
                        if isinstance(item.get("file"), str) and "file_key" not in item:
                            normalized_items.append(
                                {
                                    "type": "document",
                                    "title": title,
                                    "description": item.get("description", ""),
                                    "file": item["file"],
                                }
                            )
                        else:
                            path = get_upload(item.get("file_key"), item_type)
                            normalized_items.append(
                                {
                                    "type": "document",
                                    "title": title,
                                    "description": item.get("description", ""),
                                    "path": path,
                                }
                            )
                    elif item_type == "youtube":
                        raw_videos = item.get("videos")
                        if raw_videos is None:
                            raw_videos = [{"video_url": item.get("video_url")}]
                            group_title = title.strip()
                        else:
                            group_title = title.strip()
                        if not isinstance(raw_videos, list) or not raw_videos:
                            raise SourceError("Add at least one YouTube video to each item.")
                        videos = []
                        for video in raw_videos:
                            if not isinstance(video, dict):
                                raise SourceError("YouTube videos must be objects.")
                            video_title = video.get("title", "")
                            if video_title is None:
                                video_title = ""
                            if not isinstance(video_title, str):
                                raise SourceError("YouTube video titles must be text.")
                            video_id = extract_youtube_video_id(
                                video.get("video_url", video.get("video_id")),
                                "YouTube video",
                            )
                            normalized_video = {"video_id": video_id}
                            if video_title.strip():
                                normalized_video["title"] = video_title.strip()
                            videos.append(normalized_video)
                        normalized_youtube = {"type": "youtube", "videos": videos}
                        if group_title:
                            normalized_youtube["title"] = group_title
                        normalized_items.append(normalized_youtube)
                    else:
                        raise SourceError(f"Unsupported content item type: {item_type}")

                with project_mutation_lock(project_root):
                    if slug is None:
                        post_path = create_post(
                            project_root,
                            title=payload.get("title", ""),
                            slug=payload.get("slug", ""),
                            timestamp=payload.get("timestamp"),
                            status=payload.get("status", "draft"),
                            summary=payload.get("summary", ""),
                            items=normalized_items,
                        )
                        post_slug = payload.get("slug", "")
                    else:
                        revision_token = payload.get("revision")
                        if not isinstance(revision_token, str):
                            raise SourceError("Reload the post before editing it.")
                        post_path = update_post(
                            project_root,
                            title=payload.get("title", ""),
                            slug=slug,
                            timestamp=payload.get("timestamp"),
                            status=payload.get("status", "draft"),
                            summary=payload.get("summary", ""),
                            items=normalized_items,
                            expected_revision=revision_token,
                        )
                        post_slug = slug
                    saved_record = get_post_record(project_root, post_slug)
                    revision = saved_record["_revision"]
                    item_references = []
                    for saved_item in saved_record["items"]:
                        reference = {}
                        if saved_item["type"] in {"gallery", "audio"}:
                            reference["media"] = [
                                {"file": media_item["file"]}
                                for media_item in saved_item["media"]
                            ]
                        elif saved_item["type"] == "document":
                            reference["file"] = saved_item["file"]
                        item_references.append(reference)
            return jsonify(
                saved=True,
                post=post_path.relative_to(project_root).as_posix(),
                slug=post_slug,
                revision=revision,
                item_references=item_references,
                preview_stale=True,
            ), 201 if slug is None else 200
        except KeyError as exc:
            return jsonify(error=f"Missing form field: {exc.args[0]}"), 400
        except RevisionConflict as exc:
            return jsonify(error=str(exc)), 409
        except (json.JSONDecodeError, SourceError, OSError, TypeError, ValueError) as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/deploy")
    def deploy_site():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)

        expected_token = session.get("csrf_token", "")
        supplied_token = request.form.get("csrf_token", "")
        if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
            abort(403)

        try:
            output = deploy_pages(project_root)
        except SourceError as exc:
            return jsonify(error=str(exc)), 400
        except (FileNotFoundError, OSError, ValueError) as exc:
            return jsonify(error=f"Unable to deploy site: {exc}"), 400
        return jsonify(deployed=True, output=output)

    @app.post("/api/deploy/stream")
    def deploy_site_stream():
        require_local_csrf()
        events: queue.Queue[dict[str, object]] = queue.Queue()

        def run_deployment() -> None:
            try:
                output = deploy_pages_stream(
                    project_root,
                    lambda line: events.put({"type": "output", "line": line}),
                )
                events.put({"type": "complete", "output": output})
            except (SourceError, FileNotFoundError, OSError, ValueError) as exc:
                events.put({"type": "error", "error": f"Unable to deploy site: {exc}"})

        def stream_events():
            worker = threading.Thread(
                target=run_deployment,
                daemon=True,
                name="folio-pages-deployment",
            )
            worker.start()
            while True:
                try:
                    event = events.get(timeout=15)
                except queue.Empty:
                    yield "{\"type\":\"waiting\"}\n"
                    continue
                yield json.dumps(event, ensure_ascii=False) + "\n"
                if event["type"] in {"complete", "error"}:
                    break

        return Response(
            stream_with_context(stream_events()),
            mimetype="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/built-site-preview")
    def open_built_site_preview():
        require_local_csrf()

        try:
            include_drafts = request.form.get("include_drafts") == "yes"
            inline_preview = request.form.get("inline_preview") == "yes"
            published, drafts = build(project_root, include_drafts=include_drafts)
            summary = author_output_summary()
            output_dir = (
                preview_dir
                if include_drafts
                else output_directory(project_root, load_config(project_root))
            )
            if not (output_dir / "index.html").is_file():
                raise SourceError(f"{output_dir}: build did not create index.html")
            if inline_preview:
                url = "/preview/" if include_drafts else "/published-preview/"
            else:
                url = built_site_preview.open(output_dir)
        except (SourceError, OSError, UnicodeError, ValueError, RuntimeError) as exc:
            return jsonify(error=f"Unable to build or open the site: {exc}"), 400
        return jsonify(
            opened=True,
            inline_preview=inline_preview,
            output=str(output_dir),
            url=url,
            drafts_included=include_drafts,
            published=published,
            drafts=drafts,
            output_display=summary["output_dir_display"],
            index_exists=summary["index_exists"],
            output_stale=summary["output_stale"],
            output_file_count=summary["output_file_count"],
        )

    @app.get("/preview")
    def preview_redirect():
        return redirect("/preview/")

    @app.get("/preview/")
    def preview_index():
        # The first direct preview visit needs an initial artifact. Later
        # refreshes go through /api/built-site-preview so build progress and
        # errors are reported by the authoring UI.
        if not (preview_dir / "index.html").is_file():
            try:
                build(project_root, include_drafts=True)
            except (SourceError, OSError, UnicodeError) as exc:
                return render_template("author_error.html.jinja", message=str(exc)), 422
        return send_from_directory(preview_dir, "index.html")

    @app.get("/preview/<path:filename>")
    def preview_asset(filename: str):
        return send_from_directory(preview_dir, filename)

    @app.get("/author-media/<path:filename>")
    def author_document_asset(filename: str):
        if (
            Path(filename).name != filename
            or MEDIA_FILENAME_PATTERN.fullmatch(filename) is None
            or Path(filename).suffix.lower() not in DOCUMENT_EXTENSIONS
        ):
            abort(404)
        return send_from_directory(media_dir, filename)

    @app.get("/published-preview")
    def published_preview_redirect():
        return redirect("/published-preview/")

    @app.get("/published-preview/")
    def published_preview_index():
        try:
            output_dir = output_directory(project_root, load_config(project_root))
        except (SourceError, OSError, UnicodeError, ValueError) as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        if not (output_dir / "index.html").is_file():
            return render_template(
                "author_error.html.jinja",
                message=f"Build {output_dir} before previewing the published output.",
            ), 404
        return send_from_directory(output_dir, "index.html")

    @app.get("/published-preview/<path:filename>")
    def published_preview_asset(filename: str):
        try:
            output_dir = output_directory(project_root, load_config(project_root))
        except (SourceError, OSError, ValueError) as exc:
            return render_template("author_error.html.jinja", message=str(exc)), 422
        return send_from_directory(output_dir, filename)

    return app


def run_authoring_app(project_root: Path, port: int = 8765) -> None:
    if not 1 <= port <= 65_535:
        raise ValueError("port must be between 1 and 65535")
    url = f"http://127.0.0.1:{port}/"
    threading.Timer(0.8, lambda: webbrowser.open_new_tab(url)).start()
    create_app(project_root).run(
        host="127.0.0.1",
        port=port,
        debug=False,
        use_reloader=False,
    )


class AuthoringServer:
    """Own a loopback authoring server for a desktop webview shell."""

    def __init__(self, project_root: Path, port: int = 0) -> None:
        if not 0 <= port <= 65_535:
            raise ValueError("port must be between 0 and 65535")
        self._app = create_app(project_root)
        self._server = make_server(
            "127.0.0.1", port, self._app, threaded=True,
        )
        self._thread = Thread(
            target=self._server.serve_forever,
            name="folio-authoring-server",
            daemon=True,
        )

    @property
    def app(self) -> Flask:
        """The app owned by this server, including its preview lifecycle."""
        return self._app

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/"

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        try:
            if self._thread.is_alive():
                self._server.shutdown()
                self._thread.join(timeout=5)
        finally:
            try:
                self._server.server_close()
            finally:
                self._app.extensions["author_built_site_preview"].stop()

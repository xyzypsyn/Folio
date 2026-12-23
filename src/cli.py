import argparse
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

import yaml

from .authoring import (
    audit_media,
    create_post as create_authored_post,
    delete_post,
    get_post_history,
    get_post_record,
    restore_post_revision,
    update_post,
)
from .builder import build
from .config import load_config, output_directory
from .deployment import deploy_pages
from .frontmatter import SourceError
from .parser import parse_post
from .site_branding import LOGO_SOURCE, save_logo
from .site_clear import clear_site
from .site_settings import create_and_configure_pages_project
from .workspaces import select_author_project, workspace_state_path


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def clean_generated_outputs(project_root: Path) -> None:
    config = load_config(project_root)
    output_dir = output_directory(project_root, config)
    preview_dir = (project_root / ".author-preview").resolve()
    for path in (output_dir, preview_dir):
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()


def run_cli_menu(project_root: Path, input_fn=input) -> int:
    while True:
        print(f"\nFolio — {project_root}")
        print("  1. Open browser editor")
        print("  2. Build published site")
        print("  3. List posts")
        print("  4. Deploy with Wrangler")
        print("  5. Switch or create site project")
        print("  6. Delete a post")
        print("  7. Open Folio desktop app")
        print("  8. Clear the published site")
        print("  q. Quit")
        try:
            choice = input_fn("Select an action: ").strip().lower()
        except EOFError:
            return 0
        if choice in {"q", "quit", "0"}:
            return 0
        if choice == "1":
            from .webapp import run_authoring_app

            try:
                run_authoring_app(project_root)
            except (OSError, SourceError, ValueError) as exc:
                print(f"Folio GUI failed: {exc}", file=sys.stderr)
                return 1
            return 0
        if choice in {"2", "3"}:
            command = "build" if choice == "2" else "list"
            author_main(["--project-dir", str(project_root), command])
            continue
        if choice == "4":
            confirm = input_fn(
                "Deploy the published site to Cloudflare Pages now? [y/N]: "
            ).strip().lower()
            if confirm in {"y", "yes"}:
                author_main(["--project-dir", str(project_root), "deploy"])
            continue
        if choice == "5":
            try:
                project_root = select_author_project(
                    setup=True,
                    state_file=workspace_state_path(),
                    interactive=True,
                    initialize_if_empty=True,
                )
            except (OSError, SourceError, ValueError) as exc:
                print(f"Project selection failed: {exc}", file=sys.stderr)
            continue
        if choice == "6":
            slug = input_fn("Post slug to delete: ").strip()
            if not slug:
                print("A post slug is required.")
                continue
            confirm = input_fn(
                f"Permanently delete '{slug}' and its owned media? [y/N]: "
            ).strip().lower()
            if confirm in {"y", "yes"}:
                author_main(
                    [
                        "--project-dir",
                        str(project_root),
                        "delete",
                        slug,
                        "--yes",
                    ]
                )
        if choice == "7":
            from .desktop import run_desktop
            try:
                run_desktop(project_root)
            except (OSError, SourceError, ValueError) as exc:
                print(f"Folio desktop failed: {exc}", file=sys.stderr)
                return 1
            return 0
            continue
        if choice == "8":
            keep_data = input_fn(
                "Keep source posts, media, and revisions? [Y/n]: "
            ).strip().lower() not in {"n", "no"}
            message = input_fn("Optional message for the empty index (press Enter to skip): ").strip()
            confirmation = (
                "Build an empty site"
                + (" and delete source content" if not keep_data else " while keeping source content")
                + ". A later Deploy rebuilds from source and uploads retained Published posts. "
                "This temporary empty index and its message are not deployed. Continue? [y/N]: "
            )
            confirm = input_fn(confirmation).strip().lower()
            if confirm in {"y", "yes"}:
                command = ["empty-site", "--yes"]
                if keep_data:
                    command.append("--keep-data")
                else:
                    command.append("--delete-data")
                if message:
                    command.extend(["--message", message])
                author_main(["--project-dir", str(project_root), *command])
            continue
        print("Choose 1, 2, 3, 4, 5, 6, 7, 8, or q.")


def author_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="folio",
        description="Write and publish a local static site with Folio.",
        epilog=(
            "Most common folio commands:\n"
            "  serve      Open the browser-based authoring app\n"
            "  desktop    Open the Folio desktop app\n"
            "  build      Build the static site\n"
            "  deploy     Deploy to Cloudflare Pages with Wrangler\n"
            "  pages-create  Create a Cloudflare Pages project\n"
            "  list       List posts\n"
            "  add-post   Create a post from structured YAML or text\n\n"
            "Run `folio` in a terminal for the interactive command menu; "
            "use `folio --gui` to open the browser editor.\n"
            "Run with --help or -h for further options. See USER_GUIDE.md for details."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--project-dir",
        type=Path,
        help="use this Folio project",
    )
    parser.add_argument(
        "--setup",
        action="store_true",
        help="choose or initialize a site project before opening the menu or GUI",
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "-g",
        "--gui",
        action="store_true",
        help="open the browser-based authoring app",
    )
    subparsers = parser.add_subparsers(dest="command")

    def add_project_dir_option(command_parser: argparse.ArgumentParser) -> None:
        command_parser.add_argument(
            "--project-dir",
            type=Path,
            default=argparse.SUPPRESS,
            help="use this Folio project",
        )

    serve_parser = subparsers.add_parser(
        "serve",
        help="open the browser-based authoring app",
        description="Open the local browser-based authoring app.",
    )
    add_project_dir_option(serve_parser)
    serve_parser.add_argument(
        "--port",
        type=int,
        default=argparse.SUPPRESS,
        help="port for the local web app (default: 8765)",
    )

    desktop_parser = subparsers.add_parser(
        "desktop",
        help="open the browser editor in a Folio desktop window",
        description=(
            "Open the browser editor in Folio's GTK application shell. "
            "Pass --experimental-gtk to open the legacy GTK editor."
        ),
    )
    add_project_dir_option(desktop_parser)
    desktop_parser.add_argument(
        "--experimental-gtk",
        action="store_true",
        help="open the legacy GTK editor (experimental)",
    )

    setup_parser = subparsers.add_parser(
        "setup",
        help="choose or initialize a site project",
        description="Choose, initialize, and remember a site project.",
    )
    add_project_dir_option(setup_parser)

    build_parser = subparsers.add_parser("build", help="build the static site")
    add_project_dir_option(build_parser)
    logo_parser = subparsers.add_parser("logo", help="set or remove the site logo and icon")
    add_project_dir_option(logo_parser)
    logo_action = logo_parser.add_mutually_exclusive_group(required=True)
    logo_action.add_argument("--file", type=Path, help="image to use as the site logo")
    logo_action.add_argument("--remove", action="store_true", help="remove the site logo")

    clean_parser = subparsers.add_parser(
        "clean",
        help="remove generated site and preview output",
    )
    add_project_dir_option(clean_parser)

    empty_site_parser = subparsers.add_parser(
        "empty-site",
        help="replace the published site with an empty index",
        description=(
            "Build an empty published index. Source posts, media, and revisions "
            "are kept unless --delete-data is specified. A later normal Deploy "
            "rebuilds from project files and uploads retained Published posts; "
            "the temporary empty index and its message are not deployed."
        ),
    )
    add_project_dir_option(empty_site_parser)
    data_action = empty_site_parser.add_mutually_exclusive_group()
    data_action.add_argument(
        "--keep-data",
        action="store_true",
        help="preserve source posts, media, and revisions (the default)",
    )
    data_action.add_argument(
        "--delete-data",
        action="store_true",
        help="delete source posts, media, and revisions after the empty build succeeds",
    )
    empty_site_parser.add_argument(
        "--message",
        default=None,
        help="optional message to show on the empty index",
    )
    empty_site_parser.add_argument(
        "--yes",
        action="store_true",
        required=True,
        help="confirm replacing the published site",
    )

    deploy_parser = subparsers.add_parser(
        "deploy",
        help="build and deploy the site to Cloudflare Pages with Wrangler",
    )
    add_project_dir_option(deploy_parser)

    pages_create_parser = subparsers.add_parser(
        "pages-create",
        help="create and configure a Cloudflare Pages Direct Upload project",
    )
    add_project_dir_option(pages_create_parser)
    pages_create_parser.add_argument("name", help="new Cloudflare Pages project name")
    pages_create_parser.add_argument("--branch", default="main", help="production branch (default: main)")

    list_parser = subparsers.add_parser("list", help="list posts")
    add_project_dir_option(list_parser)
    list_parser.add_argument(
        "--status",
        choices=["all", "published", "draft"],
        default="all",
    )
    list_parser.add_argument("--search", default="")

    export_parser = subparsers.add_parser(
        "export",
        help="export a post as editable YAML",
    )
    add_project_dir_option(export_parser)
    export_parser.add_argument("slug")
    export_parser.add_argument("--output", type=Path)

    edit_parser = subparsers.add_parser(
        "edit",
        help="update an existing post from structured YAML",
    )
    add_project_dir_option(edit_parser)
    edit_parser.add_argument("slug")
    edit_parser.add_argument("--file", type=Path, required=True)

    delete_parser = subparsers.add_parser(
        "delete",
        help="permanently delete a post and its owned media",
    )
    add_project_dir_option(delete_parser)
    delete_parser.add_argument("slug")
    delete_parser.add_argument(
        "--yes",
        action="store_true",
        required=True,
        help="confirm permanently deleting the post and its owned media",
    )

    history_parser = subparsers.add_parser(
        "history",
        help="list saved revisions for a post",
    )
    add_project_dir_option(history_parser)
    history_parser.add_argument("slug")

    restore_parser = subparsers.add_parser(
        "restore",
        help="restore a saved post revision",
    )
    add_project_dir_option(restore_parser)
    restore_parser.add_argument("slug")
    restore_parser.add_argument("revision")
    restore_parser.add_argument(
        "--yes",
        action="store_true",
        required=True,
        help="confirm replacing the current post",
    )

    media_audit_parser = subparsers.add_parser(
        "media-audit",
        help="report missing, unregistered, or unused media",
    )
    add_project_dir_option(media_audit_parser)

    preview_parser = subparsers.add_parser(
        "preview",
        help="build the draft-inclusive local preview",
    )
    add_project_dir_option(preview_parser)

    add_parser = subparsers.add_parser(
        "add-post",
        help="create a post from structured YAML or text",
    )
    add_project_dir_option(add_parser)
    input_group = add_parser.add_mutually_exclusive_group()
    input_group.add_argument(
        "--file",
        type=Path,
        help="create from a structured YAML record (supports all item types)",
    )
    input_group.add_argument("--text")
    input_group.add_argument("--text-file", type=Path)
    add_parser.add_argument("--title", default="")
    add_parser.add_argument("--slug")
    add_parser.add_argument("--date", dest="post_date")
    add_parser.add_argument(
        "--timestamp",
        help="UTC ISO timestamp with seconds, for example 2026-12-16T16:30:23Z",
    )
    add_parser.add_argument("--status", choices=["published", "draft"], default="draft")
    add_parser.add_argument("--summary", default="")
    add_parser.add_argument("--item-title")

    args = parser.parse_args(argv)
    if args.gui and args.command is not None:
        parser.error("--gui cannot be combined with a command")
    command = args.command or ("serve" if args.gui else "menu")
    if command == "menu" and not sys.stdin.isatty():
        parser.print_help()
        return 0
    if command == "desktop" and args.project_dir is None:
        if args.experimental_gtk:
            from .desktop_gtk_experimental import run_desktop
        else:
            from .desktop import run_desktop
        try:
            return run_desktop()
        except (OSError, SourceError, ValueError) as exc:
            print(f"Folio desktop failed: {exc}", file=sys.stderr)
            return 1
    try:
        project_root = select_author_project(
            project_dir=args.project_dir,
            setup=args.setup or (command == "setup" and args.project_dir is None),
            state_file=workspace_state_path(),
            interactive=sys.stdin.isatty() and command in {"menu", "serve", "setup"},
            initialize_if_empty=command in {"menu", "serve", "setup"},
        )
    except (OSError, SourceError, ValueError) as exc:
        print(f"Folio failed: {exc}", file=sys.stderr)
        return 1

    if command == "setup":
        print(f"Using Folio project: {project_root}")
        return 0
    if command == "desktop":
        if args.experimental_gtk:
            from .desktop_gtk_experimental import run_desktop
        else:
            from .desktop import run_desktop
        try:
            return run_desktop(project_root)
        except (OSError, SourceError, ValueError) as exc:
            print(f"Folio desktop failed: {exc}", file=sys.stderr)
            return 1
    if command == "pages-create":
        try:
            created = create_and_configure_pages_project(project_root, args.name, args.branch)
        except (OSError, SourceError, ValueError) as exc:
            print(f"Pages project creation failed: {exc}", file=sys.stderr)
            return 1
        address = f"https://{created['domain']}" if created["domain"] else "See Cloudflare Pages for the assigned address."
        print(f"Created Pages project '{created['name']}' and configured Folio. {address}")
        print("Run `folio deploy` when you are ready to publish the site.")
        return 0
    if command == "menu":
        return run_cli_menu(project_root)
    if command == "logo":
        try:
            if args.remove:
                (project_root / LOGO_SOURCE).unlink(missing_ok=True)
                print("Removed the site logo and icon.")
            else:
                with args.file.open("rb") as source:
                    save_logo(project_root, source)
                print("Saved the site logo. Build or deploy to update the site and icon.")
        except (OSError, SourceError, ValueError) as exc:
            print(f"Folio logo failed: {exc}", file=sys.stderr)
            return 1
        return 0
    if command == "clean":
        try:
            clean_generated_outputs(project_root)
        except (OSError, SourceError, ValueError) as exc:
            print(f"Folio clean failed: {exc}", file=sys.stderr)
            return 1
        print("Removed the configured build output and local Folio preview.")
        return 0
    if command == "empty-site":
        try:
            result = clear_site(
                project_root,
                keep_data=not args.delete_data,
                message=args.message,
            )
        except (SourceError, FileNotFoundError, OSError, ValueError) as exc:
            print(f"Empty site failed: {exc}", file=sys.stderr)
            return 1
        data_message = (
            "Source posts, media, and revisions were kept."
            if result["kept_data"]
            else "Source posts, media, and revisions were deleted."
        )
        print(f"Built an empty site at {result['output']}. {data_message} Nothing was deployed.")
        return 0
    if command == "add-post":
        try:
            if args.file is not None:
                record = _read_structured_record(args.file)
                slug = record.get("slug")
                items = _resolve_item_paths(record.get("items"), args.file.parent)
                post_date = record.get("date")
                if isinstance(post_date, datetime):
                    post_date = post_date.date().isoformat()
                elif isinstance(post_date, date):
                    post_date = post_date.isoformat()
                destination = create_authored_post(
                    project_root,
                    title=record.get("title", ""),
                    slug=slug,
                    timestamp=record.get("timestamp"),
                    post_date=post_date,
                    status=record.get("status", "draft"),
                    summary=record.get("summary", ""),
                    items=items,
                )
            else:
                if not args.slug:
                    raise SourceError("provide --slug when creating a text post")
                if args.text is None and args.text_file is None:
                    raise SourceError("provide --file, --text, or --text-file")
                text = args.text
                if args.text_file is not None:
                    text = args.text_file.read_text(encoding="utf-8")
                destination = create_post(
                    project_root,
                    title=args.title,
                    slug=args.slug,
                    post_date=args.post_date,
                    timestamp=args.timestamp,
                    status=args.status,
                    summary=args.summary,
                    text=text,
                    item_title=args.item_title,
                )
        except (SourceError, OSError, TypeError, ValueError) as exc:
            print(f"Add post failed: {exc}", file=sys.stderr)
            return 1
        print(f"Created {destination}")
        return 0
    if command == "export":
        try:
            output = yaml.safe_dump(
                get_post_record(project_root, args.slug),
                sort_keys=False,
                allow_unicode=True,
            )
            if args.output is None:
                sys.stdout.write(output)
            else:
                args.output.write_text(output, encoding="utf-8")
                print(f"Exported {args.slug} to {args.output}")
        except (SourceError, OSError) as exc:
            print(f"Export failed: {exc}", file=sys.stderr)
            return 1
        return 0
    if command == "edit":
        try:
            record = _read_structured_record(args.file)
            if "slug" in record and record["slug"] != args.slug:
                raise SourceError("the structured file slug must match the target post")
            revision = record.get("_revision")
            if not isinstance(revision, str):
                raise SourceError("export the post before editing so its revision can be checked")
            destination = update_post(
                project_root,
                slug=args.slug,
                title=record.get("title", ""),
                timestamp=record.get("timestamp"),
                status=record.get("status", "draft"),
                summary=record.get("summary", ""),
                items=_resolve_item_paths(record.get("items"), args.file.parent),
                expected_revision=revision,
            )
        except (SourceError, OSError, TypeError, ValueError) as exc:
            print(f"Edit failed: {exc}", file=sys.stderr)
            return 1
        print(f"Updated {destination}")
        return 0
    if command == "delete":
        try:
            _, media_count = delete_post(project_root, slug=args.slug)
        except (SourceError, OSError, UnicodeError) as exc:
            print(f"Delete failed: {exc}", file=sys.stderr)
            return 1
        print(
            f"Deleted '{args.slug}' and {media_count} owned media asset(s). "
            "Run `folio build` to update published output; nothing was deployed."
        )
        return 0
    if command == "history":
        try:
            revisions = get_post_history(project_root, args.slug)
        except SourceError as exc:
            print(f"History failed: {exc}", file=sys.stderr)
            return 1
        if not revisions:
            print(f"No saved revisions for '{args.slug}'.")
            return 0
        for revision in revisions:
            print(
                f"{revision['revision']}  {revision['created_at']}  "
                f"{revision['title']}"
            )
        return 0
    if command == "restore":
        try:
            destination, current_revision = restore_post_revision(
                project_root,
                slug=args.slug,
                revision=args.revision,
            )
        except (SourceError, OSError) as exc:
            print(f"Restore failed: {exc}", file=sys.stderr)
            return 1
        print(
            f"Restored {destination}; previous state saved as {current_revision}."
        )
        return 0
    if command == "media-audit":
        try:
            findings = audit_media(project_root)
        except (SourceError, OSError, UnicodeError) as exc:
            print(f"Media audit failed: {exc}", file=sys.stderr)
            return 1
        if not findings:
            print("Media manifest and post references are consistent.")
            return 0
        for finding in findings:
            print(
                f"{finding['code']}: {finding['message']}",
                file=sys.stderr,
            )
        return 1
    if command == "list":
        try:
            configured_posts = load_config(project_root).get("paths", {}).get(
                "posts", "content/posts"
            )
            posts = [
                parse_post(path)
                for path in sorted((project_root / configured_posts).glob("*.txt"))
            ]
        except (SourceError, OSError, UnicodeError) as exc:
            print(f"List failed: {exc}", file=sys.stderr)
            return 1
        search = args.search.casefold()
        selected = [
            post
            for post in posts
            if (args.status == "all" or post.status == args.status)
            and (
                not search
                or search in post.title.casefold()
                or search in post.slug.casefold()
                or search in post.summary.casefold()
            )
        ]
        for post in sorted(
            selected,
            key=lambda value: (value.timestamp, value.slug),
            reverse=True,
        ):
            print(
                f"{post.timestamp.isoformat(timespec='seconds')}  "
                f"{post.status:9} {post.slug}  {post.title}"
            )
        return 0
    if command == "preview":
        try:
            published, drafts = build(project_root, include_drafts=True)
        except (SourceError, FileNotFoundError) as exc:
            print(f"Preview failed: {exc}", file=sys.stderr)
            return 1
        print(
            f"Built local preview with {published} published post(s) and "
            f"{drafts} draft(s) in .author-preview/."
        )
        return 0
    if command == "build":
        try:
            published, drafts = build(project_root)
        except SourceError as exc:
            print(f"Build failed: {exc}", file=sys.stderr)
            return 1
        except FileNotFoundError as exc:
            print(f"Build failed: missing file or directory: {exc}", file=sys.stderr)
            return 1
        print(f"Built {published} published post(s); skipped {drafts} draft(s).")
        return 0
    if command == "deploy":
        try:
            output = deploy_pages(project_root)
        except (SourceError, FileNotFoundError, OSError, ValueError) as exc:
            print(f"Deploy failed: {exc}", file=sys.stderr)
            return 1
        print(output)
        return 0

    try:
        from .webapp import run_authoring_app

        run_authoring_app(project_root, port=args.port)
    except (OSError, SourceError, ValueError) as exc:
        print(f"Folio failed: {exc}", file=sys.stderr)
        return 1
    return 0


def create_post(
    project_root: Path,
    *,
    title: str = "",
    slug: str,
    post_date: str | None = None,
    timestamp: str | datetime | None = None,
    status: str,
    summary: str,
    text: str,
    item_title: str | None = None,
) -> Path:
    text_item = {"type": "text", "text": text}
    if item_title:
        text_item["title"] = item_title
    return create_authored_post(
        project_root,
        title=title,
        slug=slug,
        post_date=post_date,
        timestamp=timestamp,
        status=status,
        summary=summary,
        items=[text_item],
    )


def _read_structured_record(path: Path) -> dict[str, object]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SourceError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(value, dict):
        raise SourceError(f"{path}: structured post must be a YAML mapping")
    return value


def _resolve_item_paths(value: object, base_dir: Path) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise SourceError("structured post must include an items list")
    items: list[dict[str, object]] = []
    for source_item in value:
        if not isinstance(source_item, dict):
            raise SourceError("every post item must be a YAML mapping")
        item = dict(source_item)
        if item.get("type") == "gallery":
            media = item.get("media")
            if not isinstance(media, list):
                raise SourceError("gallery items require a media list")
            resolved_media = []
            for source_media in media:
                if not isinstance(source_media, dict):
                    raise SourceError("gallery media entries must be YAML mappings")
                media_item = dict(source_media)
                if "path" in media_item:
                    media_path = Path(media_item["path"]).expanduser()
                    if not media_path.is_absolute():
                        media_path = base_dir / media_path
                    media_item["path"] = media_path
                resolved_media.append(media_item)
            item["media"] = resolved_media
        elif item.get("type") in {"audio", "document"} and "path" in item:
            media_path = Path(item["path"]).expanduser()
            if not media_path.is_absolute():
                media_path = base_dir / media_path
            item["path"] = media_path
        items.append(item)
    return items


def main(argv: list[str] | None = None) -> int:
    args_to_parse = argv if argv is not None else sys.argv[1:]
    if not args_to_parse:
        print("Usage: generator [--help] <command> [<args>]")
        print()
        print("Most common commands:")
        print("  build      Build the local static site")
        print("  author     Open the local browser editor (legacy generator command)")
        print("  clean      Remove generated output")
        print("  add-post   Create a structured text post")
        print()
        print("Run with --help or -h to see further options. See USER_GUIDE.md for details.")
        return 0

    parser = argparse.ArgumentParser(
        prog="generator",
        description="Build the local static site.",
        epilog=(
            "Run with --help or -h for command-specific options. "
            "See USER_GUIDE.md for detailed setup and usage guides."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("build", help="Build the local static site")
    subparsers.add_parser("clean", help="Remove generated output")
    author_parser = subparsers.add_parser(
        "author",
        help="Open the local browser-based authoring tool",
    )
    author_parser.add_argument("--port", type=int, default=8765)

    add_parser = subparsers.add_parser("add-post", help="Create a structured text post")
    add_parser.add_argument("--title", default="")
    add_parser.add_argument("--slug", required=True)
    add_parser.add_argument("--date", dest="post_date")
    add_parser.add_argument(
        "--timestamp",
        help="UTC ISO timestamp with seconds, for example 2026-12-16T16:30:23Z",
    )
    add_parser.add_argument("--status", choices=["published", "draft"], default="draft")
    add_parser.add_argument("--summary", default="")
    add_parser.add_argument("--item-title")
    text_group = add_parser.add_mutually_exclusive_group(required=True)
    text_group.add_argument("--text")
    text_group.add_argument("--text-file", type=Path)
    args = parser.parse_args(argv)

    if args.command == "clean":
        try:
            clean_generated_outputs(PROJECT_ROOT)
        except (OSError, SourceError, ValueError) as exc:
            print(f"Clean failed: {exc}", file=sys.stderr)
            return 1
        print("Removed the configured build output and local Folio preview.")
        return 0
    if args.command == "author":
        from .webapp import run_authoring_app

        try:
            run_authoring_app(PROJECT_ROOT, port=args.port)
        except (OSError, ValueError) as exc:
            print(f"Folio editor failed: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.command == "add-post":
        try:
            text = args.text
            if args.text_file is not None:
                text = args.text_file.read_text(encoding="utf-8")
            destination = create_post(
                PROJECT_ROOT,
                title=args.title,
                slug=args.slug,
                post_date=args.post_date,
                timestamp=args.timestamp,
                status=args.status,
                summary=args.summary,
                text=text,
                item_title=args.item_title,
            )
        except (SourceError, OSError) as exc:
            print(f"Add post failed: {exc}", file=sys.stderr)
            return 1
        print(f"Created {destination.relative_to(PROJECT_ROOT)}")
        return 0

    try:
        published, drafts = build(PROJECT_ROOT)
    except SourceError as exc:
        print(f"Build failed: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"Build failed: missing file or directory: {exc}", file=sys.stderr)
        return 1

    print(f"Built {published} published post(s); skipped {drafts} draft(s).")
    return 0

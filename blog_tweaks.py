"""Small tweaks for the Material blog plugin.

- Flatten the collapsible "Archive" group in the blog navigation so each
  year is a direct, always-visible link.
- Hide posts from years before ``extra.blog_feed_year`` from the main blog
  feed. They stay available through the per-year archive pages.
"""

from __future__ import annotations

import math
from datetime import date

from material.plugins.blog.structure import Archive
from mkdocs.plugins import event_priority
from mkdocs.structure.nav import Section
from mkdocs.utils import get_relative_url
from paginate import Page as Pagination


def _blog_plugin(config):
    for key, plugin in config.plugins.items():
        if key == "material/blog" or plugin.__class__.__name__ == "BlogPlugin":
            return plugin
    return None


def _feed_year(config):
    """First year allowed in the main feed (newer years are always shown)."""
    try:
        configured = int((config.extra or {}).get("blog_feed_year", 0))
    except (TypeError, ValueError):
        configured = 0
    # Never hide the current calendar year, even if the config is stale.
    return max(configured, date.today().year)


def _feed_posts(plugin, config):
    year = _feed_year(config)
    return [p for p in plugin.blog.posts if p.config.date.created.year >= year]


@event_priority(-100)
def on_files(files, config):
    plugin = _blog_plugin(config)
    if not plugin:
        return

    view = plugin.blog
    if not plugin._config_pagination(view):
        return

    step = plugin._config_pagination_per_page(view)
    needed = max(1, math.ceil(len(_feed_posts(plugin, config)) / step))

    # Drop pagination pages that only contain older posts.
    for page in view.pages[needed:]:
        try:
            files.remove(page.file)
        except ValueError:
            pass
    del view.pages[needed:]


@event_priority(-100)
def on_nav(nav, config, files):
    """Remove the collapsible Archive wrapper, keeping its year pages."""
    plugin = _blog_plugin(config)
    if not plugin:
        return

    def flatten(items, parent):
        result = []
        for item in items:
            if isinstance(item, Section):
                if item.children and all(isinstance(c, Archive) for c in item.children):
                    for child in item.children:
                        child.parent = parent
                        result.append(child)
                else:
                    item.children = flatten(item.children, item)
                    result.append(item)
            else:
                result.append(item)
        return result

    nav.items = flatten(nav.items, None)


@event_priority(0)
def on_page_content(html, page, config, files):
    # Remember the original TOC before the blog plugin adds excerpts to views.
    if page.toc.items:
        page._blog_toc_base = list(page.toc.items[0].children)
    return html


@event_priority(-200)
def on_page_context(context, page, config, nav):
    plugin = _blog_plugin(config)
    if not plugin:
        return

    # Only touch the main blog feed (entrypoint and its pagination copies),
    # not archive or category views.
    if plugin._resolve_original(page) is not plugin.blog:
        return

    view = plugin.blog
    feed = _feed_posts(plugin, config)
    paginated = plugin._config_pagination(page)
    step = plugin._config_pagination_per_page(page) if paginated else len(feed)
    index = view.pages.index(page) if paginated else 0
    start = index * step
    page_posts = feed[start:start + step]

    rendered = {id(excerpt.post): excerpt for excerpt in (context.get("posts") or [])}
    new_excerpts = []
    for post in page_posts:
        excerpt = rendered.get(id(post))
        if excerpt is None:
            excerpt = post.excerpt
            if excerpt is not None:
                plugin._render_post(excerpt, page)
        if excerpt is not None:
            new_excerpts.append(excerpt)

    context["posts"] = new_excerpts

    # Fix table of contents entries added for now-hidden posts.
    if plugin._config_toc(page) and page.toc.items:
        base = getattr(page, "_blog_toc_base", None)
        if base is not None:
            children = list(base)
            for excerpt in new_excerpts:
                if excerpt.toc.items and excerpt.toc.items[0] not in children:
                    children.append(excerpt.toc.items[0])
            page.toc.items[0].children = children
        else:
            hidden = {
                id(p.excerpt.toc.items[0])
                for p in plugin.blog.posts
                if p not in page_posts and getattr(p, "excerpt", None) and p.excerpt.toc.items
            }
            page.toc.items[0].children = [
                child for child in page.toc.items[0].children if id(child) not in hidden
            ]

    # Rebuild pagination for the filtered feed.
    if not paginated or len(feed) <= step:
        context["pagination"] = None
    else:
        def url_maker(n):
            return get_relative_url(view.pages[n - 1].url, page.url)

        pagination = Pagination(
            feed,
            page=index + 1,
            items_per_page=step,
            url_maker=url_maker,
        )
        context["pagination"] = lambda args: pagination.pager(
            format=plugin.config.pagination_format,
            show_if_single_page=plugin.config.pagination_if_single_page,
            **args,
        )

    return context

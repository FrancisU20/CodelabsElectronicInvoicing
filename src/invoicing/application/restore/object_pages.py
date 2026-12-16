from collections.abc import Iterator

from invoicing.ports.objects.listing_view import ListingView
from invoicing.ports.objects.object_page import ObjectPage
from invoicing.ports.objects.object_store import ObjectStore


def object_pages(
    objects: ObjectStore, prefix: str, limit: int, view: ListingView = ListingView.REFERENCES
) -> Iterator[ObjectPage]:
    cursor: str | None = None
    finished = False

    def read() -> ObjectPage | None:
        nonlocal cursor, finished
        if finished:
            return None
        page = objects.list_prefix(prefix, limit=limit, cursor=cursor, view=view)
        if page.next_cursor is not None and page.next_cursor == cursor:
            raise ValueError("Non-advancing restore listing")
        cursor = page.next_cursor
        finished = cursor is None
        return page

    return iter(read, None)

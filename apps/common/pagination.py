from urllib.parse import parse_qs, urlparse

from rest_framework.pagination import CursorPagination


class DefaultCursorPagination(CursorPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = ("created_at", "id")

    def get_paginated_response(self, data):
        return self.response_class(
            {
                "items": data,
                "next_cursor": self._cursor_from_link(self.get_next_link()),
                "previous_cursor": self._cursor_from_link(self.get_previous_link()),
            }
        )

    def _cursor_from_link(self, link):
        if link is None:
            return None
        query = parse_qs(urlparse(link).query)
        return query.get(self.cursor_query_param, [None])[0]
